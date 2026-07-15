from app.services.ai_client import _anthropic_messages_url, _chat_completions_url, _is_anthropic_compatible


def test_openai_compatible_url_appends_chat_completions():
    assert _chat_completions_url("https://api.deepseek.com") == "https://api.deepseek.com/chat/completions"
    assert _chat_completions_url("https://api.deepseek.com/v1") == "https://api.deepseek.com/v1/chat/completions"


def test_anthropic_compatible_url_appends_messages_endpoint():
    assert _is_anthropic_compatible("https://api.deepseek.com/anthropic") is True
    assert (
        _anthropic_messages_url("https://api.deepseek.com/anthropic")
        == "https://api.deepseek.com/anthropic/v1/messages"
    )
