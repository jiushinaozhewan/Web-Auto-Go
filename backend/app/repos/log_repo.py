from __future__ import annotations

from datetime import datetime
from typing import Iterable

from sqlalchemy.orm import Session

from app.models.site import ExecutionLog


class LogRepo:
    """执行日志数据访问层（仅 DB 操作，不包含文件系统副作用）。"""

    @staticmethod
    def create(db: Session, site_id: int, site_name: str, status: str = "running") -> ExecutionLog:
        log = ExecutionLog(site_id=site_id, site_name=site_name, status=status)
        db.add(log)
        return log

    @staticmethod
    def get(db: Session, log_id: int) -> ExecutionLog | None:
        return db.query(ExecutionLog).filter(ExecutionLog.id == log_id).first()

    @staticmethod
    def list_by_site(db: Session, site_id: int, limit: int = 50) -> list[ExecutionLog]:
        return (
            db.query(ExecutionLog)
            .filter(ExecutionLog.site_id == site_id)
            .order_by(ExecutionLog.created_at.desc())
            .limit(limit)
            .all()
        )

    @staticmethod
    def list_all(
        db: Session,
        limit: int = 100,
        site_name: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> list[ExecutionLog]:
        query = db.query(ExecutionLog)
        if site_name:
            query = query.filter(ExecutionLog.site_name.contains(site_name))
        if date_from is not None:
            query = query.filter(ExecutionLog.created_at >= date_from)
        if date_to is not None:
            query = query.filter(ExecutionLog.created_at <= date_to)
        return query.order_by(ExecutionLog.created_at.desc()).limit(limit).all()

    @staticmethod
    def delete(db: Session, log: ExecutionLog) -> None:
        db.delete(log)

    @staticmethod
    def delete_all(db: Session) -> int:
        return int(db.query(ExecutionLog).delete(synchronize_session=False))

    @staticmethod
    def ids(db: Session) -> list[int]:
        return [row[0] for row in db.query(ExecutionLog.id).all()]

    @staticmethod
    def set_result_fields(log: ExecutionLog, result: dict) -> None:
        log.status = result.get("status", log.status)
        log.message = result.get("message", log.message)
        log.duration = result.get("duration", log.duration)
        if isinstance(result.get("execution_results"), list):
            log.execution_results = result.get("execution_results")

    @staticmethod
    def set_execution_results(log: ExecutionLog, execution_results: list | None) -> None:
        if isinstance(execution_results, list):
            log.execution_results = execution_results

    @staticmethod
    def commit(db: Session) -> None:
        db.commit()

    @staticmethod
    def refresh(db: Session, obj) -> None:
        db.refresh(obj)

