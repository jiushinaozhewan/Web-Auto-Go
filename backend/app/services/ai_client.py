from __future__ import annotations

from typing import Any, Dict
from urllib.parse import urlparse

import httpx


def _chat_completions_url(api_base_url: str) -> str:
    base = (api_base_url or "").strip().rstrip("/")
    if not base:
        raise ValueError("AI API 地址不能为空")
    parsed = urlparse(base)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("AI API 地址仅支持 http/https")
    if base.endswith("/chat/completions"):
        return base
    return f"{base}/chat/completions"


def _anthropic_messages_url(api_base_url: str) -> str:
    base = (api_base_url or "").strip().rstrip("/")
    if not base:
        raise ValueError("AI API 地址不能为空")
    parsed = urlparse(base)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("AI API 地址仅支持 http/https")
    if base.endswith("/v1/messages"):
        return base
    return f"{base}/v1/messages"


def _is_anthropic_compatible(api_base_url: str) -> bool:
    path = urlparse((api_base_url or "").strip()).path.rstrip("/")
    return path.endswith("/anthropic") or "/anthropic/" in f"{path}/"


def _extract_text(payload: Dict[str, Any]) -> str:
    choices = payload.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0] if isinstance(choices[0], dict) else {}
        message = first.get("message")
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                parts: list[str] = []
                for item in content:
                    if isinstance(item, dict):
                        text = item.get("text")
                        if isinstance(text, str):
                            parts.append(text)
                return "".join(parts)
        text = first.get("text")
        if isinstance(text, str):
            return text
    output_text = payload.get("output_text")
    if isinstance(output_text, str):
        return output_text
    return ""


def _extract_anthropic_text(payload: Dict[str, Any]) -> str:
    content = payload.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if not isinstance(item, dict):
                continue
            text = item.get("text")
            if isinstance(text, str):
                parts.append(text)
        return "".join(parts)
    return ""


async def _call_anthropic_compatible_chat(
    *,
    api_base_url: str,
    api_key: str,
    model_name: str,
    prompt: str,
    system_prompt: str = "",
    timeout_ms: int = 30000,
    max_tokens: int | None = None,
    temperature: float | None = None,
) -> Dict[str, Any]:
    body: Dict[str, Any] = {
        "model": model_name.strip(),
        "max_tokens": int(max_tokens or 1000),
        "messages": [{"role": "user", "content": prompt}],
    }
    if system_prompt.strip():
        body["system"] = system_prompt.strip()
    if temperature is not None:
        body["temperature"] = max(0, min(2, float(temperature)))

    headers = {
        "Content-Type": "application/json",
        "anthropic-version": "2023-06-01",
    }
    if api_key.strip():
        headers["x-api-key"] = api_key.strip()

    timeout = max(1, min(int(timeout_ms or 30000), 600000)) / 1000
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(_anthropic_messages_url(api_base_url), headers=headers, json=body)
        response.raise_for_status()
        payload = response.json()

    usage = payload.get("usage") if isinstance(payload, dict) else {}
    total_tokens = 0
    if isinstance(usage, dict):
        try:
            total_tokens = int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0)
        except Exception:
            total_tokens = 0

    return {
        "text": _extract_anthropic_text(payload if isinstance(payload, dict) else {}),
        "raw": payload,
        "usage": usage if isinstance(usage, dict) else {},
        "total_tokens": total_tokens,
    }


async def call_openai_compatible_chat(
    *,
    api_base_url: str,
    api_key: str,
    model_name: str,
    prompt: str,
    system_prompt: str = "",
    timeout_ms: int = 30000,
    max_tokens: int | None = None,
    temperature: float | None = None,
) -> Dict[str, Any]:
    if not model_name.strip():
        raise ValueError("AI 模型名称不能为空")
    if not prompt.strip():
        raise ValueError("AI 提示词不能为空")
    if _is_anthropic_compatible(api_base_url):
        return await _call_anthropic_compatible_chat(
            api_base_url=api_base_url,
            api_key=api_key,
            model_name=model_name,
            prompt=prompt,
            system_prompt=system_prompt,
            timeout_ms=timeout_ms,
            max_tokens=max_tokens,
            temperature=temperature,
        )

    messages: list[Dict[str, str]] = []
    if system_prompt.strip():
        messages.append({"role": "system", "content": system_prompt.strip()})
    messages.append({"role": "user", "content": prompt})

    body: Dict[str, Any] = {
        "model": model_name.strip(),
        "messages": messages,
    }
    if max_tokens and max_tokens > 0:
        body["max_tokens"] = int(max_tokens)
    if temperature is not None:
        body["temperature"] = max(0, min(2, float(temperature)))

    headers = {"Content-Type": "application/json"}
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"

    timeout = max(1, min(int(timeout_ms or 30000), 600000)) / 1000
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(_chat_completions_url(api_base_url), headers=headers, json=body)
        response.raise_for_status()
        payload = response.json()

    usage = payload.get("usage") if isinstance(payload, dict) else {}
    total_tokens = 0
    if isinstance(usage, dict):
        try:
            total_tokens = int(usage.get("total_tokens") or 0)
        except Exception:
            total_tokens = 0

    return {
        "text": _extract_text(payload if isinstance(payload, dict) else {}),
        "raw": payload,
        "usage": usage if isinstance(usage, dict) else {},
        "total_tokens": total_tokens,
    }
