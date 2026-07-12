from __future__ import annotations

import asyncio
import time
from typing import Iterable, List, Optional

from app.schemas.captcha import CaptchaSolveRequest, CaptchaSolveResponse

from .registry import (
    CaptchaStrategyError,
    CaptchaStrategyNotFoundError,
    CaptchaStrategyRegistry,
)
from .stats import CaptchaStatsRecorder
from .manual_queue import ManualCaptchaQueue


class CaptchaSolveError(RuntimeError):
    def __init__(self, errors: List[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


class CaptchaService:
    """统一的验证码识别调度入口。"""

    def __init__(
        self,
        registry: CaptchaStrategyRegistry,
        stats_recorder: Optional[CaptchaStatsRecorder] = None,
        manual_queue: Optional[ManualCaptchaQueue] = None,
    ) -> None:
        self._registry = registry
        self._stats = stats_recorder
        self._manual_queue = manual_queue

    async def solve(self, req: CaptchaSolveRequest) -> CaptchaSolveResponse:
        candidate_ids: List[str] = []
        if req.preferred_strategy:
            candidate_ids.append(req.preferred_strategy)
        candidate_ids.extend(req.fallback_strategies)
        if not candidate_ids:
            raise CaptchaSolveError(["未配置可用的验证码策略"])

        errors: List[str] = []
        for strategy_id in candidate_ids:
            try:
                strategy = await self._registry.get(strategy_id)
            except CaptchaStrategyNotFoundError:
                errors.append(f"{strategy_id}: not registered")
                continue
            except CaptchaStrategyError as exc:
                errors.append(f"{strategy_id}: {exc}")
                continue

            start = time.perf_counter()
            try:
                response = await strategy.solve(req)
            except CaptchaStrategyError as exc:
                errors.append(f"{strategy_id}: {exc}")
                await self._record(strategy_id, False, start, str(exc))
                continue
            except Exception as exc:  # pragma: no cover - 保底
                errors.append(f"{strategy_id}: {exc}")
                await self._record(strategy_id, False, start, str(exc))
                continue

            await self._record(strategy_id, response.success, start, response.error)
            if response.success:
                return response

            errors.append(f"{strategy_id}: {response.error or 'unknown error'}")

        if req.allow_manual and self._manual_queue:
            task = await self._manual_queue.enqueue(
                site_id=req.metadata.site_id,
                strategies=candidate_ids,
                image_base64=req.base64,
                image_url=req.image_url,
                payload=req.metadata.model_dump(),
                error_message="; ".join(errors) if errors else None,
            )
            return CaptchaSolveResponse(
                success=False,
                used_strategy="manual",
                error="require_manual_input",
                task_id=task.id,
            )

        raise CaptchaSolveError(errors)

    async def _record(
        self,
        strategy_id: str,
        success: bool,
        start: float,
        error: Optional[str],
    ) -> None:
        if not self._stats:
            return
        latency_ms = int((time.perf_counter() - start) * 1000)
        await self._stats.record(strategy_id, success, latency_ms, error)
