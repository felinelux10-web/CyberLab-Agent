"""Regression tests for natural-language memory recall and general knowledge routing."""

from types import SimpleNamespace

import pytest

from lab_v4_dev.context.context_store import ContextStore
from lab_v4_dev.conversation.conversation_manager import ConversationManager
from lab_v4_dev.conversation.dialogue_memory import DialogueMemory
from lab_v4_dev.intent.intent_parser import (
    _is_general_cultural_request,
    parse,
)
from lab_v4_dev.intent.intents import Intent
from lab_v4_dev.nlu.conversation_semantics import classify_conversation_semantics


@pytest.mark.parametrize(
    "question",
    [
        "هل تتذكر شيئاً ناقشناه سابقاً عن مشروع فني؟",
        "ما اسم المشروع الذي صرحت به قبل قليل؟",
        "ما اسم المشروع والهدف الذي ذكرته لك؟",
        "ما الهدف الذي ذكرته عن المشروع في رسالتي السابقة؟",
    ],
)
def test_project_reference_does_not_suppress_dialogue_history_recall(question):
    signal = classify_conversation_semantics(question)

    assert signal["conversation_act"] == "CONVERSATION_HISTORY_QUERY"
    assert signal["conversation_domain"] == "general"
    if any(marker in question for marker in ("اسم المشروع", "الهدف الذي")):
        assert signal["response_attributes"]["dialogue_response_mode"] == "answer"


def test_ancient_civilizations_are_recognized_as_general_cultural_topics():
    assert _is_general_cultural_request("بلاد الرافدين ومصر القديمة")
    assert _is_general_cultural_request("تاريخ حضارات بلاد الرافدين ومصر القديمة")

    parsed = parse("ما هي حضارات بلاد الرافدين ومصر القديمة؟")
    assert parsed["intent"] == Intent.PERSONAL_CHAT
    assert parsed["conversation_domain"] == "general"



def test_live_recall_of_user_stated_project_returns_user_evidence_not_assistant_guess():
    context = ContextStore()
    memory = DialogueMemory(context)
    manager = ConversationManager(SimpleNamespace(context=context), memory)
    session_id = memory.state.session_id
    exchange = {
        "session_id": session_id,
        "exchange_id": "project-fact-1",
        "exchange_index": 1,
        "context_kind": "dialogue",
        "conversation_domain": "general",
        "target": "CyberLab Agent",
        "user": (
            "اسم المشروع الذي أعمل عليه هو CyberLab Agent، "
            "وهدفي تطوير وكيل شخصي يعتمد على الذاكرة المحلية والاسترجاع الدقيق."
        ),
        "assistant": "فهمت أنك تعمل على مشروع برمجي شخصي.",
    }

    result = manager._answer_dialogue_history(
        "ما اسم المشروع الذي صرحت به قبل قليل؟",
        "answer",
        [exchange],
    )

    assert result["status"] == "success"
    assert "CyberLab Agent" in result["text"]
    assert "الذاكرة المحلية والاسترجاع الدقيق" in result["text"]
    assert result["source"] == "dialogue_memory"
