from types import SimpleNamespace

from lab_v4_dev.context.context_store import ContextStore
from lab_v4_dev.conversation.conversation_manager import ConversationManager
from lab_v4_dev.conversation.dialogue_memory import DialogueMemory
from lab_v4_dev.intent.intent_parser import parse


def test_identity_question_preserves_colloquial_warm_constraints():
    parsed = parse("من أنت؟ تحدث معي بالعامية وكن ودودا")
    assert parsed["intent"] == "agent_identity"
    assert parsed["response_attributes"] == {
        "formality": "colloquial",
        "tone": "warm",
    }


def test_identity_style_constraint_is_applied_by_local_self_answer(monkeypatch):
    import lab_v4_dev.conversation.conversation_manager as module

    calls = []

    def forbidden_gateway(prompt, **kwargs):
        calls.append((prompt, kwargs))
        raise AssertionError("identity answers must not use the provider")

    def forbidden_project_retrieval(*_args, **_kwargs):
        raise AssertionError("identity answers must not retrieve project knowledge")

    monkeypatch.setattr(module, "gateway_ask", forbidden_gateway)
    monkeypatch.setattr(module, "retrieve_for_question", forbidden_project_retrieval)
    context = ContextStore()
    manager = ConversationManager(
        SimpleNamespace(context=context),
        DialogueMemory(context),
    )

    result = manager.process("من أنت؟ تحدث معي بالعامية وكن ودودا")

    assert result["status"] == "success"
    assert result["source"] == "local_agent_self_knowledge"
    assert result["provider_used"] is False
    assert result["semantic_request"]["response_attributes"]["formality"] == "colloquial"
    assert result["semantic_request"]["response_attributes"]["tone"] == "warm"
    assert calls == []
    assert "كنعاونك" in result["text"]
    assert "نبرة ودودة" in result["text"]
