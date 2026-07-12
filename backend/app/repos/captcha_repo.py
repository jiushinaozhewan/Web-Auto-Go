from __future__ import annotations

from typing import List, Optional

from sqlalchemy.orm import Session

from app.models.site import CaptchaManualTask


class CaptchaRepo:
    def __init__(self, db: Session):
        self.db = db

    def list_manual_tasks(self, status: str = "pending", limit: int = 50) -> List[CaptchaManualTask]:
        query = (
            self.db.query(CaptchaManualTask)
            .filter(CaptchaManualTask.status == status)
            .order_by(CaptchaManualTask.id.desc())
        )
        if limit:
            query = query.limit(limit)
        return query.all()

    def resolve_manual_task(self, task_id: int, result_text: str) -> CaptchaManualTask:
        task = self.db.query(CaptchaManualTask).filter(CaptchaManualTask.id == task_id).first()
        if not task:
            raise ValueError("任务不存在")
        task.result_text = result_text
        task.status = "resolved"
        self.db.add(task)
        self.db.commit()
        self.db.refresh(task)
        return task
