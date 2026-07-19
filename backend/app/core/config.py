from typing import Optional

from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    PROJECT_NAME: str = "Web Auto Go"
    VERSION: str = "2.0.0"
    API_PREFIX: str = "/api"

    # Database
    DATABASE_URL: str = "sqlite:///./auto_login.db"

    # 可选：保留给未来 JWT 或历史凭证兼容场景。不要在公开源码中提供弱默认值。
    SECRET_KEY: Optional[str] = None
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days

    # 可选：API Key（本机使用可不设置；如需在局域网访问，强烈建议设置）
    # 前端支持通过环境变量 VITE_API_KEY 自动携带
    API_KEY: Optional[str] = None

    # 凭证加密（用于 credentials 落库加密，避免明文存储）
    # 推荐通过环境变量设置：CREDENTIALS_ENCRYPTION_KEY
    # 如果不设置，将自动生成本机随机密钥并持久化到 CREDENTIALS_ENCRYPTION_KEY_FILE。
    CREDENTIALS_ENCRYPTION_KEY: Optional[str] = None
    CREDENTIALS_ENCRYPTION_KEY_FILE: str = "credentials.key"
    ALLOW_PRIVATE_NETWORK_FETCHES: bool = False

    # CORS
    BACKEND_CORS_ORIGINS: list = ["http://localhost:3000", "http://localhost:5173"]
    # 本机开发常见：Vite 端口被占会自动切换到 3001/5173 等，导致“暂无数据”。
    # 这里提供 allow_origin_regex：默认允许 localhost/127.0.0.1 任意端口。
    # 桌面端（Tauri）WebView 的 origin 可能是：
    # - tauri://localhost
    # - http(s)://tauri.localhost（部分版本/平台使用该形式）
    # - "null"（少数情况下）
    # 不放行会表现为：前端报 Network Error / 加载失败（浏览器因 CORS 拦截而隐藏真实响应）。
    BACKEND_CORS_ORIGIN_REGEX: Optional[str] = r"^((tauri|https?)://(localhost|127\.0\.0\.1|tauri\.localhost)(:\d+)?)$"

    # 调试产物
    ARTIFACTS_DIR: str = "./artifacts"

    # 并发控制（个人使用：避免同时打开太多浏览器导致机器卡死）
    MAX_CONCURRENT_EXECUTIONS: int = 10
    MAX_CONCURRENT_TEST_EXECUTIONS: int = 2
    MAX_CONCURRENT_AUTH_VERIFICATIONS: int = 2

    # 浏览器通道：auto 会优先使用本机 Chrome/Edge，失败后回退到 Playwright bundled Chromium。
    # 可选值示例：auto, chrome, msedge, bundled
    BROWSER_CHANNEL: str = "auto"

    class Config:
        case_sensitive = True

settings = Settings()
