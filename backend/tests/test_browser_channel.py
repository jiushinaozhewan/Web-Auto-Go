"""浏览器通道回退 + 全局 browser_channel 设置 测试（Phase 0 · Slice 2 / M2）。

覆盖：
- resolve_browser_channels：auto/空/指定/bundled 的回退顺序（末位 None=bundled chromium）。
- app_settings_service：browser_channel 默认、Optional 读取、写入持久、非法回落、
  聚合读写仅改显式字段（不误伤 allow_eval）。
- ActionExecutor._load_browser_channel：默认 None；接 DB 后返回全局设置。
"""
import sys
import types

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# --- stub playwright，使 executor 可在无浏览器环境下导入 ---
playwright_module = types.ModuleType("playwright")
playwright_async_api_module = types.ModuleType("playwright.async_api")
playwright_async_api_module.async_playwright = lambda: None
playwright_async_api_module.Page = object
sys.modules.setdefault("playwright", playwright_module)
sys.modules.setdefault("playwright.async_api", playwright_async_api_module)

from app.core import executor as executor_module  # noqa: E402
from app.core.database import Base  # noqa: E402
from app.services import app_settings_service  # noqa: E402

resolve_browser_channels = executor_module.resolve_browser_channels


def make_db():
    """单连接内存 DB 会话（服务层测试用）。"""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return Session()


def make_sessionmaker():
    """共享内存 DB 的 sessionmaker（StaticPool 让多次 SessionLocal 看到同一份数据）。"""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


# --- resolve_browser_channels 回退顺序 ---

@pytest.mark.parametrize(
    "preferred,expected",
    [
        ("auto", ["chrome", "msedge", None]),
        ("", ["chrome", "msedge", None]),
        (None, ["chrome", "msedge", None]),
        ("AUTO", ["chrome", "msedge", None]),
        ("chrome", ["chrome", None]),
        ("msedge", ["msedge", None]),
        ("bundled", [None]),
        ("chromium", [None]),
        ("playwright", [None]),
        ("  Chrome  ", ["chrome", None]),
    ],
)
def test_resolve_browser_channels_order(preferred, expected):
    assert resolve_browser_channels(preferred) == expected


# --- app_settings_service.browser_channel ---

def test_browser_channel_defaults_to_auto():
    db = make_db()
    try:
        assert app_settings_service.get_browser_channel(db) == "auto"
        # 未显式配置时 Optional 读取应为 None（交由上层回落静态 config）
        assert app_settings_service.get_browser_channel_setting(db) is None
    finally:
        db.close()


def test_set_browser_channel_persists():
    db = make_db()
    try:
        assert app_settings_service.set_browser_channel(db, "chrome") == "chrome"
        assert app_settings_service.get_browser_channel(db) == "chrome"
        assert app_settings_service.get_browser_channel_setting(db) == "chrome"
    finally:
        db.close()


def test_set_browser_channel_normalizes_case():
    db = make_db()
    try:
        assert app_settings_service.set_browser_channel(db, "  MsEdge ") == "msedge"
        assert app_settings_service.get_browser_channel(db) == "msedge"
    finally:
        db.close()


def test_set_browser_channel_invalid_falls_back_to_auto():
    db = make_db()
    try:
        assert app_settings_service.set_browser_channel(db, "safari") == "auto"
        assert app_settings_service.get_browser_channel(db) == "auto"
    finally:
        db.close()


def test_get_app_settings_includes_browser_channel():
    db = make_db()
    try:
        settings = app_settings_service.get_app_settings(db)
        assert settings == {"allow_eval": False, "browser_channel": "auto"}
    finally:
        db.close()


def test_update_app_settings_only_touches_provided_fields():
    db = make_db()
    try:
        # 仅改 browser_channel，不动 allow_eval
        app_settings_service.set_allow_eval(db, False)
        result = app_settings_service.update_app_settings(db, browser_channel="msedge")
        assert result == {"allow_eval": False, "browser_channel": "msedge"}
        # 仅改 allow_eval，不动 browser_channel
        result = app_settings_service.update_app_settings(db, allow_eval=True)
        assert result == {"allow_eval": True, "browser_channel": "msedge"}
    finally:
        db.close()


# --- ActionExecutor._load_browser_channel ---

def test_executor_browser_channel_default_none():
    ex = executor_module.ActionExecutor()
    assert ex._browser_channel is None


def test_load_browser_channel_reads_global_setting(monkeypatch):
    Session = make_sessionmaker()
    seed = Session()
    try:
        app_settings_service.set_browser_channel(seed, "chrome")
    finally:
        seed.close()
    monkeypatch.setattr(executor_module, "SessionLocal", Session)
    ex = executor_module.ActionExecutor()
    assert ex._load_browser_channel() == "chrome"


def test_load_browser_channel_none_when_unset(monkeypatch):
    Session = make_sessionmaker()
    monkeypatch.setattr(executor_module, "SessionLocal", Session)
    ex = executor_module.ActionExecutor()
    assert ex._load_browser_channel() is None
