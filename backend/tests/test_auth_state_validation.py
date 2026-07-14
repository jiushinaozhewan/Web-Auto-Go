import json
import asyncio
import sys
import types
from types import SimpleNamespace

playwright_module = types.ModuleType("playwright")
playwright_async_api_module = types.ModuleType("playwright.async_api")
playwright_async_api_module.async_playwright = lambda: None
playwright_async_api_module.Page = object
sys.modules.setdefault("playwright", playwright_module)
sys.modules.setdefault("playwright.async_api", playwright_async_api_module)

from app.core import executor


def write_state(tmp_path, payload):
    path = tmp_path / "site-5.storage-state.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


def write_session_storage(tmp_path, payload):
    path = tmp_path / "site-5.session-storage.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


def patch_state_path(monkeypatch, path):
    monkeypatch.setattr(
        executor,
        "persistent_auth_state_path_for_site",
        lambda site_id: path,
    )


def test_plain_account_local_storage_is_not_valid_auth_state(monkeypatch, tmp_path):
    path = write_state(
        tmp_path,
        {
            "cookies": [],
            "origins": [
                {
                    "origin": "https://gzzp.jyt.henan.gov.cn",
                    "localStorage": [{"name": "account", "value": "demo"}],
                }
            ],
        },
    )
    patch_state_path(monkeypatch, path)

    summary = executor.persistent_auth_state_summary(
        5,
        expected_url="https://gzzp.jyt.henan.gov.cn/Login",
    )

    assert summary["has_state"] is True
    assert summary["has_auth_signal"] is False
    assert summary["cookie_count"] == 0
    assert summary["local_storage_count"] == 1
    assert summary["auth_like_local_storage_count"] == 0
    assert (
        executor.persistent_auth_state_has_credentials(
            5,
            expected_url="https://gzzp.jyt.henan.gov.cn/Login",
        )
        is False
    )


def test_cookie_for_target_domain_is_valid_auth_state(monkeypatch, tmp_path):
    path = write_state(
        tmp_path,
        {
            "cookies": [
                {
                    "name": "SESSION",
                    "value": "redacted",
                    "domain": ".jyt.henan.gov.cn",
                    "path": "/",
                }
            ],
            "origins": [],
        },
    )
    patch_state_path(monkeypatch, path)

    summary = executor.persistent_auth_state_summary(
        5,
        expected_url="https://gzzp.jyt.henan.gov.cn/Login",
    )

    assert summary["has_auth_signal"] is True
    assert summary["cookie_count"] == 1
    assert summary["matching_cookie_count"] == 1


def test_auth_like_local_storage_is_valid_when_origin_matches(monkeypatch, tmp_path):
    path = write_state(
        tmp_path,
        {
            "cookies": [],
            "origins": [
                {
                    "origin": "https://gzzp.jyt.henan.gov.cn",
                    "localStorage": [{"name": "access_token", "value": "redacted"}],
                }
            ],
        },
    )
    patch_state_path(monkeypatch, path)

    summary = executor.persistent_auth_state_summary(
        5,
        expected_url="https://gzzp.jyt.henan.gov.cn/Login",
    )

    assert summary["has_auth_signal"] is True
    assert summary["auth_like_local_storage_count"] == 1


def test_storage_state_summary_reports_missing_file(tmp_path):
    summary = executor._storage_state_summary_from_file(
        str(tmp_path / "missing.json"),
        expected_url="https://gzzp.jyt.henan.gov.cn/Login",
    )

    assert summary["has_state"] is False
    assert summary["has_auth_signal"] is False
    assert summary["warnings"] == ["未找到 Storage State 文件。"]


def test_auth_like_session_storage_is_valid_when_origin_matches(monkeypatch, tmp_path):
    state_path = write_state(
        tmp_path,
        {
            "cookies": [],
            "origins": [
                {
                    "origin": "https://example.test",
                    "localStorage": [{"name": "account", "value": "demo"}],
                }
            ],
        },
    )
    session_path = write_session_storage(
        tmp_path,
        {
            "origins": [
                {
                    "origin": "https://example.test",
                    "sessionStorage": [{"name": "Token", "value": "redacted"}],
                }
            ]
        },
    )
    patch_state_path(monkeypatch, state_path)
    monkeypatch.setattr(
        executor,
        "persistent_auth_session_storage_path_for_site",
        lambda site_id: session_path,
    )

    summary = executor.persistent_auth_state_summary(
        5,
        expected_url="https://example.test/Login",
    )

    assert summary["has_auth_signal"] is True
    assert summary["session_storage_count"] == 1
    assert summary["auth_like_session_storage_count"] == 1
    assert summary["profile"]["strategy"] == "session_storage_token"


def test_multi_origin_session_storage_profile_is_generic(monkeypatch, tmp_path):
    state_path = write_state(
        tmp_path,
        {
            "cookies": [],
            "origins": [
                {"origin": "https://example.test", "localStorage": []},
                {"origin": "https://example.test:9000", "localStorage": []},
            ],
        },
    )
    session_path = write_session_storage(
        tmp_path,
        {
            "origins": [
                {
                    "origin": "https://example.test:9000",
                    "sessionStorage": [{"name": "access_token", "value": "redacted"}],
                }
            ]
        },
    )
    patch_state_path(monkeypatch, state_path)
    monkeypatch.setattr(
        executor,
        "persistent_auth_session_storage_path_for_site",
        lambda site_id: session_path,
    )

    summary = executor.persistent_auth_state_summary(
        5,
        expected_url="https://example.test/Login",
    )

    assert summary["profile"]["strategy"] == "multi_origin_redirect"
    assert summary["profile"]["requires_session_storage"] is True


def test_login_form_observation_marks_reuse_verification_failed():
    result = executor.auth_reuse_verification_from_observation(
        final_url="https://example.test/Login",
        login_url="https://example.test/Login",
        has_login_form=True,
    )

    assert result["status"] == "failed"
    assert result["has_reusable_auth"] is False


def test_business_page_observation_marks_reuse_verification_verified():
    result = executor.auth_reuse_verification_from_observation(
        final_url="https://example.test/dashboard",
        login_url="https://example.test/Login",
        has_login_form=False,
    )

    assert result["status"] == "verified"
    assert result["has_reusable_auth"] is True


def test_persist_session_storage_for_page_writes_current_origin(tmp_path):
    class FakePage:
        async def evaluate(self, script):
            if "window.location.origin" in script:
                return "https://example.test"
            return [{"name": "Token", "value": "redacted"}]

    path = tmp_path / "site-5.session-storage.json"

    asyncio.run(executor.persist_session_storage_for_page(FakePage(), str(path)))

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["origins"] == [
        {
            "origin": "https://example.test",
            "sessionStorage": [{"name": "Token", "value": "redacted"}],
        }
    ]


def test_apply_session_storage_init_script_registers_payload(tmp_path):
    class FakeContext:
        def __init__(self):
            self.calls = []

        async def add_init_script(self, script, arg=None):
            self.calls.append((script, arg))

    path = tmp_path / "site-5.session-storage.json"
    path.write_text(
        json.dumps(
            {
                "origins": [
                    {
                        "origin": "https://example.test",
                        "sessionStorage": [{"name": "Token", "value": "redacted"}],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    context = FakeContext()

    applied = asyncio.run(executor.apply_session_storage_init_script(context, str(path)))

    assert applied is True
    assert len(context.calls) == 1
    assert "window.sessionStorage.setItem" in context.calls[0][0]
    assert "https://example.test" in context.calls[0][0]


def test_auth_meta_payload_contains_only_summary_counts():
    payload = executor.auth_meta_payload_from_summary(
        {
            "cookie_count": 1,
            "matching_cookie_count": 1,
            "origin_count": 1,
            "local_storage_count": 1,
            "auth_like_local_storage_count": 0,
            "session_storage_count": 1,
            "auth_like_session_storage_count": 1,
            "profile": {
                "strategy": "session_storage_token",
                "requires_session_storage": True,
            },
        },
        {
            "status": "verified",
            "has_reusable_auth": True,
            "final_url": "https://example.test/dashboard",
        },
    )

    assert payload["profile"]["strategy"] == "session_storage_token"
    assert payload["verification"]["status"] == "verified"
    assert payload["summary"]["session_storage_count"] == 1
    assert "Token" not in json.dumps(payload)
    assert "redacted" not in json.dumps(payload)


def test_write_persistent_auth_verification_updates_meta(monkeypatch, tmp_path):
    state_path = write_state(
        tmp_path,
        {
            "cookies": [
                {
                    "name": "SESSION",
                    "value": "redacted",
                    "domain": "example.test",
                    "path": "/",
                }
            ],
            "origins": [],
        },
    )
    meta_path = tmp_path / "site-5.auth-meta.json"
    patch_state_path(monkeypatch, state_path)
    monkeypatch.setattr(
        executor,
        "persistent_auth_meta_path_for_site",
        lambda site_id: str(meta_path),
    )
    monkeypatch.setattr(
        executor,
        "persistent_auth_session_storage_path_for_site",
        lambda site_id: str(tmp_path / "missing.session-storage.json"),
    )

    summary = executor.write_persistent_auth_verification(
        5,
        "https://example.test/Login",
        {
            "status": "failed",
            "has_reusable_auth": False,
            "final_url": "https://example.test/Login",
            "reason": "复用后仍停留在登录页或检测到登录表单。",
        },
    )

    assert summary["verification_status"] == "failed"
    assert summary["verification_has_reusable_auth"] is False
    payload = json.loads(meta_path.read_text(encoding="utf-8"))
    assert payload["verification"]["status"] == "failed"
    assert payload["summary"]["matching_cookie_count"] == 1
    assert "redacted" not in json.dumps(payload)


def test_persistent_auth_state_summary_merges_meta_verification(monkeypatch, tmp_path):
    state_path = write_state(
        tmp_path,
        {
            "cookies": [
                {
                    "name": "SESSION",
                    "value": "redacted",
                    "domain": "example.test",
                    "path": "/",
                }
            ],
            "origins": [],
        },
    )
    meta_path = tmp_path / "site-5.auth-meta.json"
    meta_path.write_text(
        json.dumps(
            {
                "profile": {"strategy": "cookie_storage_state"},
                "verification": {
                    "status": "failed",
                    "has_reusable_auth": False,
                    "reason": "复用后仍停留在登录页或检测到登录表单。",
                },
            }
        ),
        encoding="utf-8",
    )
    patch_state_path(monkeypatch, state_path)
    monkeypatch.setattr(
        executor,
        "persistent_auth_meta_path_for_site",
        lambda site_id: str(meta_path),
    )

    summary = executor.persistent_auth_state_summary(
        5,
        expected_url="https://example.test/Login",
    )

    assert summary["verification_status"] == "failed"
    assert summary["verification_reason"] == "复用后仍停留在登录页或检测到登录表单。"
    assert summary["profile"]["strategy"] == "cookie_storage_state"


def test_verify_persistent_auth_state_returns_unknown_when_login_form_probe_raises(
    monkeypatch,
    tmp_path,
):
    state_path = write_state(
        tmp_path,
        {
            "cookies": [
                {
                    "name": "SESSION",
                    "value": "redacted",
                    "domain": "example.test",
                    "path": "/",
                }
            ],
            "origins": [],
        },
    )
    meta_path = tmp_path / "site-5.auth-meta.json"
    patch_state_path(monkeypatch, state_path)
    monkeypatch.setattr(
        executor,
        "persistent_auth_meta_path_for_site",
        lambda site_id: str(meta_path),
    )
    monkeypatch.setattr(
        executor,
        "persistent_auth_session_storage_path_for_site",
        lambda site_id: str(tmp_path / "missing.session-storage.json"),
    )

    class FakePage:
        url = ""

        async def goto(self, *_args, **_kwargs):
            raise RuntimeError("network down")

    class FakeContext:
        async def add_init_script(self, *_args, **_kwargs):
            return None

        async def new_page(self):
            return FakePage()

        async def close(self):
            return None

    class FakeBrowser:
        async def new_context(self, **_kwargs):
            return FakeContext()

        async def close(self):
            return None

    class FakeChromium:
        async def launch(self, **_kwargs):
            return FakeBrowser()

    class FakePlaywright:
        chromium = FakeChromium()

        async def stop(self):
            return None

    class FakeAsyncPlaywright:
        async def start(self):
            return FakePlaywright()

    async def probe_raises(self, page):
        raise RuntimeError("page closed")

    monkeypatch.setattr(executor, "async_playwright", lambda: FakeAsyncPlaywright())
    monkeypatch.setattr(executor.ActionExecutor, "_page_has_login_form", probe_raises)

    summary = asyncio.run(
        executor.verify_persistent_auth_state_for_site(
            5,
            "https://example.test/Login",
        )
    )

    assert summary["verification_status"] == "unknown"
    assert summary["verification_has_reusable_auth"] is False
    assert "复用验证未完成" in summary["verification_reason"]


def test_verify_persistent_auth_state_uses_auth_verification_semaphore(
    monkeypatch,
    tmp_path,
):
    state_path = write_state(
        tmp_path,
        {
            "cookies": [
                {
                    "name": "SESSION",
                    "value": "redacted",
                    "domain": "example.test",
                    "path": "/",
                }
            ],
            "origins": [],
        },
    )
    meta_path = tmp_path / "site-5.auth-meta.json"
    patch_state_path(monkeypatch, state_path)
    monkeypatch.setattr(
        executor,
        "persistent_auth_meta_path_for_site",
        lambda site_id: str(meta_path),
    )
    monkeypatch.setattr(
        executor,
        "persistent_auth_session_storage_path_for_site",
        lambda site_id: str(tmp_path / "missing.session-storage.json"),
    )

    class FakeSemaphore:
        def __init__(self):
            self.entered = 0

        async def __aenter__(self):
            self.entered += 1

        async def __aexit__(self, *_args):
            return False

    class FakeLocator:
        async def count(self):
            return 0

    class FakePage:
        url = "https://example.test/dashboard"

        async def goto(self, *_args, **_kwargs):
            return None

        async def wait_for_load_state(self, *_args, **_kwargs):
            return None

        def locator(self, *_args, **_kwargs):
            return FakeLocator()

    class FakeContext:
        async def add_init_script(self, *_args, **_kwargs):
            return None

        async def new_page(self):
            return FakePage()

        async def close(self):
            return None

    class FakeBrowser:
        async def new_context(self, **_kwargs):
            return FakeContext()

        async def close(self):
            return None

    class FakeChromium:
        async def launch(self, **_kwargs):
            return FakeBrowser()

    class FakePlaywright:
        chromium = FakeChromium()

        async def stop(self):
            return None

    class FakeAsyncPlaywright:
        async def start(self):
            return FakePlaywright()

    fake_semaphore = FakeSemaphore()
    monkeypatch.setattr(executor, "async_playwright", lambda: FakeAsyncPlaywright())
    monkeypatch.setattr(executor, "_auth_verification_semaphore", fake_semaphore, raising=False)

    summary = asyncio.run(
        executor.verify_persistent_auth_state_for_site(
            5,
            "https://example.test/Login",
        )
    )

    assert fake_semaphore.entered == 1
    assert summary["verification_status"] == "verified"


def test_solve_captcha_dom_source_defaults_to_longer_wait_timeout(monkeypatch):
    captured = {}

    class FakeLocator:
        first = None

        def __init__(self):
            self.first = self

        async def wait_for(self, **kwargs):
            captured["timeout"] = kwargs.get("timeout")

        async def screenshot(self):
            return b"fake-png"

    class FakePage:
        def locator(self, selector):
            captured["selector"] = selector
            return FakeLocator()

    class FakeCaptchaService:
        async def solve(self, request):
            captured["request_base64"] = str(request.base64 or "")
            return SimpleNamespace(
                success=True,
                result_text="1234",
                click_points=None,
                slider_offset=None,
                error=None,
                task_id=None,
            )

    monkeypatch.setattr(executor, "get_captcha_service", lambda: FakeCaptchaService())
    action = {
        "type": "solve_captcha",
        "strategy_id": "fake-strategy",
        "source": {
            "mode": "dom",
            "selector": "img.captcha",
            "attribute": "screenshot",
        },
    }
    action_executor = executor.ActionExecutor()

    asyncio.run(action_executor._handle_solve_captcha(FakePage(), action, {}))

    assert captured["selector"] == "img.captcha"
    assert captured["timeout"] == 15000
    assert captured["request_base64"].startswith("data:image/png;base64,")
    assert action_executor.context_vars["captcha_text"] == "1234"


def test_solve_captcha_dom_relative_src_falls_back_to_element_screenshot(monkeypatch):
    captured = {}

    class FakeLocator:
        first = None

        def __init__(self):
            self.first = self

        async def wait_for(self, **kwargs):
            captured["timeout"] = kwargs.get("timeout")

        async def get_attribute(self, name):
            captured["attribute"] = name
            return "/xsids/Account/VerifyCode"

        async def screenshot(self):
            captured["screenshot_called"] = True
            return b"fake-png"

    class FakePage:
        def locator(self, selector):
            captured["selector"] = selector
            return FakeLocator()

    class FakeCaptchaService:
        async def solve(self, request):
            captured["request_base64"] = request.base64
            captured["request_image_url"] = request.image_url
            return SimpleNamespace(
                success=True,
                result_text="5678",
                click_points=None,
                slider_offset=None,
                error=None,
                task_id=None,
            )

    monkeypatch.setattr(executor, "get_captcha_service", lambda: FakeCaptchaService())
    action = {
        "type": "solve_captcha",
        "strategy_id": "fake-strategy",
        "source": {
            "mode": "dom",
            "selector": "img.captcha",
            "attribute": "src",
        },
    }
    action_executor = executor.ActionExecutor()

    asyncio.run(action_executor._handle_solve_captcha(FakePage(), action, {}))

    assert captured["selector"] == "img.captcha"
    assert captured["attribute"] == "src"
    assert captured["screenshot_called"] is True
    assert captured["request_base64"].startswith("data:image/png;base64,")
    assert captured["request_image_url"] is None
    assert action_executor.context_vars["captcha_text"] == "5678"
