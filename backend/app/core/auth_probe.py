import json
import os
import re
import time
import urllib.request
import uuid
from typing import Callable
from urllib.parse import urlparse, urlunparse

from app.core.config import settings
from app.core.url_safety import assert_public_http_url


FetchText = Callable[[str], str]

OAUTH_PATTERN = re.compile(r"\boauth\b|openid|authorization_endpoint|token_endpoint|/authorize\b|/token\b", re.I)
API_KEY_PATTERN = re.compile(r"api[-_ ]?key|apikey|x-api-key|access[-_ ]?key", re.I)
OFFICIAL_API_PATTERN = re.compile(r"\bopenapi\b|\bswagger\b|\"paths\"\s*:", re.I)


def _origin_for_url(url: str) -> str:
    parsed = urlparse(url)
    return urlunparse((parsed.scheme, parsed.netloc, "", "", "", "")).rstrip("/")


def _default_fetch_text(url: str) -> str:
    assert_public_http_url(url, label="auth_probe.url")
    request = urllib.request.Request(url, headers={"User-Agent": "AutoRunAuthProbe/1.0"})
    with urllib.request.urlopen(request, timeout=5) as response:
        content_type = response.headers.get("content-type", "")
        if "text" not in content_type and "json" not in content_type and "html" not in content_type:
            return ""
        raw = response.read(200_000)
    return raw.decode("utf-8", errors="ignore")


def _candidate_urls(url: str) -> list[str]:
    origin = _origin_for_url(url)
    candidates = [url]
    if origin:
        candidates.extend(
            [
                f"{origin}/.well-known/openid-configuration",
                f"{origin}/openapi.json",
                f"{origin}/swagger.json",
                f"{origin}/api-docs",
            ]
        )
    return list(dict.fromkeys(candidates))


def _select_recommended_method(
    *,
    has_official_api: bool,
    supports_oauth2: bool,
    supports_api_key: bool,
    supports_storage_state: bool,
) -> str:
    if supports_oauth2:
        return "oauth2"
    if supports_api_key:
        return "api_key"
    if has_official_api:
        return "official_api"
    if supports_storage_state:
        return "storage_state"
    return "credentials"


def probe_browser_persistence_capabilities() -> dict:
    """探测后端本机是否能保存 Playwright Storage State。"""
    state_dir = os.path.join(settings.ARTIFACTS_DIR, "auth-state")
    probe_path = os.path.join(state_dir, f".probe-{uuid.uuid4().hex}.storage-state.json")
    evidence: list[str] = []
    supports_storage_state = False

    try:
        os.makedirs(state_dir, exist_ok=True)
        with open(probe_path, "w", encoding="utf-8") as file:
            json.dump({"cookies": [], "origins": []}, file)
        with open(probe_path, "r", encoding="utf-8") as file:
            json.load(file)
        supports_storage_state = True
        evidence.append("后端已验证 Storage State 目录可写。")
    except Exception:
        evidence.append("后端暂不能写入 Storage State 目录。")
    finally:
        try:
            if os.path.exists(probe_path):
                os.remove(probe_path)
        except Exception:
            pass

    return {
        "supports_browser_profile": False,
        "supports_storage_state": supports_storage_state,
        "evidence": evidence,
    }


def probe_auth_capabilities(
    url: str,
    fetch_text: FetchText | None = None,
    max_duration_seconds: float = 8.0,
    monotonic: Callable[[], float] | None = None,
) -> dict:
    normalized_url = (url or "").strip()
    lower_url = normalized_url.lower()
    fetch = fetch_text or _default_fetch_text
    now = monotonic or time.monotonic
    started_at = now()
    evidence: list[str] = []
    sampled_text = ""
    timed_out = False
    can_fetch_remote = True

    if fetch_text is None:
        try:
            assert_public_http_url(normalized_url, label="认证探测 URL")
        except ValueError as exc:
            can_fetch_remote = False
            evidence.append(f"{exc}，已跳过服务端网页探测。")

    if can_fetch_remote:
        for candidate in _candidate_urls(normalized_url):
            if now() - started_at >= max_duration_seconds:
                timed_out = True
                break
            try:
                text = fetch(candidate) or ""
            except Exception:
                continue
            if text:
                sampled_text += "\n" + text[:50_000]

    combined = f"{lower_url}\n{sampled_text}"
    has_official_api = bool(
        re.search(r"^https?://api\.", lower_url)
        or re.search(r"/api(/|$)", lower_url)
        or OFFICIAL_API_PATTERN.search(combined)
    )
    supports_oauth2 = bool(OAUTH_PATTERN.search(combined))
    supports_api_key = bool(API_KEY_PATTERN.search(combined))
    browser_capabilities = probe_browser_persistence_capabilities()
    supports_storage_state = (
        normalized_url.startswith(("http://", "https://"))
        and bool(browser_capabilities["supports_storage_state"])
    )
    needs_user_login = supports_storage_state and not (supports_oauth2 or supports_api_key)

    if has_official_api:
        evidence.append("检测到官方 API / OpenAPI / Swagger 线索。")
    if supports_oauth2:
        evidence.append("检测到 OAuth/OpenID/authorize/token 线索。")
    if supports_api_key:
        evidence.append("检测到 API Key 线索。")
    if supports_storage_state:
        evidence.append("可使用 Playwright Storage State 做网页登录态验证。")
    if needs_user_login:
        evidence.append("仍需要用户手动登录一次来确认登录态能否保存。")
    if timed_out:
        evidence.append("轻量认证探测达到总超时限制，已停止继续探测。")
    evidence.extend(browser_capabilities["evidence"])

    recommended_method = _select_recommended_method(
        has_official_api=has_official_api,
        supports_oauth2=supports_oauth2,
        supports_api_key=supports_api_key,
        supports_storage_state=supports_storage_state,
    )
    confidence = "medium" if recommended_method in {"oauth2", "api_key", "storage_state"} else "low"

    return {
        "url": normalized_url,
        "has_official_api": has_official_api,
        "supports_oauth2": supports_oauth2,
        "supports_api_key": supports_api_key,
        "supports_browser_profile": False,
        "supports_storage_state": supports_storage_state,
        "needs_user_login": needs_user_login,
        "confidence": confidence,
        "evidence": evidence,
        "recommended_method": recommended_method,
    }
