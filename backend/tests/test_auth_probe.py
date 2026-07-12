from app.core import auth_probe
from app.core.auth_probe import probe_auth_capabilities, probe_browser_persistence_capabilities


def test_probe_detects_oauth_from_well_known_document():
    result = probe_auth_capabilities(
        "https://example.com/login",
        fetch_text=lambda _url: '{"authorization_endpoint":"https://example.com/oauth/authorize","token_endpoint":"https://example.com/oauth/token"}',
    )

    assert result["supports_oauth2"] is True
    assert result["recommended_method"] == "oauth2"
    assert any("OAuth" in item for item in result["evidence"])


def test_probe_detects_api_key_from_page_content():
    result = probe_auth_capabilities(
        "https://example.com/docs",
        fetch_text=lambda _url: "Use the X-API-Key header when calling this API.",
    )

    assert result["supports_api_key"] is True
    assert result["recommended_method"] == "api_key"


def test_probe_falls_back_to_storage_state_for_ordinary_web_login():
    result = probe_auth_capabilities(
        "https://example.com/login",
        fetch_text=lambda _url: "<form><input type='password'></form>",
    )

    assert result["has_official_api"] is False
    assert result["supports_storage_state"] is True
    assert result["needs_user_login"] is True
    assert result["recommended_method"] == "storage_state"


def test_browser_persistence_probe_verifies_storage_state_directory(monkeypatch, tmp_path):
    monkeypatch.setattr(auth_probe.settings, "ARTIFACTS_DIR", str(tmp_path))

    result = probe_browser_persistence_capabilities()

    assert result["supports_storage_state"] is True
    assert result["supports_browser_profile"] is False
    assert any("Storage State" in item for item in result["evidence"])
    assert not list((tmp_path / "auth-state").glob(".probe-*"))


def test_probe_stops_fetching_candidates_after_total_timeout():
    calls = []

    def fetch_text(url: str) -> str:
        calls.append(url)
        return ""

    def monotonic() -> float:
        return len(calls) * 3.0

    result = probe_auth_capabilities(
        "https://example.com/login",
        fetch_text=fetch_text,
        max_duration_seconds=4,
        monotonic=monotonic,
    )

    assert len(calls) == 2
    assert any("超时" in item for item in result["evidence"])
