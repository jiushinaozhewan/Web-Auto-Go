from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, model_validator


class CaptchaMetadata(BaseModel):
    """附加上下文：帮助策略识别验证码类型并记录来源。"""

    captcha_type: Optional[str] = None
    width: Optional[int] = Field(default=None, ge=1, le=10000)
    height: Optional[int] = Field(default=None, ge=1, le=10000)
    dom_hints: Dict[str, str] = Field(default_factory=dict)
    site_id: int
    action_id: Optional[int] = None


class CaptchaSolveRequest(BaseModel):
    """统一请求：支持 base64 / URL / 上文任意组合。"""

    base64: Optional[str] = None
    image_url: Optional[str] = None
    metadata: CaptchaMetadata
    preferred_strategy: Optional[str] = None
    fallback_strategies: List[str] = Field(default_factory=list)
    allow_manual: bool = False

    @model_validator(mode="after")
    def _ensure_payload(self) -> "CaptchaSolveRequest":
        errors: list[str] = []
        if not (self.base64 or self.image_url):
            errors.append("captcha 请求必须至少包含 base64 或 image_url")
        if not self.preferred_strategy and not self.fallback_strategies:
            errors.append("必须指定主策略或备用策略")
        if errors:
            raise ValueError("; ".join(errors))
        return self


class CaptchaPoint(BaseModel):
    x: float
    y: float


class CaptchaSolveResponse(BaseModel):
    success: bool
    used_strategy: str
    result_text: Optional[str] = None
    click_points: Optional[List[CaptchaPoint]] = None
    slider_offset: Optional[float] = None
    error: Optional[str] = None
    task_id: Optional[int] = None


class CaptchaStrategyInfo(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    supported_types: List[str] = Field(default_factory=list)


class CaptchaManualTaskSchema(BaseModel):
    id: int
    site_id: int
    strategies: List[str]
    status: str
    image_base64: Optional[str] = None
    image_url: Optional[str] = None
    result_text: Optional[str] = None
    error_message: Optional[str] = None
    payload: Dict[str, object] = Field(default_factory=dict)
    created_at: datetime
    resolved_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class CaptchaManualSolveRequest(BaseModel):
    result_text: str = Field(min_length=1, max_length=500)
