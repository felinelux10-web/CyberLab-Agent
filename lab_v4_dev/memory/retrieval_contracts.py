"""Typed adapters for the existing memory retrieval paths.

This layer normalizes request scope and result provenance without replacing
ConversationArchive, session_state.search_sessions, or EvidenceRetriever.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class RetrievalRequest:
    query: str
    scope: str
    session_id: str | None = None
    exclude_session_id: str | None = None
    limit: int = 8

    def __post_init__(self) -> None:
        object.__setattr__(self, "query", str(self.query or "").strip())
        normalized_scope = str(self.scope or "").strip().casefold()
        if normalized_scope not in {"live", "saved", "all_saved"}:
            raise ValueError(f"unsupported retrieval scope: {normalized_scope}")
        object.__setattr__(self, "scope", normalized_scope)
        object.__setattr__(
            self, "session_id", str(self.session_id or "").strip() or None,
        )
        object.__setattr__(
            self,
            "exclude_session_id",
            str(self.exclude_session_id or "").strip() or None,
        )
        object.__setattr__(self, "limit", max(1, min(100, int(self.limit))))


@dataclass(frozen=True, slots=True)
class RetrievalHit:
    scope: str
    source_type: str
    session_id: str | None
    exchange_index: int | None
    text: str
    match_reason: str
    origin: str
    score: float = 0.0
    exchange_id: str | None = None
    matched_terms: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "matched_terms", tuple(self.matched_terms or ()))
        object.__setattr__(
            self, "metadata", MappingProxyType(dict(self.metadata or {})),
        )


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    request: RetrievalRequest
    hits: tuple[RetrievalHit, ...]
    status: str
    reason: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "hits", tuple(self.hits or ()))


def _as_float(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _result(
    request: RetrievalRequest,
    hits: list[RetrievalHit],
    *,
    matched_reason: str,
    empty_reason: str,
) -> RetrievalResult:
    return RetrievalResult(
        request=request,
        hits=tuple(hits),
        status="matched" if hits else "empty",
        reason=matched_reason if hits else empty_reason,
    )


def _adapt_session_candidates(
    request: RetrievalRequest,
    candidates: list[dict],
) -> list[RetrievalHit]:
    hits = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        session_id = str(candidate.get("session_id") or "").strip()
        if not session_id:
            continue
        title = str(candidate.get("title") or "").strip()
        topic = str(candidate.get("topic") or "").strip()
        summary = str(candidate.get("summary") or "").strip()
        text = "\n".join(part for part in (title, topic, summary) if part)
        score = _as_float(candidate.get("match_score"))
        matched_exchanges = _as_int(candidate.get("_fts_matched_exchanges")) or 0
        user_hits = _as_int(candidate.get("_fts_user_hits")) or 0
        match_reason = f"session_content_score={score:.4f}"
        if matched_exchanges:
            match_reason += (
                f"; fts_matched_exchanges={matched_exchanges}"
                f"; fts_user_hits={user_hits}"
            )
        origin = (
            "session_index+conversation_fts"
            if matched_exchanges
            else "session_index"
        )
        metadata = {
            key: value for key, value in candidate.items()
            if key not in {"_dialogue_content", "_dialogue_session_id"}
        }
        hits.append(RetrievalHit(
            scope=request.scope,
            source_type="session_candidate",
            session_id=session_id,
            exchange_index=None,
            text=text,
            match_reason=match_reason,
            origin=origin,
            score=score,
            metadata=metadata,
        ))
    return hits


def _adapt_dialogue_evidence(
    request: RetrievalRequest,
    records: list[dict],
) -> list[RetrievalHit]:
    hits = []
    for record in records:
        if not isinstance(record, dict):
            continue
        evidence_session_id = str(record.get("session_id") or "").strip() or None
        source_session_id = (
            str(record.get("source_session_id") or "").strip()
            or evidence_session_id
            or request.session_id
        )
        user_text = str(record.get("user") or "").strip()
        assistant_text = str(record.get("assistant") or "").strip()
        text_parts = []
        if user_text:
            text_parts.append(f"المستخدم: {user_text}")
        if assistant_text:
            text_parts.append(f"المساعد: {assistant_text}")
        if not text_parts:
            continue
        raw_terms = record.get("matched_terms") or ()
        if isinstance(raw_terms, str):
            matched_terms = (raw_terms,) if raw_terms else ()
        else:
            matched_terms = tuple(
                str(term).strip() for term in raw_terms if str(term).strip()
            )
        match_reason = (
            "matched_terms=" + ", ".join(matched_terms)
            if matched_terms
            else "lexical_dialogue_match"
        )
        origin = str(record.get("origin") or record.get("source") or "").strip()
        if not origin:
            if (
                source_session_id
                and evidence_session_id
                and source_session_id != evidence_session_id
            ):
                origin = "nested_dialogue_archive"
            elif request.scope == "live":
                origin = "live_dialogue_memory"
            else:
                origin = "saved_dialogue_archive"
        metadata = dict(record)
        metadata["evidence_session_id"] = evidence_session_id
        hits.append(RetrievalHit(
            scope=str(record.get("evidence_scope") or request.scope),
            source_type=str(record.get("source_type") or "dialogue_exchange"),
            session_id=source_session_id,
            exchange_index=_as_int(record.get("exchange_index")),
            text="\n".join(text_parts),
            match_reason=match_reason,
            origin=origin,
            score=_as_float(record.get("score")),
            exchange_id=str(record.get("exchange_id") or "").strip() or None,
            matched_terms=matched_terms,
            metadata=metadata,
        ))
    return hits


def search_saved_sessions(
    request: RetrievalRequest,
    *,
    archive=None,
    status: str | None = None,
    project: str | None = None,
    session_type: str | None = "dialogue",
) -> RetrievalResult:
    """Adapt the existing saved-session candidate search to RetrievalResult."""
    if request.scope not in {"saved", "all_saved"}:
        raise ValueError("saved-session search requires saved or all_saved scope")
    from lab_v4_dev.memory import session_state

    kwargs = {
        "status": status,
        "project": project,
        "limit": request.limit,
        "exclude_session_id": request.exclude_session_id,
        "session_type": session_type,
    }
    if callable(getattr(archive, "search_session_matches", None)):
        kwargs["archive"] = archive
    candidates = session_state.search_sessions(request.query, **kwargs)
    hits = _adapt_session_candidates(request, candidates)
    return _result(
        request, hits,
        matched_reason="saved_session_candidates_found",
        empty_reason="no_saved_session_candidates",
    )


def retrieve_dialogue_evidence(
    request: RetrievalRequest,
    *,
    record: dict | None = None,
    archive=None,
    live_state=None,
) -> RetrievalResult:
    """Adapt the existing EvidenceRetriever output to typed provenance hits."""
    from lab_v4_dev.memory.evidence_retriever import EvidenceRetriever

    records = EvidenceRetriever.retrieve(
        request.query,
        scope=request.scope,
        session_id=request.session_id,
        live_state=live_state,
        archive=archive,
        record=record,
        limit=min(request.limit, 32),
        exclude_session_id=request.exclude_session_id,
    )
    hits = _adapt_dialogue_evidence(request, records)
    return _result(
        request, hits,
        matched_reason="dialogue_evidence_found",
        empty_reason="no_matching_dialogue_evidence",
    )


__all__ = [
    "RetrievalHit",
    "RetrievalRequest",
    "RetrievalResult",
    "retrieve_dialogue_evidence",
    "search_saved_sessions",
]
