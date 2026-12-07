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


def test_identity_style_constraint_reaches_prompt_without_project_knowledge(monkeypatch):
    import lab_v4_dev.conversation.conversation_manager as module

    calls = []
    monkeypatch.setattr(
        module,
        "gateway_ask",
        lambda prompt, **kwargs: calls.append((prompt, kwargs)) or {
            "status": "success",
            "text": "أنا مساعدك، ونهضر معاك بشكل ودي.",
            "provider_used": "test",
        },
    )
    context = ContextStore()
    manager = ConversationManager(
        SimpleNamespace(context=context),
        DialogueMemory(context),
    )

    result = manager.process("من أنت؟ تحدث معي بالعامية وكن ودودا")

    assert result["status"] == "success"
    assert result["semantic_request"]["response_attributes"]["formality"] == "colloquial"
    assert result["semantic_request"]["response_attributes"]["tone"] == "warm"
    assert calls
    system = calls[-1][1]["system"]
    assert "لهجة محكية واضحة ومهذبة" in system
    assert "نبرة ودودة ومحترمة" in system
    assert "=== أدلة المكونات من الشفرة ===" not in system
