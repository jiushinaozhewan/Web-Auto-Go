"""结构化诊断报告 · 证据包 schema（皇冠资产）。

方案见 docs/action-engine-implementation-plan.md §6（Phase 1 · 结构化诊断报告）。
本文件只定义"证据包"的数据契约与响应模型；不接 AI、不产生副作用。
证据由拾取/执行侧探针填充，分类与持久化由 core/diagnosis.py 与
services/diagnosis_report_service.py 负责。所有字段均为可选/带默认值，
以保证旧数据与不完整探测结果都能照常构造报告（零回归）。
"""

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

DIAGNOSIS_REPORT_VERSION = 1


class Archetype(str, Enum):
    """页面形态分类（决定后续修复策略）。

    取值顺序与方案 §6 的形态列举一致：A 原生 video / B 自定义 shadow /
    C overlay / iframe / canvas / SPA，另加 UNKNOWN 兜底。
    """

    NATIVE_VIDEO = "native_video"  # A：页面存在原生 <video>，可用 eval video.play()
    SHADOW_DOM = "shadow_dom"  # B：交互元素位于（开放）shadow root 内，需穿透
    OVERLAY = "overlay"  # C：透明/撑满 overlay 拦截，需改选真实目标
    IFRAME = "iframe"  # 跨 frame，需先定位 frame
    CANVAS = "canvas"  # canvas 渲染，无常规 DOM 交互点
    SPA = "spa"  # 单页框架标记（react/vue 等）
    UNKNOWN = "unknown"  # 无法归类


class FrameNode(BaseModel):
    """frame 树节点（递归）。"""

    url: Optional[str] = None
    name: Optional[str] = None
    children: List["FrameNode"] = Field(default_factory=list)


class MediaCapability(BaseModel):
    """媒体能力探测：编解码器 · DRM · video.readyState。"""

    has_video: bool = False
    ready_state: Optional[int] = None
    codecs: List[str] = Field(default_factory=list)
    drm: Optional[str] = None
    error: Optional[str] = None


class DomOutlineItem(BaseModel):
    """关键交互元素候选（DOM 轮廓的一项）。"""

    tag: Optional[str] = None
    role: Optional[str] = None
    text: Optional[str] = None
    selector: Optional[str] = None
    in_shadow: bool = False


class CandidateSelector(BaseModel):
    """候选选择器；shadow_path 对接 M3 的 host 链穿透约定。"""

    selector: str
    reason: Optional[str] = None
    confidence: Optional[float] = None
    shadow_path: Optional[List[str]] = None


class FrameSignal(BaseModel):
    """子 frame 的只读诊断摘要。

    用于 iframe 播放器场景：主文档可能没有 video，但子 frame 内存在 DPlayer/video 控件。
    """

    index: Optional[int] = None
    url: Optional[str] = None
    name: Optional[str] = None
    has_native_video: bool = False
    has_dplayer: bool = False
    media_capability: Optional[MediaCapability] = None
    dom_outline: List[DomOutlineItem] = Field(default_factory=list)
    candidate_selectors: List[CandidateSelector] = Field(default_factory=list)


class DiagnosisEvidence(BaseModel):
    """证据包（皇冠资产）。

    不接 AI 也可用：用户读证据即可手修。所有字段可选/带默认，探测不全也能成包。
    """

    page_url: str = ""
    frame_tree: Optional[FrameNode] = None
    shadow_present: bool = False
    has_native_video: bool = False
    has_iframe: bool = False
    has_canvas: bool = False
    overlay_present: bool = False
    spa_framework: Optional[str] = None
    dom_outline: List[DomOutlineItem] = Field(default_factory=list)
    console_errors: List[str] = Field(default_factory=list)
    media_capability: Optional[MediaCapability] = None
    frame_summaries: List[FrameSignal] = Field(default_factory=list)
    auth_state: Optional[Dict[str, Any]] = None
    candidate_selectors: List[CandidateSelector] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class DiagnosisReportCreate(BaseModel):
    """构造一份诊断报告的入参（archetype 由分类器推导，调用方不必给）。"""

    evidence: DiagnosisEvidence
    site_id: Optional[int] = None
    execution_log_id: Optional[int] = None


class DiagnosisReportResponse(BaseModel):
    id: int
    site_id: Optional[int] = None
    execution_log_id: Optional[int] = None
    page_url: Optional[str] = None
    archetype: Optional[str] = None
    evidence: Dict[str, Any] = Field(default_factory=dict)
    screenshot_path: Optional[str] = None
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class DiagnosisReportListResponse(BaseModel):
    data: List[DiagnosisReportResponse]
    total: int


class DiagnosisReportBulkDeleteRequest(BaseModel):
    ids: List[int] = Field(default_factory=list)


class DiagnosisReportBulkDeleteResponse(BaseModel):
    requested: int
    deleted: int


# 递归模型：确保 FrameNode 的自引用被解析（Pydantic v2）。
FrameNode.model_rebuild()
