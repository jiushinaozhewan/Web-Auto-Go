"""通用应用设置（AppSetting）读写服务。

集中管理简单的全局开关型设置，作为读写的单一真相源，避免各处各写一套
AppSetting 解析逻辑（DRY）。当前管理：

- ``allow_eval``：是否允许执行脚本(eval)动作，缺省关闭（发布安全默认）。
- ``browser_channel``：自动化使用的浏览器通道（auto|chrome|msedge|chromium），缺省 auto。

存储约定：bool 型 value 存 ``{"enabled": bool}``，string 型存 ``{"value": str}``
（与 AppSetting.value 默认 dict 一致）。读取兼容历史/异常形态（裸 bool、字符串），
异常时回落默认值。
"""
from __future__ import annotations

from typing import Any, Dict

from sqlalchemy.orm import Session

from app.models.site import AppSetting

ALLOW_EVAL_KEY = "allow_eval"
DEFAULT_ALLOW_EVAL = False

BROWSER_CHANNEL_KEY = "browser_channel"
DEFAULT_BROWSER_CHANNEL = "auto"
VALID_BROWSER_CHANNELS = ("auto", "chrome", "msedge", "chromium")


def _coerce_bool(value: Any, default: bool) -> bool:
    """把 AppSetting.value 兼容地解析为 bool。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, dict):
        inner = value.get("enabled", value.get("value"))
        if isinstance(inner, bool):
            return inner
        return default
    if isinstance(value, str):
        return value.strip().lower() not in ("false", "0", "no", "off", "")
    if value is None:
        return default
    return bool(value)


def _get_bool_setting(db: Session, key: str, default: bool) -> bool:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    if row is None:
        return default
    return _coerce_bool(row.value, default)


def _set_bool_setting(db: Session, key: str, enabled: bool) -> bool:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    payload = {"enabled": bool(enabled)}
    if row is None:
        row = AppSetting(key=key, value=payload)
        db.add(row)
    else:
        row.value = payload
    db.commit()
    db.refresh(row)
    return bool(enabled)


def get_allow_eval(db: Session) -> bool:
    return _get_bool_setting(db, ALLOW_EVAL_KEY, DEFAULT_ALLOW_EVAL)


def set_allow_eval(db: Session, enabled: bool) -> bool:
    return _set_bool_setting(db, ALLOW_EVAL_KEY, enabled)


def _coerce_channel(value: Any) -> str | None:
    """把 AppSetting.value 兼容解析为合法通道字符串；无法识别时返回 None。"""
    raw: Any = value
    if isinstance(value, dict):
        raw = value.get("value", value.get("channel"))
    if not isinstance(raw, str):
        return None
    channel = raw.strip().lower()
    return channel if channel in VALID_BROWSER_CHANNELS else None


def get_browser_channel_setting(db: Session) -> str | None:
    """读取全局浏览器通道设置（Optional）。

    未显式配置（无行 / 非法值）时返回 ``None``，交由上层回落到静态 config 默认，
    以保持既有部署行为不变。
    """
    row = db.query(AppSetting).filter(AppSetting.key == BROWSER_CHANNEL_KEY).first()
    if row is None:
        return None
    return _coerce_channel(row.value)


def get_browser_channel(db: Session) -> str:
    """读取全局浏览器通道（带默认，供 API / UI 显示具体值）。"""
    return get_browser_channel_setting(db) or DEFAULT_BROWSER_CHANNEL


def set_browser_channel(db: Session, channel: str) -> str:
    """写入全局浏览器通道；非法值回落默认。"""
    normalized = str(channel or "").strip().lower()
    if normalized not in VALID_BROWSER_CHANNELS:
        normalized = DEFAULT_BROWSER_CHANNEL
    row = db.query(AppSetting).filter(AppSetting.key == BROWSER_CHANNEL_KEY).first()
    payload = {"value": normalized}
    if row is None:
        row = AppSetting(key=BROWSER_CHANNEL_KEY, value=payload)
        db.add(row)
    else:
        row.value = payload
    db.commit()
    db.refresh(row)
    return normalized


def get_app_settings(db: Session) -> Dict[str, Any]:
    """返回全部通用应用设置（供 API 读取）。"""
    return {
        "allow_eval": get_allow_eval(db),
        "browser_channel": get_browser_channel(db),
    }


def update_app_settings(
    db: Session,
    allow_eval: bool | None = None,
    browser_channel: str | None = None,
) -> Dict[str, Any]:
    """更新通用应用设置；仅更新显式传入的字段。"""
    if allow_eval is not None:
        set_allow_eval(db, allow_eval)
    if browser_channel is not None:
        set_browser_channel(db, browser_channel)
    return get_app_settings(db)
