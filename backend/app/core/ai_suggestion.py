"""AI 建议候选 · 纯核心（Phase 2 · §7 首片：候选生成骨架）。

方案见 docs/action-engine-implementation-plan.md §7（中期 · AI 建议）。
两个纯函数，无 DB / 无网络 / 无执行副作用：

- ``build_suggestion_prompt``：诊断证据包 → 确定化的 (system, user) 提示词。
- ``parse_candidates``：AI 文本 → ``List[AICandidate]``，稳健 JSON 抽取（容忍
  代码围栏与前后散文）+ 逐候选复用 ``action_risk.resolve_risk_tier`` 派生风险档
  + 丢弃缺载荷的非法候选；任何解析失败均静默退回空列表，绝不抛。

设计意图：把"提示词构造"与"响应解析"从落库/网络中剥离为纯函数，便于确定化单测，
并让候选一诞生即带正确 ``risk_tier``，直接对接后续 dry-run / 采纳的风险强制点。
"""

from __future__ import annotations

import json
import re
from typing import Any, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from app.core import action_risk
from app.schemas.ai_suggestion import (
    KIND_ACTION,
    KIND_EVAL,
    KIND_SELECTOR,
    VALID_KINDS,
    AICandidate,
)
from app.schemas.diagnosis_report import DiagnosisEvidence

# 提示词里各列表最多罗列的条目数（控制 token；证据包本身可能很长）
_MAX_ITEMS = 12
# 单条 console 错误在提示词里的最大长度（探针侧已滚动截断，这里再兜底）
_MAX_ERR_LEN = 300

_REDACTED = "[REDACTED]"
_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
_SECRET_KEY_RE = re.compile(
    r"(authorization|bearer|cookie|session|token|secret|password|passwd|pwd|"
    r"api[-_ ]?key|apikey|access[-_ ]?key|credential|jwt)",
    re.IGNORECASE,
)
_HEADER_SECRET_RE = re.compile(
    r"\b(authorization|cookie|set-cookie|x-api-key)\s*[:=]\s*([^\s;,]+)",
    re.IGNORECASE,
)
_KV_SECRET_RE = re.compile(
    r"\b(token|access_token|refresh_token|id_token|session|sessionid|sid|secret|"
    r"password|passwd|pwd|api_key|apikey|key|jwt)\s*=\s*([^&\s;,]+)",
    re.IGNORECASE,
)
_BEARER_RE = re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE)
_LONG_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9._~+=-]{32,}(?![A-Za-z0-9])")

_SYSTEM_PROMPT = (
    '你是"自愈动作引擎"的诊断修复助手。输入是一份页面自动化失败的结构化证据包，'
    "你的唯一职责是产出\"修复候选\"，供人工审阅与沙箱试跑——你绝不执行任何操作。\n"
    "\n"
    "严格只输出一个 JSON 对象，结构如下：\n"
    '{"candidates":[\n'
    '  {"kind":"selector","selector":"CSS选择器","shadow_path":["host-a"],"frame_url":"...","frame_index":0,"reason":"...","confidence":0.0},\n'
    '  {"kind":"eval","script":"JS语句","mode":"read|write","frame_url":"...","frame_index":0,"reason":"...","confidence":0.0},\n'
    '  {"kind":"action","action":{"type":"click","selector":"#play","frame_url":"...","frame_index":0},"reason":"...","confidence":0.0}\n'
    "]}\n"
    "\n"
    "规则：\n"
    "- 只输出 JSON 本身；kind 只能是 selector / eval / action 之一。\n"
    "- 优先给出高置信、最小副作用的候选；read 类探测优先于 write 类改动。\n"
    "- 如果目标在 iframe/frame 内，候选必须携带 frame_url / frame_index / frame_name 中可用的定位字段。\n"
    "- DPlayer/HTML5 video 的播放/暂停优先用 action click .dplayer-play-icon，并在 action 中给出 verify_video_state=playing|paused。\n"
    "- 不要臆造证据中不存在的元素；无把握时降低 confidence（0~1）。\n"
)


def _append_frame_tree_lines(lines: List[str], node: Any, *, depth: int = 0, budget: List[int]) -> None:
    if node is None or budget[0] <= 0:
        return
    budget[0] -= 1
    indent = "  " * depth
    url = str(getattr(node, "url", None) or "(无url)")
    name = str(getattr(node, "name", None) or "")
    name_text = f" name={name}" if name else ""
    lines.append(f"  {indent}- url={url}{name_text}")
    for child in list(getattr(node, "children", []) or []):
        _append_frame_tree_lines(lines, child, depth=depth + 1, budget=budget)


def _redact_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return url

    redacted_query = ""
    if parsed.query:
        pairs = parse_qsl(parsed.query, keep_blank_values=True)
        redacted_query = urlencode([(key, _REDACTED) for key, _value in pairs])
    return urlunparse(
        (
            parsed.scheme,
            parsed.netloc,
            _LONG_TOKEN_RE.sub(_REDACTED, parsed.path),
            parsed.params,
            redacted_query,
            _REDACTED if parsed.fragment else "",
        )
    )


def _redact_sensitive_text(value: str) -> str:
    text = _URL_RE.sub(lambda match: _redact_url(match.group(0)), value)
    text = _HEADER_SECRET_RE.sub(lambda match: f"{match.group(1)}: {_REDACTED}", text)
    text = _KV_SECRET_RE.sub(lambda match: f"{match.group(1)}={_REDACTED}", text)
    text = _BEARER_RE.sub(f"Bearer {_REDACTED}", text)
    return _LONG_TOKEN_RE.sub(_REDACTED, text)


def _redact_sensitive_value(key: str, value: Any) -> Any:
    if isinstance(value, str):
        if _SECRET_KEY_RE.search(key):
            return _REDACTED if value else value
        return _redact_sensitive_text(value)
    if isinstance(value, list):
        return [_redact_sensitive_value(key, item) for item in value]
    if isinstance(value, dict):
        return {k: _redact_sensitive_value(str(k), v) for k, v in value.items()}
    return value


def redact_evidence_for_ai(evidence: DiagnosisEvidence) -> DiagnosisEvidence:
    """返回专供外部 AI prompt 使用的脱敏证据副本，不修改原始报告证据。"""
    payload = evidence.model_dump(mode="json")
    redacted = {
        key: _redact_sensitive_value(str(key), value)
        for key, value in payload.items()
    }
    return DiagnosisEvidence.model_validate(redacted)


def build_suggestion_prompt(
    evidence: DiagnosisEvidence,
    *,
    archetype: Optional[str] = None,
    user_prompt: Optional[str] = None,
) -> Tuple[str, str]:
    """诊断证据包 → (system_prompt, user_prompt)。

    确定化：相同证据（与 archetype）恒产出相同提示词，便于单测断言与缓存。
    ``archetype`` 由报告行携带（证据包本身不含），调用方按需传入。
    ``user_prompt`` 是用户对动作目的的补充说明，作为 AI 生成候选的优先意图。
    """
    evidence = redact_evidence_for_ai(evidence)
    lines: List[str] = []
    if archetype:
        lines.append(f"页面形态(archetype): {archetype}")
    lines.append(f"页面URL: {evidence.page_url or '(未知)'}")

    flags: List[str] = []
    if evidence.has_native_video:
        flags.append("原生video")
    if evidence.shadow_present:
        flags.append("shadow-dom")
    if evidence.has_iframe:
        flags.append("iframe")
    if evidence.has_canvas:
        flags.append("canvas")
    if evidence.overlay_present:
        flags.append("overlay")
    if evidence.spa_framework:
        flags.append(f"SPA:{evidence.spa_framework}")
    lines.append("形态标记: " + (", ".join(flags) if flags else "无"))

    if evidence.frame_tree is not None:
        lines.append("frame树:")
        _append_frame_tree_lines(lines, evidence.frame_tree, budget=[_MAX_ITEMS])

    mc = evidence.media_capability
    if mc is not None:
        detail = (
            f"has_video={mc.has_video}, ready_state={mc.ready_state}, "
            f"codecs={mc.codecs}, drm={mc.drm}"
        )
        if mc.error:
            detail += f", error={mc.error}"
        lines.append(f"媒体能力: {detail}")

    if evidence.candidate_selectors:
        lines.append("已探测候选选择器:")
        for cs in evidence.candidate_selectors[:_MAX_ITEMS]:
            sp = f" shadow_path={cs.shadow_path}" if cs.shadow_path else ""
            rs = f" 理由={cs.reason}" if cs.reason else ""
            lines.append(f"  - {cs.selector}{sp}{rs}")

    if evidence.dom_outline:
        lines.append("关键DOM轮廓:")
        for item in evidence.dom_outline[:_MAX_ITEMS]:
            parts = [str(p) for p in (item.tag, item.role, item.text, item.selector) if p]
            shadow = " (in_shadow)" if item.in_shadow else ""
            lines.append("  - " + " | ".join(parts) + shadow)

    if evidence.frame_summaries:
        lines.append("子 frame 证据:")
        for frame in evidence.frame_summaries[:_MAX_ITEMS]:
            flags = []
            if frame.has_native_video:
                flags.append("原生video")
            if frame.has_dplayer:
                flags.append("DPlayer")
            frame_parts = [
                f"frame_index={frame.index}" if frame.index is not None else "",
                f"frame_url={frame.url}" if frame.url else "",
                f"frame_name={frame.name}" if frame.name else "",
                "flags=" + (",".join(flags) if flags else "无"),
            ]
            lines.append("  - " + " ".join(part for part in frame_parts if part))
            if frame.media_capability is not None:
                fmc = frame.media_capability
                lines.append(
                    f"    媒体能力: has_video={fmc.has_video}, ready_state={fmc.ready_state}, codecs={fmc.codecs}, drm={fmc.drm}"
                )
            for cs in frame.candidate_selectors[:6]:
                rs = f" 理由={cs.reason}" if cs.reason else ""
                lines.append(f"    候选: {cs.selector}{rs}")
            for item in frame.dom_outline[:6]:
                parts = [str(p) for p in (item.tag, item.role, item.text, item.selector) if p]
                if parts:
                    lines.append("    DOM: " + " | ".join(parts))
        lines.append(
            "若候选作用于子 frame，请在 eval 候选或 action 内携带 frame_url/frame_index/frame_name；"
            "DPlayer 播放/暂停优先点击 .dplayer-play-icon，并用 verify_video_state 标明 playing 或 paused。"
        )

    if evidence.console_errors:
        lines.append("控制台错误(截断):")
        for err in evidence.console_errors[:_MAX_ITEMS]:
            lines.append(f"  - {str(err)[:_MAX_ERR_LEN]}")

    if evidence.auth_state:
        # 这里再次走统一脱敏，避免未来 auth_state 结构扩展时把敏感值带入外部 AI。
        lines.append(
            "登录态摘要(脱敏): " + json.dumps(evidence.auth_state, ensure_ascii=False, sort_keys=True)
        )

    cleaned_user_prompt = (user_prompt or "").strip()
    if cleaned_user_prompt:
        lines.append("")
        lines.append("用户动作目的:")
        lines.append(cleaned_user_prompt)
        lines.append("请优先满足用户动作目的；若与证据冲突，以证据为准，并给出更安全、可验证的候选。")

    lines.append("")
    lines.append("请基于以上证据产出修复候选（selector / eval / action），按上面 JSON 结构返回。")
    return _SYSTEM_PROMPT, "\n".join(lines)


def parse_candidates(text: str) -> List[AICandidate]:
    """AI 文本 → 候选列表；解析失败静默退回空列表（绝不抛）。"""
    blob = _extract_json_blob(text)
    if blob is None:
        return []
    try:
        data = json.loads(blob)
    except (ValueError, TypeError):
        return []

    if isinstance(data, dict):
        raw_list = data.get("candidates")
    elif isinstance(data, list):
        raw_list = data
    else:
        raw_list = None
    if not isinstance(raw_list, list):
        return []

    out: List[AICandidate] = []
    for raw in raw_list:
        candidate = _normalize_candidate(raw)
        if candidate is not None:
            out.append(candidate)
    return out


# --------------------------- 内部：JSON 抽取 ---------------------------


def _first_bracket(s: str) -> Optional[int]:
    """返回最靠前的 ``{`` 或 ``[`` 下标；都没有则 None。"""
    positions = [p for p in (s.find("{"), s.find("[")) if p != -1]
    return min(positions) if positions else None


def _balanced_json(s: str, start: int) -> Optional[str]:
    """从 ``start`` 处的 ``{``/``[`` 起，返回括号平衡的 JSON 子串（字符串/转义感知）。"""
    open_ch = s[start]
    close_ch = "}" if open_ch == "{" else "]"
    depth = 0
    in_str = False
    escape = False
    for i in range(start, len(s)):
        ch = s[i]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return s[start : i + 1]
    return None


def _extract_json_blob(text: str) -> Optional[str]:
    """从可能夹带散文/代码围栏的文本里抽出第一段平衡 JSON。"""
    if not text or not text.strip():
        return None
    sources: List[str] = []
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    if fence:
        sources.append(fence.group(1))
    sources.append(text)
    for src in sources:
        idx = _first_bracket(src)
        if idx is None:
            continue
        blob = _balanced_json(src, idx)
        if blob:
            return blob
    return None


# --------------------------- 内部：候选规整 ---------------------------


def _coerce_confidence(value: Any) -> float:
    """置信度夹紧到 [0,1]；非数值/NaN 归 0。"""
    try:
        c = float(value)
    except (TypeError, ValueError):
        return 0.0
    if c != c:  # NaN
        return 0.0
    return max(0.0, min(1.0, c))


def _coerce_frame_index(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        index = int(value)
    except (TypeError, ValueError):
        return None
    return index if index >= 0 else None


def _frame_context_from_raw(raw: dict) -> dict:
    ctx = {}
    for key in ("frame_url", "frame_name"):
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            ctx[key] = value.strip()
    frame_index = _coerce_frame_index(raw.get("frame_index"))
    if frame_index is not None:
        ctx["frame_index"] = frame_index
    return ctx


def _infer_kind(raw: dict) -> str:
    """显式 kind 优先；缺省时按载荷推断（script→eval, action→action, selector→selector）。"""
    kind = str(raw.get("kind") or "").strip().lower()
    if kind in VALID_KINDS:
        return kind
    if isinstance(raw.get("script"), str):
        return KIND_EVAL
    if isinstance(raw.get("action"), dict):
        return KIND_ACTION
    if isinstance(raw.get("selector"), str):
        return KIND_SELECTOR
    return ""


def _normalize_candidate(raw: Any) -> Optional[AICandidate]:
    """把一条原始 dict 规整为 AICandidate；缺必需载荷则丢弃（返回 None）。

    ``risk_tier`` 一律派生自 ``action_risk``（不采信 AI 自报）：
    selector→diagnose（advisory 只读）；eval→按 mode；action→按其 type。
    """
    if not isinstance(raw, dict):
        return None
    kind = _infer_kind(raw)
    if not kind:
        return None
    reason = str(raw.get("reason") or "").strip()
    confidence = _coerce_confidence(raw.get("confidence"))

    if kind == KIND_SELECTOR:
        selector = raw.get("selector")
        if not isinstance(selector, str) or not selector.strip():
            return None
        shadow_path_raw = raw.get("shadow_path")
        shadow_path = (
            [str(h) for h in shadow_path_raw] if isinstance(shadow_path_raw, list) else None
        )
        return AICandidate(
            kind=KIND_SELECTOR,
            reason=reason,
            confidence=confidence,
            risk_tier=action_risk.DIAGNOSE,
            selector=selector.strip(),
            shadow_path=shadow_path,
            **_frame_context_from_raw(raw),
        )

    if kind == KIND_EVAL:
        script = raw.get("script")
        if not isinstance(script, str) or not script.strip():
            return None
        mode = str(raw.get("mode") or "write").strip().lower()
        if mode not in ("read", "write"):
            mode = "write"
        tier = action_risk.resolve_risk_tier({"type": "eval", "mode": mode})
        return AICandidate(
            kind=KIND_EVAL,
            reason=reason,
            confidence=confidence,
            risk_tier=tier,
            script=script.strip(),
            mode=mode,
            **_frame_context_from_raw(raw),
        )

    # KIND_ACTION：需完整动作 dict 且含 type
    action = raw.get("action")
    if not isinstance(action, dict) or not str(action.get("type") or "").strip():
        return None
    action = action_risk.sanitize_untrusted_action(action)
    tier = action_risk.resolve_risk_tier(action)
    return AICandidate(
        kind=KIND_ACTION,
        reason=reason,
        confidence=confidence,
        risk_tier=tier,
        action=action,
    )
