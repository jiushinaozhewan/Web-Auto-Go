import base64
import hashlib
import json
import os
import secrets
from typing import Any, Dict

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings

_ENC_MARKER_KEY = "__enc__"
_DEFAULT_SECRET_KEY = "your-secret-key-change-in-production"


def _derive_fernet(key_source: str) -> Fernet:
    digest = hashlib.sha256(key_source.encode("utf-8")).digest()
    key = base64.urlsafe_b64encode(digest)
    return Fernet(key)


def _read_or_create_local_key() -> str:
    key_path = os.path.abspath(settings.CREDENTIALS_ENCRYPTION_KEY_FILE)
    try:
        if os.path.isfile(key_path):
            with open(key_path, "r", encoding="utf-8") as file:
                existing = file.read().strip()
            if existing:
                return existing

        os.makedirs(os.path.dirname(key_path) or ".", exist_ok=True)
        generated = secrets.token_urlsafe(48)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        try:
            fd = os.open(key_path, flags, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write(generated)
        except FileExistsError:
            with open(key_path, "r", encoding="utf-8") as file:
                existing = file.read().strip()
            if existing:
                return existing
            raise
        return generated
    except OSError as exc:
        raise RuntimeError(f"无法读取或生成凭证加密密钥文件: {key_path}") from exc


def _current_key_source() -> str:
    configured = (settings.CREDENTIALS_ENCRYPTION_KEY or "").strip()
    if configured:
        return configured
    return _read_or_create_local_key()


def _legacy_key_sources() -> list[str]:
    current = _current_key_source()
    candidates = [
        (settings.SECRET_KEY or "").strip(),
        _DEFAULT_SECRET_KEY,
    ]
    return [item for item in dict.fromkeys(candidates) if item and item != current]


def _get_fernet() -> Fernet:
    # Fernet key: 32-byte urlsafe base64-encoded
    return _derive_fernet(_current_key_source())


def _decrypt_with_key_info(value: Any) -> tuple[Dict[str, Any], bool]:
    if value is None:
        return {}, False
    if not is_encrypted_credentials(value):
        return (value if isinstance(value, dict) else {}), False

    token = value.get(_ENC_MARKER_KEY)
    if not isinstance(token, str):
        return {}, False

    for index, fernet in enumerate([_get_fernet(), *[_derive_fernet(key) for key in _legacy_key_sources()]]):
        try:
            plaintext = fernet.decrypt(token.encode("utf-8"))
            decoded = json.loads(plaintext.decode("utf-8"))
            return (decoded if isinstance(decoded, dict) else {}), index > 0
        except (InvalidToken, ValueError, json.JSONDecodeError):
            continue
    return {}, False


def is_encrypted_credentials(value: Any) -> bool:
    return isinstance(value, dict) and _ENC_MARKER_KEY in value and isinstance(value.get(_ENC_MARKER_KEY), str)


def encrypt_credentials(value: Any) -> Dict[str, str]:
    """把 credentials(dict) 加密为 {"__enc__": token}，用于落库。"""
    if value is None:
        return {}
    if is_encrypted_credentials(value):
        return value  # type: ignore[return-value]
    if not isinstance(value, dict):
        raise ValueError("credentials 必须是 dict")

    plaintext = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    token = _get_fernet().encrypt(plaintext).decode("utf-8")
    return {_ENC_MARKER_KEY: token}


def decrypt_credentials(value: Any) -> Dict[str, Any]:
    """把落库的 credentials 解密为 dict；兼容历史明文（直接返回）。"""
    # key 变更/数据损坏等情况下，不抛出导致接口全挂；返回空 dict 并让上层按需提示
    return _decrypt_with_key_info(value)[0]


def credentials_need_rotation(value: Any) -> bool:
    """判断凭证是否需要用当前本机密钥重加密。"""
    if isinstance(value, dict) and value and not is_encrypted_credentials(value):
        return True
    if not is_encrypted_credentials(value):
        return False
    decoded, used_legacy_key = _decrypt_with_key_info(value)
    return bool(decoded) and used_legacy_key
