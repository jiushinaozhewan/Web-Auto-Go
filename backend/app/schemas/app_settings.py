"""通用应用设置的请求/响应模型。"""
from __future__ import annotations

from pydantic import BaseModel


class AppSettingsResponse(BaseModel):
    allow_eval: bool
    browser_channel: str


class AppSettingsUpdateRequest(BaseModel):
    allow_eval: bool | None = None
    browser_channel: str | None = None
