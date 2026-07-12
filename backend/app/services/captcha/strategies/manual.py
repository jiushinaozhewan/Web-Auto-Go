from __future__ import annotations

from app.schemas.captcha import CaptchaSolveRequest, CaptchaSolveResponse

from .base import CaptchaStrategyBase


class ManualCaptchaStrategy(CaptchaStrategyBase):
    """始终提示人工输入，用作兜底策略。"""

    async def solve(self, req: CaptchaSolveRequest) -> CaptchaSolveResponse:
        return CaptchaSolveResponse(
            success=False,
            used_strategy=self.id,
            error="manual_review_required",
        )
