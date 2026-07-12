from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from app.schemas.captcha import CaptchaSolveRequest

from .registry import (
    CaptchaStrategyRegistry,
    StrategyConfig,
    import_strategy,
    load_strategy_configs,
)
from .service import CaptchaService
from .stats import CaptchaStatsRecorder
from .manual_queue import ManualCaptchaQueue

FILE_ROOT = Path(__file__).resolve()
# 默认推断仓库根目录（backend 同级的 config）
REPO_CONFIG = FILE_ROOT.parents[4] / "config" / "captcha_strategies.yaml"
# 兼容：若仅包含 backend 目录，也允许 backend/config
BACKEND_CONFIG = FILE_ROOT.parents[3] / "config" / "captcha_strategies.yaml"

ENV_CONFIG_KEY = "CAPTCHA_STRATEGIES_CONFIG"

DEFAULT_STRATEGIES: list[StrategyConfig] = [
    StrategyConfig(
        id="manual-review",
        name="Manual Review",
        description="需要人工输入的兜底策略",
        enabled=True,
        module="app.services.captcha.strategies.manual:ManualCaptchaStrategy",
        supported_types=["text", "arithmetic", "click", "slider"],
        options={},
    ),
    StrategyConfig(
        id="dddocr-text",
        name="DddOCR 文本识别",
        description="适用于常见 4~6 位字符验证码",
        enabled=True,
        module="app.services.captcha.strategies.dddocr_text:DddocrTextStrategy",
        supported_types=["text"],
        options={},
    ),
    StrategyConfig(
        id="paddle-general",
        name="PaddleOCR 通用识别",
        description="复杂文本验证码或通用 OCR",
        enabled=True,
        module="app.services.captcha.strategies.paddle_general:PaddleOCRStrategy",
        supported_types=["text", "arithmetic"],
        options={
            "use_gpu": False,
            "use_angle_cls": True,
            "lang": "ch",
        },
    ),
]

_registry = CaptchaStrategyRegistry()
_stats = CaptchaStatsRecorder()
_manual_queue = ManualCaptchaQueue()
_service = CaptchaService(_registry, stats_recorder=_stats, manual_queue=_manual_queue)


def get_captcha_service() -> CaptchaService:
    return _service


def get_captcha_registry() -> CaptchaStrategyRegistry:
    return _registry


def resolve_captcha_config_path(config_path: Optional[Path] = None) -> Optional[Path]:
    """
    解析验证码策略配置文件路径（优先级从高到低）：
    1) 显式传参 config_path
    2) 环境变量 CAPTCHA_STRATEGIES_CONFIG（支持绝对/相对路径，相对路径按当前工作目录解析）
    3) 当前工作目录下的 config/captcha_strategies.yaml 或 captcha_strategies.yaml（桌面版可编辑）
    4) 仓库默认路径（repo/config 或 backend/config）
    """
    if config_path is not None:
        return config_path

    raw = (os.environ.get(ENV_CONFIG_KEY) or "").strip()
    if raw:
        p = Path(os.path.expandvars(os.path.expanduser(raw)))
        if not p.is_absolute():
            p = (Path.cwd() / p).resolve()
        return p

    cwd_config = Path.cwd() / "config" / "captcha_strategies.yaml"
    if cwd_config.exists():
        return cwd_config
    cwd_direct = Path.cwd() / "captcha_strategies.yaml"
    if cwd_direct.exists():
        return cwd_direct

    if REPO_CONFIG.exists():
        return REPO_CONFIG
    if BACKEND_CONFIG.exists():
        return BACKEND_CONFIG
    return None


def bootstrap_captcha_strategies(config_path: Optional[Path] = None) -> None:
    """根据配置注册策略（重复调用时会尝试覆盖既有策略）。"""
    path = resolve_captcha_config_path(config_path)
    configs = load_strategy_configs(path) if path else []
    if not configs:
        # 桌面版/打包版场景下，仓库根目录的 config 可能不会被带入运行目录；
        # 此时至少启用一组内置默认策略，避免前端显示“暂无可用策略”。
        configs = DEFAULT_STRATEGIES
    for cfg in configs:
        if not cfg.enabled:
            continue
        strategy_cls = import_strategy(cfg.module)
        strategy = strategy_cls(
            strategy_id=cfg.id,
            name=cfg.name,
            description=cfg.description,
            supported_types=cfg.supported_types,
            **(cfg.options or {}),
        )
        _registry.register(strategy)
