import pytest
import sys
import types

playwright_module = types.ModuleType("playwright")
playwright_async_api_module = types.ModuleType("playwright.async_api")
playwright_async_api_module.async_playwright = lambda: None
playwright_async_api_module.Page = object
sys.modules.setdefault("playwright", playwright_module)
sys.modules.setdefault("playwright.async_api", playwright_async_api_module)

from app.core import executor as executor_module


class FakeDb:
    def close(self):
        pass


@pytest.mark.asyncio
async def test_ai_interaction_logs_resolved_prompt_and_response(monkeypatch):
    async def fake_call_openai_compatible_chat(**kwargs):
        assert kwargs["prompt"] == "hello Alice"
        assert kwargs["system_prompt"] == "system Alice"
        return {
            "text": "hi Alice",
            "usage": {"total_tokens": 7},
            "total_tokens": 7,
        }

    monkeypatch.setattr(executor_module, "SessionLocal", lambda: FakeDb())
    monkeypatch.setattr(
        executor_module,
        "get_ai_profile_for_execution",
        lambda db, profile_id: {
            "enabled": True,
            "label": "联网轻量级模型",
            "model_name": "deepseek-v4-flash",
            "api_base_url": "https://api.deepseek.com/anthropic",
            "api_key": "fake",
            "token_limit_total": 100,
            "token_used_total": 3,
        },
    )
    monkeypatch.setattr(executor_module, "call_openai_compatible_chat", fake_call_openai_compatible_chat)
    monkeypatch.setattr(executor_module, "add_ai_usage", lambda db, profile_id, used_tokens: 10)

    action_executor = executor_module.ActionExecutor()
    logs: list[str] = []
    action_executor._log = logs.append

    await action_executor._execute_ai_interaction(
        {
            "type": "ai_interaction",
            "ai_profile": "online_light",
            "prompt": "hello ${name}",
            "system_prompt": "system ${name}",
            "save_as": "ai_response",
        },
        {"name": "Alice"},
    )

    assert action_executor.context_vars["ai_response"] == "hi Alice"
    assert any("AI 系统提示词:\nsystem Alice" in item for item in logs)
    assert any("AI 提交提示词:\nhello Alice" in item for item in logs)
    assert any("AI 返回结果:\nhi Alice" in item for item in logs)
    assert any("AI Token 用量: 本次 7，累计 10" in item for item in logs)
    assert all("fake" not in item for item in logs)
