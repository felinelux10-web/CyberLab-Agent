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



def test_previous_art_topic_search_shows_multiple_saved_candidates_without_restoring(monkeypatch):
    from lab_v4_dev.memory import dialogue_knowledge, session_state

    context = ContextStore()
    memory = DialogueMemory(context)
    manager = ConversationManager(SimpleNamespace(context=context), memory)
    live_session_id = memory.state.session_id
    saved_sessions = [
        {
            "session_id": "saved-art-topic-session-1",
            "session_type": "dialogue",
            "title": "حوار فني محفوظ أول",
            "topic": "النقش البارز والجبس",
        },
        {
            "session_id": "saved-art-topic-session-2",
            "session_type": "dialogue",
            "title": "حوار فني محفوظ ثان",
            "topic": "لوحة فنية بالجبس والألوان",
        },
    ]
    saved_records = {
        item["session_id"]: {
            **item,
            "dialogue_state": {
                "session_id": item["session_id"],
                "last_topic": item["topic"],
            },
        }
        for item in saved_sessions
    }
    evidence_by_session = {
        "saved-art-topic-session-1": {
            "session_id": "saved-art-topic-session-1",
            "source_session_id": "saved-art-topic-session-1",
            "exchange_id": "art-evidence-3",
            "exchange_index": 3,
            "user": "ناقشنا لوحة فنية بالنقش البارز والجبس في الجلسة الأولى.",
            "assistant": "تحدثنا عن تشكيل الجبس وتلوين النقش.",
            "target": "النقش البارز والجبس",
        },
        "saved-art-topic-session-2": {
            "session_id": "saved-art-topic-session-2",
            "source_session_id": "saved-art-topic-session-2",
            "exchange_id": "art-evidence-8",
            "exchange_index": 8,
            "user": "ذكرت أنك تنفذ لوحة فنية بالجبس وتضيف إليها الألوان.",
            "assistant": "ناقشنا تنسيق الألوان مع بروز النقش.",
            "target": "لوحة فنية بالجبس والألوان",
        },
    }
    retrieval_calls = []

    def fake_retrieve(record, query, **kwargs):
        retrieval_calls.append(kwargs)
        if kwargs.get("scope") == "live":
            return []
        if kwargs.get("scope") == "all_saved":
            return list(evidence_by_session.values())
        raise AssertionError(f"unexpected evidence scope: {kwargs.get('scope')}")

    monkeypatch.setattr(session_state, "get_session_index", lambda: saved_sessions)
    monkeypatch.setattr(
        session_state,
        "get_session_by_id",
        lambda session_id: saved_records.get(session_id, {}),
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
    assert [item["session_number"] for item in result["candidate_sessions"]] == [1, 2]
    assert "الجلسة رقم 1" in result["text"]
    assert "الجلسة رقم 2" in result["text"]
    assert "النقش البارز والجبس في الجلسة الأولى" in result["text"]
    assert "لوحة فنية بالجبس وتضيف إليها الألوان" in result["text"]
    assert "اختر رقم الجلسة" in result["text"]
    assert retrieval_calls[0]["scope"] == "live"
    assert retrieval_calls[1]["scope"] == "all_saved"
    assert retrieval_calls[1]["exclude_session_id"] == live_session_id
    assert memory.state.session_id == live_session_id



def test_all_saved_evidence_scope_excludes_live_identity_before_loading(monkeypatch):
    from lab_v4_dev.memory import session_state
    from lab_v4_dev.memory.evidence_retriever import EvidenceRetriever

    records = [
        {"session_id": "live-session", "session_type": "dialogue"},
        {"session_id": "saved-session", "session_type": "dialogue"},
    ]
    loaded = []
    monkeypatch.setattr(session_state, "get_session_index", lambda: records)
    monkeypatch.setattr(
        session_state,
        "get_session_by_id",
        lambda session_id: (
            loaded.append(session_id)
            or {
                "session_id": session_id,
                "session_type": "dialogue",
                "dialogue_state": {"session_id": session_id, "transcript_archive": []},
            }
        ),
    )
    monkeypatch.setattr(
        EvidenceRetriever,
        "_rank_record",
        classmethod(lambda cls, record, query, limit, **kwargs: []),
    )

    result = EvidenceRetriever.retrieve(
        "مشروع فني",
        scope="all_saved",
        exclude_session_id="live-session",
    )

    assert result == []
    assert loaded == ["saved-session"]



def test_unknown_book_and_page_question_uses_user_memory_and_abstains(monkeypatch):
    context = ContextStore()
    memory = DialogueMemory(context)
    memory_searches = []
    gateway_calls = []
    orchestrator_calls = []

    class EmptyUserMemory:
        def search_relevant_facts(self, query, *, limit=12):
            memory_searches.append((query, limit))
            return []

    orchestrator = SimpleNamespace(
        context=context,
        agent=SimpleNamespace(memory=EmptyUserMemory()),
        services=SimpleNamespace(dialogue_memory=memory),
        handle=lambda *args, **kwargs: (
            orchestrator_calls.append((args, kwargs))
            or {"status": "success", "text": "يجب ألا يصل الطلب إلى التنفيذ."}
        ),
    )
    monkeypatch.setattr(
        "lab_v4_dev.conversation.conversation_manager.gateway_ask",
        lambda *args, **kwargs: (
            gateway_calls.append((args, kwargs))
            or {"status": "success", "text": "تخمين غير مسموح."}
        ),
    )
    manager = ConversationManager(orchestrator, memory)

    result = manager.process(
        "ما اسم الكتاب الذي قرأته أمس؟ وما الصفحة التي توقفت عندها؟"
    )

    assert result["status"] == "success"
    assert result["source"] == "persistent_user_memory"
    assert result["evidence_scope"] == "user_memory"
    assert "لا توجد في الذاكرة الدائمة" in result["text"]
    assert memory_searches
    assert gateway_calls == []
    assert orchestrator_calls == []



def test_skip_save_choice_clears_pending_state_and_does_not_capture_next_turn():
    from lab_v4_dev.core.orchestrator_handlers.knowledge import handle_skip_kb

    context = ContextStore()
    context.pending_save = "شرح تقني معلق"
    context.last_result = {
        "text": "شرح تقني",
        "pending_save": "شرح تقني معلق",
        "pending_confirmation": {"kind": "save_kb"},
    }
    memory = DialogueMemory(context)
    manager = ConversationManager(SimpleNamespace(context=context), memory)
    orchestrator = SimpleNamespace(context=context)

    assert manager._pending_confirmation_intent("تجاوز") == Intent.SKIP_KB
    assert manager._pending_confirmation_intent("لا") == Intent.SKIP_KB
    assert manager._pending_confirmation_intent("نعم") == Intent.SAVE_KB

    result = handle_skip_kb(orchestrator, Intent.SKIP_KB, raw="تجاوز")

    assert result["status"] == "success"
    assert context.pending_save is None
    assert "pending_save" not in context.last_result
    assert "pending_confirmation" not in context.last_result
    assert manager._pending_confirmation_intent("مرحبا") is None



def test_process_recalls_user_stated_project_from_live_dialogue_evidence(monkeypatch):
    context = ContextStore()
    memory = DialogueMemory(context)
    session_id = memory.state.session_id
    memory.state.exchange_archive.append({
        "session_id": session_id,
        "exchange_id": "live-project-fact-1",
        "exchange_index": 1,
        "context_kind": "dialogue",
        "conversation_domain": "general",
        "target": "CyberLab Agent",
        "user": (
            "اسم المشروع الذي أعمل عليه هو CyberLab Agent، "
            "وهدفي تطوير وكيل شخصي يعتمد على الذاكرة المحلية والاسترجاع الدقيق."
        ),
        "assistant": "فهمت أنك تعمل على مشروع برمجي شخصي.",
        "response_status": "success",
    })
    gateway_calls = []
    orchestrator_calls = []

    class EmptyUserMemory:
        def search_relevant_facts(self, query, *, limit=12):
            return []

    orchestrator = SimpleNamespace(
        context=context,
        agent=SimpleNamespace(memory=EmptyUserMemory()),
        services=SimpleNamespace(dialogue_memory=memory),
        handle=lambda *args, **kwargs: (
            orchestrator_calls.append((args, kwargs))
            or {"status": "success", "text": "رد تنفيذ غير متوقع"}
        ),
    )
    monkeypatch.setattr(
        "lab_v4_dev.conversation.conversation_manager.gateway_ask",
        lambda *args, **kwargs: (
            gateway_calls.append((args, kwargs))
            or {"status": "success", "text": "إجابة غير مستندة إلى المصدر"}
        ),
    )
    manager = ConversationManager(orchestrator, memory)

    result = manager.process("ما اسم المشروع والهدف الذي ذكرته لك؟")

    assert result["status"] == "success"
    assert result["source"] == "dialogue_memory"
    assert "CyberLab Agent" in result["text"]
    assert "الذاكرة المحلية والاسترجاع الدقيق" in result["text"]
    assert gateway_calls == []
    assert orchestrator_calls == []



def test_knowledge_base_requires_explicit_consent_and_does_not_call_it_validation(monkeypatch):
    from lab_v4_dev.awareness import knowledge_base

    data = {"schema_version": knowledge_base.KB_SCHEMA_VERSION, "records": {}}
    monkeypatch.setattr(knowledge_base, "_load", lambda: data)
    monkeypatch.setattr(knowledge_base, "_save", lambda value: data.update(value))
    answer = (
        "SQL injection is a vulnerability in which untrusted input changes the "
        "structure of a database query. Parameterized queries keep SQL code and "
        "user-supplied values separate. Input validation is an additional control, "
        "not a replacement for parameterization."
    )

    assert knowledge_base.store("SQL Injection", answer, confirmed=False) is False
    assert knowledge_base._load().get("records", {}) == {}

    from lab_v4_dev.dni import knowledge_router
    assert knowledge_router.store_cyber_kb("SQL Injection", answer) is False
    assert knowledge_base._load().get("records", {}) == {}

    assert knowledge_base.store(
        "SQL Injection",
        answer,
        confirmed=True,
        confidence="EXPLICIT",
    ) is True
    saved = next(iter(knowledge_base._load()["records"].values()))
    assert saved["confidence"] == "EXPLICIT"
    assert saved["quality"] == "explicitly_confirmed"
    assert saved["quality"] != "validated"



def test_all_saved_scope_returns_matching_session_evidence_and_excludes_live_session(monkeypatch):
    from lab_v4_dev.memory import session_state
    from lab_v4_dev.memory.evidence_retriever import EvidenceRetriever

    live_id = "active-live-dialogue"
    saved_id = "saved-art-dialogue"
    saved_record = {
        "session_id": saved_id,
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": saved_id,
            "transcript_archive": [
                {
                    "session_id": saved_id,
                    "exchange_id": "saved-art-evidence-1",
                    "exchange_index": 1,
                    "timestamp": "2026-02-01T10:00:00",
                    "target": "مشروع فني بالجبس",
                    "user": "ناقشنا مشروعاً فنياً باستخدام الجبس والنقش البارز.",
                    "assistant": "تحدثنا عن تشكيل الجبس وتلوين النقش الفني.",
                    "response_status": "success",
                }
            ],
        },
    }
    loaded = []
    monkeypatch.setattr(
        session_state,
        "get_session_index",
        lambda: [
            {"session_id": live_id, "session_type": "dialogue"},
            {"session_id": saved_id, "session_type": "dialogue"},
        ],
    )

    def load_session(session_id):
        loaded.append(session_id)
        return saved_record if session_id == saved_id else {}

    monkeypatch.setattr(session_state, "get_session_by_id", load_session)

    evidence = EvidenceRetriever.retrieve(
        "هل تتذكر شيئاً ناقشناه سابقاً عن مشروع فني؟",
        scope="all_saved",
        limit=5,
        exclude_session_id=live_id,
    )

    assert loaded == [saved_id]
    assert evidence
    assert evidence[0]["source_session_id"] == saved_id
    assert evidence[0]["exchange_id"] == "saved-art-evidence-1"
    assert evidence[0]["evidence_scope"] == "all_saved"



def test_general_science_prompt_guards_against_outdated_memory_simplifications():
    from lab_v4_dev.llm.prompt_builder import build_chat_prompt

    system, _ = build_chat_prompt("اشرح الذاكرة البشرية")

    assert "7±2" in system
    assert "تقدير تاريخي" in system
    assert "الذاكرة قصيرة المدى والذاكرة العاملة" in system
    assert "REM وحدها" in system



def test_http_401_is_reported_as_authentication_failure_without_guessing(monkeypatch):
    context = ContextStore()
    memory = DialogueMemory(context)
    gateway_calls = []

    def unexpected_orchestrator_call(*args, **kwargs):
        raise AssertionError("A general knowledge question must not enter tool execution.")

    orchestrator = SimpleNamespace(
        context=context,
        agent=SimpleNamespace(memory=SimpleNamespace(search_relevant_facts=lambda *a, **k: [])),
        services=SimpleNamespace(dialogue_memory=memory),
        handle=unexpected_orchestrator_call,
    )

    def fake_gateway(*args, **kwargs):
        gateway_calls.append((args, kwargs))
        return {
            "status": "error",
            "error": {"code": "HTTP_401", "message": "Unauthorized"},
            "provider_used": "configured_provider",
        }

    monkeypatch.setattr(
        "lab_v4_dev.conversation.conversation_manager.gateway_ask",
        fake_gateway,
    )
    manager = ConversationManager(orchestrator, memory)

    result = manager.process("اشرح الذاكرة البشرية")

    assert gateway_calls
    assert result["status"] == "error"
    assert result["error_kind"] == "provider_auth_error"
    assert result["provider_failure_code"] == "HTTP_401"
    assert "المصادقة" in result["text"]
    assert "مفتاح API" in result["text"]
