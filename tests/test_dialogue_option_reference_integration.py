from types import SimpleNamespace

from lab_v4_dev.context.context_store import ContextStore
from lab_v4_dev.conversation.conversation_manager import ConversationManager
from lab_v4_dev.conversation.dialogue_memory import DialogueMemory


def test_process_resolves_option_three_from_last_assistant_reply_and_continues(monkeypatch):
    context = ContextStore()
    memory = DialogueMemory(context)
    session_id = memory.state.session_id
    assistant_reply = (
        "يمكننا المتابعة بأحد الاقتراحات:\n"
        "1. إصلاح آلية حفظ السياق بعد كل تبادل.\n"
        "2. تحسين استرجاع الموضوعات السابقة.\n"
        "3. ربط اختياراتك بقائمة الاقتراحات التي عرضتها عليك."
    )
    memory.state.last_topic = "تحسين الحوار"
    memory.state.last_assistant_response = assistant_reply
    memory.state.exchange_archive = [{
        "session_id": session_id,
        "exchange_id": "assistant-offered-options",
        "exchange_index": 1,
        "user": "أعطني ثلاثة اقتراحات لتحسين الحوار.",
        "assistant": assistant_reply,
        "intent": "personal_chat",
        "target": "تحسين الحوار",
        "conversation_domain": "general",
        "context_kind": "dialogue",
        "context_transition": "new_independent",
    }]

    orchestrator = SimpleNamespace(context=context)
    manager = ConversationManager(orchestrator, memory)
    captured = {}

    def dispatch(text, mode, parsed, **kwargs):
        captured.update({
            "text": text,
            "mode": mode,
            "parsed": parsed,
            **kwargs,
        })
        return {
            "status": "success",
            "source": "test_dispatch",
            "text": "سأتابع بناءً على الاقتراح المحدد.",
            "executed": False,
        }

    monkeypatch.setattr(manager, "_dispatch", dispatch)

    result = manager.process("اقتراح 3")

    assert result["status"] == "success"
    assert captured["parsed"]["semantic_pattern"] == "ASSISTANT_OPTION_SELECTION"
    assert captured["parsed"]["target"] == (
        "ربط اختياراتك بقائمة الاقتراحات التي عرضتها عليك."
    )
    assert captured["context_transition"] == "continue"
    assert "الاقتراح رقم 3" in captured["text"]
    assert "ربط اختياراتك بقائمة الاقتراحات" in captured["text"]
    assert captured["chat_history"][-1]["content"] == assistant_reply


def test_bare_number_is_accepted_only_when_the_previous_reply_offered_options(monkeypatch):
    context = ContextStore()
    memory = DialogueMemory(context)
    session_id = memory.state.session_id
    assistant_reply = (
        "اختر أحد الاقتراحات التالية:\\n"
        "1. إصلاح التطبيع.\\n"
        "2. إصلاح ربط السياق.\\n"
        "3. اختبار استمرار الحوار."
    )
    memory.state.last_assistant_response = assistant_reply
    memory.state.exchange_archive = [{
        "session_id": session_id,
        "exchange_id": "numbered-assistant-options",
        "exchange_index": 1,
        "user": "أعطني خيارات للعمل.",
        "assistant": assistant_reply,
        "intent": "personal_chat",
        "target": "العمل",
        "conversation_domain": "general",
        "context_kind": "dialogue",
        "context_transition": "new_independent",
    }]
    manager = ConversationManager(SimpleNamespace(context=context), memory)
    captured = {}

    def dispatch(text, mode, parsed, **kwargs):
        captured.update({"text": text, "parsed": parsed, **kwargs})
        return {"status": "success", "source": "test_dispatch", "text": "تم تحديد الخيار."}

    monkeypatch.setattr(manager, "_dispatch", dispatch)
    result = manager.process("3")

    assert result["status"] == "success"
    assert captured["parsed"]["semantic_pattern"] == "ASSISTANT_OPTION_SELECTION"
    assert captured["parsed"]["target"] == "اختبار استمرار الحوار."
    assert "الاقتراح رقم 3" in captured["text"]
