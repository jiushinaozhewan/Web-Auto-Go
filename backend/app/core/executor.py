import asyncio
import base64
from typing import Dict, Any, List, DefaultDict
from playwright.async_api import async_playwright, Page
import time
from collections import defaultdict
import re
import os
from app.core.config import settings
import traceback
import sys
import json
import struct
import urllib.request
import zlib
from ipaddress import ip_address
from urllib.parse import unquote, urlparse, urlunparse
from datetime import datetime

from app.core.url_safety import assert_public_http_url
from app.schemas.captcha import CaptchaMetadata, CaptchaSolveRequest
from app.core.database import SessionLocal
from app.core import action_risk
from app.services.ai_client import call_openai_compatible_chat
from app.services.ai_settings_service import add_ai_usage, get_ai_profile_for_execution
from app.services.captcha import CaptchaSolveError, get_captcha_service

# 全局执行器注册表
_running_executors: DefaultDict[int, List['ActionExecutor']] = defaultdict(list)

# 并发控制：分别限制后台/测试模式并发（测试模式开窗口更吃资源）
_execution_semaphore = asyncio.Semaphore(max(1, int(getattr(settings, "MAX_CONCURRENT_EXECUTIONS", 10))))
_test_execution_semaphore = asyncio.Semaphore(max(1, int(getattr(settings, "MAX_CONCURRENT_TEST_EXECUTIONS", 2))))
_auth_verification_semaphore = asyncio.Semaphore(max(1, int(getattr(settings, "MAX_CONCURRENT_AUTH_VERIFICATIONS", 2))))
DEFAULT_CAPTCHA_WAIT_TIMEOUT_MS = 15000


def persistent_auth_state_path_for_site(site_id: int) -> str | None:
    try:
        normalized_site_id = int(site_id)
    except Exception:
        normalized_site_id = 0
    if normalized_site_id <= 0:
        return None

    state_dir = os.path.join(settings.ARTIFACTS_DIR, "auth-state")
    return os.path.join(state_dir, f"site-{normalized_site_id}.storage-state.json")


def _persistent_auth_companion_path_for_site(site_id: int, suffix: str) -> str | None:
    state_path = persistent_auth_state_path_for_site(site_id)
    if not state_path:
        return None
    return state_path.replace(".storage-state.json", suffix)


def persistent_auth_session_storage_path_for_site(site_id: int) -> str | None:
    return _persistent_auth_companion_path_for_site(site_id, ".session-storage.json")


def persistent_auth_meta_path_for_site(site_id: int) -> str | None:
    return _persistent_auth_companion_path_for_site(site_id, ".auth-meta.json")


def delete_persistent_auth_state_for_site(site_id: int) -> bool:
    deleted = False
    for path in (
        persistent_auth_state_path_for_site(site_id),
        persistent_auth_session_storage_path_for_site(site_id),
        persistent_auth_meta_path_for_site(site_id),
    ):
        if not path or not os.path.exists(path):
            continue
        try:
            os.remove(path)
        except PermissionError:
            with open(path, "w", encoding="utf-8") as file:
                json.dump({"cookies": [], "origins": []}, file)
        deleted = True
    return deleted


def _load_json_file(path: str | None) -> Any:
    if not path or not os.path.exists(path) or os.path.getsize(path) <= 0:
        return None
    with open(path, "r", encoding="utf-8") as file:
        return json.load(file)


AUTH_LOCAL_STORAGE_KEY_PATTERN = re.compile(
    r"(token|session|auth|jwt|access|refresh|ticket|sid)",
    re.I,
)
LOGIN_FORM_SELECTORS = (
    'input[type="password"]',
    'input[name="password"]',
    'input[autocomplete="current-password"]',
)
AUTH_VERIFICATION_NEEDS_MANUAL = "needs_manual_verification"
AUTH_MANUAL_VERIFICATION_REASON = (
    "复用验证进入登录/第三方登录页面，headless 无法确认登录态是否真实失效。"
    "请在可见浏览器中复验，或配置登录态成功/失败断言。"
)


def _hostname_for_url(url: str | None) -> str:
    if not url:
        return ""
    try:
        return (urlparse(url).hostname or "").lower()
    except Exception:
        return ""


def _cookie_domain_matches_host(cookie_domain: str, host: str) -> bool:
    if not cookie_domain or not host:
        return False
    normalized = cookie_domain.lstrip(".").lower()
    return host == normalized or host.endswith(f".{normalized}")


def _origin_matches_host(origin: str, host: str) -> bool:
    if not origin or not host:
        return False
    return _hostname_for_url(origin) == host


def _origin_for_url(url: str | None) -> str:
    if not url:
        return ""
    try:
        parsed = urlparse(url)
        if not parsed.scheme or not parsed.netloc:
            return ""
        return urlunparse((parsed.scheme, parsed.netloc, "", "", "", ""))
    except Exception:
        return ""


def _auth_profile_from_summary(summary: Dict[str, Any]) -> Dict[str, Any]:
    requires_session_storage = bool(summary.get("auth_like_session_storage_count", 0) > 0)
    observed_origins = set(summary.get("origin_urls") or []) | set(
        summary.get("session_storage_origin_urls") or []
    )
    observed_origin_count = len(observed_origins) or (
        int(summary.get("origin_count", 0) or 0)
        + int(summary.get("session_storage_origin_count", 0) or 0)
    )

    if requires_session_storage and observed_origin_count > 1:
        strategy = "multi_origin_redirect"
    elif requires_session_storage:
        strategy = "session_storage_token"
    elif int(summary.get("auth_like_local_storage_count", 0) or 0) > 0:
        strategy = "local_storage_token"
    elif int(summary.get("matching_cookie_count", 0) or 0) > 0:
        strategy = "cookie_storage_state"
    else:
        strategy = "no_persistence"

    return {
        "strategy": strategy,
        "requires_session_storage": requires_session_storage,
        "observed_origin_count": observed_origin_count,
    }


def auth_reuse_verification_from_observation(
    final_url: str | None,
    login_url: str | None = None,
    has_login_form: bool = False,
    has_success_signal: bool | None = None,
    has_failure_signal: bool = False,
    success_selector_configured: bool = False,
    failure_selector_configured: bool = False,
    soft_fail_login_form: bool = False,
) -> Dict[str, Any]:
    final_url_text = str(final_url or "")
    login_url_text = str(login_url or "")
    final_path = (urlparse(final_url_text).path or "").lower()
    login_path = (urlparse(login_url_text).path or "").lower()
    looks_like_login_url = bool(
        final_path
        and (
            final_path == login_path
            or final_path.endswith("/login")
            or "/login/" in final_path
            or final_path.endswith("/signin")
            or final_path.endswith("/sign-in")
        )
    )

    if failure_selector_configured and has_failure_signal:
        return {
            "status": "failed",
            "has_reusable_auth": False,
            "final_url": final_url_text,
            "reason": "命中登录态失败断言。",
        }

    if has_login_form or looks_like_login_url:
        if (
            soft_fail_login_form
            and not success_selector_configured
            and not failure_selector_configured
        ):
            return {
                "status": AUTH_VERIFICATION_NEEDS_MANUAL,
                "has_reusable_auth": False,
                "final_url": final_url_text,
                "reason": AUTH_MANUAL_VERIFICATION_REASON,
            }
        return {
            "status": "failed",
            "has_reusable_auth": False,
            "final_url": final_url_text,
            "reason": "复用后仍停留在登录页或检测到登录表单。",
        }

    if success_selector_configured:
        if has_success_signal:
            return {
                "status": "verified",
                "has_reusable_auth": True,
                "final_url": final_url_text,
                "reason": "命中登录态成功断言。",
            }
        return {
            "status": "failed",
            "has_reusable_auth": False,
            "final_url": final_url_text,
            "reason": "未命中登录态成功断言。",
        }

    if final_url_text:
        return {
            "status": "verified",
            "has_reusable_auth": True,
            "final_url": final_url_text,
            "reason": "复用后未检测到登录页信号。",
        }

    return {
        "status": "unknown",
        "has_reusable_auth": False,
        "final_url": final_url_text,
        "reason": "缺少可判断的验证页面地址。",
    }


def _storage_state_summary_from_file(path: str, expected_url: str | None = None) -> Dict[str, Any]:
    summary: Dict[str, Any] = {
        "has_state": False,
        "has_auth_signal": False,
        "cookie_count": 0,
        "matching_cookie_count": 0,
        "origin_count": 0,
        "local_storage_count": 0,
        "auth_like_local_storage_count": 0,
        "origin_urls": [],
        "warnings": [],
    }

    if not path or not os.path.exists(path) or os.path.getsize(path) <= 0:
        summary["warnings"].append("未找到 Storage State 文件。")
        return summary

    summary["has_state"] = True
    expected_host = _hostname_for_url(expected_url)

    try:
        with open(path, "r", encoding="utf-8") as file:
            state = json.load(file)
    except Exception:
        summary["warnings"].append("Storage State 文件无法解析。")
        return summary

    cookies = state.get("cookies") if isinstance(state, dict) else None
    origins = state.get("origins") if isinstance(state, dict) else None

    if isinstance(cookies, list):
        summary["cookie_count"] = len(cookies)
        for cookie in cookies:
            if not isinstance(cookie, dict):
                continue
            domain = str(cookie.get("domain") or "")
            if not expected_host or _cookie_domain_matches_host(domain, expected_host):
                summary["matching_cookie_count"] += 1

    if isinstance(origins, list):
        summary["origin_count"] = len(origins)
        for origin in origins:
            if not isinstance(origin, dict):
                continue
            origin_url = str(origin.get("origin") or "")
            if expected_host and not _origin_matches_host(origin_url, expected_host):
                continue
            if origin_url:
                summary["origin_urls"].append(origin_url)
            local_storage = origin.get("localStorage") if isinstance(origin, dict) else None
            if not isinstance(local_storage, list):
                continue
            summary["local_storage_count"] += len(local_storage)
            for item in local_storage:
                if not isinstance(item, dict):
                    continue
                key = str(item.get("name") or "")
                value = str(item.get("value") or "")
                if key and value and AUTH_LOCAL_STORAGE_KEY_PATTERN.search(key):
                    summary["auth_like_local_storage_count"] += 1

    summary["has_auth_signal"] = bool(
        summary["matching_cookie_count"] > 0
        or summary["auth_like_local_storage_count"] > 0
    )
    if summary["has_state"] and not summary["has_auth_signal"]:
        summary["warnings"].append("Storage State 存在，但未检测到 cookie 或认证类 localStorage。")
    return summary


def _session_storage_summary_from_file(path: str | None, expected_url: str | None = None) -> Dict[str, Any]:
    summary: Dict[str, Any] = {
        "session_storage_origin_count": 0,
        "session_storage_count": 0,
        "auth_like_session_storage_count": 0,
        "session_storage_origin_urls": [],
        "warnings": [],
    }

    if not path or not os.path.exists(path) or os.path.getsize(path) <= 0:
        return summary

    expected_host = _hostname_for_url(expected_url)
    try:
        state = _load_json_file(path)
    except Exception:
        summary["warnings"].append("Session Storage 文件无法解析。")
        return summary

    origins = state.get("origins") if isinstance(state, dict) else None
    if not isinstance(origins, list):
        return summary

    for origin in origins:
        if not isinstance(origin, dict):
            continue
        origin_url = str(origin.get("origin") or "")
        if expected_host and not _origin_matches_host(origin_url, expected_host):
            continue
        session_storage = origin.get("sessionStorage")
        if not isinstance(session_storage, list):
            continue
        summary["session_storage_origin_count"] += 1
        if origin_url:
            summary["session_storage_origin_urls"].append(origin_url)
        summary["session_storage_count"] += len(session_storage)
        for item in session_storage:
            if not isinstance(item, dict):
                continue
            key = str(item.get("name") or "")
            value = str(item.get("value") or "")
            if key and value and AUTH_LOCAL_STORAGE_KEY_PATTERN.search(key):
                summary["auth_like_session_storage_count"] += 1

    return summary


def _normalize_session_storage_items(raw_items: Any) -> List[Dict[str, str]]:
    if not isinstance(raw_items, list):
        return []
    items: List[Dict[str, str]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        value = str(item.get("value") or "")
        if not name:
            continue
        items.append({"name": name, "value": value})
    return items


def _merge_session_storage_payload(
    existing_payload: Any,
    origin: str,
    items: List[Dict[str, str]],
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"origins": []}
    if isinstance(existing_payload, dict) and isinstance(existing_payload.get("origins"), list):
        payload["origins"] = [
            item
            for item in existing_payload["origins"]
            if isinstance(item, dict) and item.get("origin") != origin
        ]
    if origin:
        payload["origins"].append({"origin": origin, "sessionStorage": items})
    return payload


async def persist_session_storage_for_page(page: Page, path: str) -> Dict[str, Any]:
    origin = str(await page.evaluate("() => window.location.origin") or "")
    raw_items = await page.evaluate(
        "() => Object.entries(window.sessionStorage).map(([name, value]) => ({ name, value }))"
    )
    items = _normalize_session_storage_items(raw_items)
    existing_payload = None
    try:
        existing_payload = _load_json_file(path)
    except Exception:
        existing_payload = None
    payload = _merge_session_storage_payload(existing_payload, origin, items)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)
    return payload


async def apply_session_storage_init_script(context: Any, path: str | None) -> bool:
    try:
        payload = _load_json_file(path)
    except Exception:
        return False
    if not isinstance(payload, dict) or not isinstance(payload.get("origins"), list):
        return False
    if not payload["origins"]:
        return False

    payload_json = json.dumps(payload, ensure_ascii=False)
    script = f"""
        (() => {{
            const payload = {payload_json};
            const origins = Array.isArray(payload.origins) ? payload.origins : [];
            const current = window.location.origin;
            const match = origins.find((entry) => entry && entry.origin === current);
            if (!match || !Array.isArray(match.sessionStorage)) return;
            for (const item of match.sessionStorage) {{
                if (!item || !item.name) continue;
                window.sessionStorage.setItem(String(item.name), String(item.value || ""));
            }}
        }})();
    """
    await context.add_init_script(script)
    return True


def auth_meta_payload_from_summary(
    summary: Dict[str, Any],
    verification: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    count_keys = (
        "cookie_count",
        "matching_cookie_count",
        "origin_count",
        "local_storage_count",
        "auth_like_local_storage_count",
        "session_storage_origin_count",
        "session_storage_count",
        "auth_like_session_storage_count",
    )
    return {
        "captured_at": datetime.now().isoformat(),
        "profile": summary.get("profile") or _auth_profile_from_summary(summary),
        "verification": verification or {"status": "unknown", "has_reusable_auth": False},
        "summary": {key: int(summary.get(key, 0) or 0) for key in count_keys},
    }


def _persistent_auth_state_summary_from_files(site_id: int, expected_url: str | None = None) -> Dict[str, Any]:
    path = persistent_auth_state_path_for_site(site_id)
    summary = _storage_state_summary_from_file(path or "", expected_url=expected_url)
    session_summary = _session_storage_summary_from_file(
        persistent_auth_session_storage_path_for_site(site_id),
        expected_url=expected_url,
    )
    summary["warnings"].extend(session_summary.get("warnings") or [])
    for key in (
        "session_storage_origin_count",
        "session_storage_count",
        "auth_like_session_storage_count",
        "session_storage_origin_urls",
    ):
        summary[key] = session_summary.get(key, [] if key.endswith("_urls") else 0)
    summary["has_auth_signal"] = bool(
        summary.get("has_auth_signal")
        or summary.get("auth_like_session_storage_count", 0) > 0
    )
    if summary["has_state"] and summary["has_auth_signal"]:
        summary["warnings"] = [
            warning
            for warning in summary["warnings"]
            if warning != "Storage State 存在，但未检测到 cookie 或认证类 localStorage。"
        ]
    summary["profile"] = _auth_profile_from_summary(summary)
    return summary


def write_persistent_auth_verification(
    site_id: int,
    expected_url: str | None,
    verification: Dict[str, Any],
) -> Dict[str, Any]:
    summary = _persistent_auth_state_summary_from_files(site_id, expected_url=expected_url)
    meta_path = persistent_auth_meta_path_for_site(site_id)
    if meta_path:
        os.makedirs(os.path.dirname(meta_path), exist_ok=True)
        with open(meta_path, "w", encoding="utf-8") as file:
            json.dump(
                auth_meta_payload_from_summary(summary, verification),
                file,
                ensure_ascii=False,
                indent=2,
            )
    return persistent_auth_state_summary(site_id, expected_url=expected_url)


def _normalized_optional_text(value: Any) -> str:
    return str(value or "").strip()


def _page_and_frames(page: Page | None) -> List[Any]:
    if page is None:
        return []
    scopes: List[Any] = [page]
    try:
        scopes.extend(list(getattr(page, "frames", []) or []))
    except Exception:
        pass
    return scopes


async def page_has_selector(page: Page | None, selector: str | None) -> bool:
    selector_text = _normalized_optional_text(selector)
    if not selector_text:
        return False
    for scope in _page_and_frames(page):
        try:
            if await scope.locator(selector_text).count() > 0:
                return True
        except Exception:
            continue
    return False


async def page_has_login_form(page: Page | None) -> bool:
    for selector in LOGIN_FORM_SELECTORS:
        if await page_has_selector(page, selector):
            return True
    return False


async def auth_reuse_verification_for_page(
    page: Page | None,
    login_url: str | None = None,
    success_selector: str | None = None,
    failure_selector: str | None = None,
    soft_fail_login_form: bool = False,
) -> Dict[str, Any]:
    success_selector_text = _normalized_optional_text(success_selector)
    failure_selector_text = _normalized_optional_text(failure_selector)
    return auth_reuse_verification_from_observation(
        final_url=getattr(page, "url", "") if page is not None else "",
        login_url=login_url,
        has_login_form=await page_has_login_form(page),
        has_success_signal=(
            await page_has_selector(page, success_selector_text)
            if success_selector_text
            else None
        ),
        has_failure_signal=(
            await page_has_selector(page, failure_selector_text)
            if failure_selector_text
            else False
        ),
        success_selector_configured=bool(success_selector_text),
        failure_selector_configured=bool(failure_selector_text),
        soft_fail_login_form=soft_fail_login_form,
    )


async def verify_persistent_auth_state_for_site(
    site_id: int,
    url: str,
    check_url: str | None = None,
    success_selector: str | None = None,
    failure_selector: str | None = None,
    timeout_ms: int = 30000,
) -> Dict[str, Any]:
    login_url = str(url or "").strip()
    target_url = str(check_url or login_url).strip()
    summary = persistent_auth_state_summary(site_id, expected_url=login_url)
    if not target_url or not summary.get("has_state") or not summary.get("has_auth_signal"):
        return summary

    async with _auth_verification_semaphore:
        return await _verify_persistent_auth_state_for_site_unlocked(
            site_id,
            login_url,
            target_url,
            success_selector=success_selector,
            failure_selector=failure_selector,
            timeout_ms=timeout_ms,
        )


async def _verify_persistent_auth_state_for_site_unlocked(
    site_id: int,
    login_url: str,
    target_url: str,
    success_selector: str | None = None,
    failure_selector: str | None = None,
    timeout_ms: int = 30000,
) -> Dict[str, Any]:
    state_path = persistent_auth_state_path_for_site(site_id)
    session_storage_path = persistent_auth_session_storage_path_for_site(site_id)
    p = None
    browser = None
    context = None
    page: Page | None = None
    verification: Dict[str, Any] | None = None
    try:
        p = await async_playwright().start()
        browser = await p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context_options: Dict[str, Any] = {"accept_downloads": True}
        if state_path and os.path.exists(state_path):
            context_options["storage_state"] = state_path
        context = await browser.new_context(**context_options)
        if session_storage_path and os.path.exists(session_storage_path):
            await apply_session_storage_init_script(context, session_storage_path)
        await context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            delete window.__playwright;
            delete window.__pw_manual;
        """)
        page = await context.new_page()
        await page.goto(target_url, wait_until="domcontentloaded", timeout=timeout_ms)
        try:
            await page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 5000))
        except Exception:
            pass
        verification = await auth_reuse_verification_for_page(
            page,
            login_url=login_url,
            success_selector=success_selector,
            failure_selector=failure_selector,
            soft_fail_login_form=True,
        )
    except Exception as exc:
        if page is not None:
            observed = await auth_reuse_verification_for_page(
                page,
                login_url=login_url,
                success_selector=success_selector,
                failure_selector=failure_selector,
                soft_fail_login_form=True,
            )
            if observed.get("status") == "failed":
                verification = observed
        if verification is None:
            verification = {
                "status": "unknown",
                "has_reusable_auth": False,
                "final_url": getattr(page, "url", "") if page is not None else "",
                "reason": f"复用验证未完成: {format_exception(exc)}",
            }
    finally:
        try:
            if context is not None:
                await context.close()
        except Exception:
            pass
        try:
            if browser is not None:
                await browser.close()
        except Exception:
            pass
        try:
            if p is not None:
                await p.stop()
        except Exception:
            pass

    return write_persistent_auth_verification(site_id, login_url, verification)


def persistent_auth_state_summary(site_id: int, expected_url: str | None = None) -> Dict[str, Any]:
    summary = _persistent_auth_state_summary_from_files(site_id, expected_url=expected_url)
    try:
        meta = _load_json_file(persistent_auth_meta_path_for_site(site_id))
    except Exception:
        meta = None
    if isinstance(meta, dict):
        captured_at = meta.get("captured_at")
        if isinstance(captured_at, str):
            summary["verification_checked_at"] = captured_at
        profile = meta.get("profile")
        if isinstance(profile, dict):
            summary["profile"] = profile
        verification = meta.get("verification")
        if isinstance(verification, dict):
            summary["verification_status"] = str(verification.get("status") or "unknown")
            summary["verification_reason"] = str(verification.get("reason") or "")
            summary["verification_has_reusable_auth"] = bool(
                verification.get("has_reusable_auth")
            )
    summary.setdefault("verification_status", "unknown")
    summary.setdefault("verification_reason", "")
    summary.setdefault("verification_has_reusable_auth", False)
    return summary


def persistent_auth_state_has_credentials(site_id: int, expected_url: str | None = None) -> bool:
    return bool(
        persistent_auth_state_summary(site_id, expected_url=expected_url).get("has_auth_signal")
    )


def _diagnosis_auth_state(site_id: int | None) -> Dict[str, Any] | None:
    """为诊断报告派生脱敏登录态摘要（证据包 §6 · auth_state，best-effort）。

    复用 persistent_auth_state_summary：只含 cookie/localStorage 计数、origin、
    verification 元数据，**无明文 cookie/token 值**，可安全写入报告证据 JSON。
    site_id 缺失或读取失败一律返回 None，绝不让登录态采集拖累报告生成。
    """
    if not site_id:
        return None
    try:
        return persistent_auth_state_summary(int(site_id))
    except Exception:
        return None


def _attach_console_capture(page: Any, *, limit: int = 50) -> List[str]:
    """附加只读控制台错误捕获，返回有界缓冲（证据包 §6 · console_errors）。

    只收 error 级 console 消息与未捕获 pageerror；末 limit 条滚动保留以控开销。
    全程 best-effort：page 不支持 on()、回调异常都静默吞下，绝不影响主执行流程。
    返回的列表由监听闭包持续追加；调用方在生成报告时读取其快照即可。
    """
    buffer: List[str] = []

    def _push(text: str) -> None:
        try:
            if not text:
                return
            buffer.append(text)
            if len(buffer) > limit:
                del buffer[0]
        except Exception:
            pass

    def _on_console(msg: Any) -> None:
        try:
            if getattr(msg, "type", None) == "error":
                _push(str(getattr(msg, "text", "") or ""))
        except Exception:
            pass

    def _on_pageerror(err: Any) -> None:
        _push(str(err))

    try:
        page.on("console", _on_console)
        page.on("pageerror", _on_pageerror)
    except Exception:
        pass
    return buffer


def format_exception(e: BaseException) -> str:
    text = str(e).strip()
    if text:
        return text
    return repr(e)


def inherit_optional_for_child_actions(actions: List[Dict[str, Any]], parent_optional: bool) -> List[Dict[str, Any]]:
    if not parent_optional:
        return actions

    def inherit_action(action: Dict[str, Any]) -> Dict[str, Any]:
        next_action = dict(action)
        next_action["optional"] = True
        for key in ("actions", "then", "else"):
            value = next_action.get(key)
            if isinstance(value, list):
                next_action[key] = [inherit_action(item) if isinstance(item, dict) else item for item in value]
        return next_action

    return [inherit_action(action) if isinstance(action, dict) else action for action in actions]


class ActionAssertionError(Exception):
    def __init__(self, message: str, step: str = "assert"):
        super().__init__(message)
        self.step = step


def is_allowed_browser_endpoint_host(host: str) -> bool:
    normalized = (host or "").strip("[]").lower()
    if normalized == "localhost":
        return True
    try:
        ip = ip_address(normalized)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local


def describe_browser_endpoint_error(version_url: str, error: BaseException) -> str:
    detail = format_exception(error)
    tips = [
        f"无法连接客户端 Chrome 调试端点 {version_url}: {detail}",
        "请在打开前端的电脑上确认 Chrome 已使用 --remote-debugging-address=0.0.0.0 --remote-debugging-port=9222 启动",
        "客户端电脑本机访问 http://localhost:9222/json/version 应返回 JSON",
        "后端服务器访问 http://客户端IP:9222/json/version 也必须返回 JSON；如果本机可访问但后端不可访问，请检查 IP 或 Windows 防火墙 9222 端口",
    ]
    if "10061" in detail or "actively refused" in detail.lower() or "connection refused" in detail.lower():
        tips.insert(1, "当前表现通常是客户端 9222 端口未监听、Chrome 参数未生效，或防火墙拒绝连接")
    return "；".join(tips)


def describe_navigate_error(url: str, error: BaseException) -> str:
    detail = format_exception(error)
    normalized = detail.lower()
    tips = [f"打开目标网址失败 {url}: {detail}"]
    if "err_connection_timed_out" in normalized or "timed out" in normalized:
        tips.append("当前表现通常是目标站点不可达、网络出口/防火墙限制、代理未配置，或该站点只允许特定政务/校园网络访问")
        tips.append("请先在运行后端的这台机器上用浏览器直接访问该网址；如果浏览器也打不开，请检查网络、VPN/专网、代理或网站状态")
    elif "err_name_not_resolved" in normalized:
        tips.append("当前表现通常是域名解析失败，请检查 DNS、网络或网址是否正确")
    elif "err_connection_refused" in normalized:
        tips.append("当前表现通常是目标主机拒绝连接，可能是端口未开放、服务未启动或被防火墙拦截")
    return "；".join(tips)


async def normalize_browser_endpoint(raw_endpoint: str) -> str:
    endpoint = (raw_endpoint or "").strip().rstrip("/")
    if not endpoint:
        return ""

    candidate = endpoint if "://" in endpoint else f"http://{endpoint}"
    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https", "ws", "wss"}:
        raise ValueError("客户端浏览器地址必须是 http(s) 或 ws(s) 地址")
    if not parsed.hostname or not is_allowed_browser_endpoint_host(parsed.hostname):
        raise ValueError("客户端浏览器地址只允许使用 localhost 或局域网 IP")
    if parsed.scheme in {"ws", "wss"}:
        return candidate

    version_url = f"{parsed.scheme}://{parsed.netloc}/json/version"

    def fetch_version() -> dict:
        with urllib.request.urlopen(version_url, timeout=5) as response:
            body = response.read().decode("utf-8")
        return json.loads(body)

    try:
        version = await asyncio.to_thread(fetch_version)
    except Exception as e:
        raise RuntimeError(describe_browser_endpoint_error(version_url, e))

    ws_url = str(version.get("webSocketDebuggerUrl") or "").strip()
    if not ws_url:
        raise RuntimeError(f"客户端 Chrome 调试端点 {version_url} 未返回 webSocketDebuggerUrl")

    ws_parsed = urlparse(ws_url)
    return urlunparse(
        (
            ws_parsed.scheme,
            parsed.netloc,
            ws_parsed.path,
            ws_parsed.params,
            ws_parsed.query,
            ws_parsed.fragment,
        )
    )


def resolve_browser_channels(preferred: str | None) -> list[str | None]:
    """把首选浏览器通道解析为按优先级尝试的通道列表（末位 None=bundled chromium 兜底）。

    - ``auto`` / 空 → chrome → msedge → bundled
    - ``bundled`` / ``chromium`` / ``playwright`` → 仅 bundled
    - 指定通道 → 该通道 → bundled 兜底
    """
    channel = str(preferred or "auto").strip().lower()
    if channel in ("", "auto"):
        return ["chrome", "msedge", None]
    if channel in ("bundled", "chromium", "playwright"):
        return [None]
    return [channel, None]


class ActionExecutor:
    """动作执行引擎"""

    def __init__(self):
        self.context_vars = {}
        self.cancelled = False
        self._active_page = None
        self._active_credentials: Dict[str, Any] = {}
        self._pick_test_enabled = False
        self._action_test_lock = asyncio.Lock()
        # 执行来源与 eval 开关：由 execute_site 按调用来源与 AppSetting 刷新
        self._execution_source = action_risk.SOURCE_SAVED_FLOW
        self._eval_enabled = False
        # 全局浏览器通道（AppSetting）；None=未显式配置，由 execute_site 刷新
        self._browser_channel: str | None = None

    def _load_eval_enabled(self) -> bool:
        """读取全局开关 allow_eval（AppSetting，默认关闭）。

        复用 app_settings_service 作为单一真相源；读取失败（无表 / 无 DB）时默认拒绝，
        避免发布环境配置异常时 fail-open。
        """
        try:
            from app.services.app_settings_service import get_allow_eval

            db = SessionLocal()
            try:
                return get_allow_eval(db)
            finally:
                db.close()
        except Exception:
            return False

    def _load_browser_channel(self) -> str | None:
        """读取全局浏览器通道设置（AppSetting）。

        复用 app_settings_service 单一真相源；未显式配置或读取失败时返回 None，
        交由 execute_site 回落静态 config 默认，保持既有行为不变。
        """
        try:
            from app.services.app_settings_service import get_browser_channel_setting

            db = SessionLocal()
            try:
                return get_browser_channel_setting(db)
            finally:
                db.close()
        except Exception:
            return None

    def _binding_source_value(self, source: Any, key: str) -> Any:
        if isinstance(source, dict):
            return source.get(key)
        return getattr(source, key, None)

    def _pick_frame_context(self, source: Any) -> dict:
        page = self._binding_source_value(source, "page")
        frame = self._binding_source_value(source, "frame")
        if frame is None:
            return {}

        main_frame = getattr(page, "main_frame", None)
        if main_frame is not None and frame is main_frame:
            return {}

        payload: dict[str, Any] = {}
        frame_url = str(getattr(frame, "url", "") or "")
        frame_name = getattr(frame, "name", "") or ""
        if callable(frame_name):
            try:
                frame_name = frame_name()
            except Exception:
                frame_name = ""

        if frame_url:
            payload["frame_url"] = frame_url
        if frame_name:
            payload["frame_name"] = str(frame_name)

        try:
            frames = list(getattr(page, "frames", []) or [])
            payload["frame_index"] = frames.index(frame)
        except Exception:
            pass

        return payload

    def _apply_frame_context(self, action: dict, frame_context: dict | None) -> dict:
        if not frame_context:
            return action

        enriched = dict(action)
        for key in ("frame_url", "frame_name", "frame_index"):
            value = frame_context.get(key)
            if value not in (None, ""):
                enriched[key] = value
        return enriched

    async def _capture_pick_element_image(self, source: Any, selector: str) -> str | None:
        """补齐非 img 验证码容器的测试图片源。"""
        if not selector:
            return None
        frame = self._binding_source_value(source, "frame")
        page = self._binding_source_value(source, "page")
        target = frame or page
        if target is None:
            return None

        try:
            locator = target.locator(selector).first
            image_bytes = await locator.screenshot(type="png", timeout=1500)
            if not image_bytes:
                return None
            encoded = base64.b64encode(image_bytes).decode("ascii")
            return f"data:image/png;base64,{encoded}"
        except Exception:
            return None

    def _persistent_auth_state_path(self, site_config: Dict[str, Any]) -> str | None:
        if not bool(site_config.get("keep_logged_in", False)):
            return None
        try:
            site_id = int(site_config.get("site_id") or site_config.get("id") or 0)
        except Exception:
            site_id = 0
        return persistent_auth_state_path_for_site(site_id)

    def _storage_state_exists(self, storage_state_path: str | None) -> bool:
        return bool(
            storage_state_path
            and os.path.exists(storage_state_path)
            and os.path.getsize(storage_state_path) > 0
        )

    async def _page_has_login_form(self, page: Page | None) -> bool:
        return await page_has_login_form(page)

    def _pick_action_test_timeout_ms(self, action: Dict[str, Any]) -> int:
        """即时测试必须有硬超时，避免拾取界面被单个动作长期占用。"""
        candidates = [
            action.get("test_timeout"),
            action.get("action_test_timeout"),
        ]
        if self._expects_download(action):
            candidates.append(action.get("download_timeout"))
        candidates.append(action.get("timeout"))

        timeout_ms = 10000
        for value in candidates:
            if value in (None, ""):
                continue
            try:
                timeout_ms = int(value)
                break
            except Exception:
                continue

        return max(1, min(timeout_ms, 30000))

    async def test_picked_action(self, action: Dict[str, Any]) -> Dict[str, Any]:
        """在当前拾取浏览器上下文中即时测试一个候选动作。"""
        if not self._pick_test_enabled:
            raise RuntimeError("当前没有可测试的拾取会话")
        if not isinstance(action, dict):
            raise ValueError("测试动作必须是对象")

        action_type = str(action.get("type") or "")
        allowed_types = {"click", "fill", "wait", "delay", "drag", "extract", "print", "solve_captcha"}
        is_custom_action = self._is_custom_action(action)
        if action_type not in allowed_types and not is_custom_action:
            raise ValueError(f"不支持即时测试的动作类型: {action_type or 'unknown'}")

        page = self._active_page
        if page is None:
            raise RuntimeError("当前拾取页面尚未就绪")

        async with self._action_test_lock:
            before_results = self.context_vars.get("__execution_results__")
            before_len = len(before_results) if isinstance(before_results, list) else 0
            started_at = time.perf_counter()
            timeout_ms = self._pick_action_test_timeout_ms(action)
            try:
                action_to_test = dict(action)
                if is_custom_action:
                    next_page = await asyncio.wait_for(
                        self._execute_actions(
                            page,
                            [action_to_test],
                            self._active_credentials or {},
                            action_interval_ms=0,
                        ),
                        timeout=timeout_ms / 1000,
                    )
                else:
                    next_page = await asyncio.wait_for(
                        self._execute_action(page, action_to_test, self._active_credentials or {}),
                        timeout=timeout_ms / 1000,
                    )
            except asyncio.TimeoutError as exc:
                raise RuntimeError(
                    f"动作测试超时（等待 {timeout_ms}ms）。已停止本次测试，拾取页面可继续操作。"
                ) from exc
            duration_ms = max(0, int((time.perf_counter() - started_at) * 1000))
            if next_page is not None:
                self._active_page = next_page

            results = self.context_vars.get("__execution_results__")
            new_result = None
            if isinstance(results, list) and len(results) > before_len:
                new_result = results[-1]

        action_label = action.get("action_name") or action_type
        try:
            getattr(self, "_log")(f"🧪 动作测试成功: {action_label}")
        except Exception:
            pass

        payload: Dict[str, Any] = {
            "status": "success",
            "message": "动作测试成功",
            "action_type": action_type,
            "duration_ms": duration_ms,
        }
        if new_result is not None:
            payload["execution_result"] = new_result
            if isinstance(new_result, dict) and new_result.get("type") == "download":
                payload["download"] = new_result
        return payload

    def _suggest_fill_value_template(self, payload: dict) -> str:
        input_type = str(payload.get("input_type") or payload.get("type") or "").lower()
        selector = str(payload.get("selector") or "").lower()
        text = " ".join(
            str(payload.get(key) or "").lower()
            for key in ("name", "id", "placeholder", "autocomplete", "aria_label", "text")
        )
        hints = f"{input_type} {selector} {text}"

        if "password" in hints or "passwd" in hints or "pwd" in hints or "密码" in hints:
            return "${password}"

        username_markers = (
            "username",
            "user",
            "account",
            "login",
            "email",
            "mail",
            "phone",
            "mobile",
            "idinput",
            "账号",
            "帐号",
            "邮箱",
            "手机号",
            "用户名",
        )
        if any(marker in hints for marker in username_markers):
            return "${username}"

        return "${value}"

    def _frame_url_matches(self, current_url: Any, expected_url: Any) -> bool:
        current = str(current_url or "").strip()
        expected = str(expected_url or "").strip()
        if not current or not expected:
            return False
        if current == expected:
            return True

        current_parsed = urlparse(current)
        expected_parsed = urlparse(expected)
        current_base = (current_parsed.scheme, current_parsed.netloc, current_parsed.path)
        expected_base = (expected_parsed.scheme, expected_parsed.netloc, expected_parsed.path)
        if current_base == expected_base:
            return True

        return len(expected) >= 16 and expected in current

    def _is_dynamic_dom_selector(self, selector: Any) -> bool:
        text = str(selector or "").strip()
        return bool(re.search(r"#auto-id-\d{6,}", text))

    def _fill_selector_candidates(self, selector: Any, action: Dict[str, Any]) -> list[str]:
        original = str(selector or "").strip()
        raw_value = action.get("value")
        credential_key = None
        if isinstance(raw_value, str) and raw_value.startswith("${") and raw_value.endswith("}"):
            credential_key = raw_value[2:-1].strip()

        candidates: list[str] = self._saved_selector_candidates(action)
        if credential_key == "password":
            candidates.extend([
                'input[type="password"]',
                'input[placeholder*="密码"]',
            ])
        elif credential_key in ("username", "email", "account", "phone", "mobile"):
            candidates.extend([
                'input[name="username"]',
                'input[name="email"]',
                'input[type="email"]',
                'input[placeholder*="邮箱"]',
                'input[placeholder*="账号"]',
                'input[placeholder*="手机"]',
                'input[type="text"]',
                'input:not([type])',
            ])

        ordered = candidates + [original] if self._is_dynamic_dom_selector(original) else [original] + candidates
        deduped: list[str] = []
        for item in ordered:
            if item and item not in deduped:
                deduped.append(item)
        return deduped

    def _saved_selector_candidates(self, action: Dict[str, Any]) -> list[str]:
        raw_candidates = action.get("selector_candidates") or action.get("selectors") or []
        if not isinstance(raw_candidates, list):
            return []
        candidates: list[str] = []
        for item in raw_candidates:
            if isinstance(item, str) and item.strip():
                candidates.append(item.strip())
            elif isinstance(item, dict):
                value = item.get("selector")
                if isinstance(value, str) and value.strip():
                    candidates.append(value.strip())
        return candidates

    def _merge_selector_candidates(self, selector: Any, *candidate_groups: list[str]) -> list[str]:
        original = str(selector or "").strip()
        deduped: list[str] = []
        for group in candidate_groups:
            for item in group:
                candidate = str(item or "").strip()
                if candidate and candidate not in deduped:
                    deduped.append(candidate)
        if original and original not in deduped:
            deduped.append(original)
        return deduped

    def _playwright_text_literal(self, text: Any) -> str:
        value = str(text or "").strip()
        return json.dumps(value, ensure_ascii=False)

    def _click_selector_candidates(self, selector: Any, action: Dict[str, Any]) -> list[str]:
        original = str(selector or "").strip()
        candidates: list[str] = self._saved_selector_candidates(action)
        action_text = str(action.get("text") or action.get("label") or "").strip()

        if "el-select-dropdown__item" in original:
            base = ".el-select-dropdown:visible li.el-select-dropdown__item"
            if action_text:
                candidates.append(f"{base}:has-text({self._playwright_text_literal(action_text)})")

            li_match = re.search(r"li[^>]*:nth-of-type\((\d+)\)", original)
            if li_match:
                index = li_match.group(1)
                candidates.append(f"{base}:nth-of-type({index})")
                candidates.append(f"{base}.hover:nth-of-type({index})")

        if ".hover" in original:
            candidates.append(original.replace(".hover", ""))

        return self._merge_selector_candidates(original, candidates)

    def _shadow_scoped_locator(self, target: Any, candidate: str, action: Dict[str, Any]) -> Any:
        """按 shadow_path（host 链）逐层进入开放 shadow，返回定位到 candidate 的 Locator。

        - 仅当 action 携带非空 shadow_path 列表时启用：
          target.locator(host1)...locator(hostN).locator(candidate).first。
          Playwright 的 locator 链对开放 shadow 可逐层穿透，用于结构型选择器的精确定位/消歧。
        - 无 shadow_path 时返回 None，调用方沿用原字符串 API（零行为回归）。
        """
        shadow_path = action.get("shadow_path")
        if not isinstance(shadow_path, list) or not shadow_path:
            return None
        loc = target
        applied = 0
        for host_sel in shadow_path:
            if not isinstance(host_sel, str) or not host_sel.strip():
                continue
            loc = loc.locator(host_sel)
            applied += 1
        if applied == 0:
            return None
        loc = loc.locator(candidate)
        return getattr(loc, "first", loc)

    def _normalize_click_position(self, action: Dict[str, Any]) -> dict[str, float] | None:
        raw = action.get("click_position")
        if not isinstance(raw, dict):
            return None

        position: dict[str, float] = {}
        for source_key, target_key in (
            ("ratioX", "ratio_x"),
            ("ratio_x", "ratio_x"),
            ("ratioY", "ratio_y"),
            ("ratio_y", "ratio_y"),
            ("x", "x"),
            ("y", "y"),
        ):
            if source_key not in raw:
                continue
            try:
                value = float(raw[source_key])
            except (TypeError, ValueError):
                continue
            if target_key.startswith("ratio_"):
                value = min(1.0, max(0.0, value))
            elif value < 0:
                value = 0.0
            position[target_key] = value

        if {"ratio_x", "ratio_y"}.issubset(position) or {"x", "y"}.issubset(position):
            return position
        return None

    async def _resolve_click_position(self, target: Any, selector: str, action: Dict[str, Any]) -> dict[str, float] | None:
        position = self._normalize_click_position(action)
        if not position:
            return None

        if {"ratio_x", "ratio_y"}.issubset(position):
            try:
                locator = target.locator(selector).first
                box = await locator.bounding_box(timeout=int(action.get("timeout", 5000)))
                if box and box.get("width") and box.get("height"):
                    return {
                        "x": max(0.0, min(float(box["width"]), float(box["width"]) * position["ratio_x"])),
                        "y": max(0.0, min(float(box["height"]), float(box["height"]) * position["ratio_y"])),
                    }
            except Exception:
                pass

        if {"x", "y"}.issubset(position):
            return {"x": position["x"], "y": position["y"]}
        return None

    def _resolve_action_target(self, page: Page, action: Dict[str, Any], credentials: Dict[str, Any]):
        frame_data = action.get("frame") if isinstance(action.get("frame"), dict) else {}
        frame_url = self._resolve_template(
            action.get("frame_url") or action.get("iframe_url") or frame_data.get("url"),
            credentials,
        )
        frame_name = self._resolve_template(
            action.get("frame_name") or action.get("iframe_name") or frame_data.get("name"),
            credentials,
        )
        frame_index = action.get("frame_index", frame_data.get("index"))

        has_frame_hint = any(value not in (None, "") for value in (frame_url, frame_name, frame_index))
        if not has_frame_hint:
            return page

        frames = list(getattr(page, "frames", []) or [])
        if frame_name:
            for frame in frames:
                name = getattr(frame, "name", "") or ""
                if callable(name):
                    try:
                        name = name()
                    except Exception:
                        name = ""
                if str(name) == str(frame_name):
                    return frame

        if frame_url:
            for frame in frames:
                if self._frame_url_matches(getattr(frame, "url", ""), frame_url):
                    return frame

        try:
            idx = int(frame_index)
            if 0 <= idx < len(frames):
                return frames[idx]
        except Exception:
            pass

        raise ValueError(f"无法找到拾取时所在 iframe/frame: url={frame_url or '-'}, name={frame_name or '-'}")

    async def generate_diagnosis_report_now(self, db) -> "DiagnosisReport":
        """在当前拾取会话的活 page 上按需采证并生成一份诊断报告（方案 §6 按钮触发）。

        与失败时静默触发的 _maybe_generate_diagnosis_report 不同：本方法供拾取 UI 的
        "生成诊断报告"按钮显式调用，成功返回落库报告、失败向上抛错（由端点转 4xx）。
        db 由调用端点提供并管理会话；采证/截图逻辑与自动触发保持一致。
        """
        if not self._pick_test_enabled:
            raise RuntimeError("当前没有正在进行的拾取会话")
        page = self._active_page
        if page is None:
            raise RuntimeError("当前拾取页面尚未就绪")

        from app.core.diagnosis_probe import collect_evidence
        from app.services.diagnosis_report_service import DiagnosisReportService

        try:
            site_id = int(self.context_vars.get("__site_id__") or 0) or None
        except Exception:
            site_id = None
        evidence = await collect_evidence(
            page,
            auth_state=_diagnosis_auth_state(site_id),
            console_errors=getattr(self, "_active_console_errors", None),
        )
        try:
            screenshot_bytes = await page.screenshot(full_page=True)
        except Exception:
            screenshot_bytes = None
        return DiagnosisReportService().build_report(
            db, evidence, site_id=site_id, screenshot_bytes=screenshot_bytes,
        )

    async def _maybe_generate_diagnosis_report(
        self, page, *, console_errors: List[str] | None = None
    ) -> None:
        """执行失败时采集证据包并落库（Phase 1 · §6 生成触发）。

        best-effort：任何环节失败只记 debug 日志，绝不影响原始失败流程。
        db 会话自建自闭；截图以字节交给 service 走表+artifact 混合存储。
        console_errors 为执行期滚动捕获的控制台错误缓冲（可空）；auth_state 由
        site_id 派生的脱敏登录态摘要——共同补全证据包（§6 皇冠资产）。
        """
        import logging as _logging

        _log = _logging.getLogger(__name__)
        try:
            from app.core.database import SessionLocal
            from app.core.diagnosis_probe import collect_evidence
            from app.services.diagnosis_report_service import DiagnosisReportService

            try:
                site_id = int(self.context_vars.get("__site_id__") or 0) or None
            except Exception:
                site_id = None

            evidence = await collect_evidence(
                page,
                auth_state=_diagnosis_auth_state(site_id),
                console_errors=console_errors,
            )
            try:
                screenshot_bytes = await page.screenshot(full_page=True)
            except Exception:
                screenshot_bytes = None

            db = SessionLocal()
            try:
                report = DiagnosisReportService().build_report(
                    db,
                    evidence,
                    site_id=site_id,
                    screenshot_bytes=screenshot_bytes,
                )
                _log.info(
                    "已生成诊断报告 #%s（archetype=%s）",
                    report.id,
                    report.archetype,
                )
            finally:
                db.close()
        except Exception:
            _log.debug("生成诊断报告失败（已忽略）", exc_info=True)

    async def execute_site(
        self,
        site_config: Dict[str, Any],
        headless: bool = True,
        callback=None,
        pick_callback=None,
        artifact_dir: str | None = None,
        trace_enabled: bool = False,
        execution_source: str = "saved_flow",
    ) -> Dict[str, Any]:
        """执行网站自动化任务

        Args:
            site_config: 网站配置
            headless: 是否无头模式（False=显示浏览器）
            callback: 日志回调函数
            artifact_dir: 调试产物输出目录（trace/截图等）
            trace_enabled: 是否开启 Playwright tracing（建议仅测试模式开启）
            execution_source: 执行来源（saved_flow=用户已保存流程，视为已批准；
                ai_candidate/dry_run=AI 候选或试跑，execute 档需批准）
        """
        # 避免同一个执行器复用时状态污染
        self.context_vars = {}
        self.cancelled = False
        self._active_page = None
        self._active_credentials = dict(site_config.get("credentials") or {})
        self._pick_test_enabled = False
        # 执行来源决定风险强制策略；allow_eval 全局开关控制 eval 动作
        source = str(execution_source or action_risk.SOURCE_SAVED_FLOW).strip()
        self._execution_source = source or action_risk.SOURCE_SAVED_FLOW
        self._eval_enabled = self._load_eval_enabled()
        self._browser_channel = self._load_browser_channel()
        if artifact_dir:
            self.context_vars["__artifact_dir__"] = artifact_dir
        try:
            site_id = int(site_config.get("site_id") or site_config.get("id") or 0)
        except Exception:
            site_id = 0
        self.context_vars["__site_id__"] = site_id
        storage_state_path = self._persistent_auth_state_path(site_config)
        session_storage_path = (
            persistent_auth_session_storage_path_for_site(site_id)
            if storage_state_path
            else None
        )
        auth_meta_path = (
            persistent_auth_meta_path_for_site(site_id)
            if storage_state_path
            else None
        )

        start_time = time.time()
        result = {
            "status": "success",
            "message": "",
            "duration": 0,
            "logs": []
        }

        def log(message: str):
            """记录日志"""
            result["logs"].append(message)
            if callback:
                callback(message)

        # 让子方法也能实时输出日志（例如 pick 动作）
        self._log = log
        self._pick_callback = pick_callback

        def loop_supports_asyncio_subprocess() -> bool:
            # Windows 下 SelectorEventLoop 不支持 asyncio subprocess，会导致 Playwright 启动失败。
            # 这里用“当前运行 loop 的类型”做近似判断；不做探测性 subprocess，避免副作用。
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return True

            if sys.platform.startswith("win"):
                return "proactor" in type(loop).__name__.lower()

            return True

        semaphore = _test_execution_semaphore if not headless else _execution_semaphore
        # 先输出排队日志，避免等待信号量期间“前端无任何反应”
        log(f"⏳ 排队等待执行资源 (headless={headless})")

        acquired = False
        wait_start = time.time()
        last_wait_log = 0.0
        try:
            # 可取消的等待：避免卡住时无法响应“停止”
            while True:
                if self.cancelled:
                    log("⛔ 执行已取消（等待资源阶段）")
                    result["status"] = "cancelled"
                    result["message"] = "用户取消执行"
                    result["duration"] = int(time.time() - start_time)
                    return result

                try:
                    await asyncio.wait_for(semaphore.acquire(), timeout=1)
                    acquired = True
                    break
                except asyncio.TimeoutError:
                    waited = time.time() - wait_start
                    # 每 5 秒提示一次，方便你判断是否“被并发限制挡住了”
                    if waited - last_wait_log >= 5:
                        last_wait_log = waited
                        log(f"⏳ 仍在等待执行资源… 已等待 {int(waited)} 秒")

            log("✅ 已获取执行资源，准备启动 Playwright")

            async def run_playwright_flow():
                p = None
                browser = None
                context = None
                page: Page | None = None
                diag_console_errors: List[str] | None = None
                tracing_started = False
                artifacts: Dict[str, str] = {}
                remote_browser = False

                if artifact_dir:
                    os.makedirs(artifact_dir, exist_ok=True)

                try:
                    # 用 start/stop 便于加超时与定位卡点
                    p = await asyncio.wait_for(async_playwright().start(), timeout=30)
                    log("🎭 Playwright 初始化完成")

                    browser_endpoint = str(site_config.get("browser_endpoint") or "").strip()
                    if browser_endpoint:
                        remote_browser = True
                        cdp_endpoint = await normalize_browser_endpoint(browser_endpoint)
                        parsed_endpoint = urlparse(cdp_endpoint)
                        log(f"🔌 连接客户端浏览器调试端点：{parsed_endpoint.hostname}:{parsed_endpoint.port or ''}")
                        browser = await asyncio.wait_for(
                            p.chromium.connect_over_cdp(cdp_endpoint),
                            timeout=60,
                        )
                        if browser.contexts:
                            context = browser.contexts[0]
                        else:
                            context = await asyncio.wait_for(browser.new_context(accept_downloads=True), timeout=30)
                        if storage_state_path:
                            log("🔐 保持登录：使用客户端浏览器会话")
                    else:
                        log(f"🚀 启动浏览器 (headless={headless})")
                        log("🖨️ 启用静默打印参数 --kiosk-printing")
                        launch_args = [
                            "--disable-blink-features=AutomationControlled",  # 隐藏自动化标记
                            "--kiosk-printing",
                        ]
                        if not headless:
                            launch_args.append("--start-maximized")
                        preferred_channel = (
                            site_config.get("browser_channel")
                            or getattr(self, "_browser_channel", None)
                            or getattr(settings, "BROWSER_CHANNEL", "auto")
                            or "auto"
                        )
                        browser_channels = resolve_browser_channels(preferred_channel)

                        last_launch_error: Exception | None = None
                        for browser_channel in browser_channels:
                            launch_options: Dict[str, Any] = {
                                "headless": headless,
                                "slow_mo": 500 if not headless else 0,  # 测试模式下放慢速度
                                "args": launch_args,
                            }
                            if browser_channel:
                                launch_options["channel"] = browser_channel

                            try:
                                channel_label = browser_channel or "bundled chromium"
                                log(f"🌐 尝试启动浏览器通道: {channel_label}")
                                browser = await asyncio.wait_for(
                                    p.chromium.launch(**launch_options),
                                    timeout=60,
                                )
                                if browser_channel:
                                    log(f"✅ 已使用本机浏览器通道: {browser_channel}")
                                else:
                                    log("✅ 已使用 Playwright bundled Chromium")
                                break
                            except Exception as launch_error:
                                last_launch_error = launch_error
                                if browser_channel:
                                    log(f"⚠️ 浏览器通道 {browser_channel} 启动失败，尝试下一个可用通道")

                        if browser is None:
                            if last_launch_error is not None:
                                raise last_launch_error
                            raise RuntimeError("无法启动浏览器")
                        context_options: Dict[str, Any] = {"accept_downloads": True}
                        if not headless:
                            context_options["viewport"] = None
                        if self._storage_state_exists(storage_state_path):
                            context_options["storage_state"] = storage_state_path
                            log("🔐 已加载本站点保持登录状态")
                        elif storage_state_path:
                            log("🔐 保持登录已启用：本次结束后将保存登录态")
                        context = await asyncio.wait_for(browser.new_context(**context_options), timeout=30)
                        if session_storage_path and os.path.exists(session_storage_path):
                            if await apply_session_storage_init_script(context, session_storage_path):
                                log("🔐 已加载本站点 Session Storage 保持登录状态")

                    # 反自动化检测：隐藏 navigator.webdriver 等标记（兼容阿里云/GeeTest等验证码）
                    await context.add_init_script("""
                        Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
                        // 隐藏 Playwright/Puppeteer 特有属性
                        delete window.__playwright;
                        delete window.__pw_manual;
                    """)

                    page = await asyncio.wait_for(context.new_page(), timeout=30)
                    self._active_page = page
                    # 执行期滚动捕获控制台错误，供失败时诊断报告证据包（§6 · console_errors）
                    diag_console_errors = _attach_console_capture(page)

                    # tracing（测试模式强烈推荐：能回放每一步，比纯日志更好定位）
                    if trace_enabled and artifact_dir:
                        await asyncio.wait_for(
                            context.tracing.start(screenshots=True, snapshots=True, sources=True),
                            timeout=10,
                        )
                        tracing_started = True
                        log("🧭 已开启 Trace（可回放调试）")

                    # 执行动作序列
                    actions = site_config.get("actions", []) or []
                    loop_count = site_config.get("loop_count", 1) or 1
                    action_interval_ms = site_config.get("action_interval_ms", 0) or 0
                    try:
                        action_interval_ms = int(action_interval_ms)
                    except Exception:
                        action_interval_ms = 0
                    if action_interval_ms < 0:
                        action_interval_ms = 0

                    # 兼容"自定义网站"常见配置：用户只填了 URL 但未添加 navigate 动作，导致测试/执行时页面停留在 about:blank。
                    # 拾取模式会自动 navigate，因此不会暴露这个问题；这里在执行链路中做兜底更符合直觉。
                    try:
                        has_navigate = any(isinstance(a, dict) and a.get("type") == "navigate" for a in actions)
                    except Exception:
                        has_navigate = False

                    if not has_navigate:
                        base_url = site_config.get("url")
                        if isinstance(base_url, str) and base_url.strip():
                            actions = [{"type": "navigate", "url": base_url.strip(), "timeout": 30000}] + list(actions)
                            log("🧭 未检测到 navigate 动作，已自动先打开目标网址（自定义网站兜底）")

                    total_actions = len(actions) * loop_count
                    if loop_count > 1:
                        log(f"📋 准备执行 {len(actions)} 个动作，循环 {loop_count} 次（共 {total_actions} 步）")
                    else:
                        log(f"📋 准备执行 {len(actions)} 个动作")

                    if action_interval_ms > 0:
                        log(f"⏱️ 执行间隔：每个动作之间等待 {action_interval_ms} ms")

                    for loop_idx in range(loop_count):
                        if self.cancelled:
                            break

                        if loop_count > 1:
                            log(f"🔄 开始第 {loop_idx + 1}/{loop_count} 轮循环")

                        self.context_vars["__loop_index__"] = loop_idx
                        page = await self._execute_actions(
                            page,
                            actions,
                            site_config.get("credentials", {}),
                            log=log,
                            action_interval_ms=action_interval_ms,
                        )
                        self._active_page = page

                    if self.cancelled:
                        log("⛔ 执行已取消")
                        result["status"] = "cancelled"
                        result["message"] = "用户取消执行"

                    if not self.cancelled:
                        if loop_count > 1:
                            log(f"🎉 所有动作执行完成（共循环 {loop_count} 次）")
                        else:
                            log("🎉 所有动作执行完成")
                        exec_results = None
                        try:
                            exec_results = self.context_vars.get("__execution_results__")
                        except Exception:
                            exec_results = None

                        loop_info = f"（循环 {loop_count} 次）" if loop_count > 1 else ""
                        if isinstance(exec_results, list) and len(exec_results) > 0:
                            result["execution_results"] = exec_results
                            last = exec_results[-1] if isinstance(exec_results[-1], dict) else None
                            if isinstance(last, dict) and last.get("value") is not None:
                                # 兼容：仍返回 execution_result（最后一条）
                                result["execution_result"] = last
                                label = last.get("label") or "执行结果"
                                value_text = str(last.get("value"))
                                ts = last.get("extracted_at") or ""
                                result["message"] = f"成功执行 {len(actions)} 个动作{loop_info}；{label}（{ts}）：{value_text}".strip()
                            else:
                                result["message"] = f"成功执行 {len(actions)} 个动作{loop_info}"
                        else:
                            result["message"] = f"成功执行 {len(actions)} 个动作{loop_info}"

                except asyncio.TimeoutError as e:
                    log("❌ 执行失败: Playwright/浏览器启动超时（常见原因：未安装浏览器或首次启动卡住）")
                    result["status"] = "error"
                    result["message"] = f"Playwright/浏览器启动超时: {format_exception(e)}"

                except Exception as e:
                    err = format_exception(e)
                    log(f"❌ 执行失败: {err}")
                    # 把堆栈（截断）写入日志，方便直接在前端定位
                    tb_lines = traceback.format_exc().splitlines()
                    for line in tb_lines[-20:]:
                        log(f"   {line}")
                    result["status"] = "error"
                    result["message"] = err

                    # 失败截图（能极大提升“可视化调试”效率）
                    if artifact_dir and page is not None:
                        try:
                            screenshot_path = os.path.join(artifact_dir, "screenshot.png")
                            await page.screenshot(path=screenshot_path, full_page=True)
                            artifacts["screenshot"] = screenshot_path
                            log("🖼️ 已保存失败截图")
                        except Exception:
                            pass

                    # 诊断报告：失败时采集证据包并落库（Phase 1 · §6，只读探针）
                    if page is not None:
                        await self._maybe_generate_diagnosis_report(page, console_errors=diag_console_errors)

                finally:
                    # 生成 trace（即使成功也保留，方便复盘）
                    if tracing_started and artifact_dir and context is not None:
                        try:
                            trace_path = os.path.join(artifact_dir, "trace.zip")
                            await context.tracing.stop(path=trace_path)
                            artifacts["trace"] = trace_path
                            log("🧾 已保存 Trace（trace.zip）")
                        except Exception:
                            pass

                    if storage_state_path and context is not None and result.get("status") in {"success", "cancelled"}:
                        try:
                            os.makedirs(os.path.dirname(storage_state_path), exist_ok=True)
                            if session_storage_path and page is not None:
                                session_payload = await persist_session_storage_for_page(
                                    page,
                                    session_storage_path,
                                )
                                session_count = sum(
                                    len(origin.get("sessionStorage") or [])
                                    for origin in session_payload.get("origins", [])
                                    if isinstance(origin, dict)
                                )
                                if session_count > 0:
                                    log(f"🔐 已保存 Session Storage 快照（items={session_count}）")
                            await context.storage_state(path=storage_state_path)
                            verification = await auth_reuse_verification_for_page(
                                page,
                                login_url=str(site_config.get("url") or ""),
                                success_selector=site_config.get("auth_success_selector"),
                                failure_selector=site_config.get("auth_failure_selector"),
                                soft_fail_login_form=True,
                            )
                            summary = _storage_state_summary_from_file(
                                storage_state_path,
                                expected_url=str(site_config.get("url") or ""),
                            )
                            if session_storage_path:
                                session_summary = _session_storage_summary_from_file(
                                    session_storage_path,
                                    expected_url=str(site_config.get("url") or ""),
                                )
                                for key in (
                                    "session_storage_origin_count",
                                    "session_storage_count",
                                    "auth_like_session_storage_count",
                                    "session_storage_origin_urls",
                                ):
                                    summary[key] = session_summary.get(
                                        key,
                                        [] if key.endswith("_urls") else 0,
                                    )
                                summary["has_auth_signal"] = bool(
                                    summary.get("has_auth_signal")
                                    or summary.get("auth_like_session_storage_count", 0) > 0
                                )
                            summary["profile"] = _auth_profile_from_summary(summary)
                            if auth_meta_path:
                                with open(auth_meta_path, "w", encoding="utf-8") as file:
                                    json.dump(
                                        auth_meta_payload_from_summary(summary, verification),
                                        file,
                                        ensure_ascii=False,
                                        indent=2,
                                    )
                            if summary.get("has_auth_signal"):
                                log(
                                    "🔐 已保存可复用登录态 "
                                    f"(cookies={summary.get('matching_cookie_count', 0)}, "
                                    f"authLocalStorage={summary.get('auth_like_local_storage_count', 0)}, "
                                    f"authSessionStorage={summary.get('auth_like_session_storage_count', 0)}, "
                                    f"verification={verification.get('status')})"
                                )
                            else:
                                log(
                                    "⚠️ 已保存 Storage State 文件，但未检测到可复用登录态 "
                                    f"(cookies={summary.get('matching_cookie_count', 0)}, "
                                    f"localStorage={summary.get('local_storage_count', 0)})"
                                )
                        except Exception as exc:
                            log(f"⚠️ 保存保持登录状态失败: {format_exception(exc)}")

                    elif storage_state_path and context is not None and result.get("status") == "error" and page is not None:
                        try:
                            verification = await auth_reuse_verification_for_page(
                                page,
                                login_url=str(site_config.get("url") or ""),
                                success_selector=site_config.get("auth_success_selector"),
                                failure_selector=site_config.get("auth_failure_selector"),
                                soft_fail_login_form=True,
                            )
                            if verification.get("status") == "failed":
                                write_persistent_auth_verification(
                                    site_id,
                                    str(site_config.get("url") or ""),
                                    verification,
                                )
                                log("🔐 已标记保持登录状态失效：执行失败时检测到登录页信号")
                        except Exception as exc:
                            log(f"⚠️ 更新保持登录验证状态失败: {format_exception(exc)}")

                    log("🔌 断开客户端浏览器连接" if remote_browser else "🔒 关闭浏览器")
                    try:
                        if context is not None and not remote_browser:
                            await context.close()
                    except Exception:
                        pass
                    try:
                        if browser is not None and not remote_browser:
                            await browser.close()
                    except Exception:
                        pass
                    try:
                        if p is not None:
                            await p.stop()
                    except Exception:
                        pass

                    result["duration"] = int(time.time() - start_time)
                    log(f"⏱️ 总耗时: {result['duration']} 秒")

                if artifacts:
                    result["artifacts"] = artifacts

            if not loop_supports_asyncio_subprocess():
                log("🧵 当前事件循环不支持 subprocess，已切换到线程执行（Proactor loop）")

                def thread_runner():
                    if sys.platform.startswith("win"):
                        try:
                            asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
                        except Exception:
                            pass
                    asyncio.run(run_playwright_flow())

                await asyncio.to_thread(thread_runner)
            else:
                await run_playwright_flow()

        finally:
            if acquired:
                try:
                    semaphore.release()
                except Exception:
                    pass

        return result

    async def _execute_actions(
        self,
        page: Page,
        actions: List[Dict[str, Any]],
        credentials: Dict[str, Any],
        log=None,
        action_interval_ms: int = 0,
        depth: int = 0,
    ) -> Page:
        """递归执行动作树，兼容旧的线性动作列表。"""
        if log is None:
            log = getattr(self, "_log", lambda message: None)
        if not isinstance(actions, list):
            raise ValueError("actions 必须是列表")

        total = len(actions)
        indent = "  " * max(0, depth)
        for index, action in enumerate(actions, 1):
            if self.cancelled:
                return page
            if not isinstance(action, dict):
                raise ValueError(f"Action {index} must be a dict")

            action_type = action.get("type", "unknown")
            self.context_vars["__last_action_type__"] = action_type
            display_name = action.get("action_name") or action_type
            log(f"{indent}▶️ [{index}/{total}] 执行动作: {display_name}")

            # 风险分档强制点：is_allowed 内建 saved_flow 全档放行（forbidden 除外）+
            # AI 候选/试跑的 execute 需批准。统一调用以守住"forbidden 任何来源均拒绝"不变量。
            tier = action_risk.resolve_risk_tier(action)
            approved = bool(action.get("approved", False))
            allowed, reason = action_risk.is_allowed(
                tier, self._execution_source, approved
            )
            if not allowed:
                log(f"{indent}⛔ [{index}/{total}] 拦截 {display_name}（{tier}）：{reason}")
                raise action_risk.ActionRiskBlockedError(reason, action_type, tier)

            try:
                if action_type == "group":
                    page = await self._execute_group(
                        page,
                        action,
                        credentials,
                        log=log,
                        action_interval_ms=action_interval_ms,
                        depth=depth + 1,
                    )
                elif self._is_custom_action(action):
                    page = await self._execute_custom_action(
                        page,
                        action,
                        credentials,
                        log=log,
                        action_interval_ms=action_interval_ms,
                        depth=depth + 1,
                    )
                elif action_type == "for_each":
                    page = await self._execute_for_each(
                        page,
                        action,
                        credentials,
                        log=log,
                        action_interval_ms=action_interval_ms,
                        depth=depth + 1,
                    )
                elif action_type == "if":
                    page = await self._execute_if(
                        page,
                        action,
                        credentials,
                        log=log,
                        action_interval_ms=action_interval_ms,
                        depth=depth + 1,
                    )
                elif action_type == "assert":
                    await self._execute_assert(page, action, credentials)
                elif action_type == "record_failure":
                    self._record_failure(action, credentials)
                elif action_type == "record_result":
                    self._record_result(action, credentials)
                else:
                    effective_action = self._sequence_effective_action(actions, index - 1, action, log, indent)
                    page = await self._execute_action(page, effective_action, credentials)
                if page is not None:
                    self._active_page = page
            except Exception as e:
                if bool(action.get("optional", False)):
                    log(f"{indent}⚠️ 动作失败（可选，已继续）: {display_name} - {format_exception(e)}")
                else:
                    if not hasattr(e, "step"):
                        try:
                            setattr(e, "step", action_type)
                        except Exception:
                            pass
                    raise e

            log(f"{indent}✅ [{index}/{total}] 完成: {display_name}")

            if action_interval_ms > 0 and not self.cancelled and index < total:
                await asyncio.sleep(action_interval_ms / 1000)

        return page

    def _sequence_effective_action(
        self,
        actions: List[Dict[str, Any]],
        index: int,
        action: Dict[str, Any],
        log,
        indent: str,
    ) -> Dict[str, Any]:
        if not self._should_defer_click_native_save_to_next_print(actions, index):
            return action

        stripped = dict(action)
        for key in (
            "native_print_save",
            "handle_native_print_save",
            "save_print_dialog",
            "native_print_filename",
            "native_print_filename_selector",
            "native_print_filename_context_key",
            "native_print_filename_selector_timeout",
            "native_print_timeout",
            "save_dialog_timeout",
            "native_print_window_title",
            "save_dialog_title",
            "capture_original_file",
            "capture_original_download",
            "prefer_original_file",
        ):
            stripped.pop(key, None)

        try:
            log(f"{indent}↪️ 检测到后续保存动作，当前点击仅执行点击，不处理系统保存窗口")
        except Exception:
            pass
        return stripped

    def _should_defer_click_native_save_to_next_print(
        self,
        actions: List[Dict[str, Any]],
        index: int,
    ) -> bool:
        if index < 0 or index + 1 >= len(actions):
            return False

        current = actions[index]
        next_action = actions[index + 1]
        if not isinstance(current, dict) or not isinstance(next_action, dict):
            return False
        if current.get("type") != "click" or next_action.get("type") != "print":
            return False
        return self._native_print_save_requested(current) and self._native_print_save_requested(next_action)

    async def _execute_group(
        self,
        page: Page,
        action: Dict[str, Any],
        credentials: Dict[str, Any],
        log,
        action_interval_ms: int,
        depth: int,
    ) -> Page:
        child_actions = action.get("actions") or []
        if not isinstance(child_actions, list):
            raise ValueError("group.actions 必须是列表")

        try:
            repeat_count = int(action.get("repeat_count") or 1)
        except (TypeError, ValueError):
            repeat_count = 1
        if repeat_count < 1:
            repeat_count = 1

        try:
            max_iterations = int(action.get("max_iterations") or 100)
        except (TypeError, ValueError):
            max_iterations = 100
        if max_iterations < 1:
            max_iterations = 1
        if repeat_count > max_iterations:
            raise ValueError(f"group.repeat_count 超过最大循环次数 {max_iterations}")

        on_error = str(action.get("on_error") or "stop").strip() or "stop"
        label = str(action.get("action_name") or "步骤循环").strip() or "步骤循环"
        indent = "  " * max(0, depth)

        loop_keys = ("__group_loop_index__", "__group_loop_number__")
        previous_values = {key: self.context_vars.get(key) for key in loop_keys}
        existed = {key for key in loop_keys if key in self.context_vars}

        try:
            for idx in range(repeat_count):
                if self.cancelled:
                    break

                self.context_vars["__group_loop_index__"] = idx
                self.context_vars["__group_loop_number__"] = idx + 1
                log(f"{indent}🔁 {label}: 第 {idx + 1}/{repeat_count} 轮")

                try:
                    page = await self._execute_actions(
                        page,
                        child_actions,
                        credentials,
                        log=log,
                        action_interval_ms=action_interval_ms,
                        depth=depth,
                    )
                except Exception as e:
                    log(f"{indent}❌ {label}: 第 {idx + 1}/{repeat_count} 轮失败 - {format_exception(e)}")
                    if on_error != "continue":
                        raise e
        finally:
            for key in loop_keys:
                if key in existed:
                    self.context_vars[key] = previous_values[key]
                else:
                    self.context_vars.pop(key, None)

        return page

    def _is_custom_action(self, action: Dict[str, Any]) -> bool:
        action_type = str(action.get("type") or "")
        return action_type == "custom_action" or action_type.startswith("custom:")

    async def _execute_custom_action(
        self,
        page: Page,
        action: Dict[str, Any],
        credentials: Dict[str, Any],
        log,
        action_interval_ms: int,
        depth: int,
    ) -> Page:
        child_actions = action.get("actions") or []
        if not isinstance(child_actions, list):
            raise ValueError("自定义动作 actions 必须是列表")

        raw_params = action.get("params") if isinstance(action.get("params"), dict) else {}
        params = self._resolve_obj(raw_params, credentials)
        previous_values = {key: self.context_vars.get(key) for key in params}
        existed = {key for key in params if key in self.context_vars}

        try:
            self.context_vars.update(params)
            label = action.get("action_name") or action.get("custom_type_label") or action.get("type")
            log(f"{'  ' * max(0, depth)}🧩 展开自定义动作: {label}")
            effective_child_actions = inherit_optional_for_child_actions(
                child_actions,
                bool(action.get("optional", False)),
            )
            return await self._execute_actions(
                page,
                effective_child_actions,
                credentials,
                log=log,
                action_interval_ms=action_interval_ms,
                depth=depth,
            )
        finally:
            for key in params:
                if key in existed:
                    self.context_vars[key] = previous_values[key]
                else:
                    self.context_vars.pop(key, None)

    async def _execute_for_each(
        self,
        page: Page,
        action: Dict[str, Any],
        credentials: Dict[str, Any],
        log,
        action_interval_ms: int,
        depth: int,
    ) -> Page:
        raw_items = action.get("items", [])
        if isinstance(raw_items, str):
            items = [line.strip() for line in raw_items.splitlines() if line.strip()]
        elif isinstance(raw_items, list):
            items = raw_items
        else:
            raise ValueError("for_each.items 必须是列表或多行文本")

        max_iterations = int(action.get("max_iterations") or 1000)
        if max_iterations < 1:
            max_iterations = 1
        if len(items) > max_iterations:
            raise ValueError(f"for_each.items 超过最大循环次数 {max_iterations}")

        item_var = (action.get("item_var") or "item").strip() or "item"
        index_var = (action.get("index_var") or "index").strip() or "index"
        child_actions = action.get("actions") or []
        on_error = (action.get("on_error") or "stop").strip()
        collect_failures = bool(action.get("collect_failures", False))

        previous_item = self.context_vars.get(item_var, None)
        previous_index = self.context_vars.get(index_var, None)
        previous_loop_item = self.context_vars.get("__loop_item__", None)
        previous_loop_index = self.context_vars.get("__loop_item_index__", None)
        had_item = item_var in self.context_vars
        had_index = index_var in self.context_vars
        had_loop_item = "__loop_item__" in self.context_vars
        had_loop_index = "__loop_item_index__" in self.context_vars

        failures = []
        success_count = 0
        label = (action.get("action_name") or "循环结果").strip() or "循环结果"
        indent = "  " * max(0, depth)

        try:
            for idx, item in enumerate(items):
                if self.cancelled:
                    break

                self.context_vars[item_var] = item
                self.context_vars[index_var] = idx
                self.context_vars["__loop_item__"] = item
                self.context_vars["__loop_item_index__"] = idx
                log(f"{indent}🔁 {label}: 第 {idx + 1}/{len(items)} 项 {item}")

                try:
                    page = await self._execute_actions(
                        page,
                        child_actions,
                        credentials,
                        log=log,
                        action_interval_ms=action_interval_ms,
                        depth=depth,
                    )
                    success_count += 1
                except Exception as e:
                    reason = format_exception(e)
                    step = getattr(e, "step", None) or self.context_vars.get("__last_action_type__") or "unknown"
                    failure = {
                        "item": item,
                        "index": idx,
                        "reason": reason,
                        "step": step,
                    }
                    failures.append(failure)
                    log(f"{indent}❌ {label}: 第 {idx + 1}/{len(items)} 项 {item} 失败 - {reason}")
                    if on_error != "continue":
                        raise e
        finally:
            if had_item:
                self.context_vars[item_var] = previous_item
            else:
                self.context_vars.pop(item_var, None)
            if had_index:
                self.context_vars[index_var] = previous_index
            else:
                self.context_vars.pop(index_var, None)
            if had_loop_item:
                self.context_vars["__loop_item__"] = previous_loop_item
            else:
                self.context_vars.pop("__loop_item__", None)
            if had_loop_index:
                self.context_vars["__loop_item_index__"] = previous_loop_index
            else:
                self.context_vars.pop("__loop_item_index__", None)

        if collect_failures or bool(action.get("as_result", False)):
            self._append_execution_result(
                {
                    "type": "loop_summary",
                    "label": label,
                    "total": len(items),
                    "success_count": success_count,
                    "failure_count": len(failures),
                    "failures": failures,
                    "extracted_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                }
            )

        return page

    async def _execute_if(
        self,
        page: Page,
        action: Dict[str, Any],
        credentials: Dict[str, Any],
        log,
        action_interval_ms: int,
        depth: int,
    ) -> Page:
        matched = await self._evaluate_condition(page, action.get("condition"), credentials, action)
        branch_key = "then" if matched else "else"
        branch_actions = action.get(branch_key) or []
        label = action.get("action_name") or "条件判断"
        log(f"{'  ' * max(0, depth)}🔀 {label}: 执行 {branch_key} 分支")
        return await self._execute_actions(
            page,
            branch_actions,
            credentials,
            log=log,
            action_interval_ms=action_interval_ms,
            depth=depth,
        )

    async def _execute_assert(self, page: Page, action: Dict[str, Any], credentials: Dict[str, Any]) -> None:
        matched = await self._evaluate_condition(page, action.get("condition"), credentials, action)
        if not matched:
            message = self._resolve_template(action.get("message") or "断言失败", credentials)
            raise ActionAssertionError(str(message), step="assert")

    async def _evaluate_condition(
        self,
        page: Page,
        condition: Any,
        credentials: Dict[str, Any],
        action: Dict[str, Any] | None = None,
    ) -> bool:
        if isinstance(condition, bool):
            return condition
        if isinstance(condition, str):
            resolved = self._resolve_template(condition, credentials)
            return bool(resolved) and str(resolved).lower() not in ("false", "0", "none", "null", "")
        if not isinstance(condition, dict):
            return False

        kind = (condition.get("kind") or condition.get("type") or "").strip()
        if kind in ("context_equals", "context_not_equals"):
            name = condition.get("name") or condition.get("key")
            actual = self._get_context_value(name)
            expected = self._resolve_obj(condition.get("value"), credentials)
            matched = actual == expected or str(actual) == str(expected)
            return matched if kind == "context_equals" else not matched

        if kind in ("template_equals", "template_not_equals"):
            left = self._resolve_template(condition.get("left"), credentials)
            right = self._resolve_template(condition.get("right"), credentials)
            matched = str(left) == str(right)
            return matched if kind == "template_equals" else not matched

        if kind in ("selector_exists", "selector_not_exists", "text_contains"):
            selector = self._resolve_template(condition.get("selector") or (action or {}).get("selector"), credentials)
            if not selector:
                return False

            target_action = {**(action or {}), **condition}
            target_action["selector"] = selector
            target = self._resolve_action_target(page, target_action, credentials)
            timeout = int(condition.get("timeout") or (action or {}).get("timeout") or 1000)

            try:
                if kind in ("selector_exists", "selector_not_exists"):
                    await target.wait_for_selector(selector, timeout=timeout)
                    exists = True
                    return exists if kind == "selector_exists" else not exists

                loc = target.locator(selector).first
                text = await loc.inner_text(timeout=timeout)
                expected_text = str(self._resolve_template(condition.get("text") or "", credentials))
                return expected_text in text
            except Exception:
                return kind == "selector_not_exists"

        return False

    def _get_context_value(self, name: Any) -> Any:
        if not isinstance(name, str) or not name:
            return None
        if name in self.context_vars:
            return self.context_vars.get(name)

        parts = [part for part in name.split(".") if part]
        if not parts:
            return None

        current: Any = self.context_vars.get(parts[0])
        for part in parts[1:]:
            if isinstance(current, dict):
                current = current.get(part)
            elif isinstance(current, list):
                try:
                    current = current[int(part)]
                except Exception:
                    return None
            else:
                return None
        return current

    def _append_execution_result(self, payload: Dict[str, Any]) -> None:
        results = self.context_vars.get("__execution_results__")
        if not isinstance(results, list):
            results = []
        results.append(payload)
        self.context_vars["__execution_results__"] = results
        self.context_vars["__execution_result__"] = payload

    def _expects_download(self, action: Dict[str, Any]) -> bool:
        return bool(
            action.get("expect_download")
            or action.get("expects_download")
            or action.get("wait_for_download")
        )

    def _is_print_like_click_action(self, action: Dict[str, Any]) -> bool:
        text = " ".join(
            str(action.get(key) or "")
            for key in ("action_name", "text", "label")
        ).lower()
        return "打印" in text or "print" in text

    def _coerce_print_like_expected_download_action(self, action: Dict[str, Any]) -> Dict[str, Any]:
        if action.get("type") != "click":
            return action
        if not self._expects_download(action) or self._native_print_save_requested(action):
            return action
        if not self._is_print_like_click_action(action):
            return action

        coerced = dict(action)
        coerced["native_print_save"] = True
        coerced.setdefault("native_print_filename", "${__query_key__}.pdf")
        coerced.setdefault("native_print_filename_selector", 'input[name="key"]')
        coerced.setdefault("capture_original_file", True)
        return coerced

    def _capture_original_file_requested(self, action: Dict[str, Any]) -> bool:
        return bool(
            action.get("capture_original_file")
            or action.get("capture_original_download")
            or action.get("prefer_original_file")
            or self._native_print_save_requested(action)
        )

    def _safe_download_filename(self, value: Any, fallback: str = "download") -> str:
        raw = str(value or "").strip() or fallback
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", raw).strip(" .")
        if not name:
            name = fallback
        return name[:160]

    def _native_print_loop_item_filename_text(self, action: Dict[str, Any]) -> str:
        if "__loop_item__" not in self.context_vars:
            return ""

        item = self.context_vars.get("__loop_item__")
        if item in (None, ""):
            return ""
        if isinstance(item, dict):
            preferred_key = action.get("native_print_loop_item_key") or action.get("loop_item_filename_key")
            candidate_keys = [preferred_key, "key", "value", "name", "id"]
            for key in candidate_keys:
                if not key:
                    continue
                value = item.get(key)
                if value not in (None, ""):
                    return str(value).strip()
            return ""
        return str(item).strip()

    async def _prepare_native_print_filename_context(
        self,
        page: Page,
        action: Dict[str, Any],
        credentials: Dict[str, Any],
    ) -> None:
        context_key = str(action.get("native_print_filename_context_key") or "__query_key__")
        loop_item_text = self._native_print_loop_item_filename_text(action)
        if loop_item_text:
            self.context_vars[context_key] = loop_item_text
            try:
                getattr(self, "_log")(f"🖨️ 打印文件名取自当前循环项: {loop_item_text}")
            except Exception:
                pass
            return

        selector = self._resolve_template(
            action.get("native_print_filename_selector")
            or action.get("save_dialog_filename_selector")
            or action.get("filename_selector")
            or 'input[name="key"]',
            credentials,
        )
        if not selector or not hasattr(page, "locator"):
            return

        try:
            timeout = int(action.get("native_print_filename_selector_timeout") or 1000)
        except Exception:
            timeout = 1000

        try:
            locator = page.locator(selector)
            first_locator = getattr(locator, "first", locator)
            if callable(first_locator) and not hasattr(first_locator, "input_value"):
                first_locator = first_locator()

            value = None
            if hasattr(first_locator, "input_value"):
                value = await first_locator.input_value(timeout=timeout)
            if (value is None or str(value).strip() == "") and hasattr(first_locator, "get_attribute"):
                value = await first_locator.get_attribute("value", timeout=timeout)
            if (value is None or str(value).strip() == "") and hasattr(first_locator, "evaluate"):
                value = await first_locator.evaluate(
                    "(el) => el && 'value' in el ? el.value : (el ? el.textContent : '')"
                )

            text = str(value or "").strip()
            if not text:
                return
            self.context_vars[context_key] = text
            try:
                getattr(self, "_log")(f"🖨️ 打印文件名取自 {selector}: {text}")
            except Exception:
                pass
        except Exception as exc:
            try:
                getattr(self, "_log")(f"⚠️ 读取打印文件名输入框失败，继续使用配置文件名: {format_exception(exc)}")
            except Exception:
                pass

    def _action_download_dir(
        self,
        action: Dict[str, Any] | None,
        credentials: Dict[str, Any] | None,
    ) -> str:
        if isinstance(action, dict):
            raw_dir = (
                action.get("download_dir")
                or action.get("download_directory")
                or action.get("custom_download_dir")
                or action.get("download_path")
            )
            resolved_dir = self._resolve_template(raw_dir, credentials or {})
            if isinstance(resolved_dir, str) and resolved_dir.strip():
                return os.path.abspath(os.path.expanduser(resolved_dir.strip()))
        return ""

    def _downloads_dir(
        self,
        action: Dict[str, Any] | None = None,
        credentials: Dict[str, Any] | None = None,
    ) -> str:
        action_dir = self._action_download_dir(action, credentials)
        if action_dir:
            return action_dir
        artifact_dir = self.context_vars.get("__artifact_dir__")
        if isinstance(artifact_dir, str) and artifact_dir.strip():
            return os.path.join(artifact_dir, "downloads")
        return os.path.join(settings.ARTIFACTS_DIR, "pick_downloads")

    def _unique_download_path(self, directory: str, filename: str) -> str:
        base, ext = os.path.splitext(filename)
        candidate = os.path.join(directory, filename)
        index = 2
        while os.path.exists(candidate):
            candidate = os.path.join(directory, f"{base}_{index}{ext}")
            index += 1
        return candidate

    def _filename_from_content_disposition(self, value: Any) -> str:
        text = str(value or "")
        if not text:
            return ""
        match = re.search(r"filename\*=UTF-8''([^;]+)", text, flags=re.IGNORECASE)
        if match:
            return unquote(match.group(1).strip().strip('"'))
        match = re.search(r'filename="?([^";]+)"?', text, flags=re.IGNORECASE)
        if match:
            return unquote(match.group(1).strip())
        return ""

    def _filename_from_response_url(self, url: Any) -> str:
        try:
            path = urlparse(str(url or "")).path
        except Exception:
            return ""
        name = unquote(os.path.basename(path))
        return name if "." in name else ""

    def _response_original_file_candidate(self, url: Any, headers: Dict[str, Any]) -> Dict[str, Any] | None:
        normalized_headers = {str(k).lower(): str(v or "") for k, v in (headers or {}).items()}
        content_type = normalized_headers.get("content-type", "").split(";", 1)[0].strip().lower()
        disposition = normalized_headers.get("content-disposition", "")
        url_text = str(url or "")
        url_path = urlparse(url_text).path.lower() if url_text else ""

        file_like_types = {
            "application/pdf": ".pdf",
            "application/octet-stream": "",
            "application/vnd.ms-excel": ".xls",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
            "application/msword": ".doc",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
            "image/png": ".png",
            "image/jpeg": ".jpg",
            "image/jpg": ".jpg",
        }
        file_like_extensions = (".pdf", ".xls", ".xlsx", ".doc", ".docx", ".zip", ".png", ".jpg", ".jpeg")

        extension = file_like_types.get(content_type)
        is_attachment = "attachment" in disposition.lower() or "filename" in disposition.lower()
        is_file_url = any(url_path.endswith(ext) for ext in file_like_extensions)
        if extension is None and not is_attachment and not is_file_url:
            return None

        filename = self._filename_from_content_disposition(disposition) or self._filename_from_response_url(url_text)
        return {
            "content_type": content_type,
            "content_disposition": disposition,
            "filename": filename,
            "extension": extension or os.path.splitext(filename)[1],
        }

    def _native_print_save_requested(self, action: Dict[str, Any]) -> bool:
        return bool(
            action.get("native_print_save")
            or action.get("handle_native_print_save")
            or action.get("save_print_dialog")
        )

    def _native_print_save_timeout_ms(self, action: Dict[str, Any]) -> int:
        timeout_ms = 15000
        for key in (
            "native_print_timeout",
            "save_dialog_timeout",
            "download_timeout",
            "timeout",
        ):
            value = action.get(key)
            if value in (None, ""):
                continue
            try:
                timeout_ms = int(value)
                break
            except Exception:
                continue

        try:
            test_timeout = int(action.get("test_timeout"))
            if test_timeout > 0:
                timeout_ms = min(timeout_ms, test_timeout)
        except Exception:
            pass

        return max(500, min(timeout_ms, 60000))

    def _native_print_save_filename(self, action: Dict[str, Any], credentials: Dict[str, Any]) -> str:
        raw_name = (
            action.get("native_print_filename")
            or action.get("save_dialog_filename")
            or action.get("download_save_as")
            or action.get("download_filename")
            or action.get("filename")
            or "打印输出.pdf"
        )
        resolved = self._resolve_template(raw_name, credentials)
        if isinstance(resolved, str) and re.search(r"\$\{[^}]+\}", resolved):
            query_key = self.context_vars.get("__query_key__") or credentials.get("__query_key__")
            label = query_key or action.get("action_name") or action.get("text") or "打印输出"
            base = str(self._resolve_template(label, credentials) or "打印输出").strip()
            if not base.lower().endswith(".pdf"):
                base = f"{base}.pdf"
            resolved = base
        return self._safe_download_filename(resolved, "打印输出.pdf")

    def _native_print_save_dialog_path(self, action: Dict[str, Any], credentials: Dict[str, Any]) -> str:
        filename = self._native_print_save_filename(action, credentials)
        directory = self._action_download_dir(action, credentials)
        if not directory:
            return filename
        os.makedirs(directory, exist_ok=True)
        return os.path.join(directory, filename)

    async def _save_native_print_dialog(
        self,
        action: Dict[str, Any],
        credentials: Dict[str, Any],
    ) -> Dict[str, Any]:
        filename = self._native_print_save_filename(action, credentials)
        save_path = self._native_print_save_dialog_path(action, credentials)
        timeout_ms = self._native_print_save_timeout_ms(action)
        title_includes = self._resolve_template(
            action.get("native_print_window_title")
            or action.get("save_dialog_title")
            or "将打印输出另存为",
            credentials,
        )

        try:
            getattr(self, "_log")(f"🖨️ 准备处理系统打印保存窗口: {save_path}")
        except Exception:
            pass

        handles = await asyncio.to_thread(
            self._wait_for_native_print_save_dialog,
            save_path,
            timeout_ms,
            str(title_includes or ""),
        )

        payload: Dict[str, Any] = {
            "type": "native_print_save",
            "label": self._resolve_template(
                action.get("result_label") or action.get("action_name") or "本地保存",
                credentials,
            ),
            "value": filename,
            "filename": filename,
            "path": save_path if os.path.isabs(save_path) else None,
            "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            **handles,
        }
        self.context_vars["__last_native_print_save__"] = payload
        self._append_execution_result(payload)

        try:
            getattr(self, "_log")(f"🖨️ 已处理系统打印保存窗口: {save_path}")
        except Exception:
            pass

        return payload

    def _action_points_to_print_frame(self, action: Dict[str, Any]) -> bool:
        frame_data = action.get("frame") if isinstance(action.get("frame"), dict) else {}
        frame_name = str(action.get("frame_name") or action.get("iframe_name") or frame_data.get("name") or "")
        frame_url = str(action.get("frame_url") or action.get("iframe_url") or frame_data.get("url") or "")
        return frame_name == "printJS" or frame_url.startswith("about:srcdoc")

    def _find_print_frame(self, page: Page):
        for frame in list(getattr(page, "frames", []) or []):
            frame_name = getattr(frame, "name", "") or ""
            if callable(frame_name):
                try:
                    frame_name = frame_name()
                except Exception:
                    frame_name = ""
            frame_url = str(getattr(frame, "url", "") or "")
            if str(frame_name) == "printJS" or frame_url.startswith("about:srcdoc"):
                return frame
        return None

    def _resolve_print_pdf_target(self, page: Page, action: Dict[str, Any], credentials: Dict[str, Any]):
        if self._action_points_to_print_frame(action):
            return self._resolve_action_target(page, action, credentials)
        return self._find_print_frame(page) or page

    async def _extract_print_html(self, page: Page, action: Dict[str, Any], credentials: Dict[str, Any]) -> str:
        target = self._resolve_print_pdf_target(page, action, credentials)
        html = await target.evaluate(
            """
            () => {
              const root = document.documentElement || document.body;
              return root ? root.outerHTML : "";
            }
            """
        )
        html = str(html or "").strip()
        if not html:
            raise RuntimeError("未能读取可打印页面内容，无法生成 PDF")
        return html

    async def _render_html_to_pdf(
        self,
        page: Page,
        html: str,
        path: str,
    ) -> None:
        context = getattr(page, "context", None)
        pdf_page = None
        if context is not None and hasattr(context, "new_page"):
            try:
                pdf_page = await context.new_page()
                await pdf_page.set_content(html, wait_until="networkidle")
                await pdf_page.pdf(
                    path=path,
                    format="A4",
                    print_background=True,
                    prefer_css_page_size=True,
                )
                return
            except Exception as current_pdf_error:
                try:
                    getattr(self, "_log")(f"⚠️ 当前浏览器上下文生成 PDF 失败，改用无头浏览器: {format_exception(current_pdf_error)}")
                except Exception:
                    pass
            finally:
                if pdf_page is not None:
                    try:
                        await pdf_page.close()
                    except Exception:
                        pass

        p = None
        browser = None
        browser_context = None
        try:
            p = await self._headless_playwright_factory().start()
            browser = await p.chromium.launch(headless=True)
            browser_context = await browser.new_context()
            pdf_page = await browser_context.new_page()
            await pdf_page.set_content(html, wait_until="networkidle")
            await pdf_page.pdf(
                path=path,
                format="A4",
                print_background=True,
                prefer_css_page_size=True,
            )
        finally:
            for closeable in (pdf_page, browser_context, browser):
                if closeable is None:
                    continue
                try:
                    await closeable.close()
                except Exception:
                    pass
            if p is not None:
                try:
                    await p.stop()
                except Exception:
                    pass

    def _headless_playwright_factory(self):
        return async_playwright()

    async def _save_browser_print_pdf(
        self,
        page: Page,
        action: Dict[str, Any],
        credentials: Dict[str, Any],
        reason: str | None = None,
    ) -> Dict[str, Any]:
        filename = self._native_print_save_filename(action, credentials)
        directory = self._downloads_dir(action, credentials)
        os.makedirs(directory, exist_ok=True)
        path = self._unique_download_path(directory, filename)
        html = await self._extract_print_html(page, action, credentials)
        await self._render_html_to_pdf(page, html, path)

        try:
            size = os.path.getsize(path)
        except Exception:
            size = None

        payload: Dict[str, Any] = {
            "type": "native_print_save",
            "method": "browser_pdf",
            "label": self._resolve_template(
                action.get("result_label") or action.get("action_name") or "本地保存",
                credentials,
            ),
            "value": os.path.basename(path),
            "filename": os.path.basename(path),
            "path": path,
            "size": size,
            "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        if reason:
            payload["fallback_reason"] = reason

        downloads = self.context_vars.get("__downloads__")
        if not isinstance(downloads, list):
            downloads = []
        downloads.append(payload)
        self.context_vars["__downloads__"] = downloads
        self.context_vars["__last_download__"] = payload
        self.context_vars["__last_native_print_save__"] = payload
        self._append_execution_result(payload)

        try:
            size_text = f"，{size} bytes" if size is not None else ""
            getattr(self, "_log")(f"🖨️ 已通过浏览器 PDF 兜底保存: {payload['filename']}{size_text}")
        except Exception:
            pass

        return payload

    def _native_print_save_button_was_triggered(self, error: BaseException) -> bool:
        detail = format_exception(error)
        return "保存按钮已触发" in detail

    def _record_native_print_assumed_saved(
        self,
        action: Dict[str, Any],
        credentials: Dict[str, Any],
        reason: str,
    ) -> Dict[str, Any]:
        filename = self._native_print_save_filename(action, credentials)
        save_path = self._native_print_save_dialog_path(action, credentials)
        payload: Dict[str, Any] = {
            "type": "native_print_save",
            "method": "native_dialog_assumed_saved",
            "label": self._resolve_template(
                action.get("result_label") or action.get("action_name") or "本地保存",
                credentials,
            ),
            "value": filename,
            "filename": filename,
            "path": save_path if os.path.isabs(save_path) else None,
            "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "native_dialog_reason": reason,
        }
        self.context_vars["__last_native_print_save__"] = payload
        self._append_execution_result(payload)

        try:
            getattr(self, "_log")(f"🖨️ 系统保存按钮已触发，停止浏览器 PDF 兜底: {filename}")
        except Exception:
            pass

        return payload

    async def _save_native_print_dialog_or_pdf(
        self,
        page: Page,
        action: Dict[str, Any],
        credentials: Dict[str, Any],
    ) -> Dict[str, Any]:
        try:
            return await self._save_native_print_dialog(action, credentials)
        except TimeoutError as exc:
            if self._native_print_save_button_was_triggered(exc):
                return self._record_native_print_assumed_saved(action, credentials, format_exception(exc))
            try:
                getattr(self, "_log")(f"⚠️ 原生打印保存失败，改用浏览器 PDF 兜底: {format_exception(exc)}")
            except Exception:
                pass
            return await self._save_browser_print_pdf(page, action, credentials, reason=format_exception(exc))

    def _wait_for_native_print_save_dialog(
        self,
        filename: str,
        timeout_ms: int,
        title_includes: str,
    ) -> Dict[str, Any]:
        if os.name != "nt":
            raise RuntimeError("系统打印保存窗口自动处理仅支持 Windows")

        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        EnumChildProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        WM_SETTEXT = 0x000C
        BM_CLICK = 0x00F5
        CF_UNICODETEXT = 13
        GMEM_MOVEABLE = 0x0002
        VK_CONTROL = 0x11
        VK_A = 0x41
        VK_V = 0x56
        KEYEVENTF_KEYUP = 0x0002
        save_titles = []
        if title_includes.strip():
            save_titles.append(title_includes.strip())
        for fallback_title in ("将打印输出另存为", "Save Print Output As"):
            if fallback_title not in save_titles:
                save_titles.append(fallback_title)
        print_titles = ["打印", "Print"]

        def window_text(hwnd: int) -> str:
            length = user32.GetWindowTextLengthW(hwnd)
            buffer = ctypes.create_unicode_buffer(length + 16)
            user32.GetWindowTextW(hwnd, buffer, len(buffer))
            return buffer.value

        def class_name(hwnd: int) -> str:
            buffer = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, buffer, len(buffer))
            return buffer.value

        def find_dialog(title_parts: list[str]) -> int | None:
            matches: list[int] = []

            def enum_window(hwnd, _lparam):
                if not user32.IsWindowVisible(hwnd):
                    return True
                title = window_text(hwnd)
                if any(part.lower() in title.lower() for part in title_parts if part):
                    matches.append(int(hwnd))
                    return False
                return True

            callback = EnumWindowsProc(enum_window)
            user32.EnumWindows(callback, 0)
            return matches[0] if matches else None

        def is_print_button(text: str) -> bool:
            normalized = (text or "").strip().replace("&", "").lower()
            return normalized.startswith("打印") or normalized.startswith("print")

        def is_save_button(text: str) -> bool:
            normalized = (text or "").strip().replace("&", "").lower()
            return normalized.startswith("保存") or normalized.startswith("save")

        def find_button(dialog_hwnd: int, predicate) -> int | None:
            button_handle: int | None = None

            def enum_child(hwnd, _lparam):
                nonlocal button_handle
                if class_name(hwnd) == "Button" and predicate(window_text(hwnd)):
                    button_handle = int(hwnd)
                    return False
                return True

            callback = EnumChildProc(enum_child)
            user32.EnumChildWindows(dialog_hwnd, callback, 0)
            return button_handle

        def find_controls(dialog_hwnd: int) -> tuple[int | None, int | None]:
            edit_handle: int | None = None
            save_handle: int | None = None

            def enum_child(hwnd, _lparam):
                nonlocal edit_handle, save_handle
                cls = class_name(hwnd)
                title = window_text(hwnd)
                if edit_handle is None and cls == "Edit":
                    edit_handle = int(hwnd)
                if save_handle is None and cls == "Button" and is_save_button(title):
                    save_handle = int(hwnd)
                return edit_handle is None or save_handle is None

            callback = EnumChildProc(enum_child)
            user32.EnumChildWindows(dialog_hwnd, callback, 0)

            if save_handle is None:
                fallback = user32.GetDlgItem(dialog_hwnd, 1)
                if fallback:
                    save_handle = int(fallback)

            return edit_handle, save_handle

        def normalized_filename_text(value: str) -> str:
            text = str(value or "").strip().strip('"')
            if not text:
                return ""
            try:
                return os.path.normcase(os.path.normpath(text))
            except Exception:
                return text

        def verify_edit_text(edit_handle: int, expected: str) -> bool:
            current = normalized_filename_text(window_text(edit_handle))
            target = normalized_filename_text(expected)
            return bool(current and target and current == target)

        def press_key(vk: int) -> None:
            user32.keybd_event(vk, 0, 0, 0)
            time.sleep(0.03)
            user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)

        def press_ctrl_combo(vk: int) -> None:
            user32.keybd_event(VK_CONTROL, 0, 0, 0)
            time.sleep(0.03)
            press_key(vk)
            time.sleep(0.03)
            user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)

        def set_clipboard_text(text: str) -> bool:
            kernel32 = ctypes.windll.kernel32
            kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
            kernel32.GlobalAlloc.restype = ctypes.c_void_p
            kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
            kernel32.GlobalLock.restype = ctypes.c_void_p
            kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
            user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
            user32.SetClipboardData.restype = ctypes.c_void_p
            data = (str(text) + "\0").encode("utf-16-le")
            handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
            if not handle:
                return False
            locked = kernel32.GlobalLock(handle)
            if not locked:
                return False
            ctypes.memmove(locked, data, len(data))
            kernel32.GlobalUnlock(handle)

            if not user32.OpenClipboard(0):
                return False
            try:
                user32.EmptyClipboard()
                return bool(user32.SetClipboardData(CF_UNICODETEXT, handle))
            finally:
                user32.CloseClipboard()

        def paste_filename_via_clipboard(dialog_handle: int, edit_handle: int, text: str) -> bool:
            if not set_clipboard_text(text):
                return False
            user32.SetForegroundWindow(dialog_handle)
            user32.SetFocus(edit_handle)
            time.sleep(0.1)
            press_ctrl_combo(VK_A)
            time.sleep(0.05)
            press_ctrl_combo(VK_V)
            time.sleep(0.2)
            return True

        def collect_window_diagnostics() -> str:
            rows: list[str] = []

            def enum_window(hwnd, _lparam):
                if len(rows) >= 12:
                    return False
                if not user32.IsWindowVisible(hwnd):
                    return True
                title = window_text(hwnd).strip()
                cls = class_name(hwnd).strip()
                if not title and cls not in {"#32770", "Chrome_WidgetWin_1"}:
                    return True
                children: list[str] = []

                def enum_child(hwnd_child, _child_lparam):
                    if len(children) >= 8:
                        return False
                    child_cls = class_name(hwnd_child).strip()
                    child_title = window_text(hwnd_child).strip()
                    if child_cls or child_title:
                        children.append(f"{child_cls}:{child_title}"[:120])
                    return True

                child_callback = EnumChildProc(enum_child)
                user32.EnumChildWindows(hwnd, child_callback, 0)
                child_text = "; ".join(children)
                rows.append(
                    f"hwnd={int(hwnd)} class={cls or '-'} title={title or '-'} children=[{child_text}]"
                )
                return True

            callback = EnumWindowsProc(enum_window)
            user32.EnumWindows(callback, 0)
            if not rows:
                return "可见窗口诊断: 未枚举到可见窗口"
            return "可见窗口诊断: " + " | ".join(rows)

        deadline = time.monotonic() + timeout_ms / 1000
        last_error = ""
        last_diagnostics = ""
        confirmed_print_dialogs: set[int] = set()
        while time.monotonic() < deadline:
            dialog_handle = find_dialog(save_titles)
            if not dialog_handle:
                last_diagnostics = collect_window_diagnostics()
                print_dialog_handle = find_dialog(print_titles)
                if print_dialog_handle and print_dialog_handle not in confirmed_print_dialogs:
                    print_button_handle = find_button(print_dialog_handle, is_print_button)
                    if not print_button_handle:
                        last_error = "已找到系统打印对话框，但未找到“打印”按钮"
                        time.sleep(0.2)
                        continue

                    user32.SetForegroundWindow(print_dialog_handle)
                    time.sleep(0.1)
                    user32.SendMessageW(print_button_handle, BM_CLICK, 0, 0)
                    confirmed_print_dialogs.add(print_dialog_handle)
                    last_error = "已点击系统打印对话框，正在等待保存窗口"
                    time.sleep(0.5)
                    continue

                time.sleep(0.2)
                continue

            edit_handle, save_handle = find_controls(dialog_handle)
            if not edit_handle or not save_handle:
                last_error = "未找到保存对话框中的文件名输入框或保存按钮"
                last_diagnostics = collect_window_diagnostics()
                time.sleep(0.2)
                continue

            user32.SetForegroundWindow(dialog_handle)
            user32.SetFocus(edit_handle)
            user32.SendMessageW(edit_handle, WM_SETTEXT, 0, filename)
            time.sleep(0.2)
            if not verify_edit_text(edit_handle, filename):
                if not paste_filename_via_clipboard(dialog_handle, edit_handle, filename):
                    last_error = "文件名输入框写入后校验失败"
                    last_diagnostics = collect_window_diagnostics()
                    time.sleep(0.2)
                    continue
                if not verify_edit_text(edit_handle, filename):
                    last_error = "文件名输入框读回校验失败，已执行剪贴板粘贴并继续保存"

            user32.SendMessageW(save_handle, BM_CLICK, 0, 0)

            close_deadline = time.monotonic() + 2
            while time.monotonic() < close_deadline:
                if not user32.IsWindow(dialog_handle) or not user32.IsWindowVisible(dialog_handle):
                    return {
                        "dialog_handle": dialog_handle,
                        "edit_handle": edit_handle,
                        "save_handle": save_handle,
                    }
                time.sleep(0.1)

            last_error = "保存按钮已触发，但保存对话框仍未关闭"
            last_diagnostics = collect_window_diagnostics()

        detail = last_error or "在超时时间内未找到可操作的系统打印保存窗口"
        if last_diagnostics:
            detail = f"{detail}；{last_diagnostics}"
        raise TimeoutError(detail)

    async def _trigger_browser_print(self, page: Page, action: Dict[str, Any], credentials: Dict[str, Any]) -> None:
        target = self._resolve_action_target(page, action, credentials)
        await target.evaluate(
            """
            () => {
              window.__autoLoginPrintRequested = {
                at: new Date().toISOString(),
                intercepted: false
              };
              window.print();
            }
            """
        )

    async def _save_download_result(
        self,
        download: Any,
        action: Dict[str, Any],
        credentials: Dict[str, Any],
    ) -> Dict[str, Any]:
        suggested = getattr(download, "suggested_filename", None)
        if callable(suggested):
            suggested = suggested()
        suggested_name = self._safe_download_filename(suggested, "download")
        requested_name = self._resolve_template(
            action.get("download_save_as") or action.get("download_filename") or suggested_name,
            credentials,
        )
        filename = self._safe_download_filename(requested_name, suggested_name)

        directory = self._downloads_dir(action, credentials)
        os.makedirs(directory, exist_ok=True)
        path = self._unique_download_path(directory, filename)
        await download.save_as(path)

        try:
            size = os.path.getsize(path)
        except Exception:
            size = None

        download_url = getattr(download, "url", None)
        payload: Dict[str, Any] = {
            "type": "download",
            "label": self._resolve_template(action.get("result_label") or action.get("action_name") or "下载文件", credentials),
            "value": os.path.basename(path),
            "filename": os.path.basename(path),
            "suggested_filename": suggested_name,
            "path": path,
            "size": size,
            "url": download_url,
            "downloaded_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

        downloads = self.context_vars.get("__downloads__")
        if not isinstance(downloads, list):
            downloads = []
        downloads.append(payload)
        self.context_vars["__downloads__"] = downloads
        self.context_vars["__last_download__"] = payload
        self._append_execution_result(payload)

        try:
            size_text = f"，{size} bytes" if size is not None else ""
            getattr(self, "_log")(f"📥 已捕获下载: {payload['filename']}{size_text}")
        except Exception:
            pass

        return payload

    async def _save_original_response_result(
        self,
        response: Any,
        headers: Dict[str, Any],
        candidate: Dict[str, Any],
        action: Dict[str, Any],
        credentials: Dict[str, Any],
    ) -> Dict[str, Any]:
        suggested_name = self._safe_download_filename(
            candidate.get("filename") or "original-download",
            "original-download",
        )
        requested_name = self._resolve_template(
            action.get("original_file_save_as")
            or action.get("download_save_as")
            or action.get("download_filename")
            or action.get("native_print_filename")
            or action.get("filename")
            or suggested_name,
            credentials,
        )
        filename = self._safe_download_filename(requested_name, suggested_name)
        if "." not in os.path.basename(filename):
            extension = str(candidate.get("extension") or "")
            if extension:
                filename = f"{filename}{extension}"

        directory = self._downloads_dir(action, credentials)
        os.makedirs(directory, exist_ok=True)
        path = self._unique_download_path(directory, filename)
        body = await response.body()
        with open(path, "wb") as f:
            f.write(body)

        try:
            size = os.path.getsize(path)
        except Exception:
            size = None

        payload: Dict[str, Any] = {
            "type": "download",
            "method": "original_response",
            "label": self._resolve_template(action.get("result_label") or action.get("action_name") or "原始文件", credentials),
            "value": os.path.basename(path),
            "filename": os.path.basename(path),
            "suggested_filename": suggested_name,
            "path": path,
            "size": size,
            "url": getattr(response, "url", None),
            "content_type": candidate.get("content_type") or "",
            "content_disposition": candidate.get("content_disposition") or "",
            "downloaded_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

        downloads = self.context_vars.get("__downloads__")
        if not isinstance(downloads, list):
            downloads = []
        downloads.append(payload)
        self.context_vars["__downloads__"] = downloads
        self.context_vars["__last_download__"] = payload
        self.context_vars["__last_original_file__"] = payload
        self._append_execution_result(payload)

        try:
            size_text = f"，{size} bytes" if size is not None else ""
            getattr(self, "_log")(f"📥 已捕获原始文件响应: {payload['filename']}{size_text}")
        except Exception:
            pass

        return payload

    async def _capture_response_as_original_file(
        self,
        response: Any,
        action: Dict[str, Any],
        credentials: Dict[str, Any],
    ) -> Dict[str, Any] | None:
        try:
            headers = await response.all_headers()
        except Exception:
            headers = {}
        candidate = self._response_original_file_candidate(getattr(response, "url", None), headers)
        if not candidate:
            return None
        return await self._save_original_response_result(response, headers, candidate, action, credentials)

    async def _capture_original_file_during(
        self,
        page: Page,
        action: Dict[str, Any],
        credentials: Dict[str, Any],
        trigger,
    ) -> tuple[Page, Dict[str, Any] | None]:
        if not self._capture_original_file_requested(action) or not hasattr(page, "on"):
            return await trigger(), None

        try:
            wait_ms = int(action.get("original_file_timeout") or action.get("download_timeout") or 3000)
        except Exception:
            wait_ms = 3000
        wait_seconds = max(0.1, min(wait_ms, 10000) / 1000)
        loop = asyncio.get_running_loop()
        candidate_task: asyncio.Task | None = None

        try:
            getattr(self, "_log")("📡 开始监听原始文件响应")
        except Exception:
            pass

        def handle_response(response: Any) -> None:
            nonlocal candidate_task
            if candidate_task is not None and not candidate_task.done():
                return
            candidate_task = loop.create_task(self._capture_response_as_original_file(response, action, credentials))

        page.on("response", handle_response)
        try:
            result_page = await trigger()
            if candidate_task is None:
                await asyncio.sleep(wait_seconds)
            if candidate_task is not None:
                try:
                    payload = await asyncio.wait_for(candidate_task, timeout=wait_seconds)
                except Exception as exc:
                    try:
                        getattr(self, "_log")(f"⚠️ 原始文件响应捕获失败，继续后续保存策略: {format_exception(exc)}")
                    except Exception:
                        pass
                    payload = None
                if payload:
                    return result_page or page, payload
            try:
                getattr(self, "_log")("📡 未捕获原始文件响应，继续下一层策略")
            except Exception:
                pass
            return result_page or page, None
        finally:
            try:
                if hasattr(page, "remove_listener"):
                    page.remove_listener("response", handle_response)
                elif hasattr(page, "off"):
                    page.off("response", handle_response)
            except Exception:
                pass

    async def _run_with_expected_download(
        self,
        page: Page,
        action: Dict[str, Any],
        credentials: Dict[str, Any],
        trigger,
    ) -> Page:
        try:
            timeout = int(action.get("download_timeout") or action.get("timeout") or 30000)
        except Exception:
            timeout = 30000

        if not hasattr(page, "expect_download"):
            raise RuntimeError("当前页面不支持下载捕获")

        original_task: asyncio.Task | None = None
        loop = asyncio.get_running_loop()

        def handle_response(response: Any) -> None:
            nonlocal original_task
            if not self._capture_original_file_requested(action):
                return
            if original_task is not None and not original_task.done():
                return
            original_task = loop.create_task(self._capture_response_as_original_file(response, action, credentials))

        if hasattr(page, "on"):
            try:
                page.on("response", handle_response)
            except Exception:
                pass

        try:
            async with page.expect_download(timeout=timeout) as download_info:
                next_page = await trigger()
            download = await download_info.value
        except Exception as e:
            if original_task is not None:
                try:
                    payload = await asyncio.wait_for(original_task, timeout=max(0.1, min(timeout, 10000) / 1000))
                except Exception:
                    payload = None
                if payload:
                    return page
            if isinstance(e, asyncio.TimeoutError) or "Timeout" in format_exception(e):
                raise RuntimeError(f"未捕获到下载（等待 {timeout}ms）。如果这是系统打印另存为 PDF，请改用网页提供的导出/PDF 下载按钮，系统打印对话框无法稳定捕获。") from e
            raise e
        finally:
            try:
                if hasattr(page, "remove_listener"):
                    page.remove_listener("response", handle_response)
                elif hasattr(page, "off"):
                    page.off("response", handle_response)
            except Exception:
                pass

        await self._save_download_result(download, action, credentials)
        return next_page or page

    def _record_failure(self, action: Dict[str, Any], credentials: Dict[str, Any]) -> None:
        payload = {
            "type": "failure",
            "label": self._resolve_template(action.get("label") or "失败项", credentials),
            "item": self._resolve_template(action.get("item") or "${__loop_item__}", credentials),
            "reason": self._resolve_template(action.get("reason") or action.get("message") or "执行失败", credentials),
            "step": self._resolve_template(action.get("step") or self.context_vars.get("__last_action_type__") or "record_failure", credentials),
            "extracted_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        self._append_execution_result(payload)

    def _record_result(self, action: Dict[str, Any], credentials: Dict[str, Any]) -> None:
        payload = {
            "type": "result",
            "label": self._resolve_template(action.get("label") or action.get("result_label") or "执行结果", credentials),
            "value": self._resolve_template(action.get("value") or "", credentials),
            "extracted_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        extra = action.get("payload")
        if isinstance(extra, dict):
            payload.update(self._resolve_obj(extra, credentials))
        self._append_execution_result(payload)

    async def _execute_ai_interaction(self, action: Dict[str, Any], credentials: Dict[str, Any]) -> None:
        profile_id = str(action.get("ai_profile") or action.get("profile") or "online_light")
        prompt = self._resolve_template(action.get("prompt") or "", credentials)
        system_prompt = self._resolve_template(action.get("system_prompt") or "", credentials)
        save_as = str(action.get("save_as") or "ai_response").strip() or "ai_response"
        timeout_ms = int(action.get("timeout") or action.get("timeout_ms") or 30000)
        action_token_limit = int(action.get("token_limit") or action.get("max_tokens") or 0)
        temperature = action.get("temperature")
        if temperature in ("", None):
            temperature = None

        db = SessionLocal()
        try:
            profile = get_ai_profile_for_execution(db, profile_id)
            if not profile.get("enabled"):
                raise ValueError(f"AI 模型配置未启用: {profile_id}")

            token_limit_total = profile.get("token_limit_total")
            token_used_total = int(profile.get("token_used_total") or 0)
            remaining_tokens = None
            if token_limit_total:
                remaining_tokens = int(token_limit_total) - token_used_total
                if remaining_tokens <= 0:
                    raise ValueError(f"AI 模型配置 {profile.get('label') or profile_id} 已达到 token 总上限")

            max_tokens = action_token_limit if action_token_limit > 0 else None
            if remaining_tokens is not None:
                max_tokens = min(max_tokens or remaining_tokens, remaining_tokens)

            log = getattr(self, "_log", lambda message: None)
            log(f"🤖 AI 模型: {profile.get('label') or profile_id} / {profile.get('model_name') or '未命名模型'}")
            if system_prompt.strip():
                log(f"🧭 AI 系统提示词:\n{system_prompt}")
            log(f"📝 AI 提交提示词:\n{prompt}")

            result = await call_openai_compatible_chat(
                api_base_url=str(profile.get("api_base_url") or ""),
                api_key=str(profile.get("api_key") or ""),
                model_name=str(profile.get("model_name") or ""),
                prompt=prompt,
                system_prompt=system_prompt,
                timeout_ms=timeout_ms,
                max_tokens=max_tokens,
                temperature=temperature,
            )
            text = str(result.get("text") or "")
            if bool(action.get("fail_on_empty", True)) and not text.strip():
                raise ValueError("AI 返回内容为空")

            self.context_vars[save_as] = text
            self.context_vars[f"{save_as}_usage"] = result.get("usage") or {}
            self.context_vars["__last_ai_response__"] = text
            log(f"💬 AI 返回结果:\n{text}")

            used_tokens = int(result.get("total_tokens") or 0)
            token_used_total = 0
            if used_tokens > 0:
                token_used_total = add_ai_usage(db, profile_id, used_tokens)
                log(f"🔢 AI Token 用量: 本次 {used_tokens}，累计 {token_used_total}")

            if bool(action.get("as_result", True)):
                self._append_execution_result(
                    {
                        "type": "ai_interaction",
                        "label": self._resolve_template(
                            action.get("result_label") or action.get("action_name") or "AI 交互",
                            credentials,
                        ),
                        "value": text,
                        "profile_id": profile_id,
                        "model_name": profile.get("model_name") or "",
                        "used_tokens": used_tokens,
                        "extracted_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    }
                )
        finally:
            db.close()

    def _parse_hex_color(self, value: Any) -> tuple[int, int, int]:
        text = str(value or "").strip()
        if text.startswith("#"):
            text = text[1:]
        if len(text) == 3:
            text = "".join(ch * 2 for ch in text)
        if len(text) != 6:
            raise ValueError(f"颜色必须是 #rrggbb 格式: {value}")
        try:
            return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
        except ValueError as exc:
            raise ValueError(f"颜色必须是 #rrggbb 格式: {value}") from exc

    def _rgb_to_hex(self, rgb: tuple[int, int, int]) -> str:
        return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"

    def _decode_png_rgb(self, data: bytes):
        if not isinstance(data, (bytes, bytearray)) or not bytes(data).startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("find_colors 只支持 PNG 截图")

        pos = 8
        width = height = bit_depth = color_type = interlace = None
        idat_parts: list[bytes] = []
        payload = bytes(data)
        while pos + 8 <= len(payload):
            length = struct.unpack(">I", payload[pos:pos + 4])[0]
            chunk_type = payload[pos + 4:pos + 8]
            chunk_data = payload[pos + 8:pos + 8 + length]
            pos += 12 + length

            if chunk_type == b"IHDR":
                width, height, bit_depth, color_type, _compression, _filter, interlace = struct.unpack(
                    ">IIBBBBB",
                    chunk_data[:13],
                )
            elif chunk_type == b"IDAT":
                idat_parts.append(chunk_data)
            elif chunk_type == b"IEND":
                break

        if not width or not height or bit_depth != 8 or interlace:
            raise ValueError("find_colors 仅支持 8-bit 非隔行 PNG 截图")

        channels_by_type = {0: 1, 2: 3, 6: 4}
        channels = channels_by_type.get(color_type)
        if not channels:
            raise ValueError(f"find_colors 不支持 PNG color type: {color_type}")

        raw = zlib.decompress(b"".join(idat_parts))
        stride = width * channels
        rows: list[bytearray] = []
        previous = bytearray(stride)
        offset = 0

        def paeth(a: int, b: int, c: int) -> int:
            p = a + b - c
            pa = abs(p - a)
            pb = abs(p - b)
            pc = abs(p - c)
            if pa <= pb and pa <= pc:
                return a
            if pb <= pc:
                return b
            return c

        for _row in range(height):
            filter_type = raw[offset]
            offset += 1
            scanline = bytearray(raw[offset:offset + stride])
            offset += stride
            for i in range(stride):
                left = scanline[i - channels] if i >= channels else 0
                up = previous[i]
                up_left = previous[i - channels] if i >= channels else 0
                if filter_type == 1:
                    scanline[i] = (scanline[i] + left) & 0xFF
                elif filter_type == 2:
                    scanline[i] = (scanline[i] + up) & 0xFF
                elif filter_type == 3:
                    scanline[i] = (scanline[i] + ((left + up) // 2)) & 0xFF
                elif filter_type == 4:
                    scanline[i] = (scanline[i] + paeth(left, up, up_left)) & 0xFF
                elif filter_type != 0:
                    raise ValueError(f"find_colors 不支持 PNG filter: {filter_type}")
            rows.append(scanline)
            previous = scanline

        def pixel_at(x: int, y: int) -> tuple[int, int, int]:
            row = rows[y]
            idx = x * channels
            if color_type == 0:
                gray = row[idx]
                return gray, gray, gray
            return row[idx], row[idx + 1], row[idx + 2]

        return width, height, pixel_at

    async def _execute_find_colors(self, page: Page, action: Dict[str, Any], credentials: Dict[str, Any]) -> None:
        points = action.get("points")
        if not isinstance(points, list) or len(points) == 0:
            raise ValueError("find_colors.points 必须至少包含一个颜色点")

        screenshot_mode = str(action.get("screenshot") or action.get("screenshot_mode") or "viewport")
        full_page = screenshot_mode == "full_page" or bool(action.get("full_page", False))
        try:
            screenshot = await page.screenshot(full_page=full_page, scale="css")
        except TypeError:
            screenshot = await page.screenshot(full_page=full_page)

        width, height, pixel_at = self._decode_png_rgb(screenshot)
        point_results = []
        for idx, raw_point in enumerate(points):
            if not isinstance(raw_point, dict):
                raise ValueError(f"find_colors.points[{idx}] 必须是对象")

            x = int(self._resolve_template(raw_point.get("x"), credentials) or 0)
            y = int(self._resolve_template(raw_point.get("y"), credentials) or 0)
            expected = self._parse_hex_color(self._resolve_template(raw_point.get("color"), credentials))
            tolerance = int(self._resolve_template(raw_point.get("tolerance", action.get("tolerance", 0)), credentials) or 0)
            tolerance = max(0, min(255, tolerance))

            if x < 0 or y < 0 or x >= width or y >= height:
                actual = None
                distance = None
                matched = False
            else:
                actual_rgb = pixel_at(x, y)
                actual = self._rgb_to_hex(actual_rgb)
                distance = max(abs(actual_rgb[channel] - expected[channel]) for channel in range(3))
                matched = distance <= tolerance

            point_results.append(
                {
                    "index": idx,
                    "label": self._resolve_template(raw_point.get("label") or f"point_{idx + 1}", credentials),
                    "x": x,
                    "y": y,
                    "expected": self._rgb_to_hex(expected),
                    "actual": actual,
                    "tolerance": tolerance,
                    "distance": distance,
                    "matched": matched,
                }
            )

        mode = str(action.get("match_mode") or "all").lower()
        matched_count = sum(1 for item in point_results if item["matched"])
        matched = matched_count > 0 if mode == "any" else matched_count == len(point_results)
        result = {
            "matched": matched,
            "match_mode": "any" if mode == "any" else "all",
            "total": len(point_results),
            "matched_count": matched_count,
            "points": point_results,
            "screenshot": "full_page" if full_page else "viewport",
            "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

        save_as = (action.get("save_as") or "color_match").strip() or "color_match"
        self.context_vars[save_as] = result
        self.context_vars["__last_find_colors__"] = result

        if bool(action.get("as_result", False)):
            label = action.get("result_label") or action.get("action_name") or "多点找色"
            self._append_execution_result(
                {
                    "type": "find_colors",
                    "label": self._resolve_template(label, credentials),
                    "value": f"{matched_count}/{len(point_results)} 匹配",
                    **result,
                }
            )

        try:
            getattr(self, "_log")(f"🎨 多点找色: {matched_count}/{len(point_results)} 匹配")
        except Exception:
            pass

    async def _execute_action(self, page: Page, action: Dict[str, Any], credentials: Dict[str, Any]) -> Page:
        """执行单个动作"""
        action_type = action.get("type")

        if action_type == "navigate":
            url = self._resolve_template(action["url"], credentials)
            self._assert_navigate_url_allowed(url)
            try:
                await page.goto(
                    url,
                    wait_until=action.get("wait_until", "networkidle"),
                    timeout=action.get("timeout", 30000),
                )
            except Exception as exc:
                raise RuntimeError(describe_navigate_error(url, exc)) from exc
            return page

        elif action_type == "click":
            coerced_action = self._coerce_print_like_expected_download_action(action)
            if coerced_action is not action:
                action = coerced_action
                try:
                    getattr(self, "_log")("🖨️ 检测到打印类下载动作，已改用系统打印保存流程")
                except Exception:
                    pass
            selector = self._resolve_template(action["selector"], credentials)
            click_timeout = action.get("timeout", 5000)
            optional = action.get("optional", False)
            switch_to_popup = bool(action.get("switch_to_popup", False))

            async def perform_click() -> Page:
                target = self._resolve_action_target(page, action, credentials)

                async def click_target(candidate: str) -> None:
                    scoped = self._shadow_scoped_locator(target, candidate, action)
                    if scoped is not None:
                        await scoped.click(timeout=click_timeout)
                        return
                    position = await self._resolve_click_position(target, candidate, action)
                    if position:
                        await target.click(candidate, timeout=click_timeout, position=position)
                        return
                    await target.click(candidate, timeout=click_timeout)

                if switch_to_popup:
                    popup_timeout = int(action.get("popup_timeout", 15000))
                    popup_wait_until = action.get("popup_wait_until", "domcontentloaded")
                    popup_load_timeout = int(action.get("popup_load_timeout", 30000))

                    try:
                        async with page.expect_popup(timeout=popup_timeout) as popup_info:
                            await click_target(selector)
                        new_page = await popup_info.value

                        try:
                            await new_page.bring_to_front()
                        except Exception:
                            pass

                        try:
                            await new_page.wait_for_load_state(popup_wait_until, timeout=popup_load_timeout)
                        except Exception:
                            pass

                        try:
                            title = await new_page.title()
                        except Exception:
                            title = ""

                        try:
                            getattr(self, "_log")(f"🪟 已切换到新窗口：{title} {new_page.url}".strip())
                        except Exception:
                            pass

                        return new_page
                    except Exception as e:
                        # 如果用户标记为 optional，则不强制要求一定出现新窗口
                        if optional:
                            try:
                                await click_target(selector)
                            except Exception:
                                pass
                            return page
                        raise e

                last_error = None
                for candidate in self._click_selector_candidates(selector, action):
                    try:
                        await click_target(candidate)
                        if candidate != selector:
                            try:
                                getattr(self, "_log")(f"🧩 点击选择器回退成功: {candidate}")
                            except Exception:
                                pass
                        return page
                    except Exception as candidate_error:
                        last_error = candidate_error
                if last_error is not None:
                    raise last_error
                return page

            try:
                if self._native_print_save_requested(action):
                    await self._prepare_native_print_filename_context(page, action, credentials)
                if self._expects_download(action) and not self._native_print_save_requested(action):
                    return await self._run_with_expected_download(page, action, credentials, perform_click)
                result_page, original_file = await self._capture_original_file_during(
                    page,
                    action,
                    credentials,
                    perform_click,
                )
                if original_file:
                    return result_page or page
                if self._native_print_save_requested(action):
                    await self._save_native_print_dialog_or_pdf(result_page or page, action, credentials)
                return result_page
            except Exception as e:
                if not optional:
                    raise e
            return page

        elif action_type == "fill":
            value = self._resolve_value(action["value"], credentials)
            target = self._resolve_action_target(page, action, credentials)
            selector = self._resolve_template(action["selector"], credentials)
            fill_timeout = action.get("timeout", 5000)
            last_error = None
            for candidate in self._fill_selector_candidates(selector, action):
                try:
                    scoped = self._shadow_scoped_locator(target, candidate, action)
                    if scoped is not None:
                        await scoped.fill(str(value), timeout=fill_timeout)
                    else:
                        await target.fill(candidate, str(value), timeout=fill_timeout)
                    if candidate != selector:
                        try:
                            getattr(self, "_log")(f"🧩 填充选择器回退成功: {candidate}")
                        except Exception:
                            pass
                    return page
                except Exception as e:
                    last_error = e
            if last_error:
                raise last_error
            return page

        elif action_type == "wait":
            condition = action.get("condition", "timeout")
            if condition == "networkidle":
                await page.wait_for_load_state("networkidle")
            elif condition == "selector":
                target = self._resolve_action_target(page, action, credentials)
                selector = self._resolve_template(action["selector"], credentials)
                wait_timeout = action.get("timeout", 5000)
                last_error = None
                for candidate in self._merge_selector_candidates(selector, self._saved_selector_candidates(action)):
                    try:
                        scoped = self._shadow_scoped_locator(target, candidate, action)
                        if scoped is not None:
                            await scoped.wait_for(timeout=wait_timeout)
                        else:
                            await target.wait_for_selector(candidate, timeout=wait_timeout)
                        if candidate != selector:
                            try:
                                getattr(self, "_log")(f"🧩 等待选择器回退成功: {candidate}")
                            except Exception:
                                pass
                        return page
                    except Exception as candidate_error:
                        last_error = candidate_error
                if last_error is not None:
                    raise last_error
            else:
                await page.wait_for_timeout(action.get("duration", 1000))
            return page

        elif action_type == "delay":
            await page.wait_for_timeout(action.get("duration", 1000))
            return page

        elif action_type == "print":
            async def perform_print() -> Page:
                if self._native_print_save_requested(action):
                    await self._prepare_native_print_filename_context(page, action, credentials)
                    if self._action_points_to_print_frame(action):
                        async def trigger_print_frame() -> Page:
                            await self._trigger_browser_print(page, action, credentials)
                            return page

                        _result_page, original_file = await self._capture_original_file_during(
                            page,
                            action,
                            credentials,
                            trigger_print_frame,
                        )
                        if original_file:
                            return page
                        await self._save_native_print_dialog_or_pdf(page, action, credentials)
                        return page

                    async def trigger_native_print() -> Page:
                        await self._trigger_browser_print(page, action, credentials)
                        return page

                    _result_page, original_file = await self._capture_original_file_during(
                        page,
                        action,
                        credentials,
                        trigger_native_print,
                    )
                    if original_file:
                        return page
                    await self._save_native_print_dialog_or_pdf(page, action, credentials)
                    return page

                await page.evaluate(
                    """
                    () => {
                      window.__autoLoginPrintRequested = {
                        at: new Date().toISOString(),
                        intercepted: true
                      };
                    }
                    """
                )
                try:
                    getattr(self, "_log")("🖨️ 已记录打印动作（未打开系统打印对话框）")
                except Exception:
                    pass
                return page

            if self._expects_download(action):
                return await self._run_with_expected_download(page, action, credentials, perform_print)
            return await perform_print()

        elif action_type == "drag":
            # 拖动动作：支持滑块验证码等需要拖拽的场景
            selector = self._resolve_template(action["selector"], credentials)
            drag_timeout = action.get("timeout", 5000)
            
            # 获取拖动参数
            offset_x = action.get("offset_x", 0)  # 水平偏移量
            offset_y = action.get("offset_y", 0)  # 垂直偏移量
            steps = action.get("steps", 10)  # 拖动步数，步数越多越平滑
            
            # 如果有 target_selector，则拖动到目标元素
            target_selector = action.get("target_selector")
            
            try:
                target = self._resolve_action_target(page, action, credentials)
                element = await target.wait_for_selector(selector, timeout=drag_timeout)
                if not element:
                    raise Exception(f"无法找到拖动源元素: {selector}")
                
                # 获取源元素的边界框
                source_box = await element.bounding_box()
                if not source_box:
                    raise Exception(f"无法获取元素边界框: {selector}")
                
                # 计算源元素中心点
                source_x = source_box["x"] + source_box["width"] / 2
                source_y = source_box["y"] + source_box["height"] / 2
                
                if target_selector:
                    # 拖动到目标元素
                    target_selector = self._resolve_template(target_selector, credentials)
                    target_element = await target.wait_for_selector(target_selector, timeout=drag_timeout)
                    if not target_element:
                        raise Exception(f"无法找到拖动目标元素: {target_selector}")
                    
                    target_box = await target_element.bounding_box()
                    if not target_box:
                        raise Exception(f"无法获取目标元素边界框: {target_selector}")
                    
                    # 计算目标元素中心点
                    target_x = target_box["x"] + target_box["width"] / 2
                    target_y = target_box["y"] + target_box["height"] / 2
                else:
                    # 使用偏移量
                    target_x = source_x + offset_x
                    target_y = source_y + offset_y
                
                # 执行拖动操作
                await page.mouse.move(source_x, source_y)
                await page.mouse.down()
                
                # 分步移动，模拟真实拖动
                for i in range(1, steps + 1):
                    intermediate_x = source_x + (target_x - source_x) * i / steps
                    intermediate_y = source_y + (target_y - source_y) * i / steps
                    await page.mouse.move(intermediate_x, intermediate_y)
                    await page.wait_for_timeout(10)  # 每步间隔10ms
                
                await page.mouse.up()
                
                self._log(f"🎯 拖动完成: {selector} -> ({target_x:.0f}, {target_y:.0f})")
            except Exception as e:
                optional = action.get("optional", False)
                if not optional:
                    raise e
                self._log(f"⚠️ 拖动失败（可选）: {str(e)}")
            return page

        elif action_type == "pick":
            # 元素拾取模式：按住 Alt 单击页面元素，回传 selector 并给出可执行动作建议
            max_picks = int(action.get("max_picks", 50))
            duration_ms = int(action.get("duration", 10 * 60 * 1000))  # 默认 10 分钟

            picks: list[dict] = []
            done_event = asyncio.Event()
            context = page.context
            self._active_page = page
            self._active_console_errors = _attach_console_capture(page)
            self._pick_test_enabled = True

            # 多窗口：给每个 Page 一个稳定编号，方便提示“当前拾取来自哪个窗口”
            if not hasattr(self, "_pick_page_ids"):
                self._pick_page_ids: dict[int, int] = {}

            def page_number(p: Page | None) -> int | None:
                if p is None:
                    return None
                key = id(p)
                if key not in self._pick_page_ids:
                    self._pick_page_ids[key] = len(self._pick_page_ids) + 1
                return self._pick_page_ids[key]

            async def on_pick(source, payload):
                if not isinstance(payload, dict):
                    return

                if payload.get("done"):
                    try:
                        getattr(self, "_log")("✅ 已结束拾取模式")
                    except Exception:
                        pass
                    done_event.set()
                    return

                selector = payload.get("selector")
                if not selector or not isinstance(selector, str):
                    return

                frame_context = self._pick_frame_context(source)
                if frame_context:
                    payload = {**payload, **frame_context}

                image_src = payload.get("imageSrc")
                if not image_src:
                    image_src = await self._capture_pick_element_image(source, selector)
                    if image_src:
                        payload = {**payload, "imageSrc": image_src}

                pick_page: Page | None = getattr(source, "page", None)
                if pick_page is None and isinstance(source, dict):
                    pick_page = source.get("page")
                payload_url = None
                payload_title = None
                payload_page_no = page_number(pick_page)
                try:
                    if pick_page is not None:
                        self._active_page = pick_page
                        payload_url = getattr(pick_page, "url", None)
                        payload_title = await pick_page.title()
                except Exception:
                    pass

                picks.append(payload)

                # 输出选择器 + 可执行动作提示（可直接复制到动作编辑器）
                # 如果是拖动动作
                is_drag = payload.get("isDrag", False)
                offset_x = payload.get("offset_x", 0)
                offset_y = payload.get("offset_y", 0)
                payload_tag = payload.get("tag")
                payload_text = (payload.get("text") or "").strip()
                if payload_text:
                    payload_text = payload_text[:300]
                payload_text_lower = payload_text.lower()
                print_like_text = (
                    any(marker in payload_text_lower for marker in ("print", "window.print"))
                    or any(marker in payload_text for marker in ("打印", "点击打印"))
                )
                is_print = bool(payload.get("isPrint", False) or print_like_text)
                is_video_control = bool(payload.get("isVideoControl", False))
                raw_click_position = payload.get("click_position")
                click_position = raw_click_position if isinstance(raw_click_position, dict) else None
                download_like_text = any(
                    marker in payload_text_lower
                    for marker in ("download", "export", "pdf", "excel", "xlsx", "print")
                ) or any(marker in payload_text for marker in ("下载", "导出", "打印"))
                raw_selector_candidates = payload.get("selector_candidates")
                selector_candidates = [
                    str(item).strip()
                    for item in (raw_selector_candidates if isinstance(raw_selector_candidates, list) else [])
                    if isinstance(item, str) and str(item).strip()
                ]
                if selector and selector not in selector_candidates:
                    selector_candidates.insert(0, selector)

                raw_shadow_path = payload.get("shadow_path")
                shadow_path = [
                    str(item).strip()
                    for item in (raw_shadow_path if isinstance(raw_shadow_path, list) else [])
                    if isinstance(item, str) and str(item).strip()
                ]
                is_native_video = bool(payload.get("is_native_video", False))
                pick_hint = str(payload.get("pick_hint") or "").strip()

                hint_actions: list[dict] = []
                
                if is_print:
                    if selector == "__window_print__":
                        native_save_action = {
                            "type": "print",
                            "capture_original_file": True,
                            "original_file_timeout": 5000,
                            "native_print_save": True,
                            "native_print_filename": "${__query_key__}.pdf",
                            "native_print_filename_selector": 'input[name="key"]',
                            "native_print_timeout": 15000,
                            "action_name": "window.print 捕获原始文件并本地保存",
                        }
                        hint_actions.append(self._apply_frame_context(native_save_action, frame_context))
                    else:
                        click_download_action = {
                            "type": "click",
                            "selector": selector,
                            "timeout": 20000,
                            "capture_original_file": True,
                            "original_file_timeout": 5000,
                            "expect_download": True,
                            "download_timeout": 30000,
                            "action_name": payload_text or "捕获原始文件",
                        }
                        if payload_text:
                            click_download_action["text"] = payload_text
                        if len(selector_candidates) > 1:
                            click_download_action["selector_candidates"] = selector_candidates
                        hint_actions.append(self._apply_frame_context(click_download_action, frame_context))

                        native_save_action = {
                            "type": "click",
                            "selector": selector,
                            "timeout": 20000,
                            "capture_original_file": True,
                            "original_file_timeout": 5000,
                            "native_print_save": True,
                            "native_print_filename": "${__query_key__}.pdf",
                            "native_print_filename_selector": 'input[name="key"]',
                            "native_print_timeout": 15000,
                            "action_name": f"{payload_text}捕获原始文件并本地保存" if payload_text else "点击打印捕获原始文件并本地保存",
                        }
                        if payload_text:
                            native_save_action["text"] = payload_text
                        if len(selector_candidates) > 1:
                            native_save_action["selector_candidates"] = selector_candidates
                        hint_actions.append(self._apply_frame_context(native_save_action, frame_context))

                    if selector != "__window_print__":
                        print_action = {
                            "type": "print",
                            "action_name": payload_text or "打印",
                        }
                        hint_actions.append(self._apply_frame_context(print_action, frame_context))
                elif is_drag:
                    # 拖动动作建议
                    drag_action = {
                        "type": "drag",
                        "selector": selector,
                        "offset_x": offset_x,
                        "offset_y": offset_y,
                        "steps": 10,
                        "timeout": 20000
                    }
                    if len(selector_candidates) > 1:
                        drag_action["selector_candidates"] = selector_candidates
                    hint_actions.append(self._apply_frame_context(drag_action, frame_context))
                else:
                    # 常规动作建议
                    wait_action = {"type": "wait", "condition": "selector", "selector": selector, "timeout": 20000}
                    if len(selector_candidates) > 1:
                        wait_action["selector_candidates"] = selector_candidates
                    hint_actions.append(self._apply_frame_context(wait_action, frame_context))
                    click_action = {"type": "click", "selector": selector, "timeout": 20000}
                    if payload_text:
                        click_action["text"] = payload_text
                    if click_position:
                        click_action["click_position"] = click_position
                        click_action["action_name"] = "点击视频控件位置" if is_video_control else "点击指定位置"
                    if len(selector_candidates) > 1:
                        click_action["selector_candidates"] = selector_candidates
                    hint_actions.append(self._apply_frame_context(click_action, frame_context))

                    if download_like_text:
                        click_download_action = {
                            **click_action,
                            "expect_download": True,
                            "download_timeout": 30000,
                            "action_name": payload_text or "点击并下载",
                        }
                        hint_actions.append(self._apply_frame_context(click_download_action, frame_context))

                    if payload.get("editable"):
                        fill_action = {
                            "type": "fill",
                            "selector": selector,
                            "value": self._suggest_fill_value_template(payload),
                        }
                        if len(selector_candidates) > 1:
                            fill_action["selector_candidates"] = selector_candidates
                        hint_actions.append(self._apply_frame_context(
                            fill_action,
                            frame_context,
                        ))

                    if not is_video_control:
                        # 常用需求：把元素文本作为"执行结果"保存并带时间戳
                        extract_action = {
                            "type": "extract",
                            "selector": selector,
                            "extract": "innerText",
                            "trim": True,
                            "as_result": True,
                            "result_label": "执行结果",
                            "wait_state": "visible",
                            "wait_non_empty": True,
                            "timeout": 20000,
                        }
                        if len(selector_candidates) > 1:
                            extract_action["selector_candidates"] = selector_candidates
                        hint_actions.append(self._apply_frame_context(extract_action, frame_context))

                # M3：原生 <video> → 追加 eval play/pause 建议（对接 Slice 1，mode=write 受风险档约束）
                if is_native_video:
                    video_ref = (
                        f"(document.querySelector({json.dumps(selector)}) "
                        f"|| document.querySelector('video'))"
                    )
                    hint_actions.append(self._apply_frame_context({
                        "type": "eval",
                        "mode": "write",
                        "script": f"{video_ref}?.play()",
                        "action_name": "▶️ 播放视频（eval）",
                    }, frame_context))
                    hint_actions.append(self._apply_frame_context({
                        "type": "eval",
                        "mode": "write",
                        "script": f"{video_ref}?.pause()",
                        "action_name": "⏸️ 暂停视频（eval）",
                    }, frame_context))

                # M3：把 shadow host 链附加到每个建议动作，执行端据此逐层进入 open shadow
                if shadow_path:
                    for action_hint in hint_actions:
                        action_hint.setdefault("shadow_path", shadow_path)

                # 给一些通用建议
                print_payload = {
                    "selector": selector,
                    "tag": payload_tag,
                    "text": payload_text,
                    "selector_candidates": selector_candidates,
                }
                if click_position:
                    print_payload["click_position"] = click_position
                    print_payload["is_video_control"] = is_video_control
                print_payload.update(self._apply_frame_context({}, frame_context))

                # 实时输出提示到日志（会通过 SSE 推到前端）
                try:
                    if is_drag:
                        getattr(self, "_log")(f"🎯 已录制拖动：{selector} → 偏移 ({offset_x}, {offset_y})")
                    elif is_print:
                        getattr(self, "_log")("🖨️ 已拦截打印对话框，并生成打印动作")
                    elif is_video_control and click_position:
                        getattr(self, "_log")(
                            f"🎬 已选择视频控件位置：{selector} "
                            f"({click_position.get('x')}, {click_position.get('y')})"
                        )
                    else:
                        getattr(self, "_log")(f"🎯 已选择元素：{selector}")
                        if payload_text:
                            getattr(self, "_log")(f"   文本预览：{payload_text}")
                    if pick_hint:
                        getattr(self, "_log")(f"💡 {pick_hint}")
                    getattr(self, "_log")("🧩 建议动作（可直接复制）：")
                    for a in hint_actions:
                        getattr(self, "_log")("   " + json.dumps(a, ensure_ascii=False))

                    # 发送结构化的拾取结果，前端可以弹窗让用户选择操作
                    pick_result = {
                        "__pick_result__": True,
                        "selector": selector,
                        "selector_candidates": selector_candidates,
                        "tag": payload_tag,
                        "text": payload_text,
                        "editable": payload.get("editable", False),
                        "image_src": payload.get("imageSrc"),
                        "suggested_actions": hint_actions,
                        "is_drag": is_drag,
                        "is_print": is_print,
                        "is_video_control": is_video_control,
                        "is_native_video": is_native_video,
                        "shadow_path": shadow_path,
                        "pick_hint": pick_hint,
                        "click_position": click_position,
                        "offset_x": offset_x if is_drag else None,
                        "offset_y": offset_y if is_drag else None,
                        "window": {
                            "no": payload_page_no,
                            "title": payload_title,
                            "url": payload_url,
                        },
                    }
                    pick_result.update(self._apply_frame_context({}, frame_context))
                    if frame_context:
                        pick_result["frame"] = {
                            "url": frame_context.get("frame_url"),
                            "name": frame_context.get("frame_name"),
                            "index": frame_context.get("frame_index"),
                        }
                    getattr(self, "_log")("__PICK_RESULT__" + json.dumps(pick_result, ensure_ascii=False))
                    
                    # 发送独立的 pick_result 事件给前端
                    if hasattr(self, "_pick_callback") and callable(self._pick_callback):
                        self._pick_callback(pick_result)

                    # API/请求头示例只提示一次，避免多次拾取刷屏
                    if not self.context_vars.get("_api_hint_shown"):
                        self.context_vars["_api_hint_shown"] = True
                        getattr(self, "_log")("🧠 API/请求头示例（用于“先请求 token 再带 Authorization”）：")
                        getattr(self, "_log")("   " + json.dumps(
                            {
                                "type": "api_request",
                                "method": "POST",
                                "url": "https://example.com/api/auth/login",
                                "body": {"username": "${username}", "password": "${password}"},
                                "extract": {"token": "response.token"},
                            },
                            ensure_ascii=False,
                        ))
                        getattr(self, "_log")("   " + json.dumps(
                            {"type": "set_header", "name": "Authorization", "value": "Bearer ${token}"},
                            ensure_ascii=False,
                        ))
                except Exception:
                    pass

                if hasattr(self, "context_vars"):
                    self.context_vars["picked_selector"] = selector

                # 用 print 之外的方式输出：直接 raise? 不行。这里通过“写入页面 console”也没用。
                # 所以选择：在页面上提示 + 在 Python 侧通过异常日志回传（execute_site 的 log 已接入 callback）
                # 下面用 callback 的通道：复用 execute_site 内部 log，通过在页面 evaluate 触发 console 再由外层捕获不现实。
                # 最可靠：把提示写回页面 overlay，并把关键信息写入 context_vars，供后续动作引用。

                # 用 page.evaluate 在页面 overlay 显示最后一次选择器
                try:
                    await page.evaluate(
                        """({ selector }) => {
                            const panel = document.getElementById('__al_picker_panel__');
                            if (panel) {
                                const target = panel.querySelector('[data-role=\"last\"]');
                                if (target) target.textContent = selector;
                            }
                        }""",
                        {"selector": selector},
                    )
                except Exception:
                    pass

                # 通过抛出给 execute_site 的日志回调：这里无法直接调用 log，改为把提示写入 context_vars，外层会在 done 时返回
                # 但用户要“实时提示”，因此这里用一个 hack：往页面 title 写入，方便肉眼确认（同时不破坏业务）
                try:
                    await page.evaluate("([s]) => { document.title = '已选择: ' + s; }", [selector])
                except Exception:
                    pass

                # 将建议动作写入 context_vars，前端可在 done 时看到
                self.context_vars["picked_suggestion"] = {
                    "picked": print_payload,
                    "suggest_actions": hint_actions,
                    "api_examples": [
                        {
                            "type": "api_request",
                            "method": "POST",
                            "url": "https://example.com/api/auth/login",
                            "body": {"username": "${username}", "password": "${password}"},
                            "extract": {"token": "response.token"},
                        },
                        {"type": "set_header", "name": "Authorization", "value": "Bearer ${token}"},
                    ],
                }

                if len(picks) >= max_picks:
                    done_event.set()

            # 注入拾取器脚本：Alt+Click 选择元素；点击面板“结束拾取”退出
            picker_script = r"""
            (() => {
              // 多窗口拾取：脚本会被注入到每个新页面/弹窗。
              // 为避免重复注入，使用 installed 标记；通过 enabled 开关控制是否生效。
              const STATE = {
                installed: '__al_picker_installed',
                enabled: '__al_picker_enabled_v2',
                legacyEnabled: '__al_picker_enabled',
                cleanup: '__al_picker_cleanup',
                originalPrint: '__al_picker_original_print',
                printEventsInstalled: '__al_picker_print_events_installed_v2',
                version: '__al_picker_version',
              };
              const SCRIPT_VERSION = 'print-dialog-v2';
              const SHOW_PANEL = (() => {
                try { return window === window.top; } catch (e) { return true; }
              })();

              try {
                if (window[STATE.version] !== SCRIPT_VERSION && window[STATE.cleanup]) {
                  window[STATE.cleanup]();
                }
                window[STATE.legacyEnabled] = false;
              } catch (e) {}

              function cleanupUI() {
                try { document.getElementById('__al_picker_box__')?.remove(); } catch (e) {}
                try { document.getElementById('__al_picker_panel__')?.remove(); } catch (e) {}
                try { document.getElementById('__al_picker_style__')?.remove(); } catch (e) {}
              }

              function ensureOverlay() {
                // 某些页面（尤其是新弹窗刚打开时）head/body 可能还没就绪；这里做容错重试
                if (!document.documentElement) return false;
                if (!document.head) return false;
                const hasBox = !!document.getElementById('__al_picker_box__');
                const hasPanel = !SHOW_PANEL || !!document.getElementById('__al_picker_panel__');
                if (hasBox && hasPanel) return true;

                try {
                  // 样式：优先挂到 head，否则挂到 documentElement
                  if (!document.getElementById('__al_picker_style__')) {
                    const style = document.createElement('style');
                    style.id = '__al_picker_style__';
                    style.textContent = `
                      #__al_picker_box__ {
                        position: fixed; z-index: 2147483647; pointer-events: none;
                        border: 2px solid #7c3aed; border-radius: 6px;
                        box-shadow: 0 0 0 2px rgba(124,58,237,0.15);
                        background: rgba(124,58,237,0.05);
                      }
                      #__al_picker_panel__ {
                        position: fixed; z-index: 2147483647; right: 16px; bottom: 16px;
                        width: 420px; max-width: calc(100vw - 32px);
                        background: rgba(10, 15, 25, 0.92); color: #e5e7eb;
                        border: 1px solid rgba(255,255,255,0.12);
                        border-radius: 12px; padding: 12px 12px 10px;
                        font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, Arial;
                        box-shadow: 0 10px 30px rgba(0,0,0,0.35);
                      }
                      #__al_picker_panel__ .title { font-weight: 700; margin-bottom: 6px; }
                      #__al_picker_panel__ .tip { font-size: 12px; opacity: 0.9; line-height: 1.5; }
                      #__al_picker_panel__ .row { margin-top: 8px; display: flex; gap: 8px; align-items: center; }
                      #__al_picker_panel__ code { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 12px; }
                      #__al_picker_panel__ button {
                        background: #2563eb; color: white; border: 0; border-radius: 10px;
                        padding: 8px 10px; cursor: pointer; font-weight: 600;
                      }
                      #__al_picker_panel__ button.secondary {
                        background: rgba(255,255,255,0.12);
                      }
                      #__al_picker_panel__ .last { margin-top: 6px; word-break: break-all; }
                    `;
                    document.head.appendChild(style);
                  }

                  if (!hasBox) {
                    const box = document.createElement('div');
                    box.id = '__al_picker_box__';
                    document.documentElement.appendChild(box);
                  }

                  if (SHOW_PANEL && !document.getElementById('__al_picker_panel__')) {
                    const panel = document.createElement('div');
                    panel.id = '__al_picker_panel__';
                    panel.innerHTML = `
                      <div class="title">元素拾取模式</div>
                      <div class="tip">按住 <b>Alt</b> 单击页面元素进行选择；不按 Alt 的点击不会被拦截。</div>
                      <div class="tip">你可以多次选择元素；右侧按钮可结束拾取。</div>
                      <div class="row">
                        <button id="__al_picker_done__">结束拾取</button>
                        <button class="secondary" id="__al_picker_hide__">隐藏面板</button>
                      </div>
                      <div class="tip last">最后选择：<code data-role="last">（暂无）</code></div>
                      <div class="tip last" style="margin-top:6px;">可用操作：<code data-role="ops">（Alt+点击后显示）</code></div>
                    `;
                    document.documentElement.appendChild(panel);

                    panel.querySelector('#__al_picker_done__')?.addEventListener('click', () => {
                      try { window[STATE.cleanup] && window[STATE.cleanup](); } catch (e) {}
                      window.__al_pick && window.__al_pick({ done: true });
                    });
                    panel.querySelector('#__al_picker_hide__')?.addEventListener('click', () => {
                      panel.style.display = 'none';
                    });
                  }
                } catch (e) {
                  return false;
                }

                return !!document.getElementById('__al_picker_box__')
                  && (!SHOW_PANEL || !!document.getElementById('__al_picker_panel__'));
              }

              let lastPrintPickAt = 0;
              let lastPrintTrigger = null;

              function emitPrintPick(source) {
                const now = Date.now();
                if (now - lastPrintPickAt < 800) return;
                lastPrintPickAt = now;
                const trigger = lastPrintTrigger || {};
                const selector = trigger.selector || '__window_print__';
                const selectorCandidates = trigger.selectorCandidates || [selector];
                const text = trigger.text || '打印';
                const tag = trigger.tag || 'window';
                try {
                  const panel = document.getElementById('__al_picker_panel__');
                  if (panel) {
                    const last = panel.querySelector('[data-role="last"]');
                    if (last) last.textContent = selector;
                    const ops = panel.querySelector('[data-role="ops"]');
                    if (ops) ops.textContent = source === 'beforeprint' ? 'print dialog' : 'print';
                  }
                } catch (e) {}

                window.__al_pick && window.__al_pick({
                  selector,
                  selector_candidates: selectorCandidates,
                  text,
                  tag,
                  editable: false,
                  imageSrc: null,
                  isPrint: true,
                  printEvent: source || 'print'
                });
              }

              function rememberPrintTrigger(el) {
                let target = el && el.nodeType === 1 ? el : null;
                for (let i = 0; target && i < 5; i += 1) {
                  if (target === document.body || target === document.documentElement) break;
                  if (isPrintTrigger(target)) break;
                  target = target.parentElement;
                }

                if (!target) {
                  lastPrintTrigger = {
                    selector: '__window_print__',
                    selectorCandidates: ['__window_print__'],
                    text: '打印',
                    tag: 'window'
                  };
                  return;
                }

                try {
                  const candidates = selectorCandidates(target);
                  const text = (target.innerText || target.textContent || '').trim().slice(0, 500) || '打印';
                  lastPrintTrigger = {
                    selector: candidates[0] || '__window_print__',
                    selectorCandidates: candidates.length ? candidates : ['__window_print__'],
                    text,
                    tag: (target.tagName || 'window').toLowerCase()
                  };
                } catch (e) {
                  lastPrintTrigger = {
                    selector: '__window_print__',
                    selectorCandidates: ['__window_print__'],
                    text: '打印',
                    tag: 'window'
                  };
                }
              }

              function printTriggerText(el) {
                if (!el || el.nodeType !== 1) return '';
                const attrs = ['aria-label', 'title', 'value', 'alt', 'name', 'id', 'class', 'href', 'onclick'];
                const parts = [
                  el.innerText || '',
                  el.textContent || ''
                ];
                for (const attr of attrs) {
                  try { parts.push(el.getAttribute(attr) || ''); } catch (e) {}
                }
                return parts.join(' ').toLowerCase();
              }

              function isPrintTrigger(el) {
                let cur = el && el.nodeType === 1 ? el : null;
                for (let i = 0; cur && i < 5; i += 1) {
                  if (cur === document.body || cur === document.documentElement) break;
                  const text = printTriggerText(cur);
                  if (
                    text.includes('打印') ||
                    text.includes('print') ||
                    text.includes('window.print') ||
                    text.includes('javascript:print')
                  ) {
                    return true;
                  }
                  cur = cur.parentElement;
                }
                return false;
              }

              function stopPickedEvent(e) {
                try { e.preventDefault(); } catch (err) {}
                try { e.stopPropagation(); } catch (err) {}
                try { e.stopImmediatePropagation(); } catch (err) {}
              }

              function eventTargetElement(e) {
                const direct = e && e.target && e.target.nodeType === 1 ? e.target : null;
                if (direct) return direct;
                try {
                  if (Number.isFinite(e.clientX) && Number.isFinite(e.clientY)) {
                    return document.elementFromPoint(e.clientX, e.clientY);
                  }
                } catch (err) {}
                return null;
              }

              function handlePrintTriggerEvent(e) {
                if (!window[STATE.enabled]) return false;
                const el = eventTargetElement(e);
                if (!isPrintTrigger(el)) return false;
                rememberPrintTrigger(el);
                return false;
              }

              function handleBeforePrintEvent() {
                if (!window[STATE.enabled]) return;
                emitPrintPick('beforeprint');
              }

              function handleAfterPrintEvent() {
                if (!window[STATE.enabled]) return;
                try {
                  const panel = document.getElementById('__al_picker_panel__');
                  const ops = panel && panel.querySelector('[data-role="ops"]');
                  if (ops) ops.textContent = 'print done';
                } catch (e) {}
              }

              function installPrintEventInterceptors() {
                if (window[STATE.printEventsInstalled]) return;
                window[STATE.printEventsInstalled] = true;
                const options = true;
                window.addEventListener('pointerdown', handlePrintTriggerEvent, options);
                window.addEventListener('mousedown', handlePrintTriggerEvent, options);
                window.addEventListener('click', handlePrintTriggerEvent, options);
                document.addEventListener('pointerdown', handlePrintTriggerEvent, options);
                document.addEventListener('keydown', (e) => {
                  if (!window[STATE.enabled]) return;
                  if ((e.ctrlKey || e.metaKey) && String(e.key || '').toLowerCase() === 'p') {
                    rememberPrintTrigger(null);
                  }
                }, true);
                window.addEventListener('beforeprint', handleBeforePrintEvent, true);
                window.addEventListener('afterprint', handleAfterPrintEvent, true);
              }

              function installPrintInterceptor() {
                if (typeof window.print !== 'function') return;
                if (!window[STATE.originalPrint]) {
                  window[STATE.originalPrint] = window.print.bind(window);
                }
                // 不再覆盖 window.print：让真实系统打印/浏览器打印预览弹出，
                // 由 beforeprint 事件负责回传拾取结果。
              }

              function restorePrintInterceptor() {
                try {
                  if (window[STATE.originalPrint]) {
                    window.print = window[STATE.originalPrint];
                  }
                } catch (e) {}
              }

              // 安装/启用
              if (window[STATE.installed]) {
                window[STATE.enabled] = true;
                window[STATE.legacyEnabled] = false;
                window[STATE.version] = SCRIPT_VERSION;
                installPrintInterceptor();
                installPrintEventInterceptors();
                // 关键：新窗口里最常见的问题是“脚本已注入但 UI 没创建/被站点脚本移除”
                if (!ensureOverlay()) {
                  setTimeout(ensureOverlay, 50);
                  setTimeout(ensureOverlay, 200);
                }
                return;
              }

              window[STATE.installed] = true;
              window[STATE.enabled] = true;
              window[STATE.legacyEnabled] = false;
              window[STATE.version] = SCRIPT_VERSION;
              window[STATE.cleanup] = () => {
                window[STATE.enabled] = false;
                window[STATE.legacyEnabled] = false;
                restorePrintInterceptor();
                cleanupUI();
              };
              installPrintInterceptor();
              installPrintEventInterceptors();

              const cssEscape = (s) => {
                if (window.CSS && CSS.escape) return CSS.escape(s);
                return String(s).replace(/[^a-zA-Z0-9_-]/g, (c) => '\\\\' + c);
              };

              const isSafeClass = (c) => /^-?[_a-zA-Z][_a-zA-Z0-9-]*$/.test(c);
              const isStableId = (id) => {
                if (!id) return false;
                if (/^auto-id-\d{6,}$/i.test(id)) return false;
                if (/\d{10,}/.test(id)) return false;
                return true;
              };
              const playwrightTextLiteral = (text) => JSON.stringify(String(text || '').trim());

              const selectorCandidates = (el) => {
                if (!el || el.nodeType !== 1) return [];
                const candidates = [];
                const push = (value) => {
                  if (value && !candidates.includes(value)) candidates.push(value);
                };

                const id = el.getAttribute('id');
                if (id && isStableId(id)) push(`#${cssEscape(id)}`);

                const text = (el.innerText || el.textContent || '').trim();
                if (el.matches && el.matches('li.el-select-dropdown__item') && text) {
                  push(`.el-select-dropdown:visible li.el-select-dropdown__item:has-text(${playwrightTextLiteral(text.slice(0, 120))})`);
                }
                if (el.matches && el.matches('.el-tree-node__content') && text) {
                  push(`.el-tree-node__content:has-text(${playwrightTextLiteral(text.slice(0, 120))})`);
                }

                const attrs = ['data-testid', 'data-test', 'data-qa', 'aria-label', 'name', 'placeholder', 'autocomplete'];
                for (const a of attrs) {
                  const v = el.getAttribute(a);
                  if (v) push(`${el.tagName.toLowerCase()}[${a}="${v.replace(/"/g, '\\"')}"]`);
                }

                if (text) {
                  const shortText = playwrightTextLiteral(text.slice(0, 120));
                  const tag = el.tagName.toLowerCase();
                  const role = el.getAttribute('role') || '';
                  const classList = Array.from(el.classList || []).filter(isSafeClass);
                  if (['button', 'a', 'li'].includes(tag)) push(`${tag}:has-text(${shortText})`);
                  if (role) push(`[role="${role.replace(/"/g, '\\"')}"]:has-text(${shortText})`);
                  if (classList.length) push(`.${classList.slice(0, 2).map(cssEscape).join('.')}:has-text(${shortText})`);
                }

                const parts = [];
                let cur = el;
                while (cur && cur.nodeType === 1 && cur !== document.documentElement) {
                  const tag = cur.tagName.toLowerCase();
                  let part = tag;

                  const classList = Array.from(cur.classList || []).filter(isSafeClass).slice(0, 2);
                  if (classList.length) part += '.' + classList.map(cssEscape).join('.');

                  const parent = cur.parentElement;
                  if (parent) {
                    const same = Array.from(parent.children).filter((c) => c.tagName === cur.tagName);
                    if (same.length > 1) {
                      const idx = same.indexOf(cur) + 1;
                      part += `:nth-of-type(${idx})`;
                    }
                  }

                  parts.unshift(part);
                  cur = parent;
                  if (parts.length >= 5) break;
                }
                push(parts.join(' > '));
                return candidates;
              };

              const bestSelector = (el) => {
                const candidates = selectorCandidates(el);
                return candidates[0] || null;
              };

              // 组装 open shadow 的 host 链（outermost→innermost）；el 在 light DOM 时返回 []。
              const shadowHostChain = (el) => {
                const hosts = [];
                let node = el && el.nodeType === 1 ? el : null;
                for (let depth = 0; node && depth < 10; depth += 1) {
                  let root = null;
                  try { root = node.getRootNode ? node.getRootNode() : null; } catch (e) { root = null; }
                  // ShadowRoot 是 DocumentFragment(nodeType 11) 且带 host
                  if (!root || root.nodeType !== 11 || !root.host) break;
                  hosts.unshift(root.host);
                  node = root.host;
                }
                return hosts;
              };

              // shadow_path：host 链的可复原选择器数组；任一 host 无法生成稳妥选择器则视为不可靠，返回 null（触发降级提示）。
              const buildShadowPath = (el) => {
                const hosts = shadowHostChain(el);
                if (!hosts.length) return [];
                const path = [];
                for (const host of hosts) {
                  const sel = bestSelector(host);
                  if (!sel) return null;
                  path.push(sel);
                }
                return path;
              };

              // 首次安装时确保 UI 已创建
              if (!ensureOverlay()) {
                setTimeout(ensureOverlay, 50);
                setTimeout(ensureOverlay, 200);
              }

              const updateBox = (el) => {
                const box = document.getElementById('__al_picker_box__');
                if (!box) return;
              if (!el || el === document.documentElement || el === document.body) {
                  box.style.display = 'none';
                  return;
                }
                const r = el.getBoundingClientRect();
                box.style.display = 'block';
                box.style.left = `${Math.max(0, r.left)}px`;
                box.style.top = `${Math.max(0, r.top)}px`;
                box.style.width = `${Math.max(0, r.width)}px`;
                box.style.height = `${Math.max(0, r.height)}px`;
              };

              const captureImage = (el) => {
                try {
                  const tag = (el && el.tagName ? el.tagName.toLowerCase() : '');
                  if (tag !== 'img') return null;
                  const srcAttr = el.getAttribute('src') || '';
                  if (srcAttr && srcAttr.startsWith('data:image')) {
                    return srcAttr;
                  }
                  const canvas = document.createElement('canvas');
                  const ctx = canvas.getContext('2d');
                  if (!ctx) return srcAttr || null;
                  const width = el.naturalWidth || el.width || el.clientWidth || 0;
                  const height = el.naturalHeight || el.height || el.clientHeight || 0;
                  if (!width || !height) return srcAttr || null;
                  canvas.width = width;
                  canvas.height = height;
                  ctx.drawImage(el, 0, 0, width, height);
                  return canvas.toDataURL('image/png');
                } catch (error) {
                  return el && el.getAttribute ? (el.getAttribute('src') || null) : null;
                }
              };

              const closestVideoElement = (el) => {
                const target = el && el.nodeType === 1 ? el : null;
                if (!target) return null;
                const tag = (target.tagName || '').toLowerCase();
                if (tag === 'video') return target;
                try {
                  return target.closest ? target.closest('video') : null;
                } catch (e) {
                  return null;
                }
              };

              const elementClickPosition = (el, e) => {
                if (!el || !e) return null;
                try {
                  const rect = el.getBoundingClientRect();
                  const width = Math.max(0, rect.width || 0);
                  const height = Math.max(0, rect.height || 0);
                  if (!width || !height) return null;
                  const x = Math.max(0, Math.min(width, e.clientX - rect.left));
                  const y = Math.max(0, Math.min(height, e.clientY - rect.top));
                  return {
                    x: Math.round(x),
                    y: Math.round(y),
                    width: Math.round(width),
                    height: Math.round(height),
                    ratio_x: Number((x / width).toFixed(6)),
                    ratio_y: Number((y / height).toFixed(6))
                  };
                } catch (err) {
                  return null;
                }
              };

              const videoSummaryText = (video) => {
                if (!video) return '视频控件位置';
                const parts = ['视频控件位置'];
                try {
                  if (Number.isFinite(video.currentTime)) parts.push(`当前 ${Math.round(video.currentTime)}s`);
                  if (Number.isFinite(video.duration)) parts.push(`总长 ${Math.round(video.duration)}s`);
                  parts.push(video.paused ? '暂停' : '播放中');
                  if (video.muted) parts.push('静音');
                } catch (e) {}
                return parts.join(' / ');
              };

              const pickEventElement = (e) => {
                try {
                  const path = e && typeof e.composedPath === 'function' ? e.composedPath() : [];
                  for (const item of path || []) {
                    if (!item || item.nodeType !== 1) continue;
                    if (item === document.documentElement || item === document.body) continue;
                    return item;
                  }
                } catch (err) {}
                try {
                  return document.elementFromPoint(e.clientX, e.clientY);
                } catch (err) {
                  return null;
                }
              };

              const closestInteractiveElement = (el) => {
                const target = el && el.nodeType === 1 ? el : null;
                if (!target) return null;
                try {
                  const interactive = target.closest(
                    'button, a, input, textarea, select, summary, [role="button"], [role="link"], [onclick], [tabindex]:not([tabindex="-1"])'
                  );
                  if (!interactive || interactive === document.body || interactive === document.documentElement) return null;
                  return interactive;
                } catch (err) {
                  return null;
                }
              };

              const isVideoPlayerControl = (el) => {
                const target = el && el.nodeType === 1 ? el : null;
                if (!target) return false;
                try {
                  return !!target.closest('.video-js, .fish-video, .course-video, [class*="video"], [class*="Video"]');
                } catch (err) {
                  return false;
                }
              };

              let lastVideoPickAt = 0;
              let lastVideoPickPoint = null;

              const emitPickedElement = (e, videoOnly) => {
                if (!e || !e.altKey) return false;
                const el = pickEventElement(e);
                if (!el) return false;
                const videoEl = closestVideoElement(el);
                if (videoOnly && !videoEl) return false;

                const interactiveEl = videoEl ? null : closestInteractiveElement(el);
                const pickedEl = videoEl || interactiveEl || el;
                const isVideoControlPick = !!videoEl || isVideoPlayerControl(pickedEl);
                const clickPosition = videoEl ? elementClickPosition(videoEl, e) : null;
                const candidates = selectorCandidates(pickedEl);
                const selector = candidates[0] || bestSelector(pickedEl);
                if (!selector) return false;

                // M3：shadow 穿透与原生 video 识别，供执行端链式定位与建议动作使用
                const shadowPath = buildShadowPath(pickedEl);
                const isNativeVideo = !!videoEl;
                let pickHint = '';
                if (shadowPath === null) {
                  pickHint = '目标位于深层/复杂 Shadow DOM，选择器可能不稳；建议改用「执行脚本(eval)」定位或操作。';
                } else if (!videoEl && el) {
                  // 撑满页面的透明遮罩层常拦截视频交互 → 提示改选 <video> / 画面坐标
                  try {
                    const er = el.getBoundingClientRect();
                    const bigCover = er.width >= (window.innerWidth || 0) * 0.6 && er.height >= (window.innerHeight || 0) * 0.6;
                    if (bigCover) {
                      const st = getComputedStyle(el);
                      const seeThrough = st.backgroundColor === 'rgba(0, 0, 0, 0)' || st.backgroundColor === 'transparent' || parseFloat(st.opacity || '1') < 0.1;
                      if (seeThrough && document.querySelector('video')) {
                        pickHint = '命中一个撑满页面的透明遮罩层，可能拦截了视频交互；建议改选 <video>，或用画面坐标 / eval 控制播放。';
                      }
                    }
                  } catch (e) {}
                }
                const shadowPathOut = Array.isArray(shadowPath) ? shadowPath : [];

                if (videoEl) {
                  const now = Date.now();
                  const pointKey = `${Math.round(e.clientX)}:${Math.round(e.clientY)}`;
                  if (lastVideoPickPoint === pointKey && now - lastVideoPickAt < 350) {
                    stopPickedEvent(e);
                    return true;
                  }
                  lastVideoPickAt = now;
                  lastVideoPickPoint = pointKey;
                }

                stopPickedEvent(e);
                const text = videoEl
                  ? videoSummaryText(videoEl)
                  : (pickedEl.innerText || pickedEl.textContent || '').trim().slice(0, 500);
                const tag = (pickedEl.tagName || '').toLowerCase();
                const editable = !videoEl && !!(pickedEl.matches && pickedEl.matches('input, textarea, [contenteditable="true"]'));
                const imageSrc = captureImage(pickedEl);
                const fieldMeta = editable ? {
                  input_type: (pickedEl.getAttribute('type') || '').toLowerCase(),
                  name: pickedEl.getAttribute('name') || '',
                  id: pickedEl.getAttribute('id') || '',
                  placeholder: pickedEl.getAttribute('placeholder') || '',
                  autocomplete: pickedEl.getAttribute('autocomplete') || '',
                  aria_label: pickedEl.getAttribute('aria-label') || ''
                } : {};

                // 更新面板显示（用户不需要看日志也能知道能做什么）
                const panel = document.getElementById('__al_picker_panel__');
                if (panel) {
                  const last = panel.querySelector('[data-role="last"]');
                  if (last) last.textContent = selector || '（未知）';
                  const ops = panel.querySelector('[data-role="ops"]');
                  if (ops) ops.textContent = isVideoControlPick ? 'video click / wait' : (editable ? 'wait / click / fill' : 'wait / click');
                }

                window.__al_pick && window.__al_pick({
                  selector,
                  selector_candidates: candidates,
                  text,
                  tag,
                  editable,
                  imageSrc,
                  isVideoControl: isVideoControlPick,
                  is_native_video: isNativeVideo,
                  shadow_path: shadowPathOut,
                  pick_hint: pickHint,
                  click_position: clickPosition,
                  ...fieldMeta
                });
                return true;
              };

              let lastEl = null;
              let isDragging = false;
              let dragStartInfo = null;  // 记录拖动起始信息

              document.addEventListener('pointerdown', (e) => {
                if (!window[STATE.enabled]) return;
                emitPickedElement(e, true);
              }, true);

              // 拖动开始时暂停高亮更新（兼容滑块验证码等拖拽交互）
              document.addEventListener('mousedown', (e) => {
                if (!window[STATE.enabled]) return;
                if (handlePrintTriggerEvent(e)) return;
                if (emitPickedElement(e, true)) return;
                isDragging = true;
                
                // Alt+mousedown 开始录制拖动
                if (e.altKey) {
                  const el = pickEventElement(e);
                  if (el) {
                    const candidates = selectorCandidates(el);
                    dragStartInfo = {
                      element: el,
                      selector: candidates[0] || null,
                      selectorCandidates: candidates,
                      startX: e.clientX,
                      startY: e.clientY,
                      startTime: Date.now()
                    };
                  }
                }
              }, true);

              // 拖动结束后恢复高亮更新
              document.addEventListener('mouseup', (e) => {
                if (!window[STATE.enabled]) return;

                // 如果有 dragStartInfo（之前按住 Alt 开始了拖动），则结束拖动录制
                // 注意：不再要求 mouseup 时也按住 Alt
                if (dragStartInfo) {
                  const endX = e.clientX;
                  const endY = e.clientY;
                  const offsetX = endX - dragStartInfo.startX;
                  const offsetY = endY - dragStartInfo.startY;

                  // 只有移动距离超过5像素才认为是有效拖动
                  if (Math.abs(offsetX) > 5 || Math.abs(offsetY) > 5) {
                    e.preventDefault();
                    e.stopPropagation();

                    const selector = dragStartInfo.selector;
                    const tag = (dragStartInfo.element.tagName || '').toLowerCase();

                    // 更新面板显示
                    const panel = document.getElementById('__al_picker_panel__');
                    if (panel) {
                      const last = panel.querySelector('[data-role="last"]');
                      if (last) last.textContent = selector || '（未知）';
                      const ops = panel.querySelector('[data-role="ops"]');
                      if (ops) ops.textContent = 'drag';
                    }

                    // 发送拖动动作
                    window.__al_pick && window.__al_pick({
                      selector: selector,
                      text: '',
                      tag: tag,
                      editable: false,
                      imageSrc: null,
                      selector_candidates: dragStartInfo.selectorCandidates || [],
                      isDrag: true,
                      offset_x: Math.round(offsetX),
                      offset_y: Math.round(offsetY)
                    });
                  }
                }
                
                dragStartInfo = null;
                setTimeout(() => { isDragging = false; }, 50);
              }, true);

              document.addEventListener('mousemove', (e) => {
                if (!window[STATE.enabled]) return;
                if (isDragging) return;  // 拖动时不更新高亮框，避免干扰滑块验证码
                const el = document.elementFromPoint(e.clientX, e.clientY);
                if (!el || el === lastEl) return;
                lastEl = el;
                updateBox(el);
              }, true);

              document.addEventListener('click', (e) => {
                if (!window[STATE.enabled]) return;
                if (handlePrintTriggerEvent(e)) return;
                if (!e.altKey) return;
                emitPickedElement(e, false);
              }, true);
            })();
            """

            try:
                # 用 context 级 binding，确保新窗口/新标签页也能回传拾取结果
                await context.expose_binding("__al_pick", on_pick)
            except Exception:
                # binding 已存在时忽略
                pass

            try:
                # 让后续 popup / 新标签页 / 导航后的首个文档在初始化阶段就装上拾取器。
                await context.add_init_script(picker_script)
            except Exception:
                pass

            async def install_picker_in_frame(p: Page, frame: Any) -> bool:
                try:
                    await frame.evaluate(picker_script)
                    return True
                except Exception:
                    return False

            async def install_picker_on(p: Page):
                try:
                    await p.wait_for_load_state("domcontentloaded", timeout=30_000)
                except Exception:
                    pass

                installed_frames = 0
                for frame in list(getattr(p, "frames", []) or []):
                    if await install_picker_in_frame(p, frame):
                        installed_frames += 1

                def on_frame_ready(frame: Any):
                    try:
                        asyncio.create_task(install_picker_in_frame(p, frame))
                    except Exception:
                        pass

                try:
                    if not getattr(p, "_al_picker_frame_handlers", False):
                        p.on("frameattached", on_frame_ready)
                        p.on("framenavigated", on_frame_ready)
                        setattr(p, "_al_picker_frame_handlers", True)
                except Exception:
                    pass

                try:
                    url = getattr(p, "url", "") or ""
                    title = None
                    try:
                        title = await p.title()
                    except Exception:
                        pass
                    try:
                        has_panel = await p.evaluate("() => !!document.getElementById('__al_picker_panel__')")
                    except Exception:
                        has_panel = None

                    if has_panel is True:
                        getattr(self, "_log")(
                            f"🪟 窗口 #{page_number(p)} 已启用拾取面板，覆盖 {installed_frames} 个 frame：{title or ''} {url}".strip()
                        )
                    else:
                        getattr(self, "_log")(
                            f"⚠️ 窗口 #{page_number(p)} 已注入 {installed_frames} 个 frame，但顶层面板未就绪：{title or ''} {url}".strip()
                        )
                except Exception:
                    pass

            # 给当前所有页面装上拾取器（解决“点链接弹新窗口后无法拾取”）
            for p in list(getattr(context, "pages", [])):
                await install_picker_on(p)

            # 监听后续弹窗/新标签页
            def on_new_page(p: Page):
                try:
                    asyncio.create_task(install_picker_on(p))
                except Exception:
                    pass
                try:
                    p.on("popup", on_new_page)
                except Exception:
                    pass
                try:
                    p.on("domcontentloaded", on_domcontentloaded_factory(p))
                except Exception:
                    pass

            def on_domcontentloaded_factory(p: Page):
                def handler(*_args, **_kwargs):
                    try:
                        asyncio.create_task(install_picker_on(p))
                    except Exception:
                        pass

                return handler

            try:
                context.on("page", on_new_page)
            except Exception:
                pass

            # 兼容：有些场景（尤其是由当前页面触发的 window.open / target=_blank）
            # 更容易通过 page 的 popup 事件捕获到新窗口。
            for p in list(getattr(context, "pages", [])):
                try:
                    p.on("popup", on_new_page)
                except Exception:
                    pass

            # 进一步兼容：页面内跳转/重定向后，可能会丢失面板，这里在每次 DOMContentLoaded 后尝试补注入。
            for p in list(getattr(context, "pages", [])):
                try:
                    p.on("domcontentloaded", on_domcontentloaded_factory(p))
                except Exception:
                    pass

            try:
                await asyncio.wait_for(done_event.wait(), timeout=duration_ms / 1000)
            except asyncio.TimeoutError:
                pass
            finally:
                # 尽量清理 UI，避免拾取结束后覆盖层残留
                for p in list(getattr(context, "pages", [])):
                    for frame in list(getattr(p, "frames", []) or []):
                        try:
                            await frame.evaluate("window.__al_picker_cleanup && window.__al_picker_cleanup()")
                        except Exception:
                            pass
                self._pick_test_enabled = False

            # 结束时输出摘要到日志（通过异常体系已经输出到页面标题，但这里给后端结果一个可读信息）
            self.context_vars["picked_selectors"] = [p.get("selector") for p in picks if isinstance(p, dict)]
            try:
                getattr(self, "_log")(f"📌 本次共选择 {len(picks)} 个元素")
            except Exception:
                pass

            return page

        elif action_type == "extract_storage":
            storage_type = action.get("storage_type", "localStorage")
            key = action["key"]
            if storage_type == "localStorage":
                resolved_key = self._resolve_template(key, credentials)
                value = await page.evaluate("([k]) => localStorage.getItem(k)", [resolved_key])
                self.context_vars[action.get("save_as", resolved_key)] = value
            return page

        elif action_type == "set_header":
            # 通过请求拦截设置 header
            await page.set_extra_http_headers({
                self._resolve_template(action["name"], credentials): str(self._resolve_value(action["value"], credentials))
            })
            return page

        elif action_type == "api_request":
            # 使用 page.evaluate 执行 API 请求（通过参数传递，避免 JS 注入/序列化问题）
            method = self._resolve_template(action.get("method", "GET"), credentials)
            url = self._resolve_template(action["url"], credentials)
            self._assert_fetch_url_allowed(url)
            body = action.get("body", {})

            # 递归解析 body/headers 中的变量（支持嵌套 dict/list/字符串插值）
            resolved_body = self._resolve_obj(body, credentials)
            headers = action.get("headers", {})
            resolved_headers = self._resolve_obj(headers, credentials)

            result = await page.evaluate(
                """
                async ({ url, method, body, headers }) => {
                    const upper = (method || 'GET').toUpperCase();
                    const opts = { method: upper, headers: { ...(headers || {}) } };

                    // 仅在允许的情况下带 body
                    if (body != null && upper !== 'GET' && upper !== 'HEAD') {
                        if (!opts.headers['Content-Type']) {
                            opts.headers['Content-Type'] = 'application/json';
                        }
                        opts.body = typeof body === 'string' ? body : JSON.stringify(body);
                    }

                    const response = await fetch(url, opts);
                    const contentType = response.headers.get('content-type') || '';

                    if (contentType.includes('application/json')) {
                        return await response.json();
                    }
                    return await response.text();
                }
                """,
                {
                    "url": url,
                    "method": method,
                    "body": resolved_body,
                    "headers": resolved_headers,
                },
            )

            # 提取响应数据
            if "extract" in action:
                # 兼容示例里常见的 "response.xxx" 写法
                extraction_root = {"response": result, "result": result}
                for key, path in action["extract"].items():
                    resolved_path = self._resolve_template(path, credentials)
                    self.context_vars[key] = self._extract_from_path(extraction_root, resolved_path)

            return page

        elif action_type == "ai_interaction":
            await self._execute_ai_interaction(action, credentials)
            return page

        elif action_type == "eval":
            # 执行脚本（受控）：任意 JS 默认按 execute 档治理；mode 仅影响记录语义。
            # 全局开关默认关闭；关闭时（allow_eval=false）拒绝执行。
            if not getattr(self, "_eval_enabled", True):
                raise ValueError("执行脚本(eval)动作已被全局设置禁用（allow_eval=false）")
            script = self._resolve_template(action.get("script") or "", credentials)
            if not isinstance(script, str) or not script.strip():
                raise ValueError("eval.script 不能为空")
            mode = str(action.get("mode") or "write").strip().lower()
            if mode not in ("read", "write"):
                raise ValueError("eval.mode 仅支持 read 或 write")

            target = self._resolve_action_target(page, action, credentials)
            result = await target.evaluate(script)

            save_as = (action.get("save_as") or "").strip() or None
            if save_as:
                self.context_vars[save_as] = result

            if bool(action.get("as_result", False)):
                label = (action.get("result_label") or "").strip() or "脚本结果"
                extracted_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                page_url = None
                try:
                    page_url = getattr(page, "url", None)
                except Exception:
                    page_url = None

                payload = {
                    "label": label,
                    "value": result,
                    "extracted_at": extracted_at,
                    "mode": f"eval:{mode}",
                    "page_url": page_url,
                }
                frame_context = self._apply_frame_context({}, action)
                if frame_context:
                    payload.update(frame_context)

                results = self.context_vars.get("__execution_results__")
                if not isinstance(results, list):
                    results = []
                results.append(payload)
                self.context_vars["__execution_results__"] = results
                self.context_vars["__execution_result__"] = payload

            try:
                script_preview = script.strip().replace("\n", " ")[:80]
                getattr(self, "_log")(f"🧪 执行脚本[{mode}]: {script_preview}")
            except Exception:
                pass
            return page

        elif action_type == "solve_captcha":
            await self._handle_solve_captcha(page, action, credentials)
            return page

        elif action_type == "find_colors":
            await self._execute_find_colors(page, action, credentials)
            return page

        elif action_type == "extract":
            selector = self._resolve_template(action.get("selector"), credentials)
            if not selector:
                raise ValueError("extract.selector 不能为空")

            timeout = int(action.get("timeout", 5000))
            optional = bool(action.get("optional", False))
            mode = (action.get("extract") or "innerText").strip()
            attr_name = self._resolve_template(action.get("attribute_name"), credentials)
            trim = action.get("trim", True) is not False
            wait_state = (action.get("wait_state") or "attached").strip()  # attached / visible
            wait_non_empty = bool(action.get("wait_non_empty", False))
            non_empty_timeout = int(action.get("non_empty_timeout", timeout))

            try:
                target = self._resolve_action_target(page, action, credentials)
                if wait_state not in ("attached", "visible"):
                    wait_state = "attached"
                loc = None
                last_wait_error = None
                matched_selector = selector
                for candidate in self._merge_selector_candidates(selector, self._saved_selector_candidates(action)):
                    candidate_loc = target.locator(candidate).first
                    try:
                        await candidate_loc.wait_for(state=wait_state, timeout=timeout)
                        loc = candidate_loc
                        matched_selector = candidate
                        if candidate != selector:
                            try:
                                getattr(self, "_log")(f"🧩 提取选择器回退成功: {candidate}")
                            except Exception:
                                pass
                        break
                    except Exception as candidate_error:
                        last_wait_error = candidate_error

                if loc is None:
                    raise last_wait_error or ValueError(f"无法找到提取目标: {selector}")

                async def extract_once() -> str:
                    # 优先用 Playwright API（更贴近 selector 引擎），失败再回退到 evaluate
                    try:
                        if mode == "textContent":
                            v = await loc.text_content(timeout=timeout)
                            return "" if v is None else str(v)
                        if mode == "innerText":
                            return await loc.inner_text(timeout=timeout)
                    except Exception:
                        pass

                    try:
                        return str(await loc.evaluate(
                            """
                            (el, { mode, attrName }) => {
                              const m = (mode || 'innerText').toString();
                              if (m === 'value') {
                                const v = el && 'value' in el ? el.value : null;
                                return v == null ? '' : String(v);
                              }
                              if (m === 'attribute') {
                                const n = (attrName || '').toString();
                                if (!n) return '';
                                const v = el.getAttribute ? el.getAttribute(n) : null;
                                return v == null ? '' : String(v);
                              }
                              if (m === 'textContent') {
                                const v = el && el.textContent != null ? el.textContent : '';
                                return String(v);
                              }
                              const v = el && el.innerText != null ? el.innerText : (el && el.textContent != null ? el.textContent : '');
                              return String(v);
                            }
                            """,
                            {"mode": mode, "attrName": attr_name},
                        ))
                    except Exception:
                        return ""

                value_text = await extract_once()
                if trim:
                    value_text = value_text.strip()

                if wait_non_empty:
                    deadline = time.time() + max(0, non_empty_timeout) / 1000.0
                    while not value_text and time.time() < deadline:
                        await page.wait_for_timeout(200)
                        value_text = await extract_once()
                        if trim:
                            value_text = value_text.strip()

                save_as = (action.get("save_as") or "").strip() or None
                if save_as:
                    self.context_vars[save_as] = value_text

                if bool(action.get("as_result", False)):
                    label = (action.get("result_label") or "").strip() or "执行结果"
                    extracted_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    page_url = None
                    try:
                        page_url = getattr(page, "url", None)
                    except Exception:
                        page_url = None

                    payload = {
                        "label": label,
                        "value": value_text,
                        "extracted_at": extracted_at,
                        "selector": matched_selector,
                        "mode": mode,
                        "page_url": page_url,
                    }
                    frame_context = self._apply_frame_context({}, action)
                    if frame_context:
                        payload.update(frame_context)

                    # 支持多条结果：追加到数组，同时保留“最后一条”用于快速展示/向后兼容
                    results = self.context_vars.get("__execution_results__")
                    if not isinstance(results, list):
                        results = []
                    results.append(payload)
                    self.context_vars["__execution_results__"] = results
                    self.context_vars["__execution_result__"] = payload
                    try:
                        getattr(self, "_log")(f"📌 {label}（{extracted_at}）：{value_text}")
                    except Exception:
                        pass

            except Exception as e:
                if not optional:
                    raise e

            return page

        return page

    def _assert_navigate_url_allowed(self, url: Any):
        """限制 navigate 的 URL 协议，避免 file://、data: 等危险协议。

        说明：本项目以网页登录自动化为主，navigate 仅允许 http/https。
        """
        if not isinstance(url, str) or not url.strip():
            raise ValueError("navigate.url 必须是非空字符串")

        parsed = urlparse(url.strip())
        if parsed.scheme not in ("http", "https"):
            raise ValueError("navigate 仅支持 http/https URL")

    def _assert_fetch_url_allowed(self, url: Any):
        """限制 api_request 的 URL 协议，避免 file://、data:、javascript: 等危险协议。

        说明：fetch 允许相对路径（scheme 为空），以支持对当前站点发请求。
        """
        if not isinstance(url, str) or not url.strip():
            raise ValueError("api_request.url 必须是非空字符串")

        parsed = urlparse(url.strip())
        if not parsed.scheme and not parsed.netloc:
            return
        assert_public_http_url(url.strip(), label="api_request.url")

    def _resolve_value(self, value: Any, credentials: Dict[str, Any]) -> Any:
        """解析变量值"""
        if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
            var_name = value[2:-1]

            # 从 credentials 中查找
            if var_name in credentials:
                return credentials[var_name]

            # 从上下文变量中查找
            if var_name in self.context_vars:
                return self.context_vars[var_name]

        return value

    def _resolve_template(self, template: Any, credentials: Dict[str, Any]) -> Any:
        """解析字符串模板中的变量插值：支持 'Bearer ${token}' 这种用法。"""
        if not isinstance(template, str):
            return template

        pattern = re.compile(r"\$\{([^}]+)\}")

        def repl(match: re.Match):
            name = match.group(1)
            if name in credentials:
                return str(credentials[name])
            if name in self.context_vars:
                return str(self.context_vars[name])
            # 未知变量保留原样，方便在日志中暴露问题
            return match.group(0)

        return pattern.sub(repl, template)

    def _resolve_obj(self, obj: Any, credentials: Dict[str, Any]) -> Any:
        """递归解析 dict/list/字符串中的变量。"""
        if isinstance(obj, dict):
            return {
                self._resolve_template(k, credentials): self._resolve_obj(v, credentials)
                for k, v in obj.items()
            }
        if isinstance(obj, list):
            return [self._resolve_obj(v, credentials) for v in obj]
        if isinstance(obj, str):
            return self._resolve_template(obj, credentials)
        return obj

    def _extract_from_path(self, data: Any, path: str) -> Any:
        """从嵌套数据中提取值"""
        parts = [p for p in path.split(".") if p]
        current = data
        for part in parts:
            if isinstance(current, dict):
                current = current.get(part)
            elif isinstance(current, list):
                try:
                    idx = int(part)
                except ValueError:
                    return None
                if idx < 0 or idx >= len(current):
                    return None
                current = current[idx]
            else:
                return None
        return current

    def cancel(self):
        """取消执行"""
        self.cancelled = True

    async def _handle_solve_captcha(self, page: Page, action: Dict[str, Any], credentials: Dict[str, Any]) -> None:
        """调用 CaptchaService 识别验证码并写入上下文。"""
        source = action.get("source") or {}
        mode = (source.get("mode") or "dom").strip().lower()
        base64_value: str | None = None
        image_url: str | None = None
        selector = None
        attr_name = None

        if mode == "dom":
            selector = self._resolve_template(source.get("selector"), credentials)
            if not selector:
                raise ValueError("solve_captcha.source.selector 不能为空")
            attr_name = (source.get("attribute") or "src").strip()
            wait_timeout = int(source.get("timeout") or action.get("timeout") or DEFAULT_CAPTCHA_WAIT_TIMEOUT_MS)
            target = self._resolve_action_target(page, source, credentials)
            loc = target.locator(selector).first
            await loc.wait_for(state="visible", timeout=wait_timeout)
            async def capture_screenshot_base64() -> str:
                shot = await loc.screenshot()
                return "data:image/png;base64," + base64.b64encode(shot).decode("ascii")

            if attr_name == "screenshot":
                base64_value = await capture_screenshot_base64()
            else:
                attr_value = await loc.get_attribute(attr_name)
                if not attr_value:
                    raise ValueError("未能获取验证码属性值")
                attr_value = attr_value.strip()
                if attr_value.startswith("data:image"):
                    base64_value = attr_value
                elif attr_value.startswith(("http://", "https://")):
                    image_url = attr_value
                else:
                    base64_value = await capture_screenshot_base64()
        elif mode == "url":
            image_url = self._resolve_template(source.get("url"), credentials)
        elif mode == "context":
            context_key = source.get("context_key") or action.get("context_key")
            if not context_key:
                raise ValueError("solve_captcha.source.context_key 不能为空")
            value = self.context_vars.get(context_key)
            if isinstance(value, str) and value:
                if value.startswith("http"):
                    image_url = value
                else:
                    base64_value = value
            else:
                raise ValueError(f"上下文 {context_key} 为空，无法识别验证码")
        else:
            raise ValueError(f"不支持的验证码 source.mode: {mode}")

        if not base64_value and not image_url:
            raise ValueError("solve_captcha 无法获取验证码内容")

        try:
            site_id = int(self.context_vars.get("__site_id__") or 0)
        except Exception:
            site_id = 0

        metadata = CaptchaMetadata(
            captcha_type=action.get("captcha_type") or source.get("captcha_type"),
            width=source.get("width"),
            height=source.get("height"),
            dom_hints={k: v for k, v in {"selector": selector, "attribute": attr_name}.items() if v},
            site_id=site_id,
            action_id=action.get("id"),
        )

        req = CaptchaSolveRequest(
            base64=base64_value,
            image_url=image_url,
            metadata=metadata,
            preferred_strategy=action.get("strategy_id"),
            fallback_strategies=action.get("fallback_strategies") or [],
            allow_manual=bool(action.get("allow_manual")),
        )

        service = get_captcha_service()
        try:
            response = await service.solve(req)
        except CaptchaSolveError as exc:
            raise ValueError(f"验证码识别失败：{'; '.join(exc.errors)}") from exc

        if not response.success:
            if response.error == "require_manual_input" and response.task_id:
                self.context_vars["__captcha_manual_task__"] = response.task_id
                try:
                    getattr(self, "_log")(f"📝 验证码等待人工输入（任务 #{response.task_id}）")
                except Exception:
                    pass
            raise ValueError(f"验证码识别失败：{response.error or 'unknown'}")

        save_key = (action.get("save_as") or "captcha_text").strip() or "captcha_text"
        log = getattr(self, "_log", lambda message: None)
        used_strategy = getattr(response, "used_strategy", None) or action.get("strategy_id") or "unknown"
        if response.result_text is not None:
            self.context_vars[save_key] = response.result_text
            log(f"🔐 验证码识别成功，策略: {used_strategy}，已写入 {save_key}")
            log(f"🧩 验证码识别结果:\n{response.result_text}")
        elif response.click_points is not None:
            points = [point.model_dump() for point in response.click_points]
            self.context_vars[save_key] = points
            log(f"🔐 验证码识别成功，策略: {used_strategy}，已写入 {save_key}")
            log(f"🧩 验证码点击点:\n{json.dumps(points, ensure_ascii=False)}")
        elif response.slider_offset is not None:
            self.context_vars[save_key] = response.slider_offset
            log(f"🔐 验证码识别成功，策略: {used_strategy}，已写入 {save_key}")
            log(f"🧩 验证码滑块偏移: {response.slider_offset}")


def register_executor(site_id: int, executor: ActionExecutor):
    """注册执行器"""
    _running_executors[site_id].append(executor)


def unregister_executor(site_id: int, executor: ActionExecutor | None = None):
    """注销执行器（支持并发：按实例移除）"""
    executors = _running_executors.get(site_id)
    if not executors:
        return

    if executor is None:
        executors.clear()
    else:
        try:
            executors.remove(executor)
        except ValueError:
            pass

    if not executors:
        del _running_executors[site_id]


def get_pick_test_executor(site_id: int) -> ActionExecutor | None:
    """获取当前站点可用于拾取动作即时测试的执行器。"""
    executors = _running_executors.get(site_id)
    if not executors:
        return None
    for executor in reversed(list(executors)):
        if getattr(executor, "_pick_test_enabled", False):
            return executor
    return None


def cancel_execution(site_id: int) -> bool:
    """取消指定网站的执行"""
    executors = _running_executors.get(site_id)
    if not executors:
        return False
    for executor in list(executors):
        executor.cancel()
    return True
