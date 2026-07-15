from pydantic import BaseModel, Field, field_validator
from typing import Literal, Optional, List, Dict, Any
from datetime import datetime

class ActionSchema(BaseModel):
    type: str
    selector: Optional[str] = None
    value: Optional[str] = None
    url: Optional[str] = None
    duration: Optional[int] = None
    condition: Optional[str] = None
    timeout: Optional[int] = None
    optional: Optional[bool] = False
    source: Optional[Dict[str, Any]] = None
    strategy_id: Optional[str] = None
    fallback_strategies: Optional[List[str]] = None
    save_as: Optional[str] = None
    allow_manual: Optional[bool] = None

class SiteBase(BaseModel):
    name: str
    url: str
    enabled: bool = True
    keep_logged_in: bool = False
    login_method: str
    schedule_type: Literal["daily", "interval", "once"] = "daily"
    schedule_time: str = Field(default="06:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    schedule_interval_minutes: Optional[int] = Field(default=None, ge=1, le=1440)
    schedule_date: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    preferred_captcha_strategy_id: Optional[str] = Field(default=None, max_length=100)
    auth_check_url: Optional[str] = Field(default=None, max_length=500)
    auth_success_selector: Optional[str] = Field(default=None, max_length=1000)
    auth_failure_selector: Optional[str] = Field(default=None, max_length=1000)
    credentials: Dict[str, Any] = Field(default_factory=dict)
    actions: List[Dict[str, Any]] = Field(default_factory=list)
    loop_count: int = Field(default=1, ge=1, le=100)  # 动作循环次数，1-100
    action_interval_ms: int = Field(default=0, ge=0, le=600000)  # 动作执行间隔（毫秒），0-600000

    @field_validator("schedule_type", mode="before")
    @classmethod
    def default_schedule_type(cls, value: str | None) -> str:
        return value or "daily"

class SiteCreate(SiteBase):
    pass

class SiteUpdate(BaseModel):
    name: Optional[str] = None
    url: Optional[str] = None
    enabled: Optional[bool] = None
    keep_logged_in: Optional[bool] = None
    login_method: Optional[str] = None
    schedule_type: Optional[Literal["daily", "interval", "once"]] = None
    schedule_time: Optional[str] = None
    schedule_interval_minutes: Optional[int] = Field(default=None, ge=1, le=1440)
    schedule_date: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    preferred_captcha_strategy_id: Optional[str] = Field(default=None, max_length=100)
    auth_check_url: Optional[str] = Field(default=None, max_length=500)
    auth_success_selector: Optional[str] = Field(default=None, max_length=1000)
    auth_failure_selector: Optional[str] = Field(default=None, max_length=1000)
    credentials: Optional[Dict[str, Any]] = None
    actions: Optional[List[Dict[str, Any]]] = None
    loop_count: Optional[int] = Field(default=None, ge=1, le=100)
    action_interval_ms: Optional[int] = Field(default=None, ge=0, le=600000)

class SiteResponse(SiteBase):
    id: int
    created_at: datetime
    updated_at: Optional[datetime] = None
    has_credentials: bool = False
    auth_state_status: Optional[Dict[str, Any]] = None

    class Config:
        from_attributes = True


class SiteScriptData(BaseModel):
    """可跨用户迁移的站点脚本配置，不包含账号密码等凭据。"""

    name: str
    url: str
    enabled: bool = True
    keep_logged_in: bool = False
    login_method: str
    schedule_type: Literal["daily", "interval", "once"] = "daily"
    schedule_time: str = Field(default="06:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    schedule_interval_minutes: Optional[int] = Field(default=None, ge=1, le=1440)
    schedule_date: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    preferred_captcha_strategy_id: Optional[str] = Field(default=None, max_length=100)
    auth_check_url: Optional[str] = Field(default=None, max_length=500)
    auth_success_selector: Optional[str] = Field(default=None, max_length=1000)
    auth_failure_selector: Optional[str] = Field(default=None, max_length=1000)
    actions: List[Dict[str, Any]] = Field(default_factory=list)
    loop_count: int = Field(default=1, ge=1, le=100)
    action_interval_ms: int = Field(default=0, ge=0, le=600000)


class SiteScriptExport(BaseModel):
    type: str = "auto-login-v2.site-script"
    version: int = 1
    exported_at: datetime
    site: SiteScriptData


class SiteScriptImportRequest(BaseModel):
    type: str
    version: int
    site: SiteScriptData


class ExecutionResultSchema(BaseModel):
    """结构化执行结果：支持多条（例如余额/积分/价格等）。"""

    label: Optional[str] = None
    value: Optional[str] = None
    type: Optional[str] = None
    total: Optional[int] = None
    success_count: Optional[int] = None
    failure_count: Optional[int] = None
    failures: Optional[List[Dict[str, Any]]] = None
    extracted_at: Optional[str] = None  # 格式：YYYY-MM-DD HH:mm:ss（本地时间）
    selector: Optional[str] = None
    mode: Optional[str] = None
    page_url: Optional[str] = None


class ArtifactDownloadSchema(BaseModel):
    filename: str
    url: str
    size: Optional[int] = None


class ExecutionArtifactsSchema(BaseModel):
    trace: Optional[str] = None
    screenshot: Optional[str] = None
    downloads: Optional[List[ArtifactDownloadSchema]] = None


class ExecutionLogResponse(BaseModel):
    id: int
    site_id: int
    site_name: str
    status: str
    message: Optional[str] = None
    execution_results: Optional[List[ExecutionResultSchema]] = None
    duration: Optional[int] = None
    created_at: datetime
    artifacts: Optional[ExecutionArtifactsSchema] = None

    class Config:
        from_attributes = True
