"""
站点相关的响应 Schema
"""
from typing import List, Dict, Any, Optional
from datetime import datetime
from pydantic import BaseModel, Field


class SiteResponse(BaseModel):
    """单个站点响应"""
    id: int
    name: str
    url: str
    login_method: str
    credentials: Dict[str, Any]
    has_credentials: bool = False
    actions: List[Dict[str, Any]]
    enabled: bool
    keep_logged_in: bool = False
    schedule_type: str = "daily"
    schedule_time: str
    schedule_interval_minutes: Optional[int] = None
    schedule_date: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class SiteListResponse(BaseModel):
    """站点列表响应"""
    data: List[SiteResponse]
    total: int


class ExecutionResultItem(BaseModel):
    """单条执行结果"""
    label: Optional[str] = None
    value: Any = None
    type: Optional[str] = None
    total: Optional[int] = None
    success_count: Optional[int] = None
    failure_count: Optional[int] = None
    failures: Optional[List[Dict[str, Any]]] = None
    extracted_at: Optional[str] = None
    selector: Optional[str] = None
    mode: Optional[str] = None
    page_url: Optional[str] = None


class ExecutionLogResponse(BaseModel):
    """执行日志响应"""
    id: int
    site_id: int
    site_name: str
    status: str
    message: Optional[str]
    execution_results: Optional[List[ExecutionResultItem]] = None
    duration: Optional[int]
    created_at: datetime
    artifacts: Dict[str, str] = Field(default_factory=dict)

    class Config:
        from_attributes = True


class ExecutionLogListResponse(BaseModel):
    """执行日志列表响应"""
    data: List[ExecutionLogResponse]
    total: int
