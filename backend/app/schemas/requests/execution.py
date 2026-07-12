"""
执行相关的请求 Schema
"""
from pydantic import BaseModel, Field
from typing import Optional


class ExecuteRequest(BaseModel):
    """立即执行请求"""
    
    test_mode: bool = Field(
        default=False,
        description="测试模式：显示浏览器窗口、启用 trace"
    )


class PickRequest(BaseModel):
    """元素拾取请求"""
    
    duration_ms: int = Field(
        default=10 * 60 * 1000,  # 10 minutes
        ge=10000,  # Minimum 10 seconds
        le=30 * 60 * 1000,  # Maximum 30 minutes
        description="拾取持续时间（毫秒）"
    )
