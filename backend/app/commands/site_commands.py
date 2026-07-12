"""
站点命令层 - API 路由处理

参考 CC-Switch 的 Commands 模式，负责：
1. HTTP 请求参数接收
2. 调用 Service 层
3. 返回标准化响应
4. 不包含业务逻辑
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List, Optional
from datetime import datetime

from app.core.database import get_db
from app.core.errors import AppError
from app.services.site_service import SiteService
from app.services.log_service_new import LogService
from app.schemas.requests.site import SiteCreateRequest, SiteUpdateRequest
from app.schemas.responses.site import (
    SiteResponse,
    SiteListResponse,
    ExecutionLogResponse,
    ExecutionLogListResponse,
)

router = APIRouter(prefix="/sites", tags=["sites"])


# ============================================================================
# 站点管理命令
# ============================================================================

@router.get("/", response_model=SiteListResponse)
def list_sites(db: Session = Depends(get_db)):
    """获取所有站点"""
    service = SiteService(db)
    sites = service.list_all()

    return SiteListResponse(
        data=[SiteResponse.model_validate(site) for site in sites],
        total=len(sites)
    )


@router.get("/{site_id}", response_model=SiteResponse)
def get_site(site_id: int, db: Session = Depends(get_db)):
    """获取单个站点"""
    service = SiteService(db)
    site = service.get_by_id(site_id)
    return SiteResponse.model_validate(site)


@router.post("/", response_model=SiteResponse, status_code=201)
def create_site(request: SiteCreateRequest, db: Session = Depends(get_db)):
    """创建站点"""
    service = SiteService(db)
    site = service.create(request)
    return SiteResponse.model_validate(site)


@router.put("/{site_id}", response_model=SiteResponse)
def update_site(
    site_id: int,
    request: SiteUpdateRequest,
    db: Session = Depends(get_db)
):
    """更新站点"""
    service = SiteService(db)
    site = service.update(site_id, request)
    return SiteResponse.model_validate(site)


@router.delete("/{site_id}")
def delete_site(site_id: int, db: Session = Depends(get_db)):
    """删除站点"""
    service = SiteService(db)
    service.delete(site_id)
    return {"message": "Site deleted successfully"}


@router.post("/{site_id}/toggle")
def toggle_site(site_id: int, db: Session = Depends(get_db)):
    """切换站点启用状态"""
    service = SiteService(db)
    site = service.toggle_enabled(site_id)
    return SiteResponse.model_validate(site)


@router.get("/search", response_model=SiteListResponse)
def search_sites(
    keyword: Optional[str] = None,
    enabled: Optional[bool] = None,
    db: Session = Depends(get_db)
):
    """搜索站点"""
    service = SiteService(db)
    sites = service.search(keyword=keyword, enabled=enabled)

    return SiteListResponse(
        data=[SiteResponse.model_validate(site) for site in sites],
        total=len(sites)
    )


# ============================================================================
# 日志管理命令
# ============================================================================

@router.get("/logs/all", response_model=ExecutionLogListResponse)
def get_all_logs(
    site_name: Optional[str] = None,
    status: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db)
):
    """获取所有执行日志"""
    service = LogService(db)
    logs = service.list_all(
        site_name=site_name,
        status=status,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset
    )

    # 为每条日志添加产物链接
    log_responses = []
    for log in logs:
        log_dict = ExecutionLogResponse.model_validate(log).model_dump()
        log_dict["artifacts"] = service.get_artifact_urls(log.id)
        log_responses.append(log_dict)

    return ExecutionLogListResponse(
        data=log_responses,
        total=len(logs)
    )


@router.get("/{site_id}/logs", response_model=ExecutionLogListResponse)
def get_site_logs(
    site_id: int,
    limit: int = 50,
    db: Session = Depends(get_db)
):
    """获取指定站点的执行日志"""
    service = LogService(db)
    logs = service.get_by_site(site_id, limit=limit)

    log_responses = []
    for log in logs:
        log_dict = ExecutionLogResponse.model_validate(log).model_dump()
        log_dict["artifacts"] = service.get_artifact_urls(log.id)
        log_responses.append(log_dict)

    return ExecutionLogListResponse(
        data=log_responses,
        total=len(logs)
    )


@router.delete("/logs/{log_id}")
def delete_log(log_id: int, db: Session = Depends(get_db)):
    """删除单条执行日志"""
    service = LogService(db)
    service.delete(log_id)
    return {"message": "Log deleted successfully"}


@router.delete("/logs/all")
def delete_all_logs(db: Session = Depends(get_db)):
    """清空所有执行日志"""
    service = LogService(db)
    result = service.delete_all()
    return result


# ============================================================================
# 产物下载命令
# ============================================================================

from fastapi.responses import FileResponse


@router.get("/logs/{log_id}/artifacts/{kind}")
def download_artifact(log_id: int, kind: str, db: Session = Depends(get_db)):
    """下载执行产物（trace.zip / screenshot.png）"""
    from app.core.errors import ArtifactNotFoundError

    service = LogService(db)

    # 检查日志存在性
    service.get_by_id(log_id)

    artifact_dir = service.get_artifact_path(log_id)

    if kind == "trace":
        file_path = f"{artifact_dir}/trace.zip"
        filename = f"trace-log-{log_id}.zip"
    elif kind == "screenshot":
        file_path = f"{artifact_dir}/screenshot.png"
        filename = f"screenshot-log-{log_id}.png"
    else:
        raise ArtifactNotFoundError(kind)

    import os
    if not os.path.isfile(file_path):
        raise ArtifactNotFoundError(kind)

    return FileResponse(file_path, filename=filename)
