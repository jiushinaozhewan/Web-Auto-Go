#!/bin/bash
cd "$(dirname "$0")"

# 说明：默认仅监听本机 127.0.0.1，避免无意间对局域网暴露“执行/拾取/日志删除/产物下载”等接口。
# 如确需局域网访问，可自行设置：UVICORN_HOST=0.0.0.0
UVICORN_HOST="${UVICORN_HOST:-127.0.0.1}"
UVICORN_PORT="${UVICORN_PORT:-8000}"
UVICORN_RELOAD="${UVICORN_RELOAD:-0}"

# 安装依赖
if [ ! -d "venv" ]; then
    python3 -m venv venv
fi

source venv/bin/activate
pip install -r requirements.txt

# 安装 Playwright 浏览器
playwright install chromium

# 启动服务
if [ "$UVICORN_RELOAD" = "1" ] || [ "$UVICORN_RELOAD" = "true" ]; then
  uvicorn app.main:app --host "$UVICORN_HOST" --port "$UVICORN_PORT" --reload
else
  uvicorn app.main:app --host "$UVICORN_HOST" --port "$UVICORN_PORT"
fi
