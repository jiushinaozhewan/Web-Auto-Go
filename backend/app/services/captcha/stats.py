from __future__ import annotations

import asyncio
from typing import Optional

from app.core.database import SessionLocal
from app.models.site import CaptchaStrategyStat


class CaptchaStatsRecorder:
    """将策略成功率落库，便于运维统计。"""

    def __init__(self, session_factory=SessionLocal):
        self._session_factory = session_factory

    async def record(
        self,
        strategy_id: str,
        success: bool,
        latency_ms: Optional[int],
        error: Optional[str],
    ) -> None:
        def _record():
            db = self._session_factory()
            try:
                stat = (
                    db.query(CaptchaStrategyStat)
                    .filter(CaptchaStrategyStat.strategy_id == strategy_id)
                    .first()
                )
                if not stat:
                    stat = CaptchaStrategyStat(strategy_id=strategy_id)
                    db.add(stat)
                    db.flush()

                if success:
                    stat.success_count = (stat.success_count or 0) + 1
                else:
                    stat.failure_count = (stat.failure_count or 0) + 1
                    stat.last_error = error

                if latency_ms is not None:
                    total = max(1, (stat.success_count or 0) + (stat.failure_count or 0))
                    prev = stat.avg_latency_ms or 0
                    stat.avg_latency_ms = int(((prev * (total - 1)) + latency_ms) / total)

                db.commit()
            finally:
                db.close()

        await asyncio.to_thread(_record)
