"""Shadow DOM 拾取穿透：_shadow_scoped_locator 链式解析 单测（Phase 0 · Slice 3 / M3）。

覆盖执行端核心：动作携带 shadow_path（host 链）时逐层 locator(host)...locator(candidate).first；
无 / 空 / 全无效 shadow_path 时返回 None（调用方沿用原字符串 API，零行为回归）。

说明：JS 端 shadowHostChain/buildShadowPath 与 on_pick 布线依赖真实浏览器 / 页面绑定，
按方案 §4「构造 open shadow fixture 页」列为人工验收，此处不启动浏览器。
"""
import sys
import types

import pytest

# --- stub playwright，使 executor 可在无浏览器环境下导入 ---
playwright_module = types.ModuleType("playwright")
playwright_async_api_module = types.ModuleType("playwright.async_api")
playwright_async_api_module.async_playwright = lambda: None
playwright_async_api_module.Page = object
sys.modules.setdefault("playwright", playwright_module)
sys.modules.setdefault("playwright.async_api", playwright_async_api_module)

from app.core import executor as executor_module  # noqa: E402


class FakeLoc:
    """记录 locator 链路径的假 Locator；.first 追加哨兵，便于断言链路顺序。"""

    def __init__(self, path=None):
        self.path = list(path or [])

    def locator(self, selector):
        return FakeLoc(self.path + [selector])

    @property
    def first(self):
        return FakeLoc(self.path + ["::first"])


@pytest.fixture
def ex():
    return executor_module.ActionExecutor()


def test_chains_multi_host_then_candidate(ex):
    result = ex._shadow_scoped_locator(
        FakeLoc(), "button.play", {"shadow_path": ["my-widget", "inner-host"]}
    )
    assert isinstance(result, FakeLoc)
    assert result.path == ["my-widget", "inner-host", "button.play", "::first"]


def test_single_host(ex):
    result = ex._shadow_scoped_locator(FakeLoc(), "#play", {"shadow_path": ["video-player"]})
    assert result.path == ["video-player", "#play", "::first"]


def test_skips_blank_and_nonstr_hosts(ex):
    result = ex._shadow_scoped_locator(
        FakeLoc(), "btn", {"shadow_path": ["h1", "", "   ", None, 3, "h2"]}
    )
    assert result.path == ["h1", "h2", "btn", "::first"]


@pytest.mark.parametrize(
    "action",
    [
        {},
        {"shadow_path": None},
        {"shadow_path": []},
        {"shadow_path": "not-a-list"},
        {"shadow_path": ["", "   ", None]},  # 非空但全无效 → 视为无 host 链
    ],
)
def test_returns_none_without_valid_host_chain(ex, action):
    assert ex._shadow_scoped_locator(FakeLoc(), "btn", action) is None
