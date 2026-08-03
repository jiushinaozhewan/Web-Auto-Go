import asyncio
import sys
import types
from datetime import datetime
from types import SimpleNamespace

playwright_module = types.ModuleType("playwright")
playwright_async_api_module = types.ModuleType("playwright.async_api")
playwright_async_api_module.async_playwright = lambda: None
playwright_async_api_module.Page = object
sys.modules.setdefault("playwright", playwright_module)
sys.modules.setdefault("playwright.async_api", playwright_async_api_module)

from app.api import sites as sites_api
from app.core.credentials_crypto import encrypt_credentials


class FakeQuery:
    def __init__(self, *, first_value=None, all_value=None, on_delete=None):
        self._first_value = first_value
        self._all_value = all_value or []
        self._on_delete = on_delete

    def filter(self, *_args, **_kwargs):
        return self

    def first(self):
        return self._first_value

    def all(self):
        return self._all_value

    def delete(self, **_kwargs):
        if self._on_delete:
            self._on_delete()
        return 0


class FakeDB:
    def __init__(self, site):
        self.site = site
        self.query_count = 0
        self.deleted_site = None
        self.deleted_logs = False
        self.committed = False

    def query(self, *_args, **_kwargs):
        self.query_count += 1
        if self.query_count == 1:
            return FakeQuery(first_value=self.site)
        if self.query_count == 2:
            return FakeQuery(all_value=[])
        return FakeQuery(on_delete=lambda: setattr(self, "deleted_logs", True))

    def delete(self, site):
        self.deleted_site = site

    def commit(self):
        self.committed = True


def test_delete_site_removes_persistent_auth_state(monkeypatch):
    deleted_auth_state_for = []
    site = SimpleNamespace(id=42)
    db = FakeDB(site)

    monkeypatch.setattr(sites_api, "delete_artifacts_for_logs", lambda _log_ids: None)
    monkeypatch.setattr(sites_api.scheduler, "reload_tasks", lambda: None)
    monkeypatch.setattr(
        "app.core.executor.delete_persistent_auth_state_for_site",
        lambda site_id: deleted_auth_state_for.append(site_id) or True,
    )

    result = sites_api.delete_site(42, db=db)

    assert result == {"message": "Site deleted successfully"}
    assert db.deleted_site is site
    assert db.deleted_logs is True
    assert db.committed is True
    assert deleted_auth_state_for == [42]


def test_auth_state_status_payload_selects_storage_state_when_verified():
    payload = sites_api._auth_state_status_payload(
        {
            "has_state": True,
            "has_auth_signal": True,
            "cookie_count": 1,
            "matching_cookie_count": 1,
            "origin_count": 0,
            "local_storage_count": 0,
            "auth_like_local_storage_count": 0,
            "verification_status": "verified",
            "verification_has_reusable_auth": True,
            "verification_checked_at": datetime.now().isoformat(),
            "warnings": [],
        }
    )

    assert payload["has_state"] is True
    assert payload["has_state_file"] is True
    assert payload["state_status"] == "verified"
    assert payload["method"] == "storage_state"
    assert payload["confidence"] == "high"
    assert payload["summary"]["matching_cookie_count"] == 1
    assert any("可复用登录态" in item for item in payload["evidence"])


def test_auth_state_status_payload_marks_auth_signal_without_verification_as_unverified():
    payload = sites_api._auth_state_status_payload(
        {
            "has_state": True,
            "has_auth_signal": True,
            "cookie_count": 1,
            "matching_cookie_count": 1,
            "origin_count": 0,
            "local_storage_count": 0,
            "auth_like_local_storage_count": 0,
            "verification_status": "unknown",
            "warnings": [],
        }
    )

    assert payload["has_state"] is False
    assert payload["has_state_file"] is True
    assert payload["has_auth_signal"] is True
    assert payload["state_status"] == "unverified"
    assert payload["method"] == "no_persistence"


def test_auth_state_status_payload_falls_back_when_missing():
    payload = sites_api._auth_state_status_payload(
        {
            "has_state": False,
            "has_auth_signal": False,
            "cookie_count": 0,
            "matching_cookie_count": 0,
            "origin_count": 0,
            "local_storage_count": 0,
            "auth_like_local_storage_count": 0,
            "warnings": ["未找到 Storage State 文件。"],
        }
    )

    assert payload["has_state"] is False
    assert payload["has_state_file"] is False
    assert payload["state_status"] == "missing"
    assert payload["method"] == "no_persistence"
    assert payload["confidence"] == "low"
    assert payload["warnings"] == ["未找到 Storage State 文件。"]


def test_auth_state_status_payload_rejects_state_without_auth_signal():
    payload = sites_api._auth_state_status_payload(
        {
            "has_state": True,
            "has_auth_signal": False,
            "cookie_count": 0,
            "matching_cookie_count": 0,
            "origin_count": 1,
            "local_storage_count": 1,
            "auth_like_local_storage_count": 0,
            "warnings": ["Storage State 存在，但未检测到 cookie 或认证类 localStorage。"],
        }
    )

    assert payload["has_state"] is False
    assert payload["has_state_file"] is True
    assert payload["state_status"] == "unsupported"
    assert payload["method"] == "no_persistence"
    assert payload["confidence"] == "low"
    assert payload["summary"]["local_storage_count"] == 1
    assert payload["warnings"]


def test_auth_state_status_payload_rejects_failed_reuse_verification():
    payload = sites_api._auth_state_status_payload(
        {
            "has_state": True,
            "has_auth_signal": True,
            "cookie_count": 1,
            "matching_cookie_count": 1,
            "origin_count": 0,
            "local_storage_count": 0,
            "auth_like_local_storage_count": 0,
            "session_storage_count": 0,
            "auth_like_session_storage_count": 0,
            "verification_status": "failed",
            "verification_reason": "复用后仍停留在登录页或检测到登录表单。",
            "warnings": [],
        }
    )

    assert payload["has_state"] is False
    assert payload["has_state_file"] is True
    assert payload["state_status"] == "failed"
    assert payload["method"] == "no_persistence"
    assert payload["confidence"] == "low"


def test_auth_state_status_payload_marks_manual_verification_as_inconclusive():
    payload = sites_api._auth_state_status_payload(
        {
            "has_state": True,
            "has_auth_signal": True,
            "cookie_count": 1,
            "matching_cookie_count": 1,
            "origin_count": 0,
            "local_storage_count": 0,
            "auth_like_local_storage_count": 0,
            "session_storage_count": 0,
            "auth_like_session_storage_count": 0,
            "verification_status": "needs_manual_verification",
            "verification_reason": "第三方登录/headless 复验无法确认登录态是否真实失效。",
            "verification_has_reusable_auth": False,
            "warnings": [],
        }
    )

    assert payload["has_state"] is False
    assert payload["has_state_file"] is True
    assert payload["has_auth_signal"] is True
    assert payload["state_status"] == "needs_manual_verification"
    assert payload["method"] == "storage_state"
    assert payload["confidence"] == "medium"
    assert "headless" in payload["warnings"][0]


def test_verify_site_auth_state_returns_sanitized_status(monkeypatch):
    site = SimpleNamespace(
        id=42,
        url="https://example.test/Login",
        keep_logged_in=True,
    )
    db = FakeDB(site)
    calls = []

    async def fake_verify(
        site_id,
        url,
        check_url=None,
        success_selector=None,
        failure_selector=None,
    ):
        calls.append((site_id, url, check_url, success_selector, failure_selector))
        return {
            "has_state": True,
            "has_auth_signal": True,
            "cookie_count": 1,
            "matching_cookie_count": 1,
            "origin_count": 0,
            "local_storage_count": 0,
            "auth_like_local_storage_count": 0,
            "session_storage_count": 0,
            "auth_like_session_storage_count": 0,
            "verification_status": "failed",
            "verification_reason": "复用后仍停留在登录页或检测到登录表单。",
            "verification_has_reusable_auth": False,
            "warnings": [],
        }

    monkeypatch.setattr(sites_api, "verify_persistent_auth_state_for_site", fake_verify)

    result = asyncio.run(sites_api.verify_site_auth_state(42, db=db))

    assert calls == [(42, "https://example.test/Login", None, None, None)]
    assert result["state_status"] == "failed"
    assert result["has_state"] is False
    assert result["has_state_file"] is True
    assert "复用后仍停留在登录页" in result["warnings"][0]


def test_site_response_does_not_return_plaintext_credentials(monkeypatch):
    monkeypatch.setattr("app.core.credentials_crypto.settings.CREDENTIALS_ENCRYPTION_KEY", "test-key")
    site = SimpleNamespace(
        id=1,
        name="demo",
        url="https://example.com",
        enabled=True,
        keep_logged_in=False,
        login_method="credentials",
        schedule_type="daily",
        schedule_time="06:00",
        schedule_interval_minutes=None,
        schedule_date=None,
        credentials=encrypt_credentials({"username": "alice", "password": "secret"}),
        actions=[],
        loop_count=1,
        action_interval_ms=0,
        created_at=datetime.now(),
        updated_at=None,
    )

    payload = sites_api._site_to_response(site)

    assert payload["has_credentials"] is True
    assert payload["credentials"] == {}
