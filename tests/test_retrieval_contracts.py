from lab_v4_dev.memory.evidence_retriever import EvidenceRetriever
from lab_v4_dev.memory import session_state
from lab_v4_dev.memory.retrieval_contracts import (
    RetrievalRequest,
    retrieve_dialogue_evidence,
    search_saved_sessions,
)


def test_session_candidate_adapter_preserves_scope_and_fts_provenance(monkeypatch):
    candidate = {
        "session_id": "saved-art-session",
        "title": "جلسة محفوظة",
        "topic": "الفن التشكيلي",
        "summary": "حوار عن الفن والنحت.",
        "match_score": 0.74,
        "_fts_matched_exchanges": 3,
        "_fts_user_hits": 2,
        "_fts_best_rank": -2.4,
        "_dialogue_content": ["نص تبادل لا يجب نسخه إلى metadata"],
    }
    monkeypatch.setattr(
        session_state, "search_sessions",
        lambda query, **kwargs: [candidate],
    )
    request = RetrievalRequest(
        query="الفن التشكيلي",
        scope="saved",
        exclude_session_id="active-session",
        limit=5,
    )

    result = search_saved_sessions(request, session_type="dialogue")
    hit = result.hits[0]

    assert result.status == "matched"
    assert hit.scope == "saved"
    assert hit.source_type == "session_candidate"
    assert hit.session_id == "saved-art-session"
    assert hit.exchange_index is None
    assert hit.origin == "session_index+conversation_fts"
    assert "fts_matched_exchanges=3" in hit.match_reason
    assert "_dialogue_content" not in hit.metadata


def test_dialogue_evidence_adapter_preserves_exchange_provenance(monkeypatch):
    raw_evidence = {
        "session_id": "nested-dialogue-owner",
        "source_session_id": "saved-parent-session",
        "exchange_id": "exchange-7",
        "exchange_index": 7,
        "user": "ناقشنا الفن التشكيلي والنحت البارز.",
        "assistant": "تحدثنا عن معالجة الشكل والسطح.",
        "matched_terms": ["الفن", "النحت"],
        "score": 1.75,
        "evidence_scope": "saved",
    }
    monkeypatch.setattr(
        EvidenceRetriever, "retrieve",
        lambda *args, **kwargs: [raw_evidence],
    )
    request = RetrievalRequest(
        query="الفن التشكيلي",
        scope="saved",
        session_id="saved-parent-session",
        limit=1,
    )

    result = retrieve_dialogue_evidence(
        request,
        record={"session_id": "saved-parent-session"},
    )
    hit = result.hits[0]

    assert result.status == "matched"
    assert hit.scope == "saved"
    assert hit.source_type == "dialogue_exchange"
    assert hit.session_id == "saved-parent-session"
    assert hit.exchange_index == 7
    assert hit.exchange_id == "exchange-7"
    assert hit.origin == "nested_dialogue_archive"
    assert hit.matched_terms == ("الفن", "النحت")
    assert "المستخدم: ناقشنا الفن التشكيلي" in hit.text
    assert hit.metadata["evidence_session_id"] == "nested-dialogue-owner"


def test_empty_dialogue_evidence_result_is_explicit(monkeypatch):
    monkeypatch.setattr(
        EvidenceRetriever, "retrieve",
        lambda *args, **kwargs: [],
    )
    request = RetrievalRequest(
        query="موضوع غير موجود",
        scope="saved",
        session_id="saved-session",
        limit=1,
    )

    result = retrieve_dialogue_evidence(request)

    assert result.status == "empty"
    assert result.reason == "no_matching_dialogue_evidence"
    assert result.hits == ()


def test_retrieval_request_rejects_unknown_scope():
    try:
        RetrievalRequest(query="test", scope="unknown")
    except ValueError as exc:
        assert "unsupported retrieval scope" in str(exc)
    else:
        raise AssertionError("unknown scope must be rejected")
