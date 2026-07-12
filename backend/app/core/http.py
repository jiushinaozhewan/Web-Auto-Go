import uuid
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.core.errors import AppError


def install_request_id(app: FastAPI) -> None:
    """为每个请求生成 request_id，并回写到响应头。

    - 响应头：X-Request-ID
    - request.state.request_id：便于在路由/SSE meta/日志中引用
    """

    @app.middleware("http")
    async def _request_id_middleware(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        request.state.request_id = request_id

        response = await call_next(request)
        try:
            response.headers["X-Request-ID"] = request_id
        except Exception:
            pass
        return response


def install_exception_handlers(app: FastAPI) -> None:
    """统一异常结构（向后兼容）：保留 detail 字段，并追加 request_id。"""

    @app.exception_handler(AppError)
    async def _app_error_handler(request: Request, exc: AppError):
        request_id = getattr(request.state, "request_id", None)
        payload = exc.to_dict()
        if request_id:
            payload["request_id"] = request_id
        return JSONResponse(status_code=exc.status_code, content=payload)

    @app.exception_handler(HTTPException)
    async def _http_exception_handler(request: Request, exc: HTTPException):
        request_id = getattr(request.state, "request_id", None)
        payload: dict[str, Any] = {"detail": exc.detail}
        if request_id:
            payload["request_id"] = request_id
        return JSONResponse(status_code=exc.status_code, content=payload, headers=getattr(exc, "headers", None))

    @app.exception_handler(ValueError)
    async def _value_error_handler(request: Request, exc: ValueError):
        request_id = getattr(request.state, "request_id", None)
        payload: dict[str, Any] = {"detail": str(exc) or "Invalid request"}
        if request_id:
            payload["request_id"] = request_id
        return JSONResponse(status_code=400, content=payload)

    @app.exception_handler(Exception)
    async def _unhandled_exception_handler(request: Request, exc: Exception):
        request_id = getattr(request.state, "request_id", None)
        payload: dict[str, Any] = {"detail": "Internal Server Error"}
        if request_id:
            payload["request_id"] = request_id
        return JSONResponse(status_code=500, content=payload)


def install_http_layer(app: FastAPI) -> None:
    """一次性安装 HTTP 基础层能力（中间件 + 异常处理）。"""
    install_request_id(app)
    install_exception_handlers(app)
