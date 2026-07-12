"""
日志服务 - 执行日志业务逻辑
"""
from typing import List, Optional
from datetime import datetime
from sqlalchemy.orm import Session
from app.dao.log_dao import LogDAO
from app.domain.site import ExecutionLog
from app.core.errors import LogNotFoundError
import os
import shutil
from app.core.config import settings


class LogService:
    """执行日志服务"""

    def __init__(self, db: Session):
        self.db = db
        self.log_dao = LogDAO(db)

    def list_all(
        self,
        site_name: Optional[str] = None,
        status: Optional[str] = None,
        date_from: Optional[datetime] = None,
        date_to: Optional[datetime] = None,
        limit: int = 100,
        offset: int = 0
    ) -> List[ExecutionLog]:
        """查询所有日志

        Args:
            site_name: 站点名称过滤
            status: 状态过滤
            date_from: 开始日期
            date_to: 结束日期
            limit: 限制数量
            offset: 偏移量

        Returns:
            日志列表
        """
        return self.log_dao.search(
            site_name=site_name,
            status=status,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
            offset=offset
        )

    def get_by_id(self, log_id: int) -> ExecutionLog:
        """获取单条日志

        Args:
            log_id: 日志 ID

        Returns:
            日志对象

        Raises:
            LogNotFoundError: 日志不存在
        """
        log = self.log_dao.find_by_id(log_id)
        if not log:
            raise LogNotFoundError(log_id)
        return log

    def get_by_site(self, site_id: int, limit: int = 50) -> List[ExecutionLog]:
        """获取指定站点的日志

        Args:
            site_id: 站点 ID
            limit: 限制数量

        Returns:
            日志列表
        """
        return self.log_dao.find_by_site_id(site_id, limit=limit)

    def delete(self, log_id: int) -> None:
        """删除单条日志（同步删除产物）

        Args:
            log_id: 日志 ID

        Raises:
            LogNotFoundError: 日志不存在
        """
        log = self.log_dao.find_by_id(log_id)
        if not log:
            raise LogNotFoundError(log_id)

        # 1. 删除产物
        self._delete_artifacts(log_id)

        # 2. 删除日志记录
        self.log_dao.delete(log_id)
        self.db.commit()

    def delete_all(self) -> dict:
        """清空所有日志（同步删除产物）

        Returns:
            删除统计信息
        """
        # 1. 获取所有日志 ID
        log_ids = self.log_dao.get_all_ids()

        # 2. 批量删除产物
        deleted_artifacts = self._delete_artifacts_batch(log_ids)

        # 3. 删除所有日志记录
        deleted_logs = self.log_dao.delete_all()
        self.db.commit()

        return {
            "deleted_logs": deleted_logs,
            "deleted_artifacts": deleted_artifacts,
        }

    def get_artifact_path(self, log_id: int) -> str:
        """获取日志产物目录路径

        Args:
            log_id: 日志 ID

        Returns:
            产物目录路径
        """
        return os.path.join(settings.ARTIFACTS_DIR, f"log_{log_id}")

    def get_artifact_urls(self, log_id: int) -> dict:
        """获取日志产物下载链接

        Args:
            log_id: 日志 ID

        Returns:
            产物链接字典
        """
        artifact_dir = self.get_artifact_path(log_id)
        artifacts = {}

        if os.path.isfile(os.path.join(artifact_dir, "trace.zip")):
            artifacts["trace"] = f"{settings.API_PREFIX}/sites/logs/{log_id}/artifacts/trace"

        if os.path.isfile(os.path.join(artifact_dir, "screenshot.png")):
            artifacts["screenshot"] = f"{settings.API_PREFIX}/sites/logs/{log_id}/artifacts/screenshot"

        return artifacts

    def get_statistics(self) -> dict:
        """获取日志统计信息

        Returns:
            统计信息字典
        """
        total = self.log_dao.count()
        by_status = self.log_dao.count_by_status()

        return {
            "total": total,
            "by_status": by_status,
        }

    # ========================================================================
    # 私有方法
    # ========================================================================

    def _delete_artifacts(self, log_id: int) -> bool:
        """删除单条日志的产物

        Args:
            log_id: 日志 ID

        Returns:
            是否删除成功
        """
        artifact_dir = self.get_artifact_path(log_id)
        try:
            if os.path.isdir(artifact_dir):
                shutil.rmtree(artifact_dir, ignore_errors=True)
                return True
        except Exception:
            pass
        return False

    def _delete_artifacts_batch(self, log_ids: List[int]) -> int:
        """批量删除日志产物

        Args:
            log_ids: 日志 ID 列表

        Returns:
            删除的目录数量
        """
        deleted = 0
        for log_id in log_ids:
            if self._delete_artifacts(log_id):
                deleted += 1
        return deleted
