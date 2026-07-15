from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict

from sqlalchemy.orm import Session

from app.core.credentials_crypto import decrypt_credentials, encrypt_credentials
from app.models.site import AppSetting
from app.schemas.ai_settings import (
    AIModelProfile,
    AIModelProfileUpdate,
    AISettingsResponse,
    AISettingsUpdateRequest,
)

AI_SETTINGS_KEY = "ai_model_profiles"

DEFAULT_AI_PROFILES: Dict[str, Dict[str, Any]] = {
    "local": {
        "id": "local",
        "label": "本地模型",
        "description": "适合本机 Ollama、LM Studio 或内网 OpenAI-compatible 服务。",
        "enabled": False,
        "model_name": "",
        "api_base_url": "http://127.0.0.1:11434/v1",
        "token_limit_total": None,
        "token_used_total": 0,
    },
    "online_light": {
        "id": "online_light",
        "label": "联网轻量级模型",
        "description": "适合低成本文本理解、摘要、分类、字段整理等自动化动作。",
        "enabled": False,
        "model_name": "",
        "api_base_url": "",
        "token_limit_total": None,
        "token_used_total": 0,
    },
    "online_multimodal": {
        "id": "online_multimodal",
        "label": "联网多模态模型",
        "description": "预留给需要图片、页面截图或更强推理能力的模型档案。",
        "enabled": False,
        "model_name": "",
        "api_base_url": "",
        "token_limit_total": None,
        "token_used_total": 0,
    },
}


def _default_payload() -> Dict[str, Any]:
    return {"profiles": deepcopy(DEFAULT_AI_PROFILES)}


def _setting_row(db: Session) -> AppSetting:
    row = db.query(AppSetting).filter(AppSetting.key == AI_SETTINGS_KEY).first()
    if row is not None:
        return row

    row = AppSetting(key=AI_SETTINGS_KEY, value=_default_payload())
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _coerce_payload(value: Any) -> Dict[str, Any]:
    payload = value if isinstance(value, dict) else {}
    raw_profiles = payload.get("profiles") if isinstance(payload.get("profiles"), dict) else {}
    profiles = deepcopy(DEFAULT_AI_PROFILES)
    for profile_id, defaults in DEFAULT_AI_PROFILES.items():
        current = raw_profiles.get(profile_id)
        if isinstance(current, dict):
            merged = {**defaults, **current, "id": profile_id}
            merged["token_used_total"] = max(0, int(merged.get("token_used_total") or 0))
            profiles[profile_id] = merged
    return {"profiles": profiles}


def _decrypt_api_key(profile: Dict[str, Any]) -> str:
    encrypted = profile.get("api_key_enc")
    if not encrypted:
        return ""
    return str(decrypt_credentials(encrypted).get("api_key") or "")


def _public_profile(profile: Dict[str, Any]) -> AIModelProfile:
    api_key = _decrypt_api_key(profile)
    return AIModelProfile(
        id=profile["id"],
        label=profile.get("label") or DEFAULT_AI_PROFILES[profile["id"]]["label"],
        description=profile.get("description") or "",
        enabled=bool(profile.get("enabled", False)),
        model_name=str(profile.get("model_name") or ""),
        api_base_url=str(profile.get("api_base_url") or ""),
        api_key="",
        has_api_key=bool(api_key),
        token_limit_total=profile.get("token_limit_total"),
        token_used_total=max(0, int(profile.get("token_used_total") or 0)),
    )


def get_ai_settings(db: Session) -> AISettingsResponse:
    row = _setting_row(db)
    payload = _coerce_payload(row.value)
    return AISettingsResponse(
        profiles=[_public_profile(payload["profiles"][profile_id]) for profile_id in DEFAULT_AI_PROFILES]
    )


def update_ai_settings(db: Session, request: AISettingsUpdateRequest) -> AISettingsResponse:
    row = _setting_row(db)
    payload = _coerce_payload(row.value)
    profiles = payload["profiles"]

    for incoming in request.profiles:
        current = profiles[incoming.id]
        updated = {
            **current,
            "enabled": incoming.enabled,
            "model_name": incoming.model_name.strip(),
            "api_base_url": incoming.api_base_url.strip(),
            "token_limit_total": incoming.token_limit_total,
        }
        if incoming.api_key is not None and incoming.api_key.strip():
            updated["api_key_enc"] = encrypt_credentials({"api_key": incoming.api_key.strip()})
        profiles[incoming.id] = updated

    row.value = {"profiles": profiles}
    db.add(row)
    db.commit()
    db.refresh(row)
    return get_ai_settings(db)


def reset_ai_usage(db: Session, profile_id: str) -> int:
    if profile_id not in DEFAULT_AI_PROFILES:
        raise ValueError("未知 AI 模型配置")

    row = _setting_row(db)
    payload = _coerce_payload(row.value)
    payload["profiles"][profile_id]["token_used_total"] = 0
    row.value = payload
    db.add(row)
    db.commit()
    return 0


def get_ai_profile_for_execution(db: Session, profile_id: str) -> Dict[str, Any]:
    if profile_id not in DEFAULT_AI_PROFILES:
        raise ValueError("未知 AI 模型配置")

    row = _setting_row(db)
    payload = _coerce_payload(row.value)
    profile = deepcopy(payload["profiles"][profile_id])
    profile["api_key"] = _decrypt_api_key(profile)
    return profile


def add_ai_usage(db: Session, profile_id: str, used_tokens: int) -> int:
    if profile_id not in DEFAULT_AI_PROFILES or used_tokens <= 0:
        return 0

    row = _setting_row(db)
    payload = _coerce_payload(row.value)
    profile = payload["profiles"][profile_id]
    next_total = max(0, int(profile.get("token_used_total") or 0)) + int(used_tokens)
    profile["token_used_total"] = next_total
    row.value = payload
    db.add(row)
    db.commit()
    return next_total
