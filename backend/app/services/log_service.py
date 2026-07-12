from __future__ import annotations

import os
import shutil
from typing import Callable

from app.core.config import settings
from app.models.site import ExecutionLog


def artifact_dir_for_log(log_id: int) -> str:
    return os.path.join(settings.ARTIFACTS_DIR, f"log_{log_id}")


def delete_artifacts_for_log(log_id: int) -> bool:
    """删除单条日志产物目录；失败时返回 False，但不抛异常。"""
    path = artifact_dir_for_log(log_id)
    try:
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
        return True
    except Exception:
        return False


def delete_artifacts_for_logs(log_ids: list[int]) -> int:
    """批量删除日志产物目录，返回删除目录数量（尽量删除，忽略失败）。"""
    deleted = 0
    for log_id in log_ids:
        path = artifact_dir_for_log(log_id)
        try:
            if os.path.isdir(path):
                shutil.rmtree(path, ignore_errors=True)
                deleted += 1
        except Exception:
            pass
    return deleted


def log_to_response_dict(log: ExecutionLog, artifact_urls: Callable[[int], dict]) -> dict:
    """把 ORM log 转为 API 响应 dict（保持与既有接口兼容）。"""
    return {
        "id": log.id,
        "site_id": log.site_id,
        "site_name": log.site_name,
        "status": log.status,
        "message": log.message,
        "execution_results": getattr(log, "execution_results", None),
        "duration": log.duration,
        "created_at": log.created_at,
        "artifacts": artifact_urls(log.id),
    }

