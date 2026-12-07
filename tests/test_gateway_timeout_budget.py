from types import SimpleNamespace

from lab_v4_dev.llm import gateway
from lab_v4_dev.llm.contracts import LLMError, LLMRequest, LLMResponse
from lab_v4_dev.llm.provider_adapter import LegacyProviderAdapter
from lab_v4_dev.llm.base_provider import BaseProvider
from lab_v4_dev.llm import groq_provider


class _Provider:
    def __init__(self, response, seen):
        self.response = response
        self.seen = seen

    def execute(self, request):
        self.seen.append(request.timeout_ms)
        return self.response


def test_gateway_shares_configured_timeout_budget_across_fallbacks(monkeypatch):
    seen = []
    providers = {
        "openrouter": _Provider(
            LLMResponse.failure(
                LLMError(
                    code="TIMEOUT",
                    message="first provider timed out",
                    provider="openrouter",
                    retryable=True,
                    timeout=True,
                ),
                provider="openrouter",
            ),
            seen,
        ),
        "gemini": _Provider(
            LLMResponse.success("answer", provider="gemini"),
            seen,
        ),
    }
    ticks = iter([10.0, 10.2, 10.7])

    monkeypatch.setattr(gateway, "get_timeout", lambda: 1000)
    monkeypatch.setattr(gateway, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(
        gateway, "route",
        lambda _text: SimpleNamespace(provider="openrouter"),
    )
    monkeypatch.setattr(gateway, "get_active_provider", lambda: "openrouter")
    monkeypatch.setattr(gateway, "get_fallback_provider", lambda: "gemini")
    monkeypatch.setattr(gateway, "is_provider_available", lambda _name: True)
    monkeypatch.setattr(gateway, "is_provider_enabled", lambda _name: True)
    monkeypatch.setattr(gateway, "get_provider", lambda name: providers[name])

    result = gateway.ask("hello", provider_allowed=True)

    assert result["status"] == "success"
    assert result["text"] == "answer"
    assert len(seen) == 2
    assert 750 <= seen[0] <= 850
    assert 250 <= seen[1] <= 350


def test_gateway_rejects_invalid_timeout_before_provider_access(monkeypatch):
    calls = []
    monkeypatch.setattr(gateway, "get_timeout", lambda: 0)
    monkeypatch.setattr(gateway, "get_provider", lambda _name: calls.append("provider"))

    result = gateway.ask("hello", provider_allowed=True)

    assert result["status"] == "error"
    assert result["error"]["code"] == "INVALID_PROVIDER_TIMEOUT"
    assert calls == []


def test_legacy_adapter_preserves_canonical_request_timeout():
    seen = []

    class CanonicalProvider(BaseProvider):
        def execute(self, request):
            seen.append(request.timeout_ms)
            return LLMResponse.success("ok", provider="test")

    adapter = LegacyProviderAdapter("test", CanonicalProvider())
    adapter.execute(LLMRequest(prompt="hello", timeout_ms=4321))

    assert seen == [4321]


def test_groq_provider_forwards_timeout_to_legacy_client(monkeypatch):
    seen = []

    def fake_groq_ask(**kwargs):
        seen.append(kwargs.get("timeout_ms"))
        return {"status": "success", "text": "ok"}

    monkeypatch.setattr(groq_provider, "groq_ask", fake_groq_ask)
    response = groq_provider.GroqProvider().execute(
        LLMRequest(prompt="hello", timeout_ms=2345)
    )

    assert response.status == "success"
    assert seen == [2345]


def test_groq_client_classifies_timeout_and_uses_request_budget(monkeypatch):
    import requests

    from lab_v4_dev.llm import groq_client

    seen = []

    def timeout_post(*_args, **kwargs):
        seen.append(kwargs.get("timeout"))
        raise requests.Timeout("network timeout")

    monkeypatch.setattr(groq_client, "_load_key", lambda: "test-key")
    monkeypatch.setattr(groq_client.requests, "post", timeout_post)

    result = groq_client.ask("hello", timeout_ms=2500)

    assert seen == [2.5]
    assert result["code"] == "TIMEOUT"
    assert result["retryable"] is True
    assert result["timeout"] is True
