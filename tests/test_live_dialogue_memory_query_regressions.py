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



def test_previous_art_topic_search_shows_saved_evidence_without_restoring_session(monkeypatch):
    from lab_v4_dev.memory import dialogue_knowledge, session_state

    context = ContextStore()
    memory = DialogueMemory(context)
    manager = ConversationManager(SimpleNamespace(context=context), memory)
    live_session_id = memory.state.session_id
    saved_session_id = "saved-art-topic-session"
    index_record = {
        "session_id": saved_session_id,
        "session_type": "dialogue",
        "title": "حوار فني محفوظ",
        "topic": "النقش البارز والجبس",
    }
    saved_record = {
        **index_record,
        "dialogue_state": {
            "session_id": saved_session_id,
            "last_topic": "النقش البارز والجبس",
        },
    }
    evidence = {
        "session_id": saved_session_id,
        "exchange_id": "art-evidence-3",
        "exchange_index": 3,
        "user": "ناقشنا لوحة فنية بالنقش البارز والجبس.",
        "assistant": "تحدثنا عن تشكيل الجبس وتلوين النقش.",
        "target": "النقش البارز والجبس",
    }
    search_calls = []

    def fake_search(query, **kwargs):
        search_calls.append((query, kwargs))
        return [index_record]

    def fake_retrieve(record, query, **kwargs):
        if kwargs.get("scope") == "live":
            return []
        assert kwargs.get("session_id") == saved_session_id
        return [evidence]

    monkeypatch.setattr(session_state, "search_sessions", fake_search)
    monkeypatch.setattr(session_state, "get_session_index", lambda: [index_record])
    monkeypatch.setattr(
        session_state,
        "get_session_by_id",
        lambda session_id: saved_record if session_id == saved_session_id else {},
    )
    monkeypatch.setattr(
        dialogue_knowledge,
        "retrieve_dialogue_evidence",
        fake_retrieve,
    )

    result = manager._conversation_history_answer(
        "هل تتذكر شيئاً ناقشناه سابقاً عن مشروع فني؟",
        {
            "conversation_act": "CONVERSATION_HISTORY_QUERY",
            "response_attributes": {"dialogue_response_mode": "summary"},
        },
    )

    assert result["source"] == "saved_dialogue_search"
    assert result["status"] == "needs_clarification"
    assert result["candidate_sessions"][0]["session_number"] == 1
    assert "النقش البارز والجبس" in result["text"]
    assert search_calls[0][1]["exclude_session_id"] == live_session_id
    assert memory.state.session_id == live_session_id
