import ipaddress
import socket
from urllib.parse import urlparse

from app.core.config import settings


class UnsafeUrlError(ValueError):
    pass


def _is_public_address(host: str) -> bool:
    try:
        return ipaddress.ip_address(host.strip("[]")).is_global
    except ValueError:
        return False


def _resolve_host_addresses(host: str) -> set[str]:
    try:
        return {item[4][0] for item in socket.getaddrinfo(host, None)}
    except socket.gaierror as exc:
        raise UnsafeUrlError("无法解析 URL 主机") from exc


def assert_public_http_url(url: str, *, allow_relative: bool = False, label: str = "url") -> None:
    """限制服务端/动作发起的 HTTP URL，避免探测内网、环回或云元数据地址。"""
    if not isinstance(url, str) or not url.strip():
        raise UnsafeUrlError(f"{label} 必须是非空字符串")

    parsed = urlparse(url.strip())
    if allow_relative and not parsed.scheme and not parsed.netloc:
        return

    if parsed.scheme not in ("http", "https"):
        raise UnsafeUrlError(f"{label} 仅支持 http/https URL")
    if not parsed.hostname:
        raise UnsafeUrlError(f"{label} 必须包含有效主机")

    if settings.ALLOW_PRIVATE_NETWORK_FETCHES:
        return

    host = parsed.hostname.strip("[]")
    addresses = {host} if _is_public_address(host) else _resolve_host_addresses(host)
    if not addresses or any(not _is_public_address(address) for address in addresses):
        raise UnsafeUrlError(f"{label} 不允许访问本机、内网、链路本地或保留地址")
