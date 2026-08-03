"""诊断报告生成触发 + 证据探针 测试（Phase 1 · §6 · M5 生成触发）。

覆盖：
- collect_evidence：完整 raw → 证据包字段映射 + frame 树递归；evaluate 失败退回最小包不抛。
- _maybe_generate_diagnosis_report：执行失败触发采集→分类→落库（含截图表+artifact 混合存储）；
  best-effort 隔离——任一环节爆炸只吞异常静默返回，绝不污染原始失败流程。
"""
import sys
import types

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# --- stub playwright，使 executor 可在无浏览器环境下导入 ---
_pw = types.ModuleType("playwright")
_pw_async = types.ModuleType("playwright.async_api")
_pw_async.async_playwright = lambda: None
_pw_async.Page = object
sys.modules.setdefault("playwright", _pw)
sys.modules.setdefault("playwright.async_api", _pw_async)

from app.core import executor as executor_module  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.database import Base  # noqa: E402
from app.core.diagnosis_probe import collect_evidence  # noqa: E402
from app.models.site import DiagnosisReport  # noqa: E402


class FakeFrame:
    """伪造 Playwright frame，供 _build_frame_tree 递归。"""

    def __init__(self, url=None, name=None, children=None, raw=None, evaluate_raises=False):
        self.url = url
        self.name = name
        self.child_frames = children or []
        self._raw = raw
        self._evaluate_raises = evaluate_raises

    async def evaluate(self, script):
        if self._evaluate_raises:
            raise RuntimeError("frame evaluate boom")
        return self._raw if self._raw is not None else {}


class FakePage:
    """只读探针 + 失败截图所需的最小 page 面。"""

    def __init__(
        self,
        raw,
        *,
        url="https://example.test/play",
        main_frame=None,
        evaluate_raises=False,
        screenshot_bytes=b"PNGBYTES",
        screenshot_raises=False,
    ):
        self._raw = raw
        self.url = url
        self.main_frame = main_frame if main_frame is not None else FakeFrame(url=url, name="main")
        self.frames = [self.main_frame, *getattr(self.main_frame, "child_frames", [])]
        self._evaluate_raises = evaluate_raises
        self._screenshot_bytes = screenshot_bytes
        self._screenshot_raises = screenshot_raises

    async def evaluate(self, script):
        if self._evaluate_raises:
            raise RuntimeError("evaluate boom")
        return self._raw

    async def screenshot(self, full_page=False):
        if self._screenshot_raises:
            raise RuntimeError("screenshot boom")
        return self._screenshot_bytes


def _make_shared_sqlite():
    """StaticPool 单连接内存库：build_report 提交后可被新 session 查询到。"""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return engine, sessionmaker(autocommit=False, autoflush=False, bind=engine)


# --------------------------- collect_evidence ---------------------------


@pytest.mark.asyncio
async def test_collect_evidence_maps_full_packet():
    raw = {
        "page_url": "https://v.test/watch",
        "has_native_video": True,
        "has_iframe": False,
        "has_canvas": False,
        "shadow_present": True,
        "overlay_present": False,
        "spa_framework": "react",
        "media_capability": {"has_video": True, "ready_state": 4, "codecs": ["h264", "vp9"], "drm": "widevine"},
        "dom_outline": [
            {"tag": "button", "role": "button", "text": "播放", "selector": "#play", "in_shadow": True},
        ],
        "candidate_selectors": [
            {"selector": "video", "reason": "原生视频", "confidence": 0.9, "shadow_path": None},
            {"selector": "#play", "reason": "控件", "confidence": 0.7, "shadow_path": ["my-player"]},
        ],
    }
    child = FakeFrame(url="https://v.test/ad", name="ad")
    main = FakeFrame(url="https://v.test/watch", name="", children=[child])
    page = FakePage(raw, url="https://v.test/watch", main_frame=main)

    ev = await collect_evidence(page, console_errors=["Boom"])

    assert ev.page_url == "https://v.test/watch"
    assert ev.has_native_video is True
    assert ev.shadow_present is True
    assert ev.spa_framework == "react"
    assert ev.media_capability is not None
    assert ev.media_capability.ready_state == 4
    assert ev.media_capability.codecs == ["h264", "vp9"]
    assert ev.media_capability.drm == "widevine"
    assert len(ev.candidate_selectors) == 2
    assert ev.candidate_selectors[0].selector == "video"
    assert ev.candidate_selectors[0].confidence == 0.9
    assert ev.candidate_selectors[1].shadow_path == ["my-player"]
    assert len(ev.dom_outline) == 1
    assert ev.dom_outline[0].selector == "#play"
    assert ev.dom_outline[0].in_shadow is True
    assert ev.console_errors == ["Boom"]
    # frame 树递归
    assert ev.frame_tree is not None
    assert ev.frame_tree.url == "https://v.test/watch"
    assert len(ev.frame_tree.children) == 1
    assert ev.frame_tree.children[0].name == "ad"


@pytest.mark.asyncio
async def test_collect_evidence_collects_frame_summaries_for_dplayer_video():
    raw = {"page_url": "https://v.test/watch", "has_iframe": True}
    dplayer_frame = FakeFrame(
        url="https://v.test/static/player/dplayer.html",
        raw={
            "page_url": "https://v.test/static/player/dplayer.html",
            "has_native_video": True,
            "has_dplayer": True,
            "media_capability": {"has_video": True, "ready_state": 4, "codecs": ["h264"]},
            "dom_outline": [
                {
                    "tag": "button",
                    "text": "",
                    "selector": ".dplayer-play-icon",
                    "in_shadow": False,
                },
            ],
            "candidate_selectors": [
                {
                    "selector": ".dplayer-play-icon",
                    "reason": "DPlayer 播放/暂停按钮",
                    "confidence": 0.85,
                },
                {
                    "selector": "video.dplayer-video-current",
                    "reason": "DPlayer 当前 video",
                    "confidence": 0.8,
                },
            ],
        },
    )
    main = FakeFrame(url="https://v.test/watch", name="", children=[dplayer_frame])
    page = FakePage(raw, url="https://v.test/watch", main_frame=main)

    ev = await collect_evidence(page)

    assert len(ev.frame_summaries) == 1
    frame = ev.frame_summaries[0]
    assert frame.index == 1
    assert frame.url == "https://v.test/static/player/dplayer.html"
    assert frame.has_native_video is True
    assert frame.has_dplayer is True
    assert frame.media_capability is not None
    assert frame.media_capability.ready_state == 4
    assert [item.selector for item in frame.candidate_selectors] == [
        ".dplayer-play-icon",
        "video.dplayer-video-current",
    ]


@pytest.mark.asyncio
async def test_collect_evidence_survives_evaluate_failure():
    page = FakePage({}, url="https://fallback.test/x", evaluate_raises=True)
    ev = await collect_evidence(page)
    # evaluate 失败 → 最小包：page_url 退回 page.url，frame 树仍在，形态位默认 False
    assert ev.page_url == "https://fallback.test/x"
    assert ev.has_native_video is False
    assert ev.shadow_present is False
    assert ev.frame_tree is not None
    assert ev.frame_tree.url == "https://fallback.test/x"


@pytest.mark.asyncio
async def test_collect_evidence_filters_bad_candidates_and_media():
    # 无 selector 的候选丢弃；codecs 非 list 容错为空；drm 透传。
    raw = {
        "page_url": "https://x.test",
        "candidate_selectors": [
            {"reason": "缺 selector 应被丢弃"},
            {"selector": "#ok", "confidence": 0.5, "shadow_path": ["host-a", "host-b"]},
        ],
        "media_capability": {"has_video": False, "codecs": "notalist", "drm": None},
    }
    page = FakePage(raw, url="https://x.test")
    ev = await collect_evidence(page)

    assert len(ev.candidate_selectors) == 1
    assert ev.candidate_selectors[0].selector == "#ok"
    assert ev.candidate_selectors[0].shadow_path == ["host-a", "host-b"]
    assert ev.media_capability is not None
    assert ev.media_capability.codecs == []
    assert ev.media_capability.drm is None


# --------------------------- 生成触发 ---------------------------


@pytest.mark.asyncio
async def test_trigger_persists_report_with_screenshot(monkeypatch, tmp_path):
    engine, TestSession = _make_shared_sqlite()
    monkeypatch.setattr("app.core.database.SessionLocal", TestSession)
    monkeypatch.setattr(settings, "ARTIFACTS_DIR", str(tmp_path))

    raw = {"page_url": "https://v.test/watch", "has_native_video": True}
    page = FakePage(raw, url="https://v.test/watch")

    ex = executor_module.ActionExecutor()
    ex.context_vars["__site_id__"] = 7

    await ex._maybe_generate_diagnosis_report(page)

    rows = TestSession().query(DiagnosisReport).all()
    assert len(rows) == 1
    r = rows[0]
    assert r.site_id == 7
    assert r.archetype == "native_video"
    assert r.page_url == "https://v.test/watch"
    assert r.screenshot_path == f"report_{r.id}/screenshot.png"
    # 截图确实混合落盘到 ARTIFACTS_DIR/report_{id}/screenshot.png
    shot = tmp_path / f"report_{r.id}" / "screenshot.png"
    assert shot.exists()
    assert shot.read_bytes() == b"PNGBYTES"


@pytest.mark.asyncio
async def test_trigger_is_best_effort_and_never_raises(monkeypatch):
    # SessionLocal 直接爆炸 + evaluate/screenshot 也爆炸：方法必须吞异常、静默返回、零副作用
    def boom():
        raise RuntimeError("db down")

    monkeypatch.setattr("app.core.database.SessionLocal", boom)
    page = FakePage({}, evaluate_raises=True, screenshot_raises=True)

    ex = executor_module.ActionExecutor()
    ex.context_vars["__site_id__"] = 1

    result = await ex._maybe_generate_diagnosis_report(page)
    assert result is None  # 不抛异常且静默返回即通过


# --------------------------- 证据包补全（M5·Slice2：auth_state + console_errors）---------------------------


def test_attach_console_capture_buffers_errors_only():
    """只收 error 级 console 与 pageerror；末 limit 条滚动淘汰；非 error 忽略。"""

    class FakeMsg:
        def __init__(self, type_, text):
            self.type = type_
            self.text = text

    handlers = {}

    class FakeOnPage:
        def on(self, event, cb):
            handlers[event] = cb

    buf = executor_module._attach_console_capture(FakeOnPage(), limit=2)
    handlers["console"](FakeMsg("error", "E1"))
    handlers["console"](FakeMsg("warning", "W1"))  # 非 error → 忽略
    handlers["pageerror"](RuntimeError("PE1"))
    handlers["console"](FakeMsg("error", "E2"))  # 超 limit → 淘汰最旧 E1
    assert buf == ["PE1", "E2"]


@pytest.mark.asyncio
async def test_trigger_enriches_evidence_with_auth_and_console(monkeypatch, tmp_path):
    """失败触发把脱敏 auth_state 摘要与 console_errors 一并写入证据包（§6 皇冠资产补全）。"""
    engine, TestSession = _make_shared_sqlite()
    monkeypatch.setattr("app.core.database.SessionLocal", TestSession)
    monkeypatch.setattr(settings, "ARTIFACTS_DIR", str(tmp_path))
    # 确定化脱敏登录态摘要，隔离文件系统依赖
    monkeypatch.setattr(
        executor_module,
        "_diagnosis_auth_state",
        lambda site_id: {"has_auth_signal": True, "cookie_count": 3, "__site": site_id},
    )

    raw = {"page_url": "https://v.test/watch", "has_native_video": True}
    page = FakePage(raw, url="https://v.test/watch")

    ex = executor_module.ActionExecutor()
    ex.context_vars["__site_id__"] = 9

    await ex._maybe_generate_diagnosis_report(page, console_errors=["TypeError: boom", "ref err"])

    rows = TestSession().query(DiagnosisReport).all()
    assert len(rows) == 1
    ev = rows[0].evidence
    assert ev["console_errors"] == ["TypeError: boom", "ref err"]
    assert ev["auth_state"] == {"has_auth_signal": True, "cookie_count": 3, "__site": 9}
