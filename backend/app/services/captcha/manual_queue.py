from __future__ import annotations

import asyncio
from typing import List, Optional

from app.core.database import SessionLocal
from app.models.site import CaptchaManualTask


class ManualCaptchaQueue:
    """落库等待人工输入的验证码任务。"""

    def __init__(self, session_factory=SessionLocal):
        self._session_factory = session_factory

    async def enqueue(
        self,
        *,
        site_id: int,
        strategies: List[str],
        image_base64: Optional[str],
        image_url: Optional[str],
        payload: dict,
        error_message: Optional[str] = None,
    ) -> CaptchaManualTask:
        def _create() -> CaptchaManualTask:
            db = self._session_factory()
            try:
                task = CaptchaManualTask(
                    site_id=site_id,
                    strategies=strategies,
                    image_base64=image_base64,
                    image_url=image_url,
                    payload=payload,
                    error_message=error_message,
                )
                db.add(task)
                db.commit()
                db.refresh(task)
                return task
            finally:
                db.close()

        return await asyncio.to_thread(_create)
