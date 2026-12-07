from types import SimpleNamespace

import lab_v4_dev.llm.gateway as gateway
from lab_v4_dev.llm.contracts import LLMError, LLMResponse


class _Provider:
    def __init__(self, response):
        self.response = response

    def execute(self, _request):
        return self.response


def test_dummy_fallback_does_not_overwrite_the_real_provider_error(monkeypatch):
    monkeypatch.setattr(
        gateway,
        "route",
        lambda _text: SimpleNamespace(provider="openrouter"),
    )
    monkeypatch.setattr(gateway, "get_fallback_provider", lambda: "dummy")
    monkeypatch.setattr(
        gateway,
        "is_provider_available",
        lambda name: name in {"openrouter", "dummy"},
    )
    monkeypatch.setattr(
        gateway,
        "is_provider_enabled",
        lambda name: name == "openrouter",
    )
    monkeypatch.setattr(
        gateway,
        "get_provider",
        lambda name: (
            _Provider(LLMResponse.failure(
                LLMError(
                    code="TIMEOUT",
                    message="provider timed out",
                    provider="openrouter",
                    retryable=True,
                    timeout=True,
                ),
                provider="openrouter",
            ))
            if name == "openrouter"
            else _Provider(LLMResponse.fallback("dummy echo", provider="dummy"))
        ),
    )

    result = gateway.ask("ordinary conversational question", provider_allowed=True)

    assert result["status"] == "error"
    assert result["provider_used"] == "openrouter"
    assert result["error"]["code"] == "TIMEOUT"
    assert result["text"] != "dummy echo"
    assert any(
        item["code"] == "FALLBACK_NOT_ACCEPTED"
        for item in result["metadata"]["provider_errors"]
    )



def test_gateway_does_not_rotate_to_unconfigured_online_providers(monkeypatch):
    calls = []

    monkeypatch.setattr(
        gateway,
        "route",
        lambda _text: SimpleNamespace(provider="groq"),
    )
    monkeypatch.setattr(gateway, "get_fallback_provider", lambda: "local")
    monkeypatch.setattr(
        gateway,
        "is_provider_available",
        lambda name: name in {"groq", "openrouter"},
    )
    monkeypatch.setattr(gateway, "is_provider_enabled", lambda _name: True)

    def provider_for(name):
        calls.append(name)
        if name == "groq":
            return _Provider(LLMResponse.failure(
                LLMError(
                    code="TIMEOUT",
                    message="selected provider timed out",
                    provider="groq",
                    retryable=True,
                    timeout=True,
                ),
                provider="groq",
            ))
        return _Provider(LLMResponse.success(
            "must not be used as an implicit fallback",
            provider="openrouter",
        ))

    monkeypatch.setattr(gateway, "get_provider", provider_for)

    result = gateway.ask("ordinary conversational question", provider_allowed=True)

    assert calls == ["groq"]
    assert result["status"] == "error"
    assert result["provider_used"] == "groq"
    assert result["error"]["code"] == "TIMEOUT"
