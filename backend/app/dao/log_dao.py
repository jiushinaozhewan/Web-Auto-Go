"""
日志 DAO - 执行日志数据访问对象
"""
from typing import List, Optional
from datetime import datetime
from sqlalchemy.orm import Session
from sqlalchemy import and_
from app.dao.base_dao import BaseDAO
from app.models.site import ExecutionLog


class LogDAO(BaseDAO[ExecutionLog]):
    """执行日志数据访问对象

    提供执行日志的数据库操作方法。
    """

    def __init__(self, db: Session):
        super().__init__(db, ExecutionLog)

    def find_by_site_id(
        self,
        site_id: int,
        limit: int = 50,
        offset: int = 0
    ) -> List[ExecutionLog]:
        """查询指定站点的执行日志

        Args:
            site_id: 站点 ID
            limit: 限制数量
            offset: 偏移量

        Returns:
            执行日志列表
        """
        return (
            self.db.query(ExecutionLog)
            .filter(ExecutionLog.site_id == site_id)
            .order_by(ExecutionLog.created_at.desc())
            .limit(limit)
            .offset(offset)
            .all()
        )

    def find_by_status(self, status: str) -> List[ExecutionLog]:
        """根据状态查询日志

        Args:
            status: 执行状态（success, error, running, cancelled）

        Returns:
            匹配的日志列表
        """
        return (
            self.db.query(ExecutionLog)
            .filter(ExecutionLog.status == status)
            .order_by(ExecutionLog.created_at.desc())
            .all()
        )

    def find_by_site_name(self, site_name: str) -> List[ExecutionLog]:
        """根据站点名称查询日志（模糊匹配）

        Args:
            site_name: 站点名称关键词

        Returns:
            匹配的日志列表
        """
        return (
            self.db.query(ExecutionLog)
            .filter(ExecutionLog.site_name.contains(site_name))
            .order_by(ExecutionLog.created_at.desc())
            .all()
        )

    def find_by_date_range(
        self,
        date_from: Optional[datetime] = None,
        date_to: Optional[datetime] = None
    ) -> List[ExecutionLog]:
        """根据日期范围查询日志

        Args:
            date_from: 开始日期
            date_to: 结束日期

        Returns:
            匹配的日志列表
        """
        query = self.db.query(ExecutionLog)

        if date_from is not None:
            query = query.filter(ExecutionLog.created_at >= date_from)

        if date_to is not None:
            query = query.filter(ExecutionLog.created_at <= date_to)

        return query.order_by(ExecutionLog.created_at.desc()).all()

    def search(
        self,
        site_name: Optional[str] = None,
        status: Optional[str] = None,
        date_from: Optional[datetime] = None,
        date_to: Optional[datetime] = None,
        limit: int = 100,
        offset: int = 0
    ) -> List[ExecutionLog]:
        """综合搜索日志

        Args:
            site_name: 站点名称关键词
            status: 执行状态
            date_from: 开始日期
            date_to: 结束日期
            limit: 限制数量
            offset: 偏移量

        Returns:
            匹配的日志列表
        """
        query = self.db.query(ExecutionLog)

        filters = []

        if site_name:
            filters.append(ExecutionLog.site_name.contains(site_name))

        if status:
            filters.append(ExecutionLog.status == status)

        if date_from is not None:
            filters.append(ExecutionLog.created_at >= date_from)

        if date_to is not None:
            filters.append(ExecutionLog.created_at <= date_to)

        if filters:
            query = query.filter(and_(*filters))

        return (
            query.order_by(ExecutionLog.created_at.desc())
            .limit(limit)
            .offset(offset)
            .all()
        )

    def delete_by_site_id(self, site_id: int) -> int:
        """删除指定站点的所有日志

        Args:
            site_id: 站点 ID

        Returns:
            删除的记录数量
        """
        count = (
            self.db.query(ExecutionLog)
            .filter(ExecutionLog.site_id == site_id)
            .delete(synchronize_session=False)
        )
        self.db.flush()
        return count

    def delete_by_status(self, status: str) -> int:
        """删除指定状态的所有日志

        Args:
            status: 执行状态

        Returns:
            删除的记录数量
        """
        count = (
            self.db.query(ExecutionLog)
            .filter(ExecutionLog.status == status)
            .delete(synchronize_session=False)
        )
        self.db.flush()
        return count

    def delete_older_than(self, date: datetime) -> int:
        """删除指定日期之前的所有日志

        Args:
            date: 截止日期

        Returns:
            删除的记录数量
        """
        count = (
            self.db.query(ExecutionLog)
            .filter(ExecutionLog.created_at < date)
            .delete(synchronize_session=False)
        )
        self.db.flush()
        return count

    def get_all_ids(self) -> List[int]:
        """获取所有日志 ID

        Returns:
            ID 列表
        """
        return [row[0] for row in self.db.query(ExecutionLog.id).all()]

    def count_by_status(self) -> dict[str, int]:
        """按状态统计日志数量

        Returns:
            状态 -> 数量的字典
        """
        from sqlalchemy import func

        result = (
            self.db.query(
                ExecutionLog.status,
                func.count(ExecutionLog.id)
            )
            .group_by(ExecutionLog.status)
            .all()
        )

        return {status: count for status, count in result}

    def count_by_site_id(self, site_id: int) -> int:
        """统计指定站点的日志数量

        Args:
            site_id: 站点 ID

        Returns:
            日志数量
        """
        return (
            self.db.query(ExecutionLog)
            .filter(ExecutionLog.site_id == site_id)
            .count()
        )
