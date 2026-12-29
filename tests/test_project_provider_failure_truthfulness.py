from types import SimpleNamespace

import lab_v4_dev.conversation.conversation_manager as manager_module
from lab_v4_dev.context.context_store import ContextStore
from lab_v4_dev.conversation.conversation_manager import ConversationManager


class _Orchestrator:
    context = ContextStore()

    def handle(self, *args, **kwargs):
        raise AssertionError("project explanation must not execute an operation")


def test_project_provider_failure_is_not_reported_as_missing_evidence(monkeypatch):
    evidence = {
        "type": "component",
        "components": [{
            "name": "ConversationManager",
            "path": "lab_v4_dev/conversation/conversation_manager.py",
            "functions": ["process", "_dispatch"],
            "classes": ["ConversationManager"],
            "imports": [],
            "related_to": [],
        }],
        "current_project_knowledge": True,
    }

    monkeypatch.setattr(
        manager_module,
        "retrieve_for_question",
        lambda *_args, **_kwargs: evidence,
    )
    monkeypatch.setattr(
        manager_module,
        "build_chat_prompt",
        lambda *_args, **_kwargs: ("system", "grounded project prompt"),
    )
    monkeypatch.setattr(
        manager_module,
        "gateway_ask",
        lambda *_args, **_kwargs: {
            "status": "error",
            "text": "",
            "provider_used": "openrouter",
            "model": "test-model",
            "provider_chain": ["openrouter"],
            "error": {
                "code": "HTTP_401",
                "provider": "openrouter",
                "message": "authentication rejected",
            },
        },
    )

    manager = ConversationManager(_Orchestrator())
    result = manager.process(
        "ما وظيفة ConversationManager في المشروع الحالي؟"
    )

    assert result["status"] == "provider_error"
    assert result["source"] == "provider_gateway"
    assert result["provider_used"] == "openrouter"
    assert result["error"]["code"] == "HTTP_401"
    assert "تعذر الاتصال بالمزوّد" in result["text"]
    assert "أدلة كافية" not in result["text"]
    assert "لا تتوفر" not in result["text"]
