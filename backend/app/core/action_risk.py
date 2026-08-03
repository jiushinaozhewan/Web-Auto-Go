"""动作风险分档（risk_tier）—— 自愈动作引擎的贯穿地基。

四档权限（严重度严格递增）：

- ``diagnose``：只读探测，无副作用（可自动执行）。
- ``try``：低风险幂等操作。
- ``execute``：有副作用，AI 生成候选 / 试跑路径需批准。
- ``forbidden``：任何来源均拒绝。

执行来源（``execution_source``）决定强制策略：

- ``saved_flow``：用户亲手编辑并保存的流程（视为已批准）→ 全档放行（``forbidden`` 除外）。
  定时 / 无头运行照常执行，不因含 ``execute`` 档动作而弹确认。
- ``ai_candidate`` / ``dry_run``：AI 自动建议的候选或试跑 → ``execute`` 档需 ``approved`` 才放行。

设计原则：分档集中在此处定义，执行器只做强制点调用，避免每处各写一套判断（DRY）。
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

# --- 风险档位常量（顺序即严重度） ---
DIAGNOSE = "diagnose"
TRY = "try"
EXECUTE = "execute"
FORBIDDEN = "forbidden"
TRUSTED_READ_PROBE_KEY = "__trusted_read_probe"
TRUSTED_READ_PROBE_SELECTOR_EXISTS = "selector_exists"

RISK_ORDER: Dict[str, int] = {
    DIAGNOSE: 0,
    TRY: 1,
    EXECUTE: 2,
    FORBIDDEN: 3,
}

VALID_TIERS = set(RISK_ORDER)


class ActionRiskBlockedError(Exception):
    """风险分档强制点拦截：某来源下的动作未获批准，不予放行。

    Phase 2 的 AI 候选 / 试跑路径可捕获此异常改为"挂起待批"，
    而非直接中断整个流程。
    """

    def __init__(self, message: str, action_type: str = "", tier: str = ""):
        super().__init__(message)
        self.action_type = action_type
        self.tier = tier


# --- 执行来源常量 ---
SOURCE_SAVED_FLOW = "saved_flow"
SOURCE_AI_CANDIDATE = "ai_candidate"
SOURCE_DRY_RUN = "dry_run"

# 结构类动作：风险取子动作最高档
STRUCTURE_TYPES = {"group", "if", "for_each"}

# 类型默认风险表（缺省时按此取值；单个动作可用 action["risk_tier"] 覆盖）
TYPE_DEFAULT_RISK: Dict[str, str] = {
    # diagnose —— 只读探测，无副作用
    "extract": DIAGNOSE,
    "extract_storage": DIAGNOSE,
    "print": DIAGNOSE,
    "wait": DIAGNOSE,
    "delay": DIAGNOSE,
    "assert": DIAGNOSE,
    "record_result": DIAGNOSE,
    "record_failure": DIAGNOSE,
    "pick": DIAGNOSE,
    "find_colors": DIAGNOSE,
    # try —— 低风险幂等
    "navigate": TRY,
    # execute —— 有副作用
    "click": EXECUTE,
    "fill": EXECUTE,
    "drag": EXECUTE,
    "set_header": EXECUTE,
    "solve_captcha": EXECUTE,
    "ai_interaction": EXECUTE,
    # 注：eval 按 mode、api_request 按 method 动态分档，见 resolve_risk_tier
}

_MAX_DEPTH = 20


def _iter_child_actions(action: Dict[str, Any]) -> List[Dict[str, Any]]:
    """收集结构类 / 自定义动作的子动作。

    不依赖具体容器键名（group/if 的 then/else、for_each、custom 的 actions 等），
    而是扫描所有 list 值里"看起来像动作"（dict 且含 type）的元素。
    过度包含只会抬高档位（安全方向），不会漏判。
    """
    children: List[Dict[str, Any]] = []
    for value in action.values():
        if isinstance(value, list):
            for item in value:
                if isinstance(item, dict) and "type" in item:
                    children.append(item)
    return children


def resolve_risk_tier(action: Dict[str, Any], _depth: int = 0) -> str:
    """解析单个动作的风险档位。

    优先级：显式 ``risk_tier`` 覆盖 → eval/api_request 动态分档 →
    结构/自定义动作取子动作最高档 → 类型默认表 → 未知类型保守当 ``execute``。
    """
    if not isinstance(action, dict) or _depth > _MAX_DEPTH:
        return EXECUTE  # 未知形态或递归过深，保守处理

    override = str(action.get("risk_tier") or "").strip().lower()
    if override in VALID_TIERS:
        return override

    action_type = str(action.get("type") or "").strip()

    # eval：任意 JS 即便标成 read 也无法静态证明无副作用，默认按 execute。
    # 仅后端自己生成的受信 selector 命中探测可降为 diagnose；外部/AI 动作会在
    # sanitize_untrusted_action 中剥离该内部标记。
    if action_type == "eval":
        mode = str(action.get("mode") or "write").strip().lower()
        trusted_probe = str(action.get(TRUSTED_READ_PROBE_KEY) or "").strip()
        if mode == "read" and trusted_probe == TRUSTED_READ_PROBE_SELECTOR_EXISTS:
            return DIAGNOSE
        return EXECUTE

    # api_request：GET 视为只读探测；其余方法有副作用
    if action_type == "api_request":
        method = str(action.get("method") or "GET").strip().upper()
        return DIAGNOSE if method == "GET" else EXECUTE

    # 结构类 / 自定义动作：取子动作最高档
    if action_type in STRUCTURE_TYPES or action_type.startswith("custom:"):
        children = _iter_child_actions(action)
        if not children:
            return EXECUTE  # 无法确定子动作时保守处理
        tiers = [resolve_risk_tier(child, _depth + 1) for child in children]
        return max(tiers, key=lambda tier: RISK_ORDER.get(tier, RISK_ORDER[EXECUTE]))

    return TYPE_DEFAULT_RISK.get(action_type, EXECUTE)


def _sanitize_self_reported_tier(action: Any, *, preserve_forbidden: bool) -> Any:
    if isinstance(action, dict):
        sanitized: Dict[str, Any] = {}
        for key, value in action.items():
            if key == "risk_tier":
                if preserve_forbidden and str(value or "").strip().lower() == FORBIDDEN:
                    sanitized[key] = FORBIDDEN
                continue
            if key == TRUSTED_READ_PROBE_KEY:
                continue
            sanitized[key] = _sanitize_self_reported_tier(
                value,
                preserve_forbidden=preserve_forbidden,
            )
        return sanitized
    if isinstance(action, list):
        return [
            _sanitize_self_reported_tier(item, preserve_forbidden=preserve_forbidden)
            for item in action
        ]
    return action


def strip_self_reported_tier(action: Any) -> Any:
    """递归剥离动作树各层自报的 ``risk_tier``。

    皇冠不变量：AI 候选的风险档一律由 ``resolve_risk_tier`` 现算，**绝不采信 AI 自带的
    ``risk_tier`` 覆盖**——否则 AI（或经证据包提示注入）可把 ``click`` 伪标 ``diagnose``，
    绕过 ``dry_run`` / ``ai_candidate`` 来源下的 ``execute`` 批准门，在沙箱带副作用自动执行。

    仅作用于 AI 候选转换路径；用户手编的已保存流程不经此函数，其 ``risk_tier`` 覆盖仍有效
    （已保存流程视为已批准，全档放行，覆盖不构成绕过）。
    """
    return _sanitize_self_reported_tier(action, preserve_forbidden=False)


def sanitize_untrusted_action(action: Any) -> Any:
    """递归清洗 AI/外部候选动作里的不可信 ``risk_tier``。

    AI 候选的非 ``forbidden`` 自报风险档一律剥离，后续由 ``resolve_risk_tier``
    按动作内容重新派生；``forbidden`` 会保留，因为它只会让执行路径 fail-closed。
    用户手写 saved_flow 不经此函数，仍保留显式覆盖能力。
    """
    return _sanitize_self_reported_tier(action, preserve_forbidden=True)


def is_allowed(
    tier: str,
    execution_source: str,
    approved: bool = False,
) -> Tuple[bool, str]:
    """判断某风险档在给定执行来源下是否放行。

    返回 ``(allowed, reason)``；``allowed=False`` 时 ``reason`` 说明拒绝原因。
    """
    normalized = str(tier or "").strip().lower()
    if normalized not in VALID_TIERS:
        normalized = EXECUTE  # 未知档保守当 execute

    if normalized == FORBIDDEN:
        return False, "forbidden 档动作任何来源均拒绝"

    source = str(execution_source or SOURCE_SAVED_FLOW).strip() or SOURCE_SAVED_FLOW

    # 用户已保存流程：视为已批准，全档放行（forbidden 已在上面拦截）
    if source == SOURCE_SAVED_FLOW:
        return True, ""

    # AI 候选 / 试跑：execute 档需显式批准
    if normalized == EXECUTE and not approved:
        return False, f"{source} 来源的 execute 档动作需批准（approved=true）后才放行"

    return True, ""
