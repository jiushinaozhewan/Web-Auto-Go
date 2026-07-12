from __future__ import annotations

from typing import Any, Dict

from app.schemas.captcha import CaptchaSolveRequest, CaptchaSolveResponse

from ..registry import CaptchaStrategyError
from ..utils import load_image_bytes
from .base import CaptchaStrategyBase


class DddocrTextStrategy(CaptchaStrategyBase):
    """基于 ddddocr 的轻量文本验证码识别。"""

    def __init__(self, **options: Any) -> None:
        strategy_id = options.pop("strategy_id")
        name = options.pop("name", None)
        description = options.pop("description", None)
        supported_types = options.pop("supported_types", None)
        super().__init__(
            strategy_id=strategy_id,
            name=name,
            description=description,
            supported_types=supported_types,
        )
        self._options: Dict[str, Any] = options
        self._ocr = None

    async def _init(self) -> None:
        try:
            import ddddocr  # type: ignore
        except ImportError as exc:  # pragma: no cover - 环境相关
            raise CaptchaStrategyError("缺少 ddddocr 依赖，请先安装 ddddocr") from exc
        try:
            self._ocr = ddddocr.DdddOcr(det=False, ocr=True, **self._options)
        except Exception as exc:  # pragma: no cover - 运行环境差异
            raise CaptchaStrategyError(f"初始化 ddddocr 失败：{exc}") from exc

    async def solve(self, req: CaptchaSolveRequest) -> CaptchaSolveResponse:
        if not self._ocr:
            raise CaptchaStrategyError("策略尚未初始化")
        image_bytes = await load_image_bytes(req)
        if not image_bytes:
            return CaptchaSolveResponse(
                success=False,
                used_strategy=self.id,
                error="empty_image",
            )
        text = self._ocr.classification(image_bytes)
        if not text:
            return CaptchaSolveResponse(
                success=False,
                used_strategy=self.id,
                error="unrecognized",
            )
        return CaptchaSolveResponse(
            success=True,
            used_strategy=self.id,
            result_text=text,
        )
