"""
执行命令层 - API 路由处理

参考 CC-Switch 的 Commands 模式，负责：
1. HTTP 请求参数接收
2. 调用 Service 层
3. 返回标准化响应
4. 不包含业务逻辑
"""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
import json

from app.core.database import get_db
from app.services.execution_service import ExecutionService
from app.schemas.requests.execution import ExecuteRequest, PickRequest
from app.schemas.responses.execution import ExecutionResult, CancelResponse

router = APIRouter(prefix="/execution", tags=["execution"])


# ============================================================================
# 执行命令
# ============================================================================

@router.post("/sites/{site_id}/execute", response_model=ExecutionResult)
async def execute_site(
    site_id: int,
    request: ExecuteRequest = ExecuteRequest(),
    db: Session = Depends(get_db)
):
    """立即执行站点任务
    
    Args:
        site_id: 站点 ID
        request: 执行请求参数
        
    Returns:
        执行结果
    """
    service = ExecutionService(db)
    result = await service.execute_site(
        site_id=site_id,
        test_mode=request.test_mode
    )
    return ExecutionResult(**result)


@router.get("/sites/{site_id}/execute/stream")
async def execute_site_stream(
    site_id: int,
    request: Request,
    test_mode: bool = True,
    db: Session = Depends(get_db)
):
    """流式执行站点任务（SSE）
    
    用于可视化调试时实时查看每一步日志。
    
    前端通过 EventSource 订阅：
    - event: meta  -> { log_id }
    - event: log   -> { message }
    - event: done  -> { ...result, log_id, artifacts }
    - event: ping  -> {} (心跳)
    
    Args:
        site_id: 站点 ID
        test_mode: 测试模式
        
    Returns:
        SSE 流
    """
    service = ExecutionService(db)
    
    # SSE 是长连接：避免占用依赖注入的 DB session
    try:
        db.close()
    except Exception:
        pass
    
    async def event_stream():
        # 添加 request_id 到 meta
        request_id = getattr(getattr(request, "state", None), "request_id", None)
        
        async for event in service.execute_site_stream(
            site_id=site_id,
            test_mode=test_mode
        ):
            event_type = event.get("type", "log")
            event_data = event.get("data", {})
            
            # 在 meta 事件中添加 request_id
            if event_type == "meta" and request_id:
                event_data["request_id"] = request_id
            
            yield f"event: {event_type}\\ndata: {json.dumps(event_data, ensure_ascii=False)}\\n\\n"
    
    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # 兼容 Nginx
        },
    )


@router.get("/sites/{site_id}/pick/stream")
async def pick_site_stream(
    site_id: int,
    request: Request,
    pick_request: PickRequest = Depends(),
    db: Session = Depends(get_db)
):
    """元素拾取（SSE）
    
    打开浏览器并进入拾取模式，帮助用户生成 selector 与动作建议。
    
    前端通过 EventSource 订阅：
    - event: meta        -> { log_id }
    - event: log         -> { message }
    - event: pick_result -> { selector, tag, text, suggested_actions, window }
    - event: done        -> { ...result, log_id, artifacts }
    - event: ping        -> {} (心跳)
    
    Args:
        site_id: 站点 ID
        pick_request: 拾取请求参数
        
    Returns:
        SSE 流
    """
    service = ExecutionService(db)
    
    # SSE 是长连接：避免占用依赖注入的 DB session
    try:
        db.close()
    except Exception:
        pass
    
    async def event_stream():
        # 添加 request_id 到 meta
        request_id = getattr(getattr(request, "state", None), "request_id", None)
        
        async for event in service.pick_site_stream(
            site_id=site_id,
            duration_ms=pick_request.duration_ms
        ):
            event_type = event.get("type", "log")
            event_data = event.get("data", {})
            
            # 在 meta 事件中添加 request_id
            if event_type == "meta" and request_id:
                event_data["request_id"] = request_id
            
            yield f"event: {event_type}\\ndata: {json.dumps(event_data, ensure_ascii=False)}\\n\\n"
    
    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/sites/{site_id}/cancel", response_model=CancelResponse)
def cancel_site_execution(
    site_id: int,
    db: Session = Depends(get_db)
):
    """取消正在执行的任务
    
    Args:
        site_id: 站点 ID
        
    Returns:
        取消结果
    """
    service = ExecutionService(db)
    success = service.cancel_execution(site_id)
    
    if success:
        return CancelResponse(
            success=True,
            message="取消成功"
        )
    else:
        return CancelResponse(
            success=False,
            message="没有正在运行的任务"
        )


@router.get("/sites/{site_id}/status")
def get_execution_status(
    site_id: int,
    db: Session = Depends(get_db)
):
    """获取站点执行状态
    
    Args:
        site_id: 站点 ID
        
    Returns:
        执行状态
    """
    service = ExecutionService(db)
    is_running = service.is_running(site_id)
    
    return {
        "site_id": site_id,
        "is_running": is_running,
    }
