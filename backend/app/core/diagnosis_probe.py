"""页面证据探针（Phase 1 · §6 生成触发的采集侧）。

职责：在拾取/执行失败时，对存活的 Playwright `page` 做一次**只读**探测，
产出 `DiagnosisEvidence` 证据包（皇冠资产）。分类与落库分别由
`core/diagnosis.py` 与 `services/diagnosis_report_service.py` 负责。

设计约束：
- 纯只读、无副作用（不点击/不改动页面），符合 `diagnose` 档。
- 探测尽力而为：任一字段失败都不应中断，证据包所有字段可选/带默认。
- frame 树用 Playwright 侧递归构建；页面形态信号用一段 JS 一次性采集。
"""

import logging
from typing import Any, Dict, List, Optional

from app.schemas.diagnosis_report import (
    CandidateSelector,
    DiagnosisEvidence,
    DomOutlineItem,
    FrameSignal,
    FrameNode,
    MediaCapability,
)

logger = logging.getLogger(__name__)

# 单次 evaluate 采集页面形态信号；全程 try/catch，返回纯 JSON 可序列化对象。
# 只读：不触发任何点击/播放/提交。dom_outline 限量以控制大页开销。
_EVIDENCE_PROBE_JS = r"""
async () => {
    const out = {
    page_url: '',
    shadow_present: false,
    has_native_video: false,
    has_iframe: false,
    has_canvas: false,
    has_dplayer: false,
    overlay_present: false,
    spa_framework: null,
    dom_outline: [],
    candidate_selectors: [],
    media_capability: null,
  };
  const safe = (fn, dflt) => { try { return fn(); } catch (e) { return dflt; } };

  // 共享：为节点生成 CSS 选择器（id 优先，退到 tag.class）；供 dom_outline 与候选复用（DRY）。
  const cssSelector = (node) => {
    if (node.id) return '#' + CSS.escape(node.id);
    const t = (node.tagName || '').toLowerCase();
    const cls = (node.className && typeof node.className === 'string')
      ? '.' + node.className.trim().split(/\s+/).slice(0, 2).map((c) => CSS.escape(c)).join('.')
      : '';
    return t + (cls && cls !== '.' ? cls : '');
  };
  // 共享：节点若位于（开放）shadow 内，沿 host 链回传选择器数组（对接 M3 穿透约定）；否则 null。
  const shadowPathOf = (node) => {
    const chain = [];
    let root = safe(() => (node.getRootNode ? node.getRootNode() : null), null);
    let guard = 0;
    while (root && root instanceof ShadowRoot && guard++ < 10) {
      const host = root.host;
      if (!host) break;
      chain.unshift(cssSelector(host));
      root = safe(() => (host.getRootNode ? host.getRootNode() : null), null);
    }
    return chain.length ? chain : null;
  };

  out.page_url = safe(() => location.href, '') || '';
  out.has_native_video = safe(() => !!document.querySelector('video'), false);
  out.has_iframe = safe(() => !!document.querySelector('iframe'), false);
  out.has_canvas = safe(() => !!document.querySelector('canvas'), false);
  out.has_dplayer = safe(() => !!document.querySelector('.dplayer, .dplayer-video, .dplayer-play-icon'), false);

  out.shadow_present = safe(() => {
    let count = 0;
    const stack = [document.documentElement];
    while (stack.length && count < 4000) {
      const el = stack.pop();
      if (!el) continue;
      count++;
      if (el.shadowRoot) return true;
      const kids = el.children;
      if (kids) for (let i = 0; i < kids.length; i++) stack.push(kids[i]);
    }
    return false;
  }, false);

  out.spa_framework = safe(() => {
    if (window.__NEXT_DATA__) return 'next';
    if (window.__NUXT__ || document.querySelector('#__nuxt')) return 'nuxt';
    if (document.querySelector('[ng-version]') || window.ng) return 'angular';
    if (document.querySelector('[data-reactroot]') || window.React) return 'react';
    if (document.querySelector('[data-v-app]') || window.Vue) return 'vue';
    if (document.querySelector('[data-svelte-h]') || window.__svelte) return 'svelte';
    return null;
  }, null);

  out.overlay_present = safe(() => {
    const vw = window.innerWidth, vh = window.innerHeight;
    if (!vw || !vh) return false;
    const el = document.elementFromPoint(Math.floor(vw / 2), Math.floor(vh / 2));
    if (!el) return false;
    const tag = (el.tagName || '').toLowerCase();
    if (tag === 'video' || tag === 'iframe' || tag === 'canvas') return false;
    const r = el.getBoundingClientRect();
    const covers = r.width >= vw * 0.8 && r.height >= vh * 0.8;
    const txt = (el.textContent || '').trim();
    return covers && txt.length < 8;
  }, false);

  // 媒体能力：video.readyState + 支持的编解码器（同步）+ 浏览器可用 DRM（EME 只读探测，异步）。
  // requestMediaKeySystemAccess 只查询能力、不创建 MediaKeys/不弹窗，符合 diagnose 只读档。
  out.media_capability = await (async () => {
    const cap = { has_video: false, ready_state: null, codecs: [], drm: null };
    const v = safe(() => document.querySelector('video'), null);
    cap.has_video = !!v;
    if (v) cap.ready_state = safe(() => (typeof v.readyState === 'number' ? v.readyState : null), null);
    cap.codecs = safe(() => {
      const MS = window.MediaSource || window.WebKitMediaSource;
      if (!MS || !MS.isTypeSupported) return [];
      const probes = [
        ['h264', 'video/mp4; codecs="avc1.42E01E"'],
        ['hevc', 'video/mp4; codecs="hvc1.1.6.L93.B0"'],
        ['vp9', 'video/webm; codecs="vp9"'],
        ['av1', 'video/mp4; codecs="av01.0.05M.08"'],
        ['aac', 'audio/mp4; codecs="mp4a.40.2"'],
      ];
      const ok = [];
      for (let i = 0; i < probes.length; i++) {
        try { if (MS.isTypeSupported(probes[i][1])) ok.push(probes[i][0]); } catch (e) {}
      }
      return ok;
    }, []);
    try {
      if (navigator.requestMediaKeySystemAccess) {
        const systems = [
          ['widevine', 'com.widevine.alpha'],
          ['playready', 'com.microsoft.playready'],
          ['fairplay', 'com.apple.fps'],
        ];
        const cfg = [{ initDataTypes: ['cenc'], videoCapabilities: [{ contentType: 'video/mp4; codecs="avc1.42E01E"' }] }];
        const found = [];
        for (let i = 0; i < systems.length; i++) {
          try { await navigator.requestMediaKeySystemAccess(systems[i][1], cfg); found.push(systems[i][0]); } catch (e) {}
        }
        cap.drm = found.length ? found.join(',') : null;
      }
    } catch (e) {}
    return cap;
  })();

  out.dom_outline = safe(() => {
    const sel = 'video, iframe, canvas, button, a[href], [role="button"], [onclick], input[type="submit"], .dplayer, .dplayer-video, .dplayer-play-icon, .dplayer-controller';
    const nodes = Array.from(document.querySelectorAll(sel)).slice(0, 25);
    return nodes.map((node) => ({
      tag: (node.tagName || '').toLowerCase(),
      role: (node.getAttribute && node.getAttribute('role')) || null,
      text: (node.textContent || '').trim().slice(0, 40) || null,
      selector: cssSelector(node),
      in_shadow: !!(node.getRootNode && node.getRootNode() instanceof ShadowRoot),
    }));
  }, []);

  // 候选选择器：面向"修复目标"的排序子集（video 最高 → 播放/提交类控件 → 兜底），上限 5。
  // shadow_path 沿 host 链回传对接 M3 穿透执行约定；后续 Phase 2 的 AI 建议直接消费本字段。
  out.candidate_selectors = safe(() => {
    const cands = [];
    const seen = new Set();
    const add = (selector, reason, confidence, node) => {
      if (!selector || seen.has(selector)) return;
      seen.add(selector);
      cands.push({ selector, reason, confidence, shadow_path: node ? shadowPathOf(node) : null });
    };
    const v = document.querySelector('video');
    if (v) add(cssSelector(v) || 'video', '原生视频，可 eval video.play()', 0.9, v);
    const dpPlay = document.querySelector('.dplayer-play-icon');
    if (dpPlay) add('.dplayer-play-icon', 'DPlayer 播放/暂停按钮', 0.85, dpPlay);
    const dpVideo = document.querySelector('video.dplayer-video-current') || document.querySelector('.dplayer-video');
    if (dpVideo) add(cssSelector(dpVideo) || 'video.dplayer-video-current', 'DPlayer 当前 video', 0.8, dpVideo);
    const KW = /播放|开始|继续|进入|提交|确定|下一|next|play|start|submit|continue/i;
    const ctrlSel = 'button, a[href], [role="button"], input[type="submit"], [onclick]';
    const ctrls = Array.from(document.querySelectorAll(ctrlSel)).slice(0, 60);
    for (let i = 0; i < ctrls.length && cands.length < 5; i++) {
      const txt = (ctrls[i].textContent || '').trim();
      if (txt && KW.test(txt)) add(cssSelector(ctrls[i]), '交互控件：' + txt.slice(0, 20), 0.7, ctrls[i]);
    }
    if (cands.length === 0) {
      for (let i = 0; i < ctrls.length && i < 3; i++) add(cssSelector(ctrls[i]), '交互元素兜底', 0.4, ctrls[i]);
    }
    return cands.slice(0, 5);
  }, []);

  return out;
}
"""


def _build_frame_tree(page: Any) -> Optional[FrameNode]:
    """用 Playwright 侧的 frame 关系递归构建 frame 树（只读）。"""

    def node_of(frame: Any) -> FrameNode:
        url = None
        name = None
        try:
            url = frame.url or None
        except Exception:
            url = None
        try:
            name = frame.name or None
        except Exception:
            name = None
        children: List[FrameNode] = []
        try:
            for child in frame.child_frames:
                children.append(node_of(child))
        except Exception:
            pass
        return FrameNode(url=url, name=name, children=children)

    try:
        main = page.main_frame
    except Exception:
        return None
    if main is None:
        return None
    try:
        return node_of(main)
    except Exception:
        return None


def _media_from_raw(raw: Dict[str, Any]) -> Optional[MediaCapability]:
    raw_media = raw.get("media_capability")
    if not isinstance(raw_media, dict):
        return None
    raw_codecs = raw_media.get("codecs")
    return MediaCapability(
        has_video=bool(raw_media.get("has_video")),
        ready_state=raw_media.get("ready_state"),
        codecs=[str(c) for c in raw_codecs] if isinstance(raw_codecs, list) else [],
        drm=raw_media.get("drm"),
    )


def _outline_from_raw(raw: Dict[str, Any]) -> List[DomOutlineItem]:
    outline: List[DomOutlineItem] = []
    for item in raw.get("dom_outline") or []:
        if isinstance(item, dict):
            outline.append(
                DomOutlineItem(
                    tag=item.get("tag"),
                    role=item.get("role"),
                    text=item.get("text"),
                    selector=item.get("selector"),
                    in_shadow=bool(item.get("in_shadow")),
                )
            )
    return outline


def _candidates_from_raw(raw: Dict[str, Any]) -> List[CandidateSelector]:
    candidates: List[CandidateSelector] = []
    for item in raw.get("candidate_selectors") or []:
        if isinstance(item, dict) and item.get("selector"):
            sp = item.get("shadow_path")
            candidates.append(
                CandidateSelector(
                    selector=str(item.get("selector")),
                    reason=item.get("reason"),
                    confidence=item.get("confidence"),
                    shadow_path=[str(x) for x in sp] if isinstance(sp, list) else None,
                )
            )
    return candidates


def _frame_name(frame: Any) -> Optional[str]:
    name = getattr(frame, "name", None)
    if callable(name):
        try:
            name = name()
        except Exception:
            name = None
    return str(name) if name not in (None, "") else None


async def _collect_frame_summaries(page: Any) -> List[FrameSignal]:
    """对子 frame 做只读摘要采集；任一 frame 失败不影响整体报告。"""
    if page is None:
        return []
    try:
        frames = list(getattr(page, "frames", []) or [])
    except Exception:
        return []
    try:
        main_frame = getattr(page, "main_frame", None)
    except Exception:
        main_frame = None

    summaries: List[FrameSignal] = []
    for index, frame in enumerate(frames):
        if frame is main_frame:
            continue
        try:
            raw = await frame.evaluate(_EVIDENCE_PROBE_JS)
        except Exception:
            logger.debug("子 frame 证据探针 evaluate 失败，跳过该 frame。", exc_info=True)
            continue
        if not isinstance(raw, dict):
            continue
        url = str(raw.get("page_url") or getattr(frame, "url", "") or "")
        has_video = bool(raw.get("has_native_video"))
        has_dplayer = bool(raw.get("has_dplayer"))
        candidates = _candidates_from_raw(raw)
        outline = _outline_from_raw(raw)
        if not (url or has_video or has_dplayer or candidates or outline):
            continue
        summaries.append(
            FrameSignal(
                index=index,
                url=url or None,
                name=_frame_name(frame),
                has_native_video=has_video,
                has_dplayer=has_dplayer,
                media_capability=_media_from_raw(raw),
                dom_outline=outline,
                candidate_selectors=candidates,
            )
        )
    return summaries


async def collect_evidence(
    page: Any,
    *,
    auth_state: Optional[Dict[str, Any]] = None,
    console_errors: Optional[List[str]] = None,
) -> DiagnosisEvidence:
    """对存活的 `page` 做一次只读探测，产出证据包。

    尽力而为：evaluate 失败也返回带 page_url/frame_tree 的最小证据包，
    绝不抛出（生成报告不应让原始失败流程雪上加霜）。
    """
    raw: Dict[str, Any] = {}
    if page is not None:
        try:
            raw = await page.evaluate(_EVIDENCE_PROBE_JS)
        except Exception:
            logger.debug("证据探针 evaluate 失败，退回最小证据包。", exc_info=True)
            raw = {}

    page_url = str(raw.get("page_url") or "")
    if not page_url and page is not None:
        try:
            page_url = str(page.url or "")
        except Exception:
            page_url = ""

    media = _media_from_raw(raw)
    outline = _outline_from_raw(raw)
    candidates = _candidates_from_raw(raw)

    return DiagnosisEvidence(
        page_url=page_url,
        frame_tree=_build_frame_tree(page),
        shadow_present=bool(raw.get("shadow_present")),
        has_native_video=bool(raw.get("has_native_video")),
        has_iframe=bool(raw.get("has_iframe")),
        has_canvas=bool(raw.get("has_canvas")),
        overlay_present=bool(raw.get("overlay_present")),
        spa_framework=raw.get("spa_framework"),
        dom_outline=outline,
        console_errors=list(console_errors or []),
        media_capability=media,
        frame_summaries=await _collect_frame_summaries(page),
        auth_state=auth_state,
        candidate_selectors=candidates,
    )
