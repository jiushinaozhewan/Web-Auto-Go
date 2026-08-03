"""AI 候选 · dry-run 决策核心（Phase 2 · §7 · 2B 首片，纯核心）。

把"候选 → 可执行动作"的映射与"dry-run 是否放行"的风险判定，从执行器/浏览器中
剥离为纯函数，便于确定化单测；真正的沙箱试跑（驱动 Playwright）在后续 2B 片接入。

- ``candidate_to_action``：AICandidate → 可执行 action dict（selector→只读探测 eval）。
- ``evaluate_dry_run_gate``：复用 ``action_risk.is_allowed``，判定候选在 ``dry_run``
  来源下能否试跑——diagnose/try 直接放行；execute 需 ``approved`` 才放行，否则标记
  ``requires_approval`` 挂起（§7 人在回路：改动类候选须用户确认）。

无 DB / 无浏览器 / 无网络。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, Optional

from app.core import action_risk
from app.schemas.ai_suggestion import (
    KIND_ACTION,
    KIND_EVAL,
    KIND_SELECTOR,
    AICandidate,
)


def _candidate_frame_context(candidate: AICandidate) -> Dict[str, Any]:
    context: Dict[str, Any] = {}
    for key in ("frame_url", "frame_name", "frame_index"):
        value = getattr(candidate, key, None)
        if value not in (None, ""):
            context[key] = value
    return context


def candidate_to_action(candidate: AICandidate) -> Optional[Dict[str, Any]]:
    """候选 → 可执行 action；无法转换返回 None。

    - eval：直接成 eval 动作（mode 缺省 write）。
    - action：透传其完整动作 dict（需含 type）。
    - selector：advisory 本身不可执行——转成**只读探测**（querySelector 是否命中），
      以便沙箱验证"选择器能否解析"，属 diagnose 档。shadow_path 深穿透留待后续。
    """
    kind = candidate.kind
    if kind == KIND_EVAL:
        if not candidate.script:
            return None
        return {
            "type": "eval",
            "mode": candidate.mode or "write",
            "script": candidate.script,
            **_candidate_frame_context(candidate),
        }
    if kind == KIND_ACTION:
        action = candidate.action
        if not isinstance(action, dict) or not str(action.get("type") or "").strip():
            return None
        return action_risk.sanitize_untrusted_action(action)
    if kind == KIND_SELECTOR:
        if not candidate.selector:
            return None
        # json.dumps 安全转义选择器为 JS 字符串字面量，避免注入/引号破坏。
        script = f"!!document.querySelector({json.dumps(candidate.selector)})"
        return {
            "type": "eval",
            "mode": "read",
            "script": script,
            action_risk.TRUSTED_READ_PROBE_KEY: action_risk.TRUSTED_READ_PROBE_SELECTOR_EXISTS,
            **_candidate_frame_context(candidate),
        }
    return None


@dataclass
class DryRunGate:
    """dry-run 放行判定结果。

    ``action`` 为候选转换出的可执行动作（None=不可转换）；``allowed`` 决定能否直接试跑；
    ``requires_approval`` 标记"因 execute 档未批准而挂起"，供上层呈现"需用户确认"。
    """

    action: Optional[Dict[str, Any]]
    tier: str
    source: str
    allowed: bool
    reason: str
    requires_approval: bool


def evaluate_dry_run_gate(candidate: AICandidate, *, approved: bool = False) -> DryRunGate:
    """判定候选能否在 ``dry_run`` 来源下试跑（复用 action_risk 强制矩阵）。

    tier 从转换后的 action 现算（与执行器强制点同源，避免信任候选自带字段）。
    """
    action = candidate_to_action(candidate)
    if action is None:
        return DryRunGate(
            action=None,
            tier=candidate.risk_tier or action_risk.EXECUTE,
            source=action_risk.SOURCE_DRY_RUN,
            allowed=False,
            reason="候选无法转换为可执行动作",
            requires_approval=False,
        )

    tier = action_risk.resolve_risk_tier(action)
    allowed, reason = action_risk.is_allowed(tier, action_risk.SOURCE_DRY_RUN, approved)
    requires_approval = (not allowed) and tier == action_risk.EXECUTE and not approved
    return DryRunGate(
        action=action,
        tier=tier,
        source=action_risk.SOURCE_DRY_RUN,
        allowed=allowed,
        reason=reason,
        requires_approval=requires_approval,
    )
