import logging
import hmac

from fastapi import Header, HTTPException, Query

from app.core.config import settings

logger = logging.getLogger(__name__)
_DEFAULT_SECRET_KEY = "your-secret-key-change-in-production"


def verify_api_key(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    api_key: str | None = Query(default=None),
):
    """可选 API Key 鉴权。

    - 未配置 settings.API_KEY：直接放行（本机使用默认）。
    - 配置了 settings.API_KEY：要求 Header `X-API-Key` 或 Query `api_key` 匹配。
      说明：浏览器 EventSource 无法设置自定义 Header，因此 SSE 场景可用 Query 参数。
    """
    if not settings.API_KEY:
        return

    expected = settings.API_KEY
    if (
        (x_api_key is not None and hmac.compare_digest(x_api_key, expected))
        or (api_key is not None and hmac.compare_digest(api_key, expected))
    ):
        return

    raise HTTPException(status_code=401, detail="Unauthorized")


def warn_insecure_settings():
    """启动时输出安全告警（不影响运行）。"""
    secret_key = (settings.SECRET_KEY or "").strip()
    if secret_key == _DEFAULT_SECRET_KEY:
        logger.warning("检测到默认 SECRET_KEY：请尽快通过环境变量设置强随机 SECRET_KEY。")
    elif not secret_key:
        logger.info("未设置 SECRET_KEY：当前版本未启用 JWT；历史凭证兼容由 credentials_crypto 处理。")

    if not settings.CREDENTIALS_ENCRYPTION_KEY:
        logger.info("未设置 CREDENTIALS_ENCRYPTION_KEY：将使用本机随机密钥文件保护凭证。")

    if settings.API_KEY:
        logger.info("已启用 API_KEY 保护（需要携带 X-API-Key 或 api_key 参数）。")
