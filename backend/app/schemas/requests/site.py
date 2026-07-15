"""
站点相关的请求 Schema
"""
from typing import Literal, Optional, List, Dict, Any
from pydantic import BaseModel, ConfigDict, Field, field_validator


class SiteCreateRequest(BaseModel):
    """创建站点请求"""
    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(..., min_length=1, max_length=100, description="站点名称")
    url: str = Field(..., min_length=1, description="站点 URL")
    login_method: str = Field(default="credentials", description="认证方式")
    credentials: Dict[str, Any] = Field(default_factory=dict, description="登录凭证")
    actions: List[Dict[str, Any]] = Field(default_factory=list, description="动作配置")
    enabled: bool = Field(default=True, description="是否启用")
    keep_logged_in: bool = Field(default=False, description="是否保持登录")
    schedule_type: Literal["daily", "interval", "once"] = Field(
        default="daily",
        description="定时执行类型：daily 每天，interval 间隔，once 指定日期一次",
    )
    schedule_time: str = Field(
        default="06:00",
        alias="schedule",
        pattern=r"^([01]\d|2[0-3]):[0-5]\d$",
        description="定时执行时间/间隔起点，格式 HH:mm",
    )
    schedule_interval_minutes: Optional[int] = Field(default=None, ge=1, le=1440)
    schedule_date: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    preferred_captcha_strategy_id: Optional[str] = Field(default=None, max_length=100)
    auth_check_url: Optional[str] = Field(default=None, max_length=500)
    auth_success_selector: Optional[str] = Field(default=None, max_length=1000)
    auth_failure_selector: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("url")
    @classmethod
    def validate_url(cls, v: str) -> str:
        """验证 URL 格式"""
        if not v.startswith(("http://", "https://")):
            raise ValueError("URL must start with http:// or https://")
        return v


class SiteUpdateRequest(BaseModel):
    """更新站点请求"""
    model_config = ConfigDict(populate_by_name=True)

    name: Optional[str] = Field(None, min_length=1, max_length=100)
    url: Optional[str] = Field(None, min_length=1)
    login_method: Optional[str] = None
    credentials: Optional[Dict[str, Any]] = None
    actions: Optional[List[Dict[str, Any]]] = None
    enabled: Optional[bool] = None
    keep_logged_in: Optional[bool] = None
    schedule_type: Optional[Literal["daily", "interval", "once"]] = None
    schedule_time: Optional[str] = Field(
        default=None,
        alias="schedule",
        pattern=r"^([01]\d|2[0-3]):[0-5]\d$",
    )
    schedule_interval_minutes: Optional[int] = Field(default=None, ge=1, le=1440)
    schedule_date: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    preferred_captcha_strategy_id: Optional[str] = Field(default=None, max_length=100)
    auth_check_url: Optional[str] = Field(default=None, max_length=500)
    auth_success_selector: Optional[str] = Field(default=None, max_length=1000)
    auth_failure_selector: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("url")
    @classmethod
    def validate_url(cls, v: Optional[str]) -> Optional[str]:
        """验证 URL 格式"""
        if v and not v.startswith(("http://", "https://")):
            raise ValueError("URL must start with http:// or https://")
        return v
