import sys
import asyncio
import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from app.core.config import settings
from app.core.database import engine, Base, ensure_sqlite_schema
from app.api import ai_suggestions, captcha, custom_actions, diagnosis_reports, settings as settings_api, sites, templates
from app.tasks.scheduler import scheduler
import os
from fastapi import Depends
from app.core.security import verify_api_key, warn_insecure_settings
from app.core.http import install_http_layer
from app.services.captcha import bootstrap_captcha_strategies

logger = logging.getLogger(__name__)

# Windows 下如果误用了 SelectorEventLoop，会导致 asyncio.create_subprocess_exec 抛 NotImplementedError，
# Playwright 无法启动驱动进程。这里强制使用 ProactorEventLoopPolicy（需在事件循环创建前设置）。
if sys.platform.startswith("win"):
    try:
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    except Exception:
        logger.exception("设置 Windows ProactorEventLoopPolicy 失败，Playwright 子进程可能无法启动。")

@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动时
    Base.metadata.create_all(bind=engine)
    try:
        ensure_sqlite_schema()
    except Exception:
        logger.exception("SQLite schema 兼容迁移失败，部分旧数据库字段可能不可用。")
    os.makedirs(settings.ARTIFACTS_DIR, exist_ok=True)
    try:
        warn_insecure_settings()
    except Exception:
        logger.exception("安全配置检查失败。")
    try:
        bootstrap_captcha_strategies()
    except Exception:
        logger.exception("验证码策略加载失败，验证码相关能力可能不可用。")
    scheduler.start()
    yield
    # 关闭时
    scheduler.stop()

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    lifespan=lifespan
)

# 基础 HTTP 能力：request_id + 统一异常结构（向后兼容）
install_http_layer(app)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.BACKEND_CORS_ORIGINS,
    allow_origin_regex=settings.BACKEND_CORS_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 路由
app.include_router(
    sites.router,
    prefix=f"{settings.API_PREFIX}/sites",
    tags=["sites"],
    dependencies=[Depends(verify_api_key)],
)
app.include_router(
    templates.router,
    prefix=f"{settings.API_PREFIX}/templates",
    tags=["templates"],
    dependencies=[Depends(verify_api_key)],
)
app.include_router(
    captcha.router,
    prefix=f"{settings.API_PREFIX}/captcha",
    tags=["captcha"],
)
app.include_router(
    settings_api.router,
    prefix=f"{settings.API_PREFIX}/settings",
    tags=["settings"],
)
app.include_router(
    custom_actions.router,
    prefix=f"{settings.API_PREFIX}/custom-actions",
    tags=["custom-actions"],
)
app.include_router(
    diagnosis_reports.router,
    prefix=f"{settings.API_PREFIX}/diagnosis-reports",
    tags=["diagnosis-reports"],
)
app.include_router(
    ai_suggestions.router,
    prefix=f"{settings.API_PREFIX}/ai-suggestions",
    tags=["ai-suggestions"],
)

@app.get("/")
def root():
    return {
        "name": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "status": "running"
    }

@app.get("/api/health")
def health():
    return {"status": "ok"}
