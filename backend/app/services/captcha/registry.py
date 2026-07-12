from __future__ import annotations

import asyncio
import importlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Type, TypeVar

import yaml

from app.schemas.captcha import CaptchaSolveRequest, CaptchaSolveResponse


class CaptchaStrategyError(RuntimeError):
    """策略执行异常。"""


class CaptchaStrategyNotFoundError(KeyError):
    """找不到策略。"""


class CaptchaStrategyProtocol:
    """最小化的策略协议，便于静态检查。"""

    id: str
    name: str
    description: Optional[str]
    supported_types: Set[str]

    async def init(self) -> None:  # pragma: no cover - 协议定义
        ...

    async def solve(self, req: CaptchaSolveRequest) -> CaptchaSolveResponse:  # pragma: no cover - 协议定义
        ...


StrategyT = TypeVar("StrategyT", bound=CaptchaStrategyProtocol)


@dataclass
class StrategyConfig:
    id: str
    module: str
    enabled: bool = True
    name: Optional[str] = None
    description: Optional[str] = None
    supported_types: Sequence[str] = field(default_factory=list)
    options: Dict[str, object] = field(default_factory=dict)


class CaptchaStrategyRegistry:
    """策略注册表：保存并按需初始化策略实例。"""

    def __init__(self) -> None:
        self._strategies: Dict[str, CaptchaStrategyProtocol] = {}
        self._initialized: Set[str] = set()
        self._lock = asyncio.Lock()

    def register(self, strategy: CaptchaStrategyProtocol) -> None:
        self._strategies[strategy.id] = strategy

    def all(self) -> List[CaptchaStrategyProtocol]:
        return list(self._strategies.values())

    async def get(self, strategy_id: str) -> CaptchaStrategyProtocol:
        if strategy_id not in self._strategies:
            raise CaptchaStrategyNotFoundError(strategy_id)

        async with self._lock:
            strategy = self._strategies[strategy_id]
            if strategy_id not in self._initialized:
                try:
                    await strategy.init()
                except CaptchaStrategyError:
                    raise
                except Exception as exc:  # pragma: no cover - 运行环境差异
                    raise CaptchaStrategyError(f"策略初始化失败：{exc}") from exc
                self._initialized.add(strategy_id)
            return strategy


def import_strategy(import_path: str) -> Type[StrategyT]:
    """通过 'pkg.module:ClassName' 导入策略类。"""
    if ":" not in import_path:
        raise ValueError(f"无效的策略导入路径: {import_path}")
    module_name, class_name = import_path.split(":", 1)
    module = importlib.import_module(module_name)
    strategy_cls = getattr(module, class_name)
    return strategy_cls


def load_strategy_configs(config_path: Path) -> List[StrategyConfig]:
    if not config_path.exists():
        return []
    try:
        content = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except Exception:
        # 解析失败时返回空列表，交由上层决定是否启用默认策略。
        return []
    items = content.get("strategies") or []
    configs: List[StrategyConfig] = []
    for item in items:
        cfg = StrategyConfig(
            id=item.get("id"),
            module=item.get("module"),
            enabled=item.get("enabled", True),
            name=item.get("name"),
            description=item.get("description"),
            supported_types=item.get("supported_types") or [],
            options=item.get("options") or {},
        )
        configs.append(cfg)
    return configs
