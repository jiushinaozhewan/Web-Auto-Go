from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class CustomActionBase(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    type_key: Optional[str] = Field(default=None, max_length=100)
    description: Optional[str] = Field(default=None, max_length=500)
    scope: str = Field(default="global", max_length=20)
    site_id: Optional[int] = None
    source: Optional[str] = Field(default=None, max_length=100)
    origin_report_id: Optional[int] = None
    actions: List[Dict[str, Any]] = Field(default_factory=list)
    enabled: bool = True
    # 变量占位定义（引用该自定义动作时按此渲染变量输入）；旧数据可为 None
    params_schema: Optional[List[Dict[str, Any]]] = None


class CustomActionCreate(CustomActionBase):
    pass


class CustomActionUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    type_key: Optional[str] = Field(default=None, max_length=100)
    description: Optional[str] = Field(default=None, max_length=500)
    scope: Optional[str] = Field(default=None, max_length=20)
    site_id: Optional[int] = None
    source: Optional[str] = Field(default=None, max_length=100)
    origin_report_id: Optional[int] = None
    actions: Optional[List[Dict[str, Any]]] = None
    enabled: Optional[bool] = None
    params_schema: Optional[List[Dict[str, Any]]] = None


class CustomActionResponse(CustomActionBase):
    id: int
    type_key: str
    is_system: bool
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class CustomActionListResponse(BaseModel):
    data: List[CustomActionResponse]
    total: int


CUSTOM_ACTION_EXPORT_TYPE = "auto-login-v2.custom-action"
CUSTOM_ACTION_EXPORT_VERSION = 1


class CustomActionExportPayload(BaseModel):
    """可分享的自定义动作载荷（不含 id / 时间戳 / is_system）。"""

    name: str = Field(min_length=1, max_length=100)
    type_key: Optional[str] = Field(default=None, max_length=100)
    description: Optional[str] = Field(default=None, max_length=500)
    scope: str = Field(default="global", max_length=20)
    site_id: Optional[int] = None
    source: Optional[str] = Field(default=None, max_length=100)
    origin_report_id: Optional[int] = None
    actions: List[Dict[str, Any]] = Field(default_factory=list)
    enabled: bool = True
    params_schema: Optional[List[Dict[str, Any]]] = None

    model_config = {"from_attributes": True}


class CustomActionExport(BaseModel):
    """导出/导入信封：type + version 用于校验来源与兼容性。"""

    type: str = CUSTOM_ACTION_EXPORT_TYPE
    version: int = CUSTOM_ACTION_EXPORT_VERSION
    exported_at: Optional[str] = None
    action: CustomActionExportPayload


class CustomActionImportResponse(BaseModel):
    imported: int
    data: CustomActionResponse
