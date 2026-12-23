from types import SimpleNamespace

from lab_v4_dev.core.contracts import RouteDecision
from lab_v4_dev.intent.intents import Intent
from lab_v4_dev.memory.session_state import (
    resolve_saved_session_choice,
    search_sessions,
    session_route_contract,
    session_selector,
)
from lab_v4_dev.memory import session_state
from lab_v4_dev.core.orchestrator_handlers.sessions import handle_session_restore
from lab_v4_dev.nlu.conversation_semantics import classify_conversation_semantics


def test_retrieval_feature_complaint_is_not_a_saved_history_request():
    text = "لدينا مشكلة في استرجاع المواضيع السابقة"

    semantics = classify_conversation_semantics(text)
    selection = session_route_contract(text)

    assert semantics["conversation_act"] != "CONVERSATION_HISTORY_QUERY"
    assert selection["kind"] in {"none", "reference"}


def test_historical_topic_search_stays_unselected_until_user_confirms(monkeypatch):
    candidates = [
        {
            "session_id": "dialogue-art",
            "session_type": "dialogue",
            "title": "الفن التشكيلي والنحت البارز",
            "active_goal": "الفن التشكيلي والنحت البارز",
            "match_score": 0.91,
        },
        {
            "session_id": "dialogue-sculpture",
            "session_type": "dialogue",
            "title": "الرسم والنقش",
            "active_goal": "الرسم والنقش",
            "match_score": 0.54,
        },
    ]
    state = SimpleNamespace(session_id="live-session", pending_clarification=None)
    orchestrator = SimpleNamespace(
        services=SimpleNamespace(dialogue_memory=SimpleNamespace(state=state)),
        agent=None,
    )
    decision = RouteDecision(
        route="L-SESSION",
        evidence_scope="saved_sessions",
        intent=Intent.SESSION_RESTORE,
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.search_sessions",
        lambda *args, **kwargs: candidates,
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_index",
        lambda: candidates,
    )

    result = handle_session_restore(
        orchestrator,
        Intent.SESSION_RESTORE,
        raw="استرجع موضوع الفن التشكيلي والنحت البارز الذي ناقشناه سابقاً",
        route_decision=decision,
        session_selector={
            "kind": "search",
            "query": "الفن التشكيلي والنحت البارز",
            "report_mode": "summary",
        },
    )

    assert result["status"] == "needs_clarification"
    assert result["source"] == "saved_session_selector"
    assert "الفن التشكيلي والنحت البارز" in result["text"]
    assert "dialogue-art" in result["text"]
    assert "قرار التوجيه" not in result["text"]
    assert state.pending_clarification["kind"] == "saved_session_choice"


def test_historical_topic_request_without_session_number_selects_archive_search():
    selection = session_route_contract(
        "استرجع موضوع الفن التشكيلي والنحت البارز الذي ناقشناه سابقاً"
    )

    assert selection["kind"] == "search"
    assert selection["output_kind"] == "summary"
    assert "الفن التشكيلي والنحت البارز" in selection["query"]


def test_saved_dialogue_search_matches_simple_arabic_typos(monkeypatch):
    records = [{
        "session_id": "dialogue-art",
        "session_type": "dialogue",
        "status": "completed",
        "title": "جلسة محفوظة",
    }]
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_index",
        lambda: records,
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state._saved_dialogue_search_content",
        lambda item: ["الفن التشكيلي والنحت البارز"],
    )

    matches = search_sessions("التشطيلي النخث", limit=5)

    assert matches
    assert matches[0]["session_id"] == "dialogue-art"


def test_general_previous_topic_question_reads_saved_dialogue_inventory():
    selection = session_route_contract("هل تتذكر أي موضوع سابق ناقشناه من قبل؟")

    assert selection["kind"] == "list"
    assert selection["session_type"] == "dialogue"
    assert selection["report_mode"] == "summaries"


def test_explicit_historical_typo_query_enters_candidate_search():
    selection = session_selector(
        "استرجع موضوع الفن التشطيلي والنخث البارز الذي ناقشناه سابقاً"
    )

    assert selection["kind"] == "search"
    assert "التشطيلي" in selection["query"]
    assert "النخث" in selection["query"]


def test_named_topic_plus_previous_reference_searches_without_restore_verb():
    selection = session_route_contract(
        "هل تتذكر موضوع الفن التشكيلي والنحت البارز الذي ناقشناه سابقاً؟"
    )

    assert selection["kind"] == "search"
    assert selection["query"] == "الفن التشكيلي والنحت البارز"
    assert selection["output_kind"] == "summary"


def test_topic_candidates_show_original_speaker_evidence(monkeypatch):
    session_id = "dialogue-art"
    saved_record = {
        "session_id": session_id,
        "session_type": "dialogue",
        "title": "الفن التشكيلي والنحت البارز",
        "dialogue_state": {
            "session_id": session_id,
            "exchange_archive": [{
                "session_id": session_id,
                "exchange_id": "art-exchange-9",
                "exchange_index": 1,
                "target": "الفن التشكيلي والنحت البارز",
                "user": "ناقشنا تشكيل طبقة الجبس ونحت البارز.",
                "assistant": "يمكنك استخدام أداة مناسبة لتشكيل السطح.",
            }],
        },
    }
    state = SimpleNamespace(session_id="live-session", pending_clarification=None)
    orchestrator = SimpleNamespace(
        services=SimpleNamespace(dialogue_memory=SimpleNamespace(state=state)),
        agent=None,
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.search_sessions",
        lambda *args, **kwargs: [{**saved_record, "match_score": 0.9}],
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_index",
        lambda: [saved_record],
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_by_id",
        lambda session_id: saved_record if session_id == saved_record["session_id"] else {},
    )

    result = handle_session_restore(
        orchestrator,
        Intent.SESSION_RESTORE,
        raw="استرجع موضوع الفن التشكيلي والنحت البارز",
        session_selector={
            "kind": "search",
            "query": "الفن التشكيلي والنحت البارز",
            "report_mode": "summary",
        },
    )

    assert result["status"] == "needs_clarification"
    assert "الجلسة #1" in result["text"]
    assert "دليل المستخدم" in result["text"]
    assert "art-exchange-9" in result["text"]
    assert "ناقشنا تشكيل طبقة الجبس" in result["text"]
    assert "يمكنك استخدام أداة" in result["text"]
    assert state.pending_clarification["candidates"][0]["session_number"] == 1


def test_general_topic_inventory_excludes_the_live_session(monkeypatch):
    live = {
        "session_id": "live-session",
        "session_type": "dialogue",
        "title": "الحوار الجاري",
        "status": "active",
    }
    saved = {
        "session_id": "saved-film-session",
        "session_type": "dialogue",
        "title": "الأفلام",
        "topic": "الأفلام",
        "summary": "نقاش محفوظ عن الأفلام.",
        "status": "completed",
    }
    state = SimpleNamespace(session_id="live-session", pending_clarification=None)
    orchestrator = SimpleNamespace(
        services=SimpleNamespace(dialogue_memory=SimpleNamespace(state=state)),
        agent=None,
    )
    search_calls = []

    def fake_search(query, **kwargs):
        search_calls.append((query, kwargs))
        return [saved]

    monkeypatch.setattr("lab_v4_dev.memory.session_state.search_sessions", fake_search)
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_index",
        lambda: [live, saved],
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_by_id",
        lambda session_id: saved if session_id == saved["session_id"] else {},
    )

    selection = session_route_contract("هل تتذكر أي موضوع سابق ناقشناه من قبل؟")
    result = handle_session_restore(
        orchestrator,
        Intent.SESSION_RESTORE,
        raw="هل تتذكر أي موضوع سابق ناقشناه من قبل؟",
        session_selector=selection,
    )

    assert search_calls == [("", {
        "limit": 5,
        "exclude_session_id": "live-session",
        "session_type": "dialogue",
    })]
    assert "الأفلام" in result["text"]
    assert "الحوار الجاري" not in result["text"]


def test_candidate_choice_accepts_the_displayed_stable_session_number():
    candidates = [{
        "session_id": "saved-session-74",
        "session_number": 74,
        "title": "الفلك والفضاء",
    }]

    assert resolve_saved_session_choice("74", candidates) == "saved-session-74"


def test_saved_dialogue_search_excludes_retrieval_control_exchanges(monkeypatch):
    session_id = "saved-dialogue-control-filter"
    record = {
        "session_id": session_id,
        "session_type": "dialogue",
        "title": "جلسة محفوظة",
    }
    detail = {
        "session_id": session_id,
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": session_id,
            "last_topic": "موضوع عام",
            "exchange_archive": [
                {
                    "session_id": session_id,
                    "exchange_id": "retrieval-control",
                    "user": "ما الأدوات التي ذكرتها؟",
                    "assistant": "ذكرت سكيناً ومفكاً وملعقة.",
                    "target": "الأدوات المنزلية البسيطة",
                },
                {
                    "session_id": session_id,
                    "exchange_id": "original-topic",
                    "user": "أستخدم سكيناً ومفكاً وملعقة في العمل الفني.",
                    "assistant": "يمكن استخدامها لتشكيل السطح.",
                    "target": "الفن التشكيلي",
                },
            ],
        },
    }
    monkeypatch.setattr(
        session_state, "_load_session_detail",
        lambda requested: detail if requested == session_id else {},
    )
    monkeypatch.setattr(
        session_state, "_load_sqlite_dialogue_exchanges", lambda _session_id: [],
    )

    content = session_state._saved_dialogue_search_content(record)
    joined = " ".join(content)

    assert "ما الأدوات التي ذكرتها" not in joined
    assert "ذكرت سكيناً ومفكاً وملعقة" not in joined
    assert "أستخدم سكيناً ومفكاً وملعقة" in joined




def test_saved_dialogue_search_matches_arabic_inflection_variants(monkeypatch):
    records = [{
        "session_id": "dialogue-colors",
        "session_type": "dialogue",
        "status": "completed",
        "title": "جلسة محفوظة",
    }]
    monkeypatch.setattr(
        session_state, "get_session_index", lambda: records,
    )
    monkeypatch.setattr(
        session_state,
        "_saved_dialogue_search_content",
        lambda _item: ["أضفت الألوان الذهبية والبيضاء والزرقاء إلى اللوحة."],
    )

    matches = search_sessions("ما اللون الذي أضفته؟", limit=5)

    assert matches
    assert matches[0]["session_id"] == "dialogue-colors"





def test_saved_session_search_uses_fts_depth_as_a_tie_breaker(monkeypatch):
    records = [
        {
            "session_id": "session-shallow",
            "session_type": "dialogue",
            "status": "completed",
            "title": "جلسة محفوظة",
        },
        {
            "session_id": "session-deep",
            "session_type": "dialogue",
            "status": "completed",
            "title": "جلسة محفوظة",
        },
    ]

    class FakeArchive:
        def search_session_matches(self, query, *, limit, exclude_session_id=None):
            assert query == "الفن التشكيلي"
            assert limit == 100
            assert exclude_session_id is None
            return [
                {
                    "session_id": "session-deep",
                    "best_rank": -3.0,
                    "matched_exchanges": 4,
                    "user_hits": 3,
                },
                {
                    "session_id": "session-shallow",
                    "best_rank": -0.5,
                    "matched_exchanges": 1,
                    "user_hits": 1,
                },
            ]

    monkeypatch.setattr(
        session_state, "get_session_index", lambda: records,
    )
    monkeypatch.setattr(
        session_state,
        "_saved_dialogue_search_content",
        lambda _item: ["الفن التشكيلي والنحت البارز"],
    )

    matches = search_sessions(
        "الفن التشكيلي", limit=2, archive=FakeArchive(),
    )

    assert [item["session_id"] for item in matches] == [
        "session-deep", "session-shallow",
    ]



def test_explicit_restore_topic_query_strips_previous_discussion_clause():
    selection = session_selector(
        "استرجع موضوع الفن التشكيلي والنحت البارز الذي ناقشناه سابقاً"
    )

    assert selection["kind"] == "search"
    assert selection["query"] == "الفن التشكيلي والنحت البارز"




def test_dialogue_search_uses_transcript_not_metadata_when_archive_exists(monkeypatch):
    decoy = {
        "session_id": "metadata-only-decoy",
        "session_type": "dialogue",
        "status": "completed",
        "title": "ما اللون الذي أضفته إلى اللوحة؟",
        "summary": "الألوان الذهبية والبيضاء والزرقاء التي أضفتها إلى اللوحة.",
    }
    actual = {
        "session_id": "transcript-backed-topic",
        "session_type": "dialogue",
        "status": "completed",
        "title": "جلسة محفوظة",
        "summary": "جلسة حوار عامة.",
    }
    details = {
        "metadata-only-decoy": {
            **decoy,
            "dialogue_state": {
                "session_id": "metadata-only-decoy",
                "exchange_archive": [{
                    "session_id": "metadata-only-decoy",
                    "exchange_id": "retrieval-only",
                    "user": "ما الألوان التي ذكرتها؟",
                    "assistant": "ذكرت الألوان الذهبية والبيضاء والزرقاء.",
                }],
            },
        },
        "transcript-backed-topic": {
            **actual,
            "dialogue_state": {
                "session_id": "transcript-backed-topic",
                "exchange_archive": [{
                    "session_id": "transcript-backed-topic",
                    "exchange_id": "original-topic",
                    "user": "أضفت الألوان الذهبية والبيضاء والزرقاء إلى اللوحة.",
                    "assistant": "هذه الألوان استُخدمت في العمل الفني.",
                }],
            },
        },
    }
    monkeypatch.setattr(
        session_state, "get_session_index", lambda: [decoy, actual],
    )
    monkeypatch.setattr(
        session_state, "_load_session_detail",
        lambda session_id: details.get(session_id, {}),
    )
    monkeypatch.setattr(
        session_state, "_load_sqlite_dialogue_exchanges", lambda _session_id: [],
    )

    matches = search_sessions(
        "ما اللون الذي أضفته؟",
        limit=5,
        session_type="dialogue",
    )

    assert [item["session_id"] for item in matches] == [
        "transcript-backed-topic",
    ]


def test_dialogue_search_falls_back_to_metadata_only_without_transcript(monkeypatch):
    legacy = {
        "session_id": "legacy-metadata-topic",
        "session_type": "dialogue",
        "status": "completed",
        "title": "الفن التشكيلي والنحت البارز",
        "summary": "جلسة قديمة عن الفن التشكيلي والنحت البارز.",
    }
    monkeypatch.setattr(
        session_state, "get_session_index", lambda: [legacy],
    )
    monkeypatch.setattr(
        session_state, "_load_session_detail", lambda _session_id: legacy,
    )
    monkeypatch.setattr(
        session_state, "_load_sqlite_dialogue_exchanges", lambda _session_id: [],
    )

    matches = search_sessions(
        "الفن التشكيلي",
        limit=5,
        session_type="dialogue",
    )

    assert matches
    assert matches[0]["session_id"] == "legacy-metadata-topic"



def test_named_topic_previous_reference_supports_common_verb_forms():
    cases = (
        ("هل تتذكر موضوع الفلك الذي ناقشنا فيه سابقاً؟", "الفلك"),
        ("ما موضوع الفلك الذي تحدثنا عنه من قبل؟", "الفلك"),
        ("موضوع الفن الذي تكلمنا فيه في السابق", "الفن"),
    )

    for query, expected_topic in cases:
        selection = session_selector(query)
        assert selection["kind"] == "search"
        assert selection["query"] == expected_topic


