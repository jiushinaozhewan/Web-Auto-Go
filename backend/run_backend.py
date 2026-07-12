"""
Backend entry point for PyInstaller packaging
"""
import sys
import os
from pathlib import Path

def get_app_data_dir():
    """获取应用数据目录"""
    if sys.platform == 'win32':
        app_data = os.environ.get('APPDATA', os.path.expanduser('~'))
        return os.path.join(app_data, 'com.autologin.desktop')
    elif sys.platform == 'darwin':
        return os.path.expanduser('~/Library/Application Support/com.autologin.desktop')
    else:
        return os.path.expanduser('~/.local/share/com.autologin.desktop')

def ensure_desktop_captcha_config(app_data_dir: str) -> None:
    """
    桌面版：在应用数据目录生成可编辑的验证码策略配置文件（仅首次生成）。

    用户可通过环境变量 CAPTCHA_STRATEGIES_CONFIG 指向自定义配置文件路径，
    若未设置，则默认读取：
      - <APP_DATA_DIR>/config/captcha_strategies.yaml
    """
    config_dir = Path(app_data_dir) / "config"
    config_path = config_dir / "captcha_strategies.yaml"
    config_dir.mkdir(parents=True, exist_ok=True)

    content = """strategies:
  - id: manual-review
    name: "Manual Review"
    description: "需要人工输入的兜底策略"
    enabled: true
    module: app.services.captcha.strategies.manual:ManualCaptchaStrategy
    supported_types:
      - text
      - arithmetic
      - click
      - slider
    options: {}
  - id: dddocr-text
    name: "DddOCR 文本识别"
    description: "适用于常见 4~6 位字符验证码"
    enabled: true
    module: app.services.captcha.strategies.dddocr_text:DddocrTextStrategy
    supported_types:
      - text
    options: {}
  - id: paddle-general
    name: "PaddleOCR 通用识别"
    description: "复杂文本验证码或通用 OCR"
    enabled: true
    module: app.services.captcha.strategies.paddle_general:PaddleOCRStrategy
    supported_types:
      - text
      - arithmetic
    options:
      use_gpu: false
      use_angle_cls: true
      lang: ch
"""
    if not config_path.exists():
        config_path.write_text(content, encoding="utf-8")
        return

    # 兼容历史版本：如果用户已有配置但缺少某些默认策略，则自动补齐（不覆盖用户已存在的条目）。
    try:
        import yaml  # type: ignore
    except Exception:
        return
    try:
        existing = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        defaults = yaml.safe_load(content) or {}
    except Exception:
        return

    existing_items = existing.get("strategies")
    default_items = defaults.get("strategies")
    if not isinstance(existing_items, list) or not isinstance(default_items, list):
        return

    existing_ids = {
        item.get("id")
        for item in existing_items
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    changed = False
    for item in default_items:
        if not isinstance(item, dict):
            continue
        strategy_id = item.get("id")
        if isinstance(strategy_id, str) and strategy_id not in existing_ids:
            existing_items.append(item)
            changed = True

    if changed:
        existing["strategies"] = existing_items
        config_path.write_text(
            yaml.safe_dump(existing, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

# 设置应用数据目录
APP_DATA_DIR = get_app_data_dir()
os.makedirs(APP_DATA_DIR, exist_ok=True)

# 设置数据库路径环境变量（在导入 app 之前）
DB_PATH = os.path.join(APP_DATA_DIR, 'auto_login.db')
os.environ['DATABASE_URL'] = f'sqlite:///{DB_PATH}'

# 设置工作目录为应用数据目录
os.chdir(APP_DATA_DIR)

# 生成默认“可编辑策略配置文件”（如果不存在）
try:
    ensure_desktop_captcha_config(APP_DATA_DIR)
except Exception:
    pass

# 桌面版默认从应用数据目录读取策略配置；如需自定义可自行设置 CAPTCHA_STRATEGIES_CONFIG 覆盖。
try:
    default_cfg = str(Path(APP_DATA_DIR) / "config" / "captcha_strategies.yaml")
    os.environ.setdefault("CAPTCHA_STRATEGIES_CONFIG", default_cfg)
except Exception:
    pass

# Playwright 浏览器安装路径（打包版推荐使用内置 .local-browsers）
# - 在 PyInstaller onefile 场景下，Playwright 默认会尝试从解包目录的
#   `playwright/driver/package/.local-browsers` 寻找浏览器。
# - 如果未显式设置，部分环境可能走到用户缓存目录，导致“装了但找不到/每次丢失”等问题难排查。
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "0")

# 写入启动标记（用于诊断）
try:
    with open(os.path.join(APP_DATA_DIR, 'backend.marker'), 'w') as f:
        f.write(f'Backend started\nDB: {DB_PATH}\nPID: {os.getpid()}\n')
except Exception as e:
    pass

# Import and run the app
import uvicorn
from app.main import app

if __name__ == "__main__":
    # Get port from environment or use default
    port = int(os.environ.get("BACKEND_PORT", 8000))
    host = os.environ.get("BACKEND_HOST", "127.0.0.1")

    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level="info",
    )
