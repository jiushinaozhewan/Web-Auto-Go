"""AI 建议候选 · 数据契约（Phase 2 · §7 首片：候选生成骨架）。

方案见 docs/action-engine-implementation-plan.md §7（中期 · AI 建议）。
本文件只定义"候选"的数据契约：报告证据 → AI → 候选（选择器 / eval / 动作定义）。
不接网络、不落库、不执行——纯 schema。候选先经 dry-run 沙箱验证（后续切片），
通过再"一键采纳"进动作库；``execute`` 档改动候选采纳前须用户确认（§7 人在回路）。

关键不变量：``risk_tier`` 由解析阶段复用 ``action_risk.resolve_risk_tier`` 派生，
**不采信 AI 自报**，以确保候选纳入既有风险治理（后续 dry-run / 采纳强制点直接可用）。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

# 候选类型：与方案 §7 "选择器 / eval / 动作定义" 一一对应
KIND_SELECTOR = "selector"
KIND_EVAL = "eval"
KIND_ACTION = "action"
VALID_KINDS = (KIND_SELECTOR, KIND_EVAL, KIND_ACTION)


class AICandidate(BaseModel):
    """单条 AI 建议候选。

    ``kind`` 决定生效载荷：

    - ``selector``：``selector``（+ 可选 ``shadow_path``）——建议的更优选择器（advisory）。
    - ``eval``：``script`` + ``mode``（read/write）——建议的脚本动作。
    - ``action``：``action``（完整动作定义 dict）——建议的动作。

    ``risk_tier`` 由 parse 阶段派生填充（复用 action_risk），非 AI 自评。
    """

    kind: str
    reason: str = ""
    confidence: float = 0.0  # 0..1，parse 阶段夹紧
    risk_tier: str = ""  # 派生填充，不信任 AI 自报

    # kind=selector
    selector: Optional[str] = None
    shadow_path: Optional[List[str]] = None

    # iframe/frame context：当候选目标位于子 frame 内时，执行器用这些字段切换目标。
    frame_url: Optional[str] = None
    frame_name: Optional[str] = None
    frame_index: Optional[int] = None

    # kind=eval
    script: Optional[str] = None
    mode: Optional[str] = None  # read | write

    # kind=action
    action: Optional[Dict[str, Any]] = None


class AISuggestionResult(BaseModel):
    """一次候选生成的完整结果（供落库 / API —— 后续切片消费）。"""

    candidates: List[AICandidate] = Field(default_factory=list)
    raw_text: str = ""
    profile_id: str = ""
    model_name: str = ""
    used_tokens: int = 0


class AISuggestionResponse(BaseModel):
    """落库后的候选集 · 只读响应（映射 AISuggestion 行）。

    ``candidates`` 由 JSON 列反序列化为 ``List[AICandidate]``；``raw_text`` 属审计
    留存，不进精简响应。
    """

    id: int
    report_id: Optional[int] = None
    profile_id: str = ""
    model_name: str = ""
    candidates: List[AICandidate] = Field(default_factory=list)
    used_tokens: int = 0
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class AISuggestionListResponse(BaseModel):
    data: List[AISuggestionResponse]
    total: int


class GenerateSuggestionRequest(BaseModel):
    """由用户补充的 AI 建议生成意图。"""

    user_prompt: Optional[str] = Field(default=None, max_length=2000)
    external_ai_acknowledged: bool = False


# ----------------------- 2C：dry-run 批量试跑 + 一键采纳 -----------------------


class DryRunRequest(BaseModel):
    """触发一份建议候选批量 dry-run 的入参。

    ``approved_indices`` 列出用户已确认的 execute 档候选序号（§7 人在回路）；
    未列入者按未批准处理（execute 档→挂起 requires_approval，不启动浏览器）。
    """

    approved_indices: List[int] = Field(default_factory=list)
    headless: bool = True


class DryRunCandidateResult(BaseModel):
    """单个候选的 dry-run 结果（映射 core 层 DryRunResult + gate）。"""

    index: int
    kind: str = ""
    tier: str = ""
    status: str  # unconvertible | requires_approval | blocked | passed | failed
    ran: bool = False
    requires_approval: bool = False
    value: Any = None
    console_errors: List[str] = Field(default_factory=list)
    error: str = ""
    duration_ms: int = 0


class SuggestionDryRunResponse(BaseModel):
    """一份建议候选批量 dry-run 的完整结果。"""

    suggestion_id: int
    report_id: Optional[int] = None
    url: str = ""
    results: List[DryRunCandidateResult] = Field(default_factory=list)


class AdoptCandidateRequest(BaseModel):
    """一键采纳单个候选为动作库条目的入参。

    ``approved`` 对应 §7"execute 档改动候选采纳前须用户确认"；采纳即写入动作库
    （saved 存储），故 execute 档需 ``approved=true`` 才放行。
    """

    index: int
    name: str = Field(min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=500)
    approved: bool = False
    scope: Optional[str] = Field(default=None, max_length=20)
