import pytest

from app.core import url_safety


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8000/api",
        "http://localhost:8000/api",
        "http://169.254.169.254/latest/meta-data",
        "file:///etc/passwd",
    ],
)
def test_assert_public_http_url_rejects_unsafe_targets(monkeypatch, url):
    monkeypatch.setattr(url_safety.settings, "ALLOW_PRIVATE_NETWORK_FETCHES", False)

    with pytest.raises(ValueError):
        url_safety.assert_public_http_url(url)


def test_assert_public_http_url_allows_relative_when_requested(monkeypatch):
    monkeypatch.setattr(url_safety.settings, "ALLOW_PRIVATE_NETWORK_FETCHES", False)

    url_safety.assert_public_http_url("/api/current-site", allow_relative=True)
