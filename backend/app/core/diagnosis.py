"""页面形态分类器（archetype classifier）。

方案见 docs/action-engine-implementation-plan.md §6：报告需附带形态分类，
用于指导后续修复策略（穿透 shadow / eval 播放 / 改选目标 / 进 frame 等）。

设计要点：
- 纯函数、无副作用、不接 AI（案例推理的最前一环）。
- 多信号可能同时为真 → 用**确定性优先级**取"主导障碍"，
  顺序与方案 §6 形态列举一致：A 原生 video / B 自定义 shadow / C overlay /
  iframe / canvas / SPA（播放目标优先，再到结构性障碍，最后框架标记）。
"""

from app.schemas.diagnosis_report import Archetype, DiagnosisEvidence


def classify_archetype(evidence: DiagnosisEvidence) -> Archetype:
    """根据证据包信号推导页面形态。

    优先级（首个命中即返回）：
      1. has_native_video → NATIVE_VIDEO(A)   可 eval video.play()
      2. shadow_present   → SHADOW_DOM(B)     需穿透开放 shadow
      3. overlay_present  → OVERLAY(C)        改选真实目标
      4. has_iframe       → IFRAME            先定位 frame
      5. has_canvas       → CANVAS            无常规 DOM 交互点
      6. spa_framework    → SPA               单页框架标记
      7. 否则             → UNKNOWN
    """
    if evidence.has_native_video:
        return Archetype.NATIVE_VIDEO
    if evidence.shadow_present:
        return Archetype.SHADOW_DOM
    if evidence.overlay_present:
        return Archetype.OVERLAY
    if evidence.has_iframe:
        return Archetype.IFRAME
    if evidence.has_canvas:
        return Archetype.CANVAS
    if evidence.spa_framework:
        return Archetype.SPA
    return Archetype.UNKNOWN
