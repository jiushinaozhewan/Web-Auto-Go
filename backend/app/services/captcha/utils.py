from __future__ import annotations

import base64
import re
from typing import Optional

import httpx

from app.core.url_safety import assert_public_http_url
from app.schemas.captcha import CaptchaSolveRequest

DATA_URL_RE = re.compile(r"^data:image/\w+;base64,", re.IGNORECASE)


async def load_image_bytes(req: CaptchaSolveRequest) -> bytes:
    """根据请求内容返回图片二进制。"""
    if req.base64:
        return decode_base64(req.base64)
    if req.image_url:
        assert_public_http_url(req.image_url, label="captcha.image_url")
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(req.image_url)
            resp.raise_for_status()
            return resp.content
    return b""


def decode_base64(data: str) -> bytes:
    text = data.strip()
    if DATA_URL_RE.match(text):
        text = DATA_URL_RE.sub("", text)
    padding = len(text) % 4
    if padding:
        text += "=" * (4 - padding)
    return base64.b64decode(text)
