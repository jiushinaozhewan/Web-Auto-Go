from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional, Set

from app.schemas.captcha import CaptchaSolveRequest, CaptchaSolveResponse


@dataclass
class CaptchaStrategyContext:
    """策略运行上下文：保留初始化后的参数。"""

    strategy_id: str
    name: Optional[str]
    description: Optional[str]
    supported_types: Set[str]


class CaptchaStrategyBase:
    """策略基类：提供懒加载与元数据描述。"""

    def __init__(
        self,
        strategy_id: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
        supported_types: Iterable[str] | None = None,
        **_: object,
    ) -> None:
        self.ctx = CaptchaStrategyContext(
            strategy_id=strategy_id,
            name=name or strategy_id,
            description=description,
            supported_types=set(supported_types or []),
        )
        self._initialized = False

    @property
    def id(self) -> str:
        return self.ctx.strategy_id

    @property
    def name(self) -> str:
        return self.ctx.name or self.ctx.strategy_id

    @property
    def description(self) -> Optional[str]:
        return self.ctx.description

    @property
    def supported_types(self) -> Set[str]:
        return self.ctx.supported_types

    async def init(self) -> None:
        if self._initialized:
            return
        await self._init()
        self._initialized = True

    async def _init(self) -> None:
        """子类可覆写：例如加载模型文件。"""

    async def solve(self, req: CaptchaSolveRequest) -> CaptchaSolveResponse:
        raise NotImplementedError
