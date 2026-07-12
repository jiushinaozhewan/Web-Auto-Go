"""
执行相关的响应 Schema
"""
from pydantic import BaseModel, Field
from typing import Any, Dict, List, Optional


class ExecutionResult(BaseModel):
    """执行结果"""
    
    status: str = Field(..., description="执行状态：success, error, cancelled")
    message: str = Field(..., description="结果消息")
    duration: int = Field(..., description="执行耗时（秒）")
    logs: List[str] = Field(default_factory=list, description="执行日志")
    log_id: int = Field(..., description="执行日志 ID")
    artifacts: Dict[str, str] = Field(
        default_factory=dict,
        description="产物下载链接"
    )
    execution_result: Optional[Dict[str, Any]] = Field(
        None,
        description="提取的执行结果"
    )
    execution_results: Optional[List[Dict[str, Any]]] = Field(
        None,
        description="多个提取结果"
    )


class PickSuggestion(BaseModel):
    """拾取建议"""
    
    selector: str = Field(..., description="元素选择器")
    tag: Optional[str] = Field(None, description="元素标签")
    text: Optional[str] = Field(None, description="元素文本预览")
    editable: bool = Field(False, description="是否可编辑")
    suggested_actions: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="建议的动作列表"
    )
    window: Optional[Dict[str, Any]] = Field(
        None,
        description="窗口信息"
    )


class CancelResponse(BaseModel):
    """取消执行响应"""
    
    success: bool = Field(..., description="是否成功取消")
    message: str = Field(..., description="响应消息")
