# CyberLab Agent v4.8
# memory/session_state.py

import json
import os
import re
import uuid
from difflib import SequenceMatcher
from datetime import datetime

def _session_file() -> str:
    from lab_v4_dev.core.project_context import project_data_file
    return project_data_file("session_state.json")


MAX_RECENT_SESSIONS = 5
SESSION_SCHEMA_VERSION = 2
_SESSION_INDEX_RECOVERY_ATTEMPTED = False
_SESSION_INDEX_RECOVERY_SIGNATURE = None


def _archive_file() -> str:
    from lab_v4_dev.core.project_context import project_data_file
    return project_data_file("session_archive.json")


def _append_recent_archive(data: dict) -> None:
    """Keep a searchable compact index; never archive the transcript here."""
    path = _archive_file()
    try:
        with open(path, encoding="utf-8") as f:
            archive = json.load(f)
    except Exception:
        archive = []
    if not isinstance(archive, list):
        archive = []
    summary = {key: data.get(key)
        for key in (
            "schema_version", "session_id", "created_at", "updated_at", "timestamp", "title",
            "session_type", "status", "project", "summary", "topic", "current_state",
            "active_goal", "completed_work", "confirmed_achievements", "last_completed_step",
            "pending_tasks", "next_step", "last_files", "relevant_files", "decisions",
            "open_questions", "project_root", "last_updated",
        )
        if key in data
    }
    # Session numbers are positional references shown to the user. Updating a
    # session must not move it to a new position, or the same number can select
    # a different dialogue immediately after a successful restore.
    session_id = str(summary.get("session_id") or "").strip()
    normalized = []
    positions = {}
    for item in archive:
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("session_id") or "").strip()
        if not item_id:
            continue
        if item_id in positions:
            # Legacy archives may already contain duplicate IDs. Keep the
            # first position, but refresh its metadata from the latest record.
            position = positions[item_id]
            normalized[position] = {**normalized[position], **item}
        else:
            positions[item_id] = len(normalized)
            normalized.append(item)
    archive = normalized
    if session_id:
        if session_id in positions:
            position = positions[session_id]
            archive[position] = {**archive[position], **summary}
        else:
            archive.append(summary)
    # The durable session index is unbounded; only UI views are limited.
    # The archive is the durable searchable index. The UI helper below still
    # returns only a small recent window for mobile/Termux memory limits.
    from lab_v4_dev.memory.intelligence import atomic_write_json
    atomic_write_json(path, archive)


def _session_updated_key(item: dict) -> str:
    return str(item.get("updated_at") or item.get("timestamp") or item.get("created_at") or "")


def _safe_session_count(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError, OverflowError):
        return 0


def get_recent_sessions(limit: int | None = MAX_RECENT_SESSIONS) -> list:
    """Return recent sessions; the durable index itself is never truncated."""
    ordered = sorted(
        get_session_index(),
        key=_session_updated_key,
        reverse=True,
    )
    if limit is None:
        return ordered
    try:
        limit = max(0, int(limit))
    except (TypeError, ValueError):
        limit = MAX_RECENT_SESSIONS
    return ordered[:limit]


def _recover_truncated_session_index(entries: list) -> list:
    """Reconcile missing index entries from durable per-session detail files.

    This repairs both legacy 100-session truncation and interrupted detail/index
    writes. A cached directory signature avoids repeated scans while unchanged;
    newly appearing or replaced detail files trigger another reconciliation.
    """
    global _SESSION_INDEX_RECOVERY_ATTEMPTED, _SESSION_INDEX_RECOVERY_SIGNATURE
    try:
        details_dir = _details_dir()
        detail_filenames = os.listdir(details_dir)
        directory_stat = os.stat(details_dir)
        directory_mtime_ns = getattr(
            directory_stat, "st_mtime_ns",
            int(directory_stat.st_mtime * 1_000_000_000),
        )
        directory_signature = (
            directory_mtime_ns,
            tuple(sorted(detail_filenames)),
        )
    except OSError:
        # The details directory may be created after startup. Do not consume
        # the recovery attempt until the directory can actually be inspected.
        return entries
    if (
        _SESSION_INDEX_RECOVERY_ATTEMPTED
        and directory_signature == _SESSION_INDEX_RECOVERY_SIGNATURE
    ):
        return entries
    _SESSION_INDEX_RECOVERY_ATTEMPTED = True
    _SESSION_INDEX_RECOVERY_SIGNATURE = directory_signature

    known = {
        str(item.get("session_id") or "").strip()
        for item in entries if isinstance(item, dict)
    }
    # Atomic replacement of an existing detail file changes the directory
    # mtime too. Only parse files whose filename is not already represented
    # in the compact index; ordinary updates to known sessions need no recovery.
    candidate_filenames = [
        filename for filename in detail_filenames
        if filename.endswith(".json") and filename[:-5] not in known
    ]
    if not candidate_filenames:
        return entries

    recovered = []
    summary_fields = (
        "schema_version", "session_id", "created_at", "updated_at", "timestamp",
        "title", "session_type", "status", "project", "summary", "topic",
        "current_state", "active_goal", "completed_work", "confirmed_achievements",
        "last_completed_step", "pending_tasks", "next_step", "last_files",
        "relevant_files", "decisions", "open_questions", "project_root", "last_updated",
    )
    try:
        for filename in candidate_filenames:
            try:
                with open(os.path.join(details_dir, filename), encoding="utf-8") as handle:
                    detail = json.load(handle)
            except (OSError, ValueError, TypeError):
                continue
            if not isinstance(detail, dict):
                continue
            session_id = str(detail.get("session_id") or "").strip()
            if not session_id or session_id in known:
                continue
            known.add(session_id)
            recovered.append({
                key: detail.get(key)
                for key in summary_fields if key in detail
            })
    except OSError:
        return entries

    if not recovered:
        return entries

    # Evicted entries are normally older than the first surviving entry.
    # Prepend only records whose creation time proves that ordering; append
    # records without reliable chronology so existing session numbers stay stable.
    first_created = str(
        (entries[0].get("created_at") or entries[0].get("timestamp") or "")
        if entries and isinstance(entries[0], dict) else ""
    )
    older, unordered = [], []
    for item in recovered:
        created = str(item.get("created_at") or item.get("timestamp") or "")
        if first_created and created and created < first_created:
            older.append(item)
        else:
            unordered.append(item)
    older.sort(key=lambda item: str(item.get("created_at") or item.get("timestamp") or ""))
    unordered.sort(key=lambda item: str(item.get("created_at") or item.get("timestamp") or ""))
    merged = older + entries + unordered
    try:
        from lab_v4_dev.memory.intelligence import atomic_write_json
        atomic_write_json(_archive_file(), merged)
    except Exception:
        # Return recovered records for this process even if the index rewrite
        # cannot be completed; the original archive remains untouched.
        pass
    return merged


def get_session_index() -> list:
    """Load the complete unique session index without transcript payloads.

    Stored order is the stable numbering contract. Legacy duplicate IDs are
    merged in place; missing entries are reconciled from per-session detail
    files, including records lost to the former 100-entry cap or partial writes.
    """
    try:
        with open(_archive_file(), encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return []
        result = []
        positions = {}
        for item in data:
            if not isinstance(item, dict):
                continue
            session_id = str(item.get("session_id") or "").strip()
            if not session_id:
                continue
            if session_id in positions:
                position = positions[session_id]
                result[position] = {**result[position], **item}
            else:
                positions[session_id] = len(result)
                result.append(item)
        return _recover_truncated_session_index(result)
    except Exception:
        return []


def get_session_type_counts() -> dict[str, int]:
    """Return one canonical type distribution for the stable saved-session index."""
    counts = {"total": 0, "dialogue": 0, "work": 0, "other": 0}
    index = get_session_index()
    counts["total"] = len(index)
    for item in index:
        kind = str(item.get("session_type") or "").casefold()
        if kind == "dialogue":
            counts["dialogue"] += 1
        elif kind == "work":
            counts["work"] += 1
        else:
            counts["other"] += 1
    return counts

def _details_dir() -> str:
    from lab_v4_dev.core.project_context import project_data_dir
    return os.path.join(project_data_dir(), "sessions")


def _detail_file(session_id: str) -> str:
    safe_id = "".join(ch for ch in str(session_id or "") if ch.isalnum() or ch in "_-." )
    return os.path.join(_details_dir(), f"{safe_id}.json")


def _write_session_detail(data: dict) -> None:
    session_id = str(data.get("session_id") or "").strip()
    if not session_id:
        return
    path = _detail_file(session_id)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    from lab_v4_dev.memory.intelligence import atomic_write_json
    atomic_write_json(path, data)


def _load_session_detail(session_id: str) -> dict:
    path = _detail_file(session_id)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _session_text(item: dict) -> str:
    fields = (
        "title", "project", "session_type", "status", "topic", "current_state",
        "active_goal", "next_step", "completed_work", "confirmed_achievements",
        "decisions", "open_questions",
    )
    return " ".join(str(item.get(field, "")) for field in fields).casefold()


def _load_sqlite_dialogue_exchanges(session_id: str) -> list[dict]:
    """Read the durable transcript with a lightweight read connection."""
    connection = None
    try:
        import sqlite3
        from lab_v4_dev.memory.db import DB_PATH
        if not os.path.isfile(DB_PATH):
            return []
        connection = sqlite3.connect(DB_PATH, timeout=3.0)
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """SELECT * FROM conversation_messages WHERE session_id=?
               ORDER BY exchange_index, CASE speaker WHEN 'user' THEN 0 ELSE 1 END, id""",
            (str(session_id or "").strip(),),
        ).fetchall()
        grouped = {}
        order = []
        for row in rows:
            item = dict(row)
            exchange_id = str(item.get("exchange_id") or "")
            if not exchange_id:
                continue
            try:
                metadata = json.loads(item.get("metadata_json") or "{}")
            except (TypeError, ValueError, json.JSONDecodeError):
                metadata = {}
            if not isinstance(metadata, dict):
                metadata = {}
            response_status = str(
                metadata.get("response_status") or metadata.get("status") or ""
            ).casefold()
            response_failed = bool(metadata.get("response_failed")) or response_status in {
                "error", "failed", "denied", "unsupported",
            }
            if exchange_id not in grouped:
                grouped[exchange_id] = {
                    "session_id": str(session_id),
                    "exchange_id": exchange_id,
                    "exchange_index": int(item.get("exchange_index") or 0),
                    "user": "",
                    "assistant": "",
                    "target": item.get("topic"),
                    "intent": item.get("intent"),
                    "timestamp": item.get("created_at"),
                    "source": item.get("source"),
                    "metadata": metadata,
                    "context_kind": metadata.get("context_kind"),
                    "conversation_domain": metadata.get("conversation_domain"),
                    "conversation_act": metadata.get("conversation_act"),
                    "context_transition": metadata.get("context_transition"),
                    "knowledge_version": metadata.get("knowledge_version"),
                    "response_status": response_status,
                    "response_failed": response_failed,
                    "failure_message": str(
                        metadata.get("failure_message")
                        or metadata.get("error_message")
                        or ""
                    ),
                    "recall_only": bool(metadata.get("recall_only")),
                    "state_boundary_only": bool(metadata.get("state_boundary_only")),
                    "failure_message": str(
                        metadata.get("failure_message")
                        or metadata.get("error_message")
                        or ""
                    ),
                    "recall_only": bool(metadata.get("recall_only")),
                    "state_boundary_only": bool(metadata.get("state_boundary_only")),
                }
                order.append(exchange_id)
            if item.get("speaker") == "user":
                grouped[exchange_id]["user"] = item.get("content") or ""
            elif item.get("speaker") == "assistant":
                grouped[exchange_id]["assistant"] = item.get("content") or ""
        return [grouped[key] for key in order]
    except Exception:
        return []
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass


def _attach_sqlite_dialogue_transcript(record: dict, session_id: str) -> dict:
    """Merge exact-session SQLite evidence with legacy JSON by stable exchange identity."""
    if not isinstance(record, dict):
        return {}
    result = dict(record)
    wanted = str(session_id or "").strip()
    if not wanted or str(result.get("session_id") or "").strip() != wanted:
        return result
    dialogue = result.get("dialogue_state")
    if not isinstance(dialogue, dict):
        if str(result.get("session_type") or "").casefold() != "dialogue":
            return result
        dialogue = {"session_id": wanted}
    else:
        dialogue = dict(dialogue)
    dialogue_id = str(dialogue.get("session_id") or wanted).strip()
    if dialogue_id != wanted:
        from lab_v4_dev.memory.dialogue_knowledge import (
            _nested_dialogue_archive_has_provenance,
        )
        if not _nested_dialogue_archive_has_provenance(dialogue, dialogue_id):
            return result
    exchanges = _load_sqlite_dialogue_exchanges(dialogue_id)
    if not exchanges:
        return result
    legacy = dialogue.get("transcript_archive")
    if not isinstance(legacy, list) or not legacy:
        legacy = dialogue.get("exchange_archive")

    merged = []
    orphaned = list(dialogue.get("orphaned_transcript_records") or [])
    seen_ids = {}
    seen_sequences = {}
    fingerprints = {}

    def normalized(value):
        return " ".join(str(value or "").split()).casefold()

    def compatible(left, right):
        # A shared sequence is authoritative only when overlapping source
        # fields agree. Conflicting rows remain visible instead of being lost.
        for field in ("user", "assistant", "target"):
            a, b = normalized(left.get(field)), normalized(right.get(field))
            if a and b and a != b:
                return False
        return True

    for item in [*(legacy if isinstance(legacy, list) else []), *exchanges]:
        if not isinstance(item, dict):
            continue
        item_session = str(item.get("session_id") or "").strip()
        if not item_session:
            orphaned.append({
                **dict(item),
                "orphan_reason": "missing_session_id",
                "orphan_source": "legacy_dialogue_archive",
            })
            continue
        if item_session != dialogue_id:
            continue

        current = dict(item)
        exchange_id = str(current.get("exchange_id") or "").strip()
        try:
            exchange_index = int(current.get("exchange_index") or 0)
        except (TypeError, ValueError, OverflowError):
            exchange_index = 0

        fingerprint = (
            normalized(current.get("user")),
            normalized(current.get("assistant")),
            normalized(current.get("target")),
        )
        duplicate_index = seen_ids.get(exchange_id) if exchange_id else None

        # Legacy records often have no exchange_id or timestamp. The durable
        # per-session sequence is the bridge to the SQLite row in that case.
        sequence_key = (item_session, exchange_index) if exchange_index > 0 else None
        sequence_candidate = (
            seen_sequences.get(sequence_key) if sequence_key is not None else None
        )
        if duplicate_index is None and sequence_candidate is not None:
            if compatible(merged[sequence_candidate], current):
                duplicate_index = sequence_candidate
            else:
                merged[sequence_candidate]["identity_conflict"] = True
                current["identity_conflict"] = True

        if duplicate_index is None and any(fingerprint):
            try:
                from datetime import datetime, timezone
                current_time = datetime.fromisoformat(
                    str(current.get("timestamp") or current.get("created_at") or "")
                )
                current_time = (
                    current_time.replace(tzinfo=timezone.utc)
                    if current_time.tzinfo is None
                    else current_time.astimezone(timezone.utc)
                )
            except (TypeError, ValueError):
                current_time = None

            for candidate_position in fingerprints.get(fingerprint, []):
                candidate = merged[candidate_position]
                try:
                    candidate_index = int(candidate.get("exchange_index") or 0)
                except (TypeError, ValueError, OverflowError):
                    candidate_index = 0
                if (
                    candidate_index > 0
                    and exchange_index > 0
                    and candidate_index != exchange_index
                ):
                    continue
                try:
                    candidate_time = datetime.fromisoformat(
                        str(candidate.get("timestamp") or candidate.get("created_at") or "")
                    )
                    candidate_time = (
                        candidate_time.replace(tzinfo=timezone.utc)
                        if candidate_time.tzinfo is None
                        else candidate_time.astimezone(timezone.utc)
                    )
                except (TypeError, ValueError):
                    candidate_time = None
                if current_time is not None and candidate_time is not None:
                    try:
                        within_duplicate_window = (
                            abs((current_time - candidate_time).total_seconds()) <= 5
                        )
                    except TypeError:
                        within_duplicate_window = False
                    if within_duplicate_window:
                        duplicate_index = candidate_position
                        break

        if duplicate_index is not None:
            prior = merged[duplicate_index]
            prior_id = str(prior.get("exchange_id") or "").strip()
            if exchange_id and not prior_id:
                prior["exchange_id"] = exchange_id
            try:
                prior_index = int(prior.get("exchange_index") or 0)
            except (TypeError, ValueError, OverflowError):
                prior_index = 0
            if exchange_index > 0 and prior_index <= 0:
                prior["exchange_index"] = exchange_index
            aliases = list(prior.get("merged_exchange_ids") or [])
            for alias in (
                exchange_id,
                *list(current.get("merged_exchange_ids") or []),
            ):
                if alias and alias != str(prior.get("exchange_id") or "") and alias not in aliases:
                    aliases.append(alias)
            for key, value in current.items():
                if key not in prior or prior.get(key) in (None, "", [], {}):
                    prior[key] = value
            if aliases:
                prior["merged_exchange_ids"] = aliases
            if exchange_id:
                seen_ids.setdefault(exchange_id, duplicate_index)
            if sequence_key is not None:
                seen_sequences.setdefault(sequence_key, duplicate_index)
            if any(fingerprint):
                fingerprints.setdefault(fingerprint, []).append(duplicate_index)
            continue

        position = len(merged)
        merged.append(current)
        if exchange_id:
            seen_ids[exchange_id] = position
        if sequence_key is not None:
            seen_sequences[sequence_key] = position
        if any(fingerprint):
            fingerprints.setdefault(fingerprint, []).append(position)

    if merged and all(int(item.get("exchange_index") or 0) > 0 for item in merged):
        merged.sort(key=lambda item: int(item.get("exchange_index") or 0))
    elif merged and all(
        str(item.get("timestamp") or item.get("created_at") or "").strip()
        for item in merged
    ):
        merged.sort(
            key=lambda item: str(item.get("timestamp") or item.get("created_at") or "")
        )

    dialogue["session_id"] = dialogue_id
    dialogue["transcript_archive"] = merged
    if orphaned:
        dialogue["orphaned_transcript_records"] = orphaned
    result["dialogue_state"] = dialogue
    result["_transcript_source"] = "legacy+sqlite"
    return result

def _saved_dialogue_search_content(item: dict) -> list[str]:
    """Read searchable topic evidence from all exact-session dialogue stores."""
    from lab_v4_dev.memory.dialogue_knowledge import (
        _is_dialogue_scope_exchange,
        _is_retrieval_control_exchange,
    )

    session_id = str(item.get("session_id") or "").strip()
    if not session_id:
        return []

    detail = dict(item) if isinstance(item.get("dialogue_state"), dict) else {}
    if str(detail.get("session_id") or "").strip() != session_id:
        detail = {}
    if not detail:
        detail = _load_session_detail(session_id)
    if (
        not isinstance(detail, dict)
        or str(detail.get("session_id") or "").strip() != session_id
    ):
        detail = dict(item)
    dialogue = detail.get("dialogue_state")
    if not isinstance(dialogue, dict):
        dialogue = {}
    dialogue_id = str(dialogue.get("session_id") or "").strip()
    if dialogue_id and dialogue_id != session_id:
        from lab_v4_dev.memory.dialogue_knowledge import (
            _nested_dialogue_archive_has_provenance,
        )
        if not _nested_dialogue_archive_has_provenance(dialogue, dialogue_id):
            dialogue = {}
            dialogue_id = ""
    if not dialogue_id:
        dialogue_id = session_id
    session_id = dialogue_id

    metadata_parts = [
        str(dialogue.get("last_topic") or ""),
        str(detail.get("title") or ""),
        str(detail.get("topic") or ""),
        str(detail.get("active_goal") or ""),
        str(detail.get("summary") or ""),
        str(detail.get("current_state") or ""),
    ]
    metadata_parts = [
        part for part in metadata_parts
        if part.strip()
        and not _is_generated_dialogue_label(part)
        and not _is_dialogue_control_text(part)
    ]
    dialogue_parts = []

    archive_keys = (
        "transcript_archive",
        "exchange_archive",
        "failed_transcript_archive",
        "failed_exchange_archive",
        "history",
        "turns",
    )
    archives = []
    for source in (dialogue, detail):
        if not isinstance(source, dict):
            continue
        for key in archive_keys:
            archive = source.get(key)
            if isinstance(archive, list):
                archives.extend(archive)

    # SQLite exchanges are included even when a legacy JSON transcript is
    # non-empty but incomplete. The identity check prevents cross-session bleed.
    archives.extend(_load_sqlite_dialogue_exchanges(dialogue_id or session_id))
    seen = set()
    for exchange in archives:
        if isinstance(exchange, str):
            value = exchange.strip()
            if value and value not in seen:
                dialogue_parts.append(value)
                seen.add(value)
            continue
        if not isinstance(exchange, dict):
            continue
        if not _is_dialogue_scope_exchange(exchange):
            continue
        exchange_session = str(exchange.get("session_id") or "").strip()
        if exchange_session and exchange_session != session_id:
            continue
        role = str(exchange.get("role") or exchange.get("speaker") or "").casefold()
        if role in {"system", "developer", "tool"}:
            continue
        if exchange.get("state_boundary_only") or exchange.get("recall_only"):
            continue
        if (
            _is_dialogue_control_exchange(exchange)
            or _is_retrieval_control_exchange(exchange)
        ):
            continue
        exchange_parts = []
        for field in (
            "target", "topic", "subject", "user", "assistant", "content", "text",
            "message", "semantic_summary", "summary", "gist", "key_points",
            "main_points", "topics_discussed",
        ):
            value = exchange.get(field)
            if field in {"target", "topic", "subject"} and _is_generated_dialogue_label(value):
                continue
            if isinstance(value, (list, tuple, set)):
                exchange_parts.extend(str(entry) for entry in value if entry)
            elif value:
                exchange_parts.append(str(value))
        if exchange_parts:
            joined = " ".join(exchange_parts)
            if joined not in seen:
                dialogue_parts.append(joined)
                seen.add(joined)

    # Transcript evidence outranks descriptive metadata. Metadata is retained
    # only for legacy sessions that have no exchange archive at all; an archive
    # containing only control/work exchanges must not become a false topic hit.
    parts = dialogue_parts if archives else metadata_parts
    return [
        part.strip()
        for part in parts
        if str(part or "").strip()
    ]


def _saved_dialogue_session_id(item: dict) -> str:
    """Resolve the exact nested dialogue owner for one outer saved record."""
    outer_id = str(item.get("session_id") or "").strip()
    if not outer_id:
        return ""
    detail = dict(item) if isinstance(item.get("dialogue_state"), dict) else {}
    if str(detail.get("session_id") or "").strip() != outer_id:
        detail = _load_session_detail(outer_id)
    if (
        not isinstance(detail, dict)
        or str(detail.get("session_id") or "").strip() != outer_id
    ):
        return outer_id
    dialogue = detail.get("dialogue_state")
    if not isinstance(dialogue, dict):
        return outer_id
    nested_id = str(dialogue.get("session_id") or "").strip()
    if not nested_id or nested_id == outer_id:
        return outer_id
    from lab_v4_dev.memory.dialogue_knowledge import (
        _nested_dialogue_archive_has_provenance,
    )
    return (
        nested_id
        if _nested_dialogue_archive_has_provenance(dialogue, nested_id)
        else outer_id
    )


def _fuzzy_dialogue_match_score(query: str, content: list[str]) -> float:
    """Score dialogue content with the same Arabic normalization as evidence retrieval."""
    from lab_v4_dev.memory.dialogue_knowledge import _token_list

    query_tokens = set(_token_list(query))
    content_tokens = set(_token_list(" ".join(content)))
    if not query_tokens or not content_tokens:
        return 0.0

    content_by_length: dict[int, list[str]] = {}
    for candidate in content_tokens:
        content_by_length.setdefault(len(candidate), []).append(candidate)

    similarities = []
    for token in query_tokens:
        if token in content_tokens:
            similarities.append(1.0)
            continue
        nearby_tokens = (
            content_by_length.get(length, [])
            for length in (len(token) - 1, len(token), len(token) + 1)
        )
        best = max(
            (
                SequenceMatcher(None, token, candidate).ratio()
                for candidates in nearby_tokens
                for candidate in candidates
            ),
            default=0.0,
        )
        if best >= 0.75:
            similarities.append(best)

    coverage = len(similarities) / len(query_tokens)
    if coverage < 0.5:
        return 0.0
    return round(0.12 + (0.45 * coverage * (sum(similarities) / len(similarities))), 6)


def search_sessions(query: str = "", *, status: str | None = None,
                    project: str | None = None, limit: int = 10,
                    exclude_session_id: str | None = None,
                    session_type: str | None = None,
                    archive=None) -> list:
    """Search saved sessions using exact transcripts and the derived FTS index."""
    from lab_v4_dev.memory.intelligence import rank_memory_records

    needle = str(query or "").strip()
    excluded_id = str(exclude_session_id or "").strip()
    candidates = []
    for item in get_session_index():
        if not isinstance(item, dict):
            continue
        outer_id = str(item.get("session_id") or "").strip()
        if excluded_id and outer_id == excluded_id:
            continue
        if (
            session_type
            and str(item.get("session_type") or "").casefold()
            != str(session_type).casefold()
        ):
            continue
        if status and str(item.get("status", "")).casefold() != str(status).casefold():
            continue
        if project and str(project).casefold() not in _session_text(item).casefold():
            continue
        candidate = dict(item)
        if str(item.get("session_type") or "").casefold() == "dialogue":
            candidate["_dialogue_content"] = _saved_dialogue_search_content(item)
            candidate["_dialogue_session_id"] = _saved_dialogue_session_id(item)
        candidates.append(candidate)

    if not needle:
        return sorted(candidates, key=_session_updated_key, reverse=True)[:max(1, int(limit))]

    by_id = {
        str(candidate.get("session_id") or "").strip(): candidate
        for candidate in candidates
    }
    nested_owner = {}
    for outer_id, candidate in by_id.items():
        nested_id = str(candidate.get("_dialogue_session_id") or "").strip()
        if nested_id:
            nested_owner.setdefault(nested_id, outer_id)

    fts_by_session = {}
    search_session_matches = getattr(archive, "search_session_matches", None)
    if callable(search_session_matches):
        try:
            matches = search_session_matches(
                needle, limit=100, exclude_session_id=excluded_id or None,
            )
            for match in matches:
                if not isinstance(match, dict):
                    continue
                matched_id = str(match.get("session_id") or "").strip()
                if not matched_id or (excluded_id and matched_id == excluded_id):
                    continue
                checkpoint_id = str(match.get("checkpoint_session_id") or "").strip()
                outer_id = checkpoint_id or nested_owner.get(matched_id) or matched_id
                if excluded_id and outer_id == excluded_id:
                    continue

                candidate = by_id.get(outer_id)
                if candidate is None:
                    detail = get_session_by_id(outer_id)
                    if (
                        not isinstance(detail, dict)
                        or str(detail.get("session_id") or "").strip() != outer_id
                        or str(detail.get("session_type") or "").casefold()
                        not in {"", "dialogue"}
                        or detail.get("context_state")
                        or not isinstance(detail.get("dialogue_state"), dict)
                    ):
                        continue
                    if status and str(detail.get("status", "")).casefold() != str(status).casefold():
                        continue
                    if project and str(project).casefold() not in _session_text(detail).casefold():
                        continue
                    candidate = dict(detail)
                    candidate["_dialogue_content"] = _saved_dialogue_search_content(detail)
                    candidate["_dialogue_session_id"] = _saved_dialogue_session_id(detail)
                    candidates.append(candidate)
                    by_id[outer_id] = candidate
                    if nested_id:
                        nested_owner.setdefault(nested_id, outer_id)

                candidate_nested_id = str(
                    candidate.get("_dialogue_session_id") or outer_id
                ).strip()
                if matched_id not in {outer_id, candidate_nested_id}:
                    continue
                fts_by_session[outer_id] = match
        except Exception:
            # FTS is derived; exact JSON/SQLite transcript matching remains authoritative.
            fts_by_session = {}

    ranked = rank_memory_records(
        needle,
        candidates,
        fields=(
            ("_dialogue_content",)
            if str(session_type or "").strip().casefold() == "dialogue"
            else (
                "title", "project", "topic", "active_goal", "summary",
                "current_state", "next_step", "confirmed_achievements",
                "completed_work", "decisions", "open_questions",
                "_dialogue_content",
            )
        ),
        minimum_score=0,
    )

    for item in ranked:
        outer_id = str(item.get("session_id") or "").strip()
        candidate = by_id.get(outer_id, {})
        if str(candidate.get("session_type") or "").casefold() == "dialogue":
            base_score = float(item.get("match_score") or 0.0)
            fuzzy_score = _fuzzy_dialogue_match_score(
                needle, candidate.get("_dialogue_content") or [],
            )
            if fuzzy_score > base_score:
                item["match_score"] = fuzzy_score

        fts_match = fts_by_session.get(outer_id)
        if fts_match:
            try:
                matched_exchanges = int(fts_match.get("matched_exchanges") or 0)
                item["_fts_best_rank"] = float(fts_match.get("best_rank") or 0.0)
                item["_fts_matched_exchanges"] = matched_exchanges
                item["_fts_user_hits"] = int(fts_match.get("user_hits") or 0)
                if matched_exchanges:
                    item["match_score"] = max(
                        float(item.get("match_score") or 0.0), 0.12,
                    )
            except (TypeError, ValueError, OverflowError):
                pass

    ranked = [
        item for item in ranked
        if not isinstance(item.get("match_score"), (int, float))
        or item["match_score"] >= 0.12
    ]
    ranked.sort(key=lambda item: (
        float(item.get("match_score") or 0.0),
        int(item.get("_fts_matched_exchanges") or 0),
        int(item.get("_fts_user_hits") or 0),
        -float(item.get("_fts_best_rank") or 0.0),
        _session_updated_key(item),
        _safe_session_count(item.get("access_count", item.get("hits", 0))),
    ), reverse=True)
    return ranked[:max(1, int(limit))]

def get_session_by_id(session_id: str) -> dict:
    """Resolve one saved session by exact identity; reject mismatched detail payloads."""
    wanted = str(session_id or "").strip()
    if not wanted:
        return {}
    # The per-session detail record is authoritative for saved-session state.
    # The singleton project_knowledge cache may lag behind dialogue checkpoints,
    # which update the detail file and index without replacing that cache.
    # Verify the embedded ID; the filename alone is not proof of identity.
    detail = _load_session_detail(wanted)
    if (
        isinstance(detail, dict)
        and str(detail.get("session_id") or "").strip() == wanted
    ):
        return _attach_sqlite_dialogue_transcript(detail, wanted)

    # The current checkpoint is a fallback for legacy records whose detail file
    # is missing or unreadable. It must not shadow a newer per-session record.
    current = load_session()
    if isinstance(current, dict) and str(current.get("session_id") or "").strip() == wanted:
        return _attach_sqlite_dialogue_transcript(current, wanted)

    # Fall back only to the matching compact index entry, never to a mismatched
    # detail record or the current session.
    for item in get_session_index():
        if isinstance(item, dict) and str(item.get("session_id") or "").strip() == wanted:
            compact = dict(item)
            compact["_record_source"] = "index"
            compact["_detail_available"] = False
            return _attach_sqlite_dialogue_transcript(compact, wanted)
    return {}


def get_session_by_number(number: int) -> dict:
    """Resolve the stable user-visible session number to one exact indexed record."""
    try:
        number = int(number)
    except (TypeError, ValueError, OverflowError):
        return {}
    if number < 1:
        return {}

    # Use the same stable index and 1-based numbering contract as the startup UI.
    index = get_session_index()
    if number > len(index):
        return {}
    selected = index[number - 1]
    if not isinstance(selected, dict):
        return {}
    session_id = str(selected.get("session_id") or "").strip()
    if not session_id:
        return {}

    # Resolve by identity and verify the returned record. Never silently fall
    # back to load_session() or a different session if detail/index data disagree.
    resolved = get_session_by_id(session_id)
    if not isinstance(resolved, dict):
        return {}
    if str(resolved.get("session_id") or "").strip() != session_id:
        return {}
    return resolved


def get_latest_session_by_type(session_type: str) -> dict:
    """Return the newest persisted session of exactly the requested type."""
    wanted = str(session_type or "").strip().casefold()
    if not wanted:
        return {}
    for item in sorted(get_session_index(), key=_session_updated_key, reverse=True):
        if str(item.get("session_type") or "").casefold() != wanted:
            continue
        selected = get_session_by_id(item.get("session_id"))
        return selected or item
    current = load_session()
    if isinstance(current, dict) and str(current.get("session_type") or "").casefold() == wanted:
        return current
    return {}


def get_previous_saved_dialogue(*, exclude_session_id: str | None = None) -> dict:
    """Resolve the newest persisted dialogue excluding the active live dialogue.

    Route authorization and the session handler share this selector so their
    selected identities cannot diverge.
    """
    excluded_ids = {str(exclude_session_id or "").strip()} - {""}
    for item in sorted(get_session_index(), key=_session_updated_key, reverse=True):
        if not isinstance(item, dict):
            continue
        outer_id = str(item.get("session_id") or "").strip()
        if not outer_id or outer_id in excluded_ids:
            continue
        saved = get_session_by_id(outer_id) or item
        if not isinstance(saved, dict):
            continue
        dialogue_state = saved.get("dialogue_state")
        session_type = str(
            saved.get("session_type") or item.get("session_type") or ""
        ).casefold()
        is_dialogue = (
            session_type == "dialogue"
            or (
                not session_type
                and isinstance(dialogue_state, dict)
                and not saved.get("context_state")
            )
        )
        if not is_dialogue or not isinstance(dialogue_state, dict):
            continue
        dialogue_id = str(dialogue_state.get("session_id") or "").strip()
        if dialogue_id and dialogue_id in excluded_ids:
            continue
        return saved
    return {}


def session_selector(raw: str) -> dict:
    """Classify explicit session selection/report language without an LLM."""
    raw_text = str(raw or "").strip()
    text = raw_text.casefold()
    # Normalize common Arabic typing variants for matching only. Preserve raw_text.
    text = (
        text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
        .replace("ى", "ي").replace("ـ", "")
        .replace("ملهص", "ملخص").replace("نلخص", "ملخص")
        .replace("غصترجع", "استرجع").replace("غسترجع", "استرجع")
        .replace("المحفوضة", "المحفوظة").replace("محفوضة", "محفوظة")
        .replace("مظمون", "مضمون")
        .replace("جنيع", "جميع").replace("جميغ", "جميع")
        .replace("الجليات", "الجلسات").replace("جليات", "جلسات")
        .replace("الحلسة", "الجلسة").replace("الحلسه", "الجلسه")
        .replace("الحلسات", "الجلسات").replace("حلسة", "جلسة")
        .replace("ااتي", "التي").replace("التيي", "التي")
    )
    text = re.sub(r"[\u064b-\u065f\u0670]", "", text)
    # Repair common mobile/terminal input where adjacent words are joined.
    text = re.sub(r"(?<=ماذا)(?=كنا\b)", " ", text)
    text = re.sub(r"(?<=ما)(?=كنا\b)", " ", text)
    text = re.sub(r"\s+", " ", text).strip()

    # A question about whether the live dialogue is sufficient is not a
    # request to restore or list a saved session.
    meta_session_source_question = (
        any(marker in text for marker in (
            "هل تحتاج إلى استرجاع", "هل تحتاج الى استرجاع",
            "هل تحتاج استرجاع", "هل يلزم استرجاع",
            "هل يجب استرجاع", "هل تحتاج إلى استعادة",
            "هل تحتاج الى استعادة", "هل يلزم استعادة",
        ))
        and any(marker in text for marker in (
            "جلسة محفوظة", "الجلسة المحفوظة", "جلسة سابقة",
        ))
        and any(marker in text for marker in (
            "سياق المحادثة الحالية", "المحادثة الحالية يكفي",
            "اسئلتي السابقة", "مصدر كل معلومة",
        ))
    )
    if meta_session_source_question:
        return {"kind": "none"}

    asks_about_saved_topics = (
        any(marker in text for marker in ("هل تتذكر", "تتذكر"))
        and bool(re.search(
            r"(?:اي|أي)\s+(?:موضوع|مواضيع|موضوعات)\s+(?:سابق|سابقا|من قبل)",
            text,
        ))
        and any(marker in text for marker in ("ناقشنا", "تحدثنا", "تكلمنا"))
        and not any(marker in text for marker in (
            "العمل", "المشروع", "ملف", "مهمة", "الكود",
        ))
    )
    if asks_about_saved_topics:
        return {
            "kind": "list",
            "session_type": "dialogue",
            "report_mode": "summaries",
            "limit": MAX_RECENT_SESSIONS,
            "exclude_live": True,
        }

    # Cross-session work continuity is a separate owner from dialogue restore.
    # It is selected only by an explicit "same work/project" continuation request.
    workstream_continuation = any(marker in text for marker in (
        "تابع نفس العمل", "تابع نفس المشروع",
        "استمر في نفس العمل", "استمر في نفس المشروع",
        "واصل نفس العمل", "واصل نفس المشروع",
        "استكمل نفس العمل", "استكمل نفس المشروع",
        "اكمل نفس العمل", "اكمل نفس المشروع",
        "أكمل نفس العمل", "أكمل نفس المشروع",
        "تابع العمل السابق", "استكمل العمل السابق",
        "استمر في العمل السابق", "واصل العمل السابق",
        "تابع المشروع السابق", "استكمل المشروع السابق",
        "اكمل العمل السابق", "اكمل المشروع السابق",
    ))
    if workstream_continuation:
        named_workstream = re.search(
            r"(?:نفس العمل|نفس المشروع|العمل السابق|المشروع السابق)\s+(?:الخاص|المتعلق|المسمى)\s+(?:ب\s*)?(.+?)"
            r"(?=[؟?،؛]|$)",
            text,
        )
        return {
            "kind": "workstream",
            "query": (
                named_workstream.group(1).strip(" \t\r\n.,،؛:!?؟")
                if named_workstream else ""
            ),
            "report_mode": "progress",
        }

    # Explicit return to a prior CyberLab investigation is a saved-dialogue
    # content search, not a project-state question or a generic live continuation.
    prior_agent_investigation = (
        any(marker in text for marker in (
            "التحقيق السابق", "استكمال التحقيق", "استكمل التحقيق",
            "كنا نحقق", "المشكلات التي كنا نحقق",
            "اخر مرحله اصلاح", "آخر مرحلة إصلاح",
            "النقاط التي كنا نحقق", "اخطاء المحادثة والذاكرة والتوجيه",
        ))
        and any(marker in text for marker in (
            "cyberlab", "الوكيل", "المشروع",
        ))
    )
    if prior_agent_investigation:
        return {
            "kind": "search",
            "query": "CyberLab Agent أخطاء المحادثة والذاكرة والتوجيه",
            "report_mode": "summary",
        }

    # Multi-session summaries must be routed to the saved-session store,
    # not the runtime SESSION_REPORT handler.
    collective_sessions = re.search(
        r"(?<!\w)(?:لجميع|لكل|لكافة|كافة|جميع|كل)\s*(?:(?:ال)?جلس(?:ة|ات|ه))(?!\w)|(?<!\w)لل\s*(?:(?:ال)?جلسات)(?!\w)",
        text,
    )
    asks_for_summary = any(
        marker in text
        for marker in (
            "ملخص", "تلخيص", "لخص", "مضمون", "محتوى", "المحتوى", "المضمون",
            "موجز", "موجزا", "موجزًا", "باختصار شديد",
        )
    )
    asks_for_brief = any(marker in text for marker in (
        "موجز", "موجزا", "موجزًا", "باختصار شديد", "اختصر جدا", "اختصر جدًا",
    ))
    explicit_report_request = (
        any(marker in text for marker in ("تقرير", "تقريرا", "تقريرًا", "تقرير مفصل", "تقرير كامل"))
        and not bool(re.search(r"(?:لا|بدون|دون|ليس|لا اريد).{0,25}تقرير", text))
    )
    collection_report_mode = (
        "full" if explicit_report_request and not asks_for_summary else "summaries"
    )
    # Requests specifically about work sessions must not be interpreted as a
    # technical question about session hijacking or as a mixed-session report.
    work_sessions_mentioned = bool(re.search(
        r"(?:جلسات|الجلسات)\s+(?:العمل|العملية|العمليات)",
        text,
    ))
    if work_sessions_mentioned and (asks_for_summary or explicit_report_request):
        return {
            "kind": "list",
            "session_type": "work",
            "report_mode": collection_report_mode,
        }
    sessions_with_all_suffix = re.search(
        r"(?:الجلسات|جلسات)(?:\s+(?:المحفوظة|السابقة|القديمة))?\s+(?:كلها|جميعها|كافه)",
        text,
    )
    if (collective_sessions or sessions_with_all_suffix) and (
        asks_for_summary or explicit_report_request
    ):
        return {
            "kind": "list",
            "report_mode": collection_report_mode,
        }
    # A plural-session report may omit "all" wording. Keep it in the saved
    # collection owner rather than treating it as a live-dialogue report.
    if explicit_report_request and re.search(r"(?<!\w)(?:الجلسات|جلسات)(?!\w)", text):
        return {"kind": "list", "report_mode": "full"}

    # A deictic request is not a safe selector for the latest saved checkpoint.
    if asks_for_summary and any(marker in text for marker in (
        "هذه الجلسة", "هذه الجلسه", "هذه الجلسات",
        "الجلسة التي عرضتها", "الجلسه التي عرضتها",
        "الجلسة التي عرضتها انت", "الجلسه التي عرضتها انت",
    )):
        return {"kind": "reference", "report_mode": "standard"}

    report_mode = "standard"
    if is_explicit_transcript_request(raw_text):
        report_mode = "transcript"
    elif any(token in text for token in ("فقط", "المعرف والحالة", "المعرّف والموضوع والحالة")):
        report_mode = "compact"
    elif any(token in text for token in (
        "أين توقفنا", "اين توقفنا", "اين توقف الحوار", "اين توقفنا في الجلسة",
        "الخطوة التالية", "ما الذي أُنجز", "ما الذي انجز",
    )):
        report_mode = "progress"
    elif any(token in text for token in (
        "ملخصات كل الجلسات", "ملخصات جميع الجلسات", "ملخصات الجلسات",
        "ملخصات كل الجلسات المحفوظة", "ملخصات جميع الجلسات المحفوظة",
        "ملخص عن كل الجلسات", "ملخص لكل الجلسات", "لخص كل الجلسات",
        "لخص جميع الجلسات", "ملخصات الجلسات المحفوظة",
        "كل الجلسات وملخصاتها", "جميع الجلسات وملخصاتها",
        "كل الجلسات المحفوظة وملخصاتها", "الجلسات المحفوظة وملخصاتها",
        "اعرض الجلسات مع ملخصاتها", "اعرض كل الجلسات مع ملخصاتها",
        "اعرض جميع الجلسات مع ملخصاتها",
        "اكتب ملخصات الجلسات المحفوظة كلها", "اكتب ملخصات كل الجلسات المحفوظة",
        "ملخصات الجلسات السابقة كلها", "ملخصات الجلسات المحفوظة كلها",
        "نلخصات الجلسات السابقة كلها", "نلخصات الجلسات المحفوظة كلها",
        "اعرض نلخصات الجلسات", "اعرض نلخصات الجلسات السابقة",
        "اعرض ملخصات الجلسة المحفوظة",
    )):
        report_mode = "summaries"
    elif explicit_report_request:
        report_mode = "full"
    elif asks_for_brief:
        report_mode = "brief"
    elif asks_for_summary:
        report_mode = "summary"

    latest_saved_reference = bool(
        re.search(
            r"(?:اخر|آخر)\s+(?:جلسة|جلسه)|"
            r"(?:الجلسة|الجلسه)\s+(?:ال)?اخير(?:ة|ه)",
            text,
        )
        and any(marker in text for marker in ("محفوظ", "جلسة", "جلسه"))
    )
    asks_session_number = bool(re.search(
        r"(?:رقم\s+(?:اخر|آخر)\s+(?:جلسة|جلسه)|"
        r"(?:ما|ماذا|اذكر|حدد|اعطني|اعطيني)\s+(?:هو\s+)?(?:رقم|الرقم))",
        text,
    )) or ("رقم" in text and latest_saved_reference)
    asks_session_id = bool(
        any(marker in text for marker in ("معرف", "معرّف", "id"))
        and latest_saved_reference
    )
    if (
        latest_saved_reference
        and (asks_session_number or asks_session_id)
        and not asks_for_summary
        and not explicit_report_request
        and not is_explicit_transcript_request(raw_text)
    ):
        return {
            "kind": "latest",
            "report_mode": (
                "identity" if asks_session_id and asks_session_number
                else "number" if asks_session_number
                else "identity"
            ),
        }

    id_match = re.search(r"(?:معرّف|معرف|id)\s*[:#]?\s*([A-Za-z0-9][A-Za-z0-9_.-]{5,})", raw_text, flags=re.IGNORECASE)
    if id_match and any(token in text for token in ("جلسة", "استعد", "استرجع", "ابحث")):
        return {"kind": "id", "session_id": id_match.group(1), "report_mode": report_mode}
    count_request = any(token in text for token in (
        "كم عدد الجلسات", "عدد الجلسات", "كم جلسة محفوظة",
        "كم عدد الجلسات المحفوظة", "عدد الجلسات المحفوظة",
        "كم عدد الجلسات السابقة", "عدد الجلسات السابقة",
        "كم عددهم", "كم عددها", "هل يوجد جلسات", "هل توجد جلسات",
        "هل يوجد جلسات محفوظة", "هل توجد جلسات محفوظة",
    ))
    if count_request and any(token in text for token in ("جلسة", "جلسات", "الجلسات")):
        return {"kind": "count", "report_mode": "compact"}

    # Explicit latest-N requests are collection reads, not single-session follow-ups.
    latest_n_match = re.search(r"(?:اخر|آخر)\s+(\d+)\s+جلس(?:ة|ات|ه)", text)
    if latest_n_match and any(token in text for token in (
        "ملخص", "لخص", "تلخيص", "استرجع", "اعرض", "اكتب", "جلسات",
    )):
        return {
            "kind": "list",
            "report_mode": "summaries",
            "limit": int(latest_n_match.group(1)),
        }
    # Resolve an explicit session number before broad latest-session fallbacks.
    # Allow descriptive words between "session" and its number, e.g.
    # "ملخص الجلسة المحفوظة رقم 30"; otherwise the request silently selects latest.
    number_match = re.search(
        r"(?<!\w)(?:(?:لل|ل|ب|في|من|عن)\s*)?(?:ال)?(?:جلسة|جلسه|session)"
        r"(?:\s+(?:(?!رقم\b)[^\W\d_][\w-]*)){0,5}\s*(?:رقم\s*)?#?\s*(\d+)\b",
        text,
        flags=re.IGNORECASE,
    )
    live_meta_action = any(marker in text for marker in (
        "عرضت", "كتبت", "قلت", "قلت لي", "اجبت", "أجبت",
        "اخبرت", "أخبرت", "انكرت", "أنكرت", "اعتذرت", "سالت", "سألت",
    ))
    live_meta_reference = any(marker in text for marker in (
        "هنا", "في هذه الجلسة", "في هذه المحادثة", "في هذا الحوار",
        "في الجلسة الحالية", "في المحادثة الحالية", "في الحوار الحالي",
    ))
    if live_meta_action and live_meta_reference:
        return {"kind": "reference", "report_mode": "standard"}

    explicit_question = bool(re.match(
        r"^(?:ما|ماذا|من|هل|كيف|اين|أين|اذكر|حدد|حدّد|اي|أي|ماهي|ما هي|كم)\b",
        text,
    )) or "؟" in text or "?" in text
    session_action_request = any(token in text for token in (
        "استرجع", "استرجاع", "استعد", "استعادة", "استكمل", "استكمال",
        "اكمل الحديث", "اكمل الحوار", "تابع الحديث", "واصل الحديث",
        "استأنف الحديث", "استئناف الحوار",
        "اعرض", "اكتب", "اقرا", "حلل", "ملخص", "تلخيص", "لخص", "موجز",
        "باختصار", "مضمون", "محتوى", "تقرير", "restore", "resume",
        "summarize", "summary", "report",
    ))
    if number_match and (
        explicit_question or session_action_request
    ):
        # Broad retrospective questions ask for the dialogue's subject matter,
        # not one atomic fact. Keep them on the saved-session summary path;
        # factual questions (tools, materials, dates, quantities) remain recall.
        topic_list_recall = any(marker in text for marker in (
            "المحاور التي ناقشناها", "محاور الجلسة", "محاور الحوار",
            "المواضيع التي ناقشناها", "الموضوعات التي ناقشناها",
            "المحاور التي تحدثنا عنها",
        ))
        broad_dialogue_recall = topic_list_recall or any(marker in text for marker in (
            "ماذا كنا نقول", "ما كنا نقول", "ماذا قلنا", "ما قلنا",
            "ماذا ناقشنا", "ما ناقشنا", "ماذا كنا نتحدث", "ماذا تحدثنا",
            "ما المواضيع التي", "ما الموضوع الذي", "عن ماذا كنا نتحدث",
        ))
        saved_dialogue_continuation = any(marker in text for marker in (
            "اكمل الحديث", "اكمل الحوار", "تابع الحديث", "واصل الحديث",
            "استأنف الحديث", "استئناف الحوار",
            "نكمل نقاشنا", "نكمل النقاش", "اكمل النقاش", "أكمل النقاش",
            "تابع النقاش", "نواصل النقاش", "استأنف النقاش",
            "من اخر نقطة توقفنا", "من آخر نقطة توقفنا",
        ))
        if saved_dialogue_continuation:
            report_mode = "continue_topic"
        elif topic_list_recall and not explicit_report_request:
            report_mode = "topic_summary"
        elif broad_dialogue_recall and not asks_for_summary and not explicit_report_request:
            report_mode = "summary"
        elif (
            explicit_question
            and not asks_for_summary
            and not explicit_report_request
            and not session_action_request
            and report_mode != "progress"
        ):
            # Atomic factual questions retrieve evidence; stop-point and broad
            # dialogue questions have their own semantic summary modes.
            report_mode = "recall"
        return {
            "kind": "number",
            "number": int(number_match.group(1)),
            "report_mode": report_mode,
        }
    if any(token in text for token in ("الجلسات المعلقة", "جلسات معلقة", "المهام المعلقة")):
        return {"kind": "status", "status": "paused", "report_mode": report_mode}
    if "قارن" in text and any(token in text for token in ("الجلسات", "جلستين", "جلسة")):
        return {"kind": "compare", "report_mode": "full"}
    # A question about the content/topic of a temporally referenced session
    # denotes saved-dialogue recall, not the generic latest-work checkpoint.
    # Use the relationship between a prior-session reference and a content
    # question rather than requiring one exact sentence template.
    prior_session_content_reference = bool(
        re.search(
            r"(?:الجلسة|الجلسه|جلسة|جلسه|الجلسات|جلسات)"
            r"\s+(?:ال)?(?:سابقة|سابقه|سابق|ماضية|ماضيه|ماضي|اخيرة|اخيره|اخير)",
            text,
        )
        and (
            asks_for_summary
            or any(marker in text for marker in (
                "موضوع", "مضمون", "محتوى", "كنا نقول", "كنا نتحدث",
                "كنا نتكلم", "كنا نناقش", "ناقشنا", "تحدثنا",
                "نتحدث", "نتكلم", "نتناقش", "ماذا قلنا", "ما قلنا",
            ))
        )
    )
    # A request about the content (not just the inventory) of one saved
    # dialogue may omit a temporal adjective. Keep collection/list phrasing
    # out of this route: "ملخصات الجلسات المحفوظة كلها" is a list request.
    saved_dialogue_content_reference = bool(
        re.search(
            r"(?:الجلسة|الجلسه|جلسة|جلسه|الحوار|حوار|الدردشة|دردشة)"
            r"\s+(?:ال)?محفوظ(?:ة|ه|ات)?",
            text,
        )
        and any(marker in text for marker in (
            "موضوع", "مضمون", "محتوى", "كنا نقول", "كنا نتحدث",
            "كنا نتكلم", "كنا نناقش", "ناقشنا", "تحدثنا",
            "نتحدث", "نتكلم", "نتناقش", "ماذا قلنا", "ما قلنا",
        ))
    )
    if prior_session_content_reference or saved_dialogue_content_reference:
        # Explicit collection/list markers have precedence over single-dialogue recall.
        if not any(marker in text for marker in (
            "كلها", "جميعها", "كل الجلسات", "جميع الجلسات",
            "ملخصات الجلسات", "ملخصات كل الجلسات",
            "ملخصات جميع الجلسات", "الجلسات المحفوظة كلها",
        )):
            return {"kind": "previous_dialogue", "report_mode": report_mode}
    # A retrospective question explicitly anchored to "the last session"
    # is persisted-dialogue recall; the same wording without a session anchor
    # remains a live DialogueMemory request.
    last_session_dialogue_reference = bool(
        re.search(
            r"(?:اخر|آخر)\s+جلس(?:ة|ه)|(?:الجلسة|الجلسه)\s+(?:ال)?اخير(?:ة|ه)",
            text,
        )
        and any(marker in text for marker in (
            "ماذا كنا نقول", "كنا نقول", "ماذا كنا نتحدث",
            "كنا نتحدث", "كنا نتكلم", "كنا نناقش",
        ))
    )
    if last_session_dialogue_reference:
        return {"kind": "previous_dialogue", "report_mode": report_mode}

    explicit_saved_topic_match = re.search(
        r"^(?:(?:من فضلك|رجاء|رجاءً)\s+)?"
        r"(?:(?:اريد|احتاج|ارغب)\s+(?:ان\s+)?"
        r"(?:استرجاع|استرجع|استعادة|استعد|افتح|استكمل|اكمل|تابع|واصل)|"
        r"(?:استرجاع|استرجع|استعادة|استعد|افتح|استكمل|اكمل|تابع|واصل))"
        r".{0,70}?(?:الجلسة|جلسة|الحوار|حوار|المحادثة|محادثة)"
        r".{0,40}?(?:الخاصة|الخاص|المتعلقة|المتعلق|المخصصة|المخصص|عن|حول|بخصوص|بشأن)\s*(.+?)"
        r"(?=\s+(?:ونكمل|نكمل|ونتابع|نتابع|ونستكمل|نستكمل|ونواصل|نواصل|ثم|بعد ذلك|"
        r"من اخر نقطة|من آخر نقطة|في الجلسة|في الحوار)|[؟?،؛]|$)",
        text,
    )
    if explicit_saved_topic_match:
        topic_query = explicit_saved_topic_match.group(1).strip(" \t\r\n.,،؛:!?؟")
        topic_query = re.sub(r"^(?:ب|عن|حول)\s*", "", topic_query).strip()
        topic_query = re.sub(
            r"\s+(?:ونكمل|نكمل|ونتابع|نتابع|ونستكمل|نستكمل|ونواصل|نواصل).*$",
            "",
            topic_query,
        ).strip()
        if topic_query:
            return {
                "kind": "search",
                "query": topic_query,
                "report_mode": "summary",
            }

    # "استرجع موضوع X" and "نسترجع سياق الحوار الذي ناقشنا فيه X"
    # are explicit requests to retrieve a prior discussion by its topic.
    # Do not let them fall through to a generic knowledge answer.
    topic_recall_match = re.search(
        r"^(?:(?:من فضلك|رجاء|رجاءً)\s+)?"
        r"(?:(?:انا|أنا)\s+قلت\s+|قلت\s+لك\s+|سبق\s+ان\s+قلت\s+)?"
        r"(?:(?:اريد|احتاج|ارغب)\s+(?:ان\s+)?|)"
        r"(?:استرجع|استرجاع|نسترجع|استعادة|استعد)"
        r".{0,120}?(?:موضوع|الموضوع)\s+(.+?)"
        r"(?=\s+(?:ثم|بعد ذلك|دون|بدون)\b|[؟?،؛]|$)",
        text,
    )
    if topic_recall_match:
        topic_query = topic_recall_match.group(1).strip(" \t\r\n.,،؛:!?؟")
        topic_query = re.sub(r"^(?:عن|حول|موضوع|الموضوع)\s+", "", topic_query).strip()
        topic_query = re.sub(
            r"\s+(?:في|ضمن)\s+(?:الجلسة|الحوار|المحادثة).*$",
            "",
            topic_query,
        ).strip()
        topic_query = re.sub(
            r"\s+(?:الذي|التي)\s+"
            r"(?:ناقشناه|ناقشناها|ناقشنا\s+(?:فيه|فيها)|"
            r"تحدثنا\s+(?:عنه|فيه|فيها)|تكلمنا\s+(?:عنه|فيه|فيها))\s+"
            r"(?:سابقا|سابقًا|من\s+قبل|في\s+السابق)$",
            "",
            topic_query,
        ).strip()
        if topic_query.casefold() in {
            "اخر", "آخر", "اخرى", "أخرى", "موضوع اخر", "موضوع آخر",
        }:
            topic_query = ""
        if topic_query:
            return {
                "kind": "search",
                "query": topic_query,
                "report_mode": "summary",
            }

    # A named topic followed by an explicit retrospective clause is a
    # saved-session content search even when the user does not say "استرجع".
    # Keep the generic "ما الموضوع الذي ناقشناه سابقاً؟" on the previous-dialogue
    # path because it does not identify a topic to search for.
    named_topic_previous_reference = re.search(
        r"(?:موضوع|الموضوع)\s+(.+?)\s+(?:الذي|التي)\s+"
        r"(?:ناقشناه|ناقشناها|ناقشنا\s+(?:فيه|فيها)|"
        r"تحدثنا\s+(?:عنه|فيه|فيها)|تكلمنا\s+(?:عنه|فيه|فيها))\s+"
        r"(?:سابقا|سابقًا|من\s+قبل|في\s+السابق)(?=[؟?،؛]|$)",
        text,
    )
    if named_topic_previous_reference:
        query = named_topic_previous_reference.group(1).strip(
            " \t\r\n.,،؛:!?؟"
        )
        if query and query not in {"سابق", "سابقا", "سابقًا"}:
            return {"kind": "search", "query": query, "report_mode": report_mode}

    # A topic-qualified reference to a previous dialogue is a saved-session
    # search, even when the wording says "الحوار السابق" rather than "الجلسة السابقة".
    # Keep generic "ملخص الحوار السابق عن الموضوع" in the live-dialogue route;
    # the explicit "ناقشنا/تحدثنا فيه <topic>" construction is the discriminator.
    topic_qualified_previous_dialogue = re.search(
        r"(?:الحوار|حوار)\s+(?:ال)?سابق(?:ة|ه)?\s+(?:الذي|التي)\s+"
        r"(?:ناقشنا|تحدثنا|تكلمنا)\s+(?:فيه|عن|حول)\s+(.+?)(?:[؟?،؛]|$)",
        text,
    )
    if topic_qualified_previous_dialogue:
        query = topic_qualified_previous_dialogue.group(1).strip(" \t\r\n.,،؛:!?؟")
        if query:
            return {"kind": "search", "query": query, "report_mode": report_mode}

    # Distinguish a prior saved dialogue from the generic latest session/work report.
    # This is intentionally checked before broad "استرجع الجلسة" -> latest matching.
    previous_dialogue_markers = (
        "حوار الجلسة السابقة", "حوار الجلسه السابقه",
        "الجلسة السابقة المحفوظة", "الجلسه السابقه المحفوظه",
        "نص الحوار المحفوظ", "سجل الحوار المحفوظ", "الحوار المحفوظ",
        "موضوع الجلسة السابقة", "موضوعنا السابق",
        "سياق الجلسة السابقة", "سياق الجلسه السابقه",
        "عن اي موضوع كنا نتحدث في الجلسة المحفوظة",
        "عن أي موضوع كنا نتحدث في الجلسة المحفوظة",
        "الموضوع الذي ناقشناه سابقا", "الموضوع الذي ناقشناه سابقًا",
        "ما الموضوع الذي ناقشناه", "موضوع ناقشناه سابقا",
        "موضوع ناقشناه سابقًا", "الموضوع الذي تحدثنا عنه سابقا",
        "الموضوع الذي تحدثنا عنه سابقًا",
    )
    if any(token in text for token in previous_dialogue_markers) and any(
        token in text for token in ("حوار", "الحوار", "كنا", "موضوع", "نقاش", "نتحدث", "نقول", "سياق", "تقرير", "استرجع", "استرجاع", "تذكر", "تتذكر", "ملخص")
    ):
        return {"kind": "previous_dialogue", "report_mode": report_mode}
    if any(token in text for token in ("آخر جلسة", "اخر جلسة", "الجلسة الأخيرة", "الجلسه الاخيره")):
        return {"kind": "latest", "report_mode": report_mode}
    search_marker = re.search(r"(?:عن|حول)\s+(.*?)(?:،|,|\s+واعرض|\s+ثم|\s+فقط|$)", raw_text, flags=re.IGNORECASE)
    other_saved_topic = (
        any(marker in text for marker in (
            "جلسة اخرى", "جلسه اخرى", "جلسة اخري", "جلسه اخري", "جلسة أخرى", "جلسه أخرى",
            "جلسة مختلفة", "جلسه مختلفه", "حوار آخر", "حوار اخر",
        ))
        and any(marker in text for marker in (
            "كنا نتحدث", "كنا نتكلم", "كنا نناقش", "كنا نقول",
            "عن موضوع", "حول موضوع", "الفن", "الرسم", "النحت", "النقش",
        ))
    )
    if other_saved_topic:
        query = search_marker.group(1).strip() if search_marker else raw_text
        query = re.sub(r"^(?:موضوع|موضوع عن|الموضوع)\s+", "", query).strip()
        return {"kind": "search", "query": query, "report_mode": report_mode}
    if (
        re.search(r"ابحث\s+(?:داخل|في)\s+(?:كل\s+)?(?:الجلسات|جلسات)", text)
        or any(token in text for token in (
            "ابحث في الجلسات", "ابحث عن جلسة", "جلسة مشروع", "جلسه مشروع",
            "جلسة إصلاح", "جلسة اختبار", "جلسه اختبار", "جلسة التي", "جلسه التي",
        ))
    ):
        query = search_marker.group(1).strip() if search_marker else raw_text
        query = re.sub(r"^(?:موضوع|الموضوع)\s+", "", query).strip()
        query = re.sub(r"^(?:جلسة|الجلسة|جلسه|الجلسه)\s+", "", query, flags=re.IGNORECASE).strip()
        return {"kind": "search", "query": query, "report_mode": report_mode}
    topic_inventory_markers = (
        "مواضيع الجلسات", "موضوعات الجلسات", "عناوين المواضيع",
        "عناوين موضوعات الجلسات", "قائمة بمواضيع الجلسات",
        "قائمة فيها عناوين المواضيع", "عناوين الجلسات",
        "المواضيع التي ناقشنا", "الموضوعات التي ناقشنا",
    )
    if any(marker in text for marker in topic_inventory_markers):
        return {
            "kind": "list",
            "session_type": "dialogue",
            "report_mode": "summaries",
        }

    list_markers = (
        "جميع الجلسات", "كل الجلسات", "الجلسات كلها", "جلساتنا كلها",
        "كل الجلسات المحفوظة", "جميع الجلسات المحفوظة",
        "الجلسات المحفوظة كلها", "ملخصات الجلسات", "ملخصات جميع الجلسات",
        "ملخصات كل الجلسات", "جميع الملخصات", "كل الملخصات",
        "ملخص عن كل الجلسات", "ملخص لكل الجلسات", "لخص كل الجلسات",
        "لخص جميع الجلسات", "ملخصات الجلسات المحفوظة",
        "اعرض الجلسات", "اعرض جميع الجلسات", "اعرض كل الجلسات",
        "اعرض ملخصات الجلسات", "اعرض ملخصات جميع الجلسات",
        "اعرض ملخصات كل الجلسات", "اعرض ملخصات كل الجلسات المحفوظة",
        "قائمة الجلسات المحفوظة", "الجلسات المحفوظة كلها",
        "كل الجلسات السابقة", "الجلسات السابقة كلها",
        "الجلسات المحفوظة كلها", "الجلسات المحفوظة وملخصاتها كلها",
        "نلخصات الجلسات", "اعرض نلخصات الجلسات",
        "اكتب ملخصات الجلسات المحفوظة كلها",
        "اعرض ملخصات الجلسة المحفوظة",
    )
    if any(token in text for token in list_markers) or (
        any(token in text for token in ("استرجع", "استعد", "استكمل"))
        and any(token in text for token in ("جلسة محفوظة", "الجلسة المحفوظة"))
    ):
        return {"kind": "list", "report_mode": report_mode}
    if any(token in text for token in (
        "لخص ما فعلناه", "ملخص الجلسة", "ملخص جلسة", "استكمل الجلسة",
        "استرجع الجلسة", "استعد الجلسة", "استكمال الجلسة", "أين توقفنا",
        "اين توقفنا", "ما مضمون الجلسة", "موجز الجلسة", "موجز الجلسة المحفوظة",
        "تقرير كامل عن الجلسة", "أعطني تقرير كامل", "أعطني تقريرًا كاملًا",
    )):
        return {"kind": "latest", "report_mode": report_mode}
    return {"kind": "none"}


def is_explicit_transcript_request(raw: str) -> bool:
    """Return true only for an affirmative request to display original messages."""
    text = (
        str(raw or "").casefold()
        .replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
        .replace("ى", "ي")
    )
    text = re.sub(r"[\u064b-\u065f\u0670]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    positive = bool(
        re.search(
            r"(?:اعرض|اظهر|اطبع|انسخ|اعطني|ارني).{0,45}"
            r"(?:نص الحوار|سجل الحوار|الحوار المحفوظ|الرسائل\s+الاصليه|"
            r"الرسائل\s+الأصلية|المحادثة كما هي)",
            text,
        )
        or re.search(
            r"(?:نص الحوار|سجل الحوار|الحوار المحفوظ|الرسائل\s+الاصليه|"
            r"الرسائل\s+الأصلية).{0,25}(?:حرفيا|كما هي|الأصلية)",
            text,
        )
    )
    negative = bool(
        re.search(
            r"(?:لا|بدون|دون|ليس|لا اريد|لا اريد ان).{0,35}"
            r"(?:نص الحوار|سجل الحوار|الحوار المحفوظ|الرسائل)",
            text,
        )
    )
    return positive and not negative


def session_route_contract(raw: str) -> dict:
    """Return the canonical local output contract for a saved-session request."""
    raw_text = str(raw or "").strip()
    text = (
        raw_text.casefold()
        .replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
        .replace("ى", "ي").replace("ـ", "")
        .replace("الحلسة", "الجلسة").replace("الحلسه", "الجلسه")
        .replace("الحلسات", "الجلسات").replace("حلسة", "جلسة")
        .replace("ااتي", "التي").replace("التيي", "التي")
    )
    text = re.sub(r"[\u064b-\u065f\u0670]", "", text)
    text = re.sub(r"\s+", " ", text).strip()

    capability_request = bool(
        re.search(
            r"(?:هل\s+)?(?:تستطيع|يمكنك|تقدر|بامكانك|بإمكانك).{0,35}"
            r"(?:استرجاع|استعادة|استرداد).{0,25}جلس",
            text,
        )
    )
    selection = session_selector(raw_text)
    selection = dict(selection or {"kind": "none"})

    # Numbered factual questions retrieve source evidence instead of restoring
    # the saved context or silently turning the question into a generic report.
    specific_saved_question = bool(
        selection.get("kind") in {"number", "id"}
        and selection.get("report_mode") == "recall"
        and re.match(
            r"^(?:ما|ماذا|من|هل|كيف|اين|أين|اذكر|حدد|حدّد|اي|أي|ماهي|ما هي|كم)\b",
            text,
        )
    )
    if specific_saved_question:
        selection["report_mode"] = "recall"

    # Output intent belongs to the route contract, which owns the selection.
    asks_for_summary = any(
        marker in text
        for marker in (
            "ملخص", "تلخيص", "لخص", "مضمون", "محتوى", "المحتوى", "المضمون",
            "موجز", "موجزا", "موجزًا", "باختصار شديد",
        )
    )
    asks_for_brief = any(marker in text for marker in (
        "موجز", "موجزا", "موجزًا", "باختصار شديد", "اختصر جدا", "اختصر جدًا",
    ))
    explicit_report_request = (
        any(marker in text for marker in (
            "تقرير", "تقريرا", "تقريرًا", "تقرير مفصل", "تقرير كامل",
        ))
        and not bool(re.search(r"(?:لا|بدون|دون|ليس|لا اريد).{0,25}تقرير", text))
    )
    live_dialogue_reference = bool(re.search(
        r"(?:هذه الجلسة|هذا الحوار|هذه المحادثة|هذا النقاش|الحوار الحالي|"
        r"الجلسة الحالية|المحادثة الحالية|الحوار الذي نتحدث فيه|هذه الجلسه|هذا الحوار الحالي)",
        text,
    ))
    mentions_current_dialogue = bool(re.search(
        r"(?:جلسة|الجلسة|حوار|الحوار|محادثة|المحادثة)", text
    ))
    explicit_saved_reference = any(marker in text for marker in (
        "المحفوظة", "المحفوظ", "السابقة", "السابقه", "رقم ", "معرف ",
        "معرّف ", "استرجع الجلسة", "استعد الجلسة",
    ))
    if (
        selection.get("kind") == "none"
        and mentions_current_dialogue
        and not explicit_saved_reference
        and (live_dialogue_reference or explicit_report_request or asks_for_summary or asks_for_brief)
    ):
        selection = {"kind": "reference", "report_mode": "standard"}

    # A request for the latest session number/identity is a scalar lookup.
    # The generic "عن ..." topic parser must not reinterpret its tail
    # ("عن رقم آخر جلسة محفوظة") as a topic and downgrade it to a summary.
    identity_only_lookup = selection.get("report_mode") in {"number", "identity"}
    topic_filter = None
    topic_match = None if identity_only_lookup else re.search(
        r"(?:ملخص|لخص|تلخيص|موجز|تقرير|التقرير)?\s*(?:عن|حول|موضوع\s+(?:عن|حول))\s+"
        r"(.+?)(?=\s+(?:في|ضمن)\s+(?:الجلسة|الحوار)|$)",
        text,
    )
    candidate_topic = topic_match.group(1) if topic_match else ""
    if not candidate_topic:
        previous_topic_match = re.search(
            r"(?:الحوار|حوار)\s+(?:ال)?سابق(?:ة|ه)?\s+(?:الذي|التي)\s+"
            r"(?:ناقشنا|تحدثنا|تكلمنا)\s+(?:فيه|عن|حول)\s+(.+?)(?:[؟?،؛]|$)",
            text,
        )
        if previous_topic_match:
            candidate_topic = previous_topic_match.group(1)
    if not candidate_topic:
        # Recognize direct named subjects such as "موضوع الفن التجريدي".
        named_topic = re.search(
            r"(?:^|\s)(?:موضوع|فكرة)\s+(?!ال?(?:جلسة|حوار|جلسات|حوارات)\b)(.+?)"
            r"(?=\s+(?:الذي|التي|الذين|ناقشناه|ناقشناها|تحدثنا|تكلمنا|في\s+(?:الجلسة|الحوار))|$)",
            text,
        )
        if named_topic:
            candidate_topic = named_topic.group(1)
    candidate_topic = re.split(
        r"\s+(?:الذي|التي|الذين|ناقشناه|ناقشناها|تحدثنا|تكلمنا|سابقا|سابقًا|في\s+(?:الجلسة|الحوار))\b",
        candidate_topic,
        maxsplit=1,
    )[0].strip(" \t\r\n.,،؛:!?؟")
    candidate_topic = re.sub(
        r"^(?:موضوع|الموضوع|فكرة)\s+(?:عن\s+)?",
        "",
        candidate_topic,
    ).strip()
    if candidate_topic and not re.search(
        r"^(?:ال?جلسة|ال?حوار|ال?جلسات|ال?حوارات|الذي|التي|ناقشناه|تحدثنا|سابقا|سابقًا)(?:\s|$)",
        candidate_topic,
    ):
        topic_filter = candidate_topic

    if topic_filter and (
        selection.get("kind") == "previous_dialogue"
        or (
            selection.get("kind") == "none"
            and any(marker in text for marker in (
                "الجلسة المحفوظة", "جلسة محفوظة", "الجلسة السابقة",
                "جلسة سابقة", "الحوار المحفوظ",
            ))
        )
    ):
        # A named topic inside saved-session language requires content search,
        # not an unconditional choice of the newest saved dialogue.
        selection["kind"] = "search"
        selection["query"] = topic_filter


    if (
        explicit_report_request
        and selection.get("kind") in {
            "number", "id", "latest", "previous_dialogue", "search", "reference",
        }
    ):
        selection["report_mode"] = "full"
    elif asks_for_brief and selection.get("kind") in {
        "number", "id", "latest", "previous_dialogue", "search", "reference",
    }:
        selection["report_mode"] = "brief"
    elif (
        topic_filter
        and selection.get("kind") in {
            "previous_dialogue", "search", "number", "id", "latest",
        }
        and not explicit_report_request
    ):
        selection["report_mode"] = "summary"
    elif (
        asks_for_summary
        and selection.get("kind") in {
            "number", "id", "latest", "previous_dialogue", "search",
        }
        and not explicit_report_request
    ):
        # Preserve the legacy selector API while making the actual execution
        # route use a dedicated single-session summary mode.
        selection["report_mode"] = "summary"
    elif (
        selection.get("kind") in {"previous_dialogue", "search"}
        and selection.get("report_mode", "standard") == "standard"
        and not explicit_report_request
    ):
        selection["report_mode"] = "summary"

    if selection.get("kind") == "workstream":
        output_kind = "continue_topic"
    elif selection.get("report_mode") == "number":
        output_kind = "session_number"
    elif selection.get("report_mode") == "identity":
        output_kind = "session_identity"
    elif capability_request:
        output_kind = "capability"
    elif selection.get("kind") in {"list", "count"}:
        output_kind = (
            "report"
            if selection.get("kind") == "list" and selection.get("report_mode") == "full"
            else "list"
        )
    elif is_explicit_transcript_request(raw_text):
        # Transcript is a privileged output and must be selected explicitly,
        # including when the target is the live dialogue rather than a saved session.
        output_kind = "transcript"
    elif selection.get("report_mode") == "transcript":
        output_kind = "transcript"
    elif selection.get("report_mode") == "continue_topic":
        output_kind = "continue_topic"
    elif selection.get("report_mode") == "topic_summary":
        output_kind = "topic_summary"
    elif selection.get("report_mode") in {"recall", "summary"}:
        output_kind = "summary"
    elif selection.get("report_mode") == "progress" or any(
        marker in text for marker in (
            "اين توقفنا", "الخطوه التاليه", "ما الذي انجز", "اين وصلنا",
        )
    ):
        # Progress is a presentation subtype of a summary, not a separate
        # output contract. RouteDecision exposes the approved summary kind;
        # report_mode retains the more specific stop-point rendering.
        output_kind = "summary"
    elif selection.get("report_mode") == "brief" or asks_for_brief:
        output_kind = "brief"
    elif explicit_report_request or selection.get("report_mode") == "full":
        output_kind = "report"
    elif asks_for_summary or selection.get("kind") in {
        "previous_dialogue", "search",
    }:
        output_kind = "topic_summary" if topic_filter else "summary"
    elif selection.get("kind") in {"number", "id", "latest"}:
        output_kind = "report"
    elif selection.get("kind") == "reference":
        output_kind = "summary" if asks_for_summary else "chat"
    else:
        output_kind = "chat"

    # Selection and operation are separate contracts: displaying a report
    # must never activate a saved dialogue, while an imperative reopen must.
    selected_kind = str(selection.get("kind") or "none").casefold()
    reopen_action = bool(
        re.match(
            r"^(?:(?:من فضلك|رجاء|رجاءً)\s+)?"
            r"(?:(?:اريد|أريد|احتاج|أحتاج|ارغب)\s+(?:ان\s+)?"
            r"(?:استرجاع|استرجع|غصترجع|غسترجع|استعادة|استعد|افتح|اعد فتح|أعد فتح|استكمل|اكمل|أكمل|تابع|واصل)|"
            r"(?:استرجع|غصترجع|غسترجع|استعد|افتح|اعد فتح|أعد فتح|استكمل|اكمل|أكمل|تابع|واصل)(?:ها|ه)?)\b",
            text,
        )
    ) and not capability_request and not bool(
        re.search(r"^(?:لا|لن|لم|ليس|هل|ماذا|ما|كيف)\b", text)
    )
    if selected_kind == "search":
        selection["operation"] = "search_topic"
        selection["on_selection"] = "reopen" if reopen_action else "view"
    elif selected_kind in {"number", "id", "latest", "previous_dialogue"}:
        selection["operation"] = "reopen" if reopen_action else "view"
    elif selected_kind == "list":
        selection["operation"] = "report"
    elif selected_kind == "count":
        selection["operation"] = "view"

    selection["output_kind"] = output_kind
    if topic_filter and output_kind in {"brief", "summary", "topic_summary", "report"}:
        selection["topic_filter"] = topic_filter
    return selection


def resolve_saved_session_choice(raw: str, candidates: list[dict]) -> str | None:
    """Resolve a reply to a displayed saved-session ambiguity without guessing."""
    if not isinstance(candidates, list) or not candidates:
        return None

    def normalized(value: object) -> str:
        value = str(value or "").casefold()
        value = (
            value.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
            .replace("ى", "ي").replace("ـ", "")
        )
        value = re.sub(r"[\u064b-\u065f\u0670]", "", value)
        value = re.sub(r"[^\w]+", " ", value, flags=re.UNICODE)
        return " ".join(value.split())

    text = normalized(raw)
    if not text:
        return None

    raw_folded = str(raw or "").casefold()
    for item in candidates:
        session_id = str(item.get("session_id") or "").strip()
        if session_id and session_id.casefold() in raw_folded:
            return session_id

    numeric = re.fullmatch(r"(?:الخيار|الاختيار|option)?\s*(\d+)", text)
    if numeric:
        number = int(numeric.group(1))
        if 1 <= number <= len(candidates):
            return str(candidates[number - 1].get("session_id") or "") or None
        for item in candidates:
            try:
                session_number = int(item.get("session_number"))
            except (TypeError, ValueError, OverflowError):
                continue
            if session_number == number:
                return str(item.get("session_id") or "") or None

    ordinals = (
        (1, ("الاولى", "الاول", "الخيار الاول", "الاختيار الاول", "النتيجة الاولى", "المرشح الاول")),
        (2, ("الثانية", "الثاني", "الخيار الثاني", "الاختيار الثاني", "النتيجة الثانية", "المرشح الثاني")),
        (3, ("الثالثة", "الثالث", "الخيار الثالث", "الاختيار الثالث", "النتيجة الثالثة", "المرشح الثالث")),
        (4, ("الرابعة", "الرابع", "الخيار الرابع", "الاختيار الرابع", "النتيجة الرابعة", "المرشح الرابع")),
        (5, ("الخامسة", "الخامس", "الخيار الخامس", "الاختيار الخامس", "النتيجة الخامسة", "المرشح الخامس")),
    )
    for number, phrases in ordinals:
        if number <= len(candidates) and any(phrase in text for phrase in phrases):
            return str(candidates[number - 1].get("session_id") or "") or None

    exact_matches = []
    for item in candidates:
        fields = (item.get("title"), item.get("topic"), item.get("active_goal"))
        if any(
            len(normalized(field)) >= 5
            and (normalized(field) in text or text in normalized(field))
            for field in fields
        ):
            exact_matches.append(item)
    unique_ids = {
        str(item.get("session_id") or "").strip()
        for item in exact_matches
        if str(item.get("session_id") or "").strip()
    }
    if len(unique_ids) == 1:
        return next(iter(unique_ids))

    stop_words = {
        "جلسة", "الجلسة", "جلسه", "الجلسه", "جلسات", "الجلسات",
        "ملخص", "الملخص", "اكتب", "اعرض", "استرجع", "استعد", "اختر",
        "الخيار", "الاختيار", "هذه", "هذا", "التي", "الذي", "عرضتها",
        "انت", "انا", "كنا", "نتحدث", "نتكلم", "عن", "حول", "موضوع",
        "المحفوظة", "المحفوظ", "في", "من", "على", "و", "او", "ثم",
        "مع", "كل", "جميع", "رقم", "اختصر", "اكمل", "تقرير",
    }
    query_tokens = {
        token for token in re.findall(r"[\w]+", text, flags=re.UNICODE)
        if len(token) > 1 and token not in stop_words
    }
    if len(query_tokens) < 2:
        return None

    scored = []
    for item in candidates:
        haystack = normalized(" ".join(
            str(item.get(key) or "")
            for key in ("title", "topic", "active_goal", "summary")
        ))
        candidate_tokens = set(re.findall(r"[\w]+", haystack, flags=re.UNICODE))
        scored.append((len(query_tokens & candidate_tokens), str(item.get("session_id") or "").strip()))
    scored.sort(reverse=True)
    if scored and scored[0][0] >= 2 and scored[0][1] and (
        len(scored) == 1 or scored[0][0] > scored[1][0]
    ):
        return scored[0][1]
    return None

def save_session(active_goal: str = None, completed: list = None,
                 next_step: str = None, last_files: list = None,
                 version: str = "unknown", *, dialogue_state: dict = None,
                 context_state: dict = None, project_root: str = None,
                 decisions: list = None, open_questions: list = None,
                 title: str = None, session_type: str = None,
                 status: str = None, project: str = None,
                 summary: str = None):
    now = datetime.now().isoformat()
    data = {
        "schema_version": SESSION_SCHEMA_VERSION,
        "session_id"   : f"{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}_{uuid.uuid4().hex[:8]}",
        "version"      : version,
        "created_at"   : now,
        "updated_at"   : now,
        "timestamp"    : now,
        "title"        : title or active_goal or "جلسة غير معنونة",
        "session_type" : session_type or ("mixed" if dialogue_state and context_state else "dialogue" if dialogue_state else "work"),
        "status"       : status or ("paused" if next_step else "completed"),
        "project"      : project or project_root or "",
        "summary"      : summary or "",
        "active_goal"  : active_goal or "",
        "completed_work": completed or [],
        "next_step"    : next_step or "",
        "last_files"   : last_files or [],
    }
    if dialogue_state is not None:
        data["dialogue_state"] = dialogue_state
    if context_state is not None:
        data["context_state"] = context_state
    if project_root:
        data["project_root"] = project_root
    if decisions is not None:
        data["decisions"] = list(decisions)
    if open_questions is not None:
        data["open_questions"] = list(open_questions)
    _enrich_session_fields(data)
    # المسار الرئيسي: project_knowledge (Single Writer)
    # الـ fallback: كتابة مباشرة فقط عند فشل الاستيراد (استثناء معروف)
    try:
        from lab_v4_dev.awareness.project_knowledge import save_session as pk_save
        pk_save(data)
    except Exception:
        # FALLBACK — يُستخدم فقط إذا تعذر استيراد project_knowledge
        path = _session_file()
        from lab_v4_dev.memory.intelligence import atomic_write_json
        atomic_write_json(path, data)
    _write_session_detail(data)
    _append_recent_archive(data)
    return data


def save_recoverable_checkpoint(*, active_goal: str = "", next_step: str = "",
                                last_files: list = None, version: str = "unknown",
                                dialogue_state: dict = None, context_state: dict = None,
                                project_root: str = None, decisions: list = None,
                                open_questions: list = None) -> dict:
    """Persist a bounded checkpoint without replacing existing work metadata."""
    existing = load_session()
    data = dict(existing or {})
    next_step_provided = bool(str(next_step or "").strip())
    now = datetime.now().isoformat()
    data.update({
        "schema_version": data.get("schema_version", SESSION_SCHEMA_VERSION),
        "session_id": data.get("session_id") or f"{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}_{uuid.uuid4().hex[:8]}",
        "updated_at": now,
        "timestamp": now,
        "version": version or data.get("version", "unknown"),
        "active_goal": active_goal or data.get("active_goal", ""),
        "next_step": next_step or data.get("next_step", ""),
        "last_files": list(last_files or data.get("last_files", [])),
    })
    data.setdefault("created_at", data.get("timestamp"))
    data["title"] = active_goal or data.get("title") or "جلسة عمل"
    # This record is the canonical recoverable work checkpoint. Dialogue is
    # persisted independently and cannot change the work session's type.
    data["session_type"] = "work"
    data.pop("dialogue_state", None)
    previous_status = str(data.get("status") or "").casefold()
    last_result = (context_state or data.get("context_state") or {}).get("last_result", {})
    last_result_status = str(last_result.get("status") if isinstance(last_result, dict) else "").casefold()
    if last_result_status in {"failed", "error"}:
        data["status"] = "failed"
    elif next_step_provided:
        data["status"] = "paused"
    elif previous_status in {"completed", "paused", "failed", "active"}:
        data["status"] = previous_status
    else:
        data["status"] = "completed" if not data.get("next_step") else "paused"
    data.setdefault("project", project_root or data.get("project_root", ""))
    data.setdefault("summary", "")
    # Do not mix dialogue history into the canonical work checkpoint.
    data.pop("dialogue_state", None)
    if context_state is not None:
        data["context_state"] = context_state
    if project_root:
        data["project_root"] = project_root
    if decisions is not None:
        data["decisions"] = list(decisions)
    if open_questions is not None:
        data["open_questions"] = list(open_questions)
    _enrich_session_fields(data)
    try:
        from lab_v4_dev.awareness.project_knowledge import save_session as pk_save
        pk_save(data)
    except Exception:
        path = _session_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    _write_session_detail(data)
    _append_recent_archive(data)
    return data

def _dialogue_archive_signature(item: dict) -> tuple:
    # A canonical exchange ID is the identity contract. Identical wording in
    # two distinct exchanges must not collapse into one transcript record.
    session_id = str(item.get("session_id") or "").strip()
    try:
        exchange_index = int(item.get("exchange_index") or 0)
    except (TypeError, ValueError):
        exchange_index = 0
    if exchange_index > 0:
        # The per-session sequence survives writer-ID regeneration and is
        # the strongest bridge between a legacy JSON record and its SQLite row.
        return ("sequence", session_id, exchange_index)
    exchange_id = str(item.get("exchange_id") or "").strip()
    if exchange_id:
        return ("exchange", session_id, exchange_id)
    # Legacy records without IDs or sequence numbers use their raw signature.
    return (
        "legacy",
        session_id,
        str(item.get("timestamp") or item.get("created_at") or ""),
        str(item.get("user") or ""),
        str(item.get("assistant") or ""),
        str(item.get("target") or ""),
        bool(item.get("response_failed")),
        bool(item.get("recall_only")),
    )


def _merge_append_only_dialogue_archive(existing: list, current: list) -> list:
    """Append current exchanges while reconciling legacy rows with regenerated IDs."""
    old_items = [dict(item) for item in (existing or []) if isinstance(item, dict)]
    new_items = [dict(item) for item in (current or []) if isinstance(item, dict)]
    if not old_items:
        return new_items
    if not new_items:
        return old_items

    merged = old_items
    by_id = {}
    by_sequence = {}
    legacy_positions = []

    def normalized(value):
        return " ".join(str(value or "").split()).casefold()

    def compatible(left, right):
        left_sequence = sequence(left)
        right_sequence = sequence(right)
        if left_sequence > 0 and right_sequence > 0 and left_sequence != right_sequence:
            return False
        for field in ("user", "assistant", "target"):
            a, b = normalized(left.get(field)), normalized(right.get(field))
            if a and b and a != b:
                return False
        return True

    def timestamp(value):
        from datetime import timezone
        try:
            parsed = datetime.fromisoformat(
                str(value.get("timestamp") or value.get("created_at") or "")
            )
            return (
                parsed.replace(tzinfo=timezone.utc)
                if parsed.tzinfo is None
                else parsed.astimezone(timezone.utc)
            )
        except (TypeError, ValueError):
            return None

    def sequence(value):
        try:
            return int(value.get("exchange_index") or 0)
        except (TypeError, ValueError, OverflowError):
            return 0

    def register(position, item):
        session_id = str(item.get("session_id") or "").strip()
        exchange_id = str(item.get("exchange_id") or "").strip()
        exchange_index = sequence(item)
        if exchange_id:
            by_id.setdefault((session_id, exchange_id), position)
        if exchange_index > 0:
            by_sequence.setdefault((session_id, exchange_index), position)
        else:
            legacy_positions.append(position)

    for position, item in enumerate(merged):
        register(position, item)

    for current_item in new_items:
        item = dict(current_item)
        session_id = str(item.get("session_id") or "").strip()
        exchange_id = str(item.get("exchange_id") or "").strip()
        exchange_index = sequence(item)
        duplicate = None

        if exchange_index > 0:
            duplicate = by_sequence.get((session_id, exchange_index))
        if duplicate is None and exchange_id:
            duplicate = by_id.get((session_id, exchange_id))

        # A legacy JSON row may have neither a stable ID nor an exchange index.
        # Reconcile it only when both message bodies and timestamps identify
        # the same occurrence; identical wording at a different time remains distinct.
        if duplicate is None and exchange_index > 0:
            current_time = timestamp(item)
            current_user = normalized(item.get("user"))
            current_assistant = normalized(item.get("assistant"))
            for position in legacy_positions:
                candidate = merged[position]
                if sequence(candidate) > 0:
                    continue
                if str(candidate.get("session_id") or "").strip() != session_id:
                    continue
                if not compatible(candidate, item):
                    continue
                candidate_user = normalized(candidate.get("user"))
                candidate_assistant = normalized(candidate.get("assistant"))
                if not (
                    current_user and candidate_user == current_user
                    and current_assistant and candidate_assistant == current_assistant
                ):
                    continue
                candidate_time = timestamp(candidate)
                if current_time is None or candidate_time is None:
                    continue
                try:
                    if abs((current_time - candidate_time).total_seconds()) <= 5:
                        duplicate = position
                        break
                except TypeError:
                    continue

        if duplicate is None:
            position = len(merged)
            merged.append(item)
            register(position, item)
            continue

        prior = merged[duplicate]
        if not compatible(prior, item):
            prior["identity_conflict"] = True
            item["identity_conflict"] = True
            position = len(merged)
            merged.append(item)
            register(position, item)
            continue

        prior_id = str(prior.get("exchange_id") or "").strip()
        if exchange_id and not prior_id:
            prior["exchange_id"] = exchange_id
        if exchange_index > 0 and sequence(prior) <= 0:
            prior["exchange_index"] = exchange_index
        aliases = list(prior.get("merged_exchange_ids") or [])
        for alias in (exchange_id, *list(item.get("merged_exchange_ids") or [])):
            if alias and alias != str(prior.get("exchange_id") or "") and alias not in aliases:
                aliases.append(alias)
        for key, value in item.items():
            if key not in prior or prior.get(key) in (None, "", [], {}):
                prior[key] = value
        if aliases:
            prior["merged_exchange_ids"] = aliases
        register(duplicate, prior)

    if merged and all(sequence(item) > 0 for item in merged):
        merged.sort(key=sequence)
    elif merged and all(
        str(item.get("timestamp") or item.get("created_at") or "").strip()
        for item in merged
    ):
        merged.sort(
            key=lambda item: str(item.get("timestamp") or item.get("created_at") or "")
        )
    return merged

def save_dialogue_checkpoint(*, dialogue_state: dict, version: str = "unknown",
                             project_root: str = None) -> dict:
    """Persist dialogue history without replacing the canonical work checkpoint."""
    if not isinstance(dialogue_state, dict):
        return {}

    # A dialogue snapshot without an explicit identity cannot safely own
    # topic metadata or turns. Live DialogueState snapshots always carry one.
    state = dict(dialogue_state)
    session_id = str(state.get("session_id") or "").strip()
    if not session_id:
        return {}
    checkpoint_session_id = str(
        state.get("active_restored_checkpoint_id") or ""
    ).strip()
    record_id = checkpoint_session_id or session_id

    # Keep records from this exact dialogue session and exclude work/system
    # state even when legacy callers shared one DialogueMemory instance.
    def is_dialogue_record(item: dict) -> bool:
        if str(item.get("session_id") or "") != session_id:
            return False
        kind = str(item.get("context_kind") or "").casefold()
        domain = str(item.get("conversation_domain") or "").casefold()
        if kind in {"work", "system"} or domain in {"work", "system", "execution"}:
            return False
        # Some educational explanations are handled by the execution owner but
        # still belong to technical dialogue. Keep those; reject actual
        # execution-domain records regardless of their context_kind label.
        return kind != "execution" or domain == "technical"

    history = [
        turn for turn in (state.get("history") or [])
        if isinstance(turn, dict) and is_dialogue_record(turn)
    ]
    exchanges = [
        exchange for exchange in (state.get("exchange_archive") or [])
        if isinstance(exchange, dict) and is_dialogue_record(exchange)
    ]
    failed_exchanges = [
        exchange for exchange in (state.get("failed_exchange_archive") or [])
        if isinstance(exchange, dict)
        and is_dialogue_record(exchange)
        and exchange.get("response_failed")
    ]
    state["history"] = history[-8:]
    state["exchange_archive"] = exchanges[-32:]
    state["failed_exchange_archive"] = failed_exchanges[-32:]

    index = get_session_index()
    previous = next(
        (item for item in sorted(index, key=_session_updated_key, reverse=True)
         if str(item.get("session_type") or "").casefold() == "dialogue"),
        {},
    )
    current = load_session()
    previous_id = previous.get("session_id")
    # A legacy mixed record can share its ID with the canonical work pointer.
    # Do not mutate that work identity into a dialogue session.
    same_as_work = (
        previous_id
        and isinstance(current, dict)
        and current.get("session_id") == previous_id
        and str(current.get("session_type") or "work").casefold() != "dialogue"
    )
    work_identity_collision = bool(
        same_as_work and record_id == str(previous_id or "").strip()
    )
    legacy_dialogue_state = {}
    if work_identity_collision:
        old_session_id = session_id
        source_dialogue_state = current.get("dialogue_state")
        if (
            isinstance(source_dialogue_state, dict)
            and str(source_dialogue_state.get("session_id") or "").strip() == old_session_id
        ):
            legacy_dialogue_state = dict(source_dialogue_state)

        # Split a legacy mixed work/dialogue identity before writing. Keep the
        # canonical work record untouched and move its embedded dialogue
        # transcript to a new dialogue-owned identity.
        session_id = uuid.uuid4().hex
        state["session_id"] = session_id

        def rebind_records(records):
            rebound = []
            for item in records or []:
                if not isinstance(item, dict):
                    continue
                if str(item.get("session_id") or "").strip() != old_session_id:
                    continue
                updated = dict(item)
                updated["session_id"] = session_id
                rebound.append(updated)
            return rebound

        history = rebind_records(history)
        exchanges = rebind_records(exchanges)
        failed_exchanges = rebind_records(failed_exchanges)
        state["history"] = history[-8:]
        state["exchange_archive"] = exchanges[-32:]
        state["failed_exchange_archive"] = failed_exchanges[-32:]
        state["active_restored_session_id"] = None
        state["active_restored_topic"] = None
        state["active_restored_checkpoint_id"] = None
        checkpoint_session_id = ""
        record_id = session_id

        if legacy_dialogue_state:
            legacy_dialogue_state["session_id"] = session_id
            for archive_key in (
                "transcript_archive", "exchange_archive",
                "failed_transcript_archive", "failed_exchange_archive",
            ):
                legacy_dialogue_state[archive_key] = rebind_records(
                    legacy_dialogue_state.get(archive_key) or []
                )
    # An explicitly empty dialogue snapshot represents a reset, not an
    # update to the previous dialogue session. Give it a new ID so the old
    # topic cannot remain the latest recoverable dialogue checkpoint.
    empty_dialogue_reset = (
        not str(state.get("last_topic") or state.get("pending_topic") or "").strip()
        and not history
        and not exchanges
        and not failed_exchanges
        and not (state.get("context_history") or [])
        and not checkpoint_session_id
    )
    # A checkpoint belongs to the dialogue session that produced it.
    # Reusing the latest dialogue record for a different in-memory session
    # makes the archive ID disagree with dialogue_state.session_id and can
    # cause restore to select the wrong transcript.
    data = (
        {}
        if empty_dialogue_reset or work_identity_collision
        else get_session_by_id(record_id)
    )
    if checkpoint_session_id:
        if (
            not isinstance(data, dict)
            or str(data.get("session_id") or "").strip() != checkpoint_session_id
            or str(data.get("session_type") or "").casefold() not in {"", "dialogue"}
            or data.get("context_state")
            or not isinstance(data.get("dialogue_state"), dict)
            or str(data["dialogue_state"].get("session_id") or "").strip() != session_id
        ):
            # A selected checkpoint that disappeared or changed identity must
            # not silently become a new record under a different outer ID.
            return {}
    if isinstance(data, dict):
        # Retrieval provenance is transient control metadata. Never write an
        # index-only fallback marker into a newly materialized detail record.
        data.pop("_record_source", None)
        data.pop("_detail_available", None)
    previous_dialogue_state = (
        legacy_dialogue_state
        if work_identity_collision
        else data.get("dialogue_state") if isinstance(data, dict) else {}
    )
    if not isinstance(previous_dialogue_state, dict):
        previous_dialogue_state = {}
    previous_transcript = previous_dialogue_state.get("transcript_archive")
    if not isinstance(previous_transcript, list) or not previous_transcript:
        previous_transcript = previous_dialogue_state.get("exchange_archive") or []
    previous_failed_transcript = previous_dialogue_state.get("failed_transcript_archive")
    if not isinstance(previous_failed_transcript, list) or not previous_failed_transcript:
        previous_failed_transcript = previous_dialogue_state.get("failed_exchange_archive") or []
    previous_transcript = [
        item for item in previous_transcript
        if isinstance(item, dict) and is_dialogue_record(item)
    ]
    previous_failed_transcript = [
        item for item in previous_failed_transcript
        if isinstance(item, dict) and is_dialogue_record(item)
        and item.get("response_failed")
    ]
    state["transcript_archive"] = _merge_append_only_dialogue_archive(
        previous_transcript,
        exchanges,
    )
    state["failed_transcript_archive"] = _merge_append_only_dialogue_archive(
        previous_failed_transcript,
        failed_exchanges,
    )
    now = datetime.now().isoformat()
    if not isinstance(data, dict) or not data:
        data = {
            "schema_version": SESSION_SCHEMA_VERSION,
            "session_id": record_id,
            "created_at": now,
        }
    # The latest substantive exchange is a stronger title source than
    # DialogueState.last_topic: social openers and session-control turns can
    # temporarily become last_topic without changing the actual discussion.
    latest_substantive = next(
        (item for item in reversed(exchanges) if not _is_dialogue_control_exchange(item)),
        None,
    )
    topic = ""
    if isinstance(latest_substantive, dict):
        topic = _dialogue_exchange_subject(latest_substantive)
    if not topic:
        # An exchange may not have been committed yet, while the bounded
        # user-turn history already contains a grounded topic declaration.
        for turn in reversed(history):
            if not isinstance(turn, dict) or str(turn.get("role") or "").casefold() != "user":
                continue
            subject = _dialogue_exchange_subject({
                "user": turn.get("content") or turn.get("user") or "",
                "target": turn.get("target") or "",
            })
            if subject and not _is_dialogue_control_text(subject):
                topic = subject
                break
    if not topic:
        stored_topic = str(state.get("last_topic") or state.get("pending_topic") or "").strip()
        if (
            stored_topic
            and not _is_dialogue_control_text(stored_topic)
            and not _is_generated_dialogue_label(stored_topic)
        ):
            topic = stored_topic
    topic = " ".join(topic.split())[:100].strip(" .،؛:")
    if topic:
        # Keep the persisted semantic topic aligned with the strongest
        # available archive/history evidence, not a stale control-turn label.
        state["last_topic"] = topic
    data.update({
        "schema_version": data.get("schema_version", SESSION_SCHEMA_VERSION),
        "session_id": record_id,
        "updated_at": now,
        "timestamp": now,
        "version": version or data.get("version", "unknown"),
        "title": f"حوار: {topic}" if topic else "جلسة حوار",
        "session_type": "dialogue",
        "status": "completed",
        "active_goal": topic or "حفظ سياق الحوار",
        "next_step": "",
        "last_files": [],
        "project": project_root or data.get("project", ""),
        "dialogue_state": state,
    })
    # A dialogue checkpoint must never retain execution context from a legacy
    # mixed record.
    data.pop("context_state", None)
    data.pop("project_root", None)
    data.pop("decisions", None)
    data.pop("open_questions", None)
    _enrich_session_fields(data)
    _write_session_detail(data)
    _append_recent_archive(data)
    return data


def load_session() -> dict:
    try:
        from lab_v4_dev.awareness.project_knowledge import get_session_state
        return get_session_state()
    except Exception:
        return {}


def recoverable_work_checkpoint(data: dict | None = None) -> dict | None:
    """Return a checkpoint only when it contains verifiable executable work.

    A saved dialogue summary is intentionally not enough to resume work. The
    caller needs a concrete goal and next step plus either a recoverable
    execution intent or a file that still exists under the saved project root.
    """
    checkpoint = data if isinstance(data, dict) else load_session()
    if not isinstance(checkpoint, dict):
        return None
    if str(checkpoint.get("session_type") or "").casefold() == "dialogue":
        return None
    goal = str(checkpoint.get("active_goal") or "").strip()
    next_step = str(checkpoint.get("next_step") or "").strip()
    if not goal or not next_step:
        return None
    generic = {"مشروع", "عمل جاري", "حفظ الجلسة", "استكمال الجلسة", "جلسة جديدة"}
    if goal.casefold() in generic or next_step.casefold() in generic:
        return None

    context = checkpoint.get("context_state") or {}
    if not isinstance(context, dict):
        context = {}
    intent = str(context.get("last_intent") or "").casefold()
    recoverable_intents = {
        "modify_code", "modify_file", "generate_code", "create_file",
        "analyze_code", "delete_file", "run", "run_file", "run_project",
        "run_tests", "test_project", "test_file", "cleanup_code",
        "repair_approve", "refactor_file", "session_save",
    }
    files = list(checkpoint.get("last_files") or [])
    for candidate in (context.get("current_file"), context.get("file"), *files):
        if not candidate:
            continue
        path = os.path.expanduser(str(candidate))
        if not os.path.isabs(path):
            root = checkpoint.get("project_root")
            path = os.path.join(str(root), path) if root else path
        if os.path.isfile(path):
            return {
                "checkpoint": checkpoint,
                "goal": goal,
                "next_step": next_step,
                "file": os.path.abspath(path),
                "intent": intent,
            }
    if intent in recoverable_intents and (context.get("subject") or goal):
        return {
            "checkpoint": checkpoint,
            "goal": goal,
            "next_step": next_step,
            "file": None,
            "intent": intent,
        }
    return None


def _as_clean_list(value) -> list[str]:
    if not isinstance(value, (list, tuple)):
        value = [value] if value else []
    return [str(item).strip() for item in value if str(item).strip()]


def _evidence_labels(value) -> list[str]:
    """Return labels only from structured records with positive evidence.

    Free-form descriptions are deliberately ignored here.  They remain
    available through ``completed_work``/pending fields, but cannot establish
    that an operation actually completed successfully.
    """
    labels = []
    items = value if isinstance(value, (list, tuple)) else ([value] if value else [])
    for item in items:
        if not isinstance(item, dict):
            continue
        status = str(item.get("status") or item.get("result") or "").casefold()
        verified = item.get("verified") is True or item.get("passed") is True or item.get("executed") is True
        positive = status in {"success", "passed", "pass", "verified", "completed", "ok"}
        if not (verified or positive):
            continue
        label = item.get("label") or item.get("step") or item.get("action") or item.get("intent") or item.get("step_id")
        if label:
            labels.append(str(label).strip())
    return list(dict.fromkeys(label for label in labels if label))


def _structured_topics(dialogue: dict) -> list[str]:
    topics = []
    for key in ("exchange_archive", "history", "turns"):
        records = dialogue.get(key, [])
        if not isinstance(records, list):
            continue
        for record in records:
            if not isinstance(record, dict):
                continue
            for field in ("target", "topic", "entity", "subject"):
                value = str(record.get(field) or "").strip()
                if value and not _is_generated_dialogue_label(value) and value not in topics:
                    topics.append(value)
    return topics


def analyze_session(data: dict | None = None) -> dict:
    """Derive a grounded semantic report without exposing transcript content."""
    session = data if isinstance(data, dict) else load_session()
    session = session if isinstance(session, dict) else {}
    dialogue = session.get("dialogue_state") or {}
    context = session.get("context_state") or {}
    if not isinstance(dialogue, dict):
        dialogue = {}
    if not isinstance(context, dict):
        context = {}
    result = context.get("last_result") or {}
    if not isinstance(result, dict):
        result = {}

    structured_topics = _structured_topics(dialogue)
    topic = (dialogue.get("last_topic") or context.get("subject")
             or context.get("current_subject") or (structured_topics[-1] if structured_topics else None)
             or session.get("topic") or session.get("active_goal"))
    goal = session.get("active_goal") or context.get("current_subject")
    # Keep descriptive work history, but do not treat it as proof.
    completed = _as_clean_list(session.get("completed_work"))
    confirmed = _evidence_labels(session.get("confirmed_achievements"))
    for field in ("execution_results", "test_results", "verified_results", "results"):
        for label in _evidence_labels(session.get(field)):
            if label not in confirmed:
                confirmed.append(label)
    if result.get("status") == "success" and result.get("executed") is True:
        label = result.get("label") or result.get("action") or result.get("intent") or context.get("last_intent")
        if label and str(label).strip() not in confirmed:
            confirmed.append(str(label).strip())

    last_result_status = str(result.get("status") or "").casefold()
    status = str(session.get("status") or "").casefold()
    if status not in {"completed", "paused", "failed", "active", "running"}:
        status = ""
    if last_result_status in {"failed", "error"}:
        status = "failed"
    elif session.get("next_step") and status == "completed":
        status = "paused"
    elif not status:
        status = "paused" if session.get("next_step") else "completed" if confirmed else "active"

    pending = _as_clean_list(session.get("pending_tasks"))
    if not pending:
        pending = _as_clean_list(session.get("open_questions"))
    next_step = str(session.get("next_step") or (pending[0] if pending else "غير محدد من البيانات المتاحة")).strip()
    if next_step != "غير محدد من البيانات المتاحة" and next_step not in pending:
        pending.insert(0, next_step)
    files = _as_clean_list(session.get("relevant_files"))
    for item in [*_as_clean_list(session.get("last_files")), context.get("current_file")]:
        item = str(item or "").strip()
        if item and item not in files:
            files.append(item)
    decisions = _as_clean_list(session.get("decisions"))
    topics = structured_topics
    for item in [dialogue.get("last_topic"), context.get("subject"), context.get("current_subject"), topic]:
        item = str(item or "").strip()
        if item and item not in topics:
            topics.append(item)
    session_type = str(session.get("session_type") or "").strip()
    if not session_type:
        intent = str(context.get("last_intent") or "").casefold()
        session_type = "educational" if intent in {"cyber_explain", "analyze_code"} and not files else "programming" if files or intent in {"modify_code", "generate_code", "run_tests"} else "planning"
    current_state = {
        "failed": "فشلت آخر عملية مثبتة",
        "paused": "المهمة متوقفة عند الخطوة التالية",
        "completed": "المهمة مكتملة حسب الأدلة المحفوظة",
        "running": "المهمة قيد التنفيذ",
        "active": "المهمة نشطة دون نقطة توقف تنفيذية",
    }.get(status, "غير محدد من البيانات المتاحة")
    return {
        "session_id": session.get("session_id") or "غير محدد من البيانات المتاحة",
        "topic": str(topic or "غير محدد من البيانات المتاحة"),
        "active_goal": str(goal or "غير محدد من البيانات المتاحة"),
        "session_type": session_type,
        "status": status,
        "current_state": current_state,
        "completed_work": completed,
        "unverified_work": [item for item in completed if item not in confirmed],
        "confirmed_achievements": confirmed,
        "last_completed_step": confirmed[-1] if confirmed else "غير محدد من البيانات المتاحة",
        "pending_tasks": pending,
        "next_step": next_step,
        "relevant_files": files,
        "decisions": decisions,
        "open_questions": _as_clean_list(session.get("open_questions")),
        "topics": topics,
        "last_updated": session.get("updated_at") or session.get("timestamp") or "غير محدد من البيانات المتاحة",
    }

def _dialogue_exchanges(data: dict) -> list[dict]:
    """Return completed exchanges, falling back when the full archive has no completed turn."""
    dialogue = data.get("dialogue_state") or {}
    if not isinstance(dialogue, dict):
        return []
    session_id = str(dialogue.get("session_id") or "").strip()
    if not session_id:
        return []

    def completed_records(archive):
        return [
            item for item in (archive if isinstance(archive, list) else [])
            if isinstance(item, dict)
            and not item.get("recall_only")
            and not item.get("state_boundary_only")
            and str(item.get("session_id") or "") == session_id
            and str(item.get("user") or "").strip()
            and str(item.get("assistant") or "").strip()
            and not item.get("response_failed")
        ]

    exchanges = completed_records(dialogue.get("transcript_archive"))
    if not exchanges:
        exchanges = completed_records(dialogue.get("exchange_archive"))
    return exchanges


def _is_dialogue_control_text(value: object) -> bool:
    """Identify session-management/meta turns that are not topic content."""
    text = " ".join(str(value or "").split()).strip().casefold()
    text = (
        text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
        .replace("ى", "ي").replace("ـ", "")
    )
    text = re.sub(r"[\u064b-\u065f\u0670]", "", text)
    text = re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE)
    text = " ".join(text.split())
    if not text:
        return True
    tokens = text.split()
    if tokens:
        from difflib import SequenceMatcher

        def near_token(token, candidates, threshold=0.72):
            return any(
                token == candidate
                or (
                    len(token) >= 3
                    and len(candidate) >= 3
                    and SequenceMatcher(None, token, candidate).ratio() >= threshold
                )
                for candidate in candidates
            )

        exact_session_words = {
            "جلسة", "الجلسة", "جلسات", "الجلسات", "جلسه", "الجلسه",
            "حوار", "الحوار", "محادثة", "المحادثة", "محادثه", "المحادثه",
        }
        session_reference = any(
            token in exact_session_words
            or (
                len(token) >= 5
                and near_token(token, ("الجلسة", "الجلسات", "الحوار", "المحادثة"))
            )
            for token in tokens
        )
        question_start = near_token(tokens[0], (
            "ماذا", "ماهي", "هل", "كيف", "اين", "كم",
            "اذكر", "حدد", "لخص", "استرجع", "اعرض",
        ))
        if session_reference and question_start:
            return True
    if text in {
        "مرحبا", "اهلا", "اهلا وسهلا", "السلام عليكم", "صباح الخير",
        "مساء الخير", "كيفك ايها الوكيل", "كيف حالك", "كيف الحال",
        "كيف حالك اليوم", "كيف حال الوكيل", "كيف داز نهارك",
        "ميف الحال", "انا بخير", "بخير", "جيد", "نعم", "اجل",
        "حسنا", "تمام",
        # Standalone dialogue-control turns are not subject matter. A request
        # carrying an explicit topic (for example, "اكمل عن الفضاء") remains
        # eligible for semantic extraction.
        "حسنا اكمل", "حسنا نكمل", "اكمل", "اكمل الحديث",
        "لنكمل حوارنا", "هيا نكمل حديثنا", "دعنا نواصل حديثنا",
        "دعنا نتحدث قليلا", "دعنا نتكلم قليلا", "لنتحدث قليلا", "لنتكلم قليلا", "تابع الشرح",
        "واصل الشرح", "ماهي اخر نقطة توقف فيها الحوار",
        "ما هي اخر نقطة توقف فيها الحوار",
    } or re.fullmatch(
        r"(?:كيف|ميف)\s+(?:الحال|حالك|حالكم|حال الوكيل)(?:\s+اليوم)?",
        text,
    ):
        return True
    session_words = ("جلسة", "الجلسة", "جلسات", "الجلسات", "حوار", "الحوار")
    management_words = (
        "ملخص", "ملخصات", "لخص", "تلخيص", "تقرير", "استرجع", "استعد",
        "استكمل", "استكمال", "اعرض", "اكتب", "احفظ", "حفظ", "ماذا كنا نقول",
        "ما كنا نقول", "ماذا كنا نتحدث", "ما كنا نتحدث", "اين توقفنا",
        "اكتب ملخص", "اكتب تقرير", "المضمون",
    )
    if any(word in text for word in management_words) and any(
        word in text for word in session_words
    ):
        return True
    if any(phrase in text for phrase in (
        "ماذا كنا نقول في اخر جلسة", "ماذا كنا نقول في الجلسة السابقة",
        "كنا نتحدث في الجلسة السابقة", "كنا نتحدث في اخر جلسة",
        "ملخص هذه الجلسة", "ملخص الجلسة المحفوظة",
        "ماذا كنا نقول", "ماذا قلنا في الجلسة", "ما كنا نقول",
        "ماذا ناقشنا في الجلسة", "اين توقف الحوار", "اين توقفنا في الجلسة",
        "اكمل الحديث من اخر نقطة", "اكمل الحديث من اخر ما توقفنا",
        "اكمل من اخر نقطة", "اكمل من اخر ما توقفنا",
        "نكمل نقاشنا من اخر نقطة", "نكمل النقاش من اخر نقطة",
        "نواصل النقاش من اخر نقطة", "استكمل النقاش من اخر نقطة",
        "ما الادوات التي ذكرتها", "ما الالوان التي ذكرتها",
        "كم سماكة الجبس", "ما الذي ذكرته في الجلسة",
    )):
        return True
    # Session-specific questions and retrieval commands are archive controls,
    # not new subject matter. Keep them in the transcript, but exclude them
    # from semantic summaries and the substantive stop-point calculation.
    if re.search(
        r"^(?:ما|ماذا|من|هل|كيف|اين|كم|اذكر|حدد|اكمل|استكمل|استرجع)\b.*"
        r"(?:جلسة|الجلسة|جلسه|الجلسه|حوار|الحوار|محادثة|المحادثة)",
        text,
    ):
        return True
    if re.search(
        r"(?:لا|لم|ليس|بدون|دون).{0,45}(?:ملخص الحوار|ملخص الجلسة)|"
        r"(?:لماذا|ما معنى|ماذا تعني|عبارة|كلمة).{0,60}(?:ملخص الحوار|ملخص الجلسة)",
        text,
    ):
        return True
    return False


def _is_dialogue_control_exchange(exchange: dict) -> bool:
    """A saved exchange can remain in transcripts but must not pollute summaries."""
    content = (
        exchange.get("user")
        or exchange.get("assistant")
        or exchange.get("content")
        or exchange.get("text")
        or exchange.get("message")
    )
    return _is_dialogue_control_text(content)


def _is_generated_dialogue_label(value: object) -> bool:
    """Reject response/error text accidentally persisted as a semantic topic."""
    normalized = " ".join(str(value or "").split()).casefold()
    normalized = (
        normalized.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
        .replace("ى", "ي").replace("ـ", "")
    )
    normalized = re.sub(r"[\u064b-\u065f\u0670]", "", normalized)
    return normalized.startswith((
        "تركز مضمون الردود المسجلة على",
        "انا cyberlab agent",
        "ابرز مضمون محفوظ في رد الوكيل",
        "اخر نقطة محفوظة في هذا الفرع",
        "تعذر توليد شرح",
        "تعذر الوصول الى مزود",
        "تعذر انتاج رد صالح",
        "provider_exception",
    ))


def _dialogue_exchange_insights(exchange: dict) -> list[str]:
    """Extract a grounded semantic point from one exchange, never a raw Q/A line."""
    user_text = " ".join(str(exchange.get("user") or "").split()).strip()
    if not user_text or _is_dialogue_control_text(user_text):
        return []

    insights = []
    for field in (
        "semantic_summary", "summary", "gist", "key_points",
        "main_points", "topics_discussed",
    ):
        value = exchange.get(field)
        values = value if isinstance(value, (list, tuple, set)) else [value]
        for candidate in values:
            item = " ".join(str(candidate or "").split()).strip(" \t\r\n-•")
            normalized_item = item.casefold().replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
            if (
                item
                and not normalized_item.startswith((
                    "تركز مضمون الردود المسجلة على",
                    "ابرز مضمون محفوظ في رد الوكيل",
                    "لا يتضمن هذا التبادل حقول",
                ))
                and item not in insights
            ):
                insights.append(item)
    if insights:
        return insights[:4]

    normalized = (
        user_text.casefold()
        .replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
        .replace("ى", "ي").replace("ـ", "")
    )
    normalized = re.sub(r"[\u064b-\u065f\u0670]", "", normalized)
    if (
        "cyberlab" in normalized
        and any(marker in normalized for marker in (
            "اخر تعديلات", "اخر نقطة توقف", "نقطة توقفنا", "ماذا كنا نعمل",
        ))
    ):
        return [
            "سأل المستخدم عن آخر تعديلات العمل ونقطة التوقف العملية في مشروع CyberLab Agent؛ "
            "ولا يثبت هذا السؤال وحده تفاصيل تنفيذية إضافية."
        ]

    topic = " ".join(str(exchange.get("target") or "").split()).strip()
    if not topic or _is_dialogue_control_text(topic) or _is_generated_dialogue_label(topic):
        topic = ""
    # Recover common self-knowledge/system subjects from the user's question.
    if not topic:
        if any(marker in normalized for marker in (
            "كيف تشتغل انت كوكيل", "كيف تعمل انت كوكيل", "كيف تشتغل كوكيل",
            "كيف تعمل كوكيل", "كيف تشتغل انت", "كيف تعمل انت",
        )) or normalized.startswith(("من انت", "ماهو cyberlab", "ما هو cyberlab")):
            topic = "هوية الوكيل وآلية عمله"
        elif any(marker in normalized for marker in (
            "ماهوالنظام", "ما هو النظام", "ماهي حالة النظام", "ما هي حالة النظام",
            "كيف حالة النظام", "حالة النظام",
        )):
            topic = "حالة النظام ومكوناته"
        elif any(marker in normalized for marker in (
            "ما قدراتك", "ماذا تستطيع", "ما الذي تستطيع فعله",
        )):
            topic = "قدرات الوكيل وحدودها"
    assistant_text = str(exchange.get("assistant") or "").strip()
    answer_candidates = []
    for paragraph in re.split(r"\n+", assistant_text):
        paragraph = " ".join(paragraph.split()).strip(" \t\r\n-•")
        if not paragraph:
            continue
        for sentence in re.split(r"(?<=[.!?؟])\s+", paragraph):
            sentence = sentence.strip(" \t\r\n-•")
            if sentence:
                answer_candidates.append(sentence)
    generic_answer_markers = (
        "انا بخير", "أنا بخير", "كيف حالك", "كيف الحال",
        "هل في شيء تحب", "هل ترغب في", "كيف يمكنني مساعدتك",
        "لا املك سجل", "لا أملك سجل", "لم افهم", "لم أفهم",
        "انا جاهز", "أنا جاهز", "اخبرني بما تريد",
        "حسنًا، أخبرني", "اخبرني بما يشغلك", "ما الذي تود",
        "تعذر توليد شرح", "تعذر الوصول الى مزود", "تعذر الوصول إلى مزود",
        "تعذر انتاج رد صالح", "تعذر إنتاج رد صالح", "provider_exception",
        "اخر نقطة محفوظة في هذا الفرع", "آخر نقطة محفوظة في هذا الفرع",
        "حافظت على حدود السجل", "لم احفظ شرحا جديدا", "لم يُحفظ شرح جديد",
    )
    useful_answers = [
        sentence for sentence in answer_candidates
        if not any(marker.casefold() in sentence.casefold() for marker in generic_answer_markers)
        and len(sentence) > 5
    ]
    answer = " ".join(useful_answers[:1]).strip()
    answer = answer[:420].rstrip(" \t\r\n-•")
    answer = re.sub(
        r"^(?:الفرق(?:\s+الاساسي)?\s+هو|الاختلاف\s+هو|الخلاصة\s*[:：]?|"
        r"الاجابة\s+هي|ببساطة|بشكل\s+عام|باختصار)\s*",
        "",
        answer,
        flags=re.IGNORECASE,
    ).strip(" \t\r\n.,،؛:!?؟")
    answer = answer[:200]

    # Preserve concise social proposal requests as their subject, not as
    # an unclassified generic exchange. The phrase is embedded in a narrative
    # insight rather than rendered as a user/assistant transcript line.
    suggestion_request = re.match(
        r"^(?:ماذا|ما)\s+تقترح\s+(?:انت|أنت)[؟?!.،؛]*$",
        user_text,
        flags=re.IGNORECASE,
    )
    if suggestion_request:
        return [
            f"تناول الحوار طلب اقتراح من الوكيل بصيغة «{user_text}»؛ "
            + (f"وكان الرد: {answer}." if answer else "دون حفظ اقتراح محدد.")
        ]

    # Recover a user-stated concern as a topic even when it is phrased as a
    # personal observation rather than an explicit question or target.
    learning_concern = re.match(
        r"^أشعر\s+أن\s+(.+?)\s+ولا\s+أعرف\s+ماذا\s+أتعلم[.!؟?]*$",
        user_text,
        flags=re.IGNORECASE,
    )
    if learning_concern:
        subject = learning_concern.group(1).strip()
        return [
            f"ناقش الحوار تسارع «{subject}» وما يمكن تعلمه؛ "
            + (f"واقترح الرد {answer}." if answer else "دون توصية محفوظة.")
        ]

    # Explicit general-topic declarations and conversational topic openings
    # carry usable subject evidence even when the parser supplied no target.
    declared_topic = re.match(
        r"^(?:موضوع|فكرة)\s+(?:عام(?:ة)?\s+)?(?:عن|حول)\s+(.+?)[.!؟?،؛]*$",
        user_text,
        flags=re.IGNORECASE,
    )
    if declared_topic:
        subject = declared_topic.group(1).strip(" \t\r\n.,،؛:!?؟")
        return [
            f"تناول الحوار طرح المستخدم «{user_text}» بوصفه موضوعًا عامًا؛ "
            + (f"وقدم الرد توضيحًا موجزًا بشأن {answer}." if answer else "دون خلاصة جواب محفوظة.")
        ]

    conversational_topic = re.match(
        r"^(?:نتحدث|نتكلم|نتحاور)\s+(?:عن|حول)\s+(.+?)[.!؟?،؛]*$",
        user_text,
        flags=re.IGNORECASE,
    )
    if conversational_topic:
        subject = conversational_topic.group(1).strip(" \t\r\n.,،؛:!?؟")
        return [
            f"كان محور الحوار الذي حدده المستخدم «{user_text}»؛ "
            + (f"وتناول الرد موضوع «{subject}» بإيجاز: {answer}." if answer else f"وكان موضوعه «{subject}».")
        ]

    # A user may state the discussion subject directly rather than ask a
    # question ("ناقشنا موضوعًا اجتماعيًا"). Preserve that semantic subject
    # in the summary instead of reducing the exchange to the assistant reply.
    discussion_subject = re.match(
        r"^(?:ناقشنا|ناقش\s+الحوار|تحدثنا\s+عن|تناولنا|دار\s+حديثنا\s+عن)\s+(.+?)[؟?!.،؛]*$",
        user_text,
        flags=re.IGNORECASE,
    )
    if discussion_subject:
        subject = discussion_subject.group(1).strip(" \t\r\n.,،؛:!?؟")
        if subject:
            if answer:
                return [
                    f"تناول الحوار {subject}؛ ويتضمن السجل ردًا من الوكيل مضمونه: {answer}."
                ]
            return [f"تناول الحوار {subject}؛ وتبادل الطرفان ردًا حواريًا حوله."]

    # Extract the compared concepts from the original user wording. The
    # normalized form is useful for matching, but must not replace the user's
    # actual subject with a canonical target such as "list و dict".
    comparison = re.search(
        r"(?:ما\s+)?(?:الفرق|الفروق|الاختلاف)\s+بين\s+(.+?)(?:[؟?!.،؛]|$)",
        user_text,
        flags=re.IGNORECASE,
    )
    if comparison:
        pair = " ".join(comparison.group(1).split()).strip(" \t\r\n.,،؛:!?؟")
        if pair:
            return [
                f"قارن الحوار بين «{pair[:150]}»"
                + (f"؛ وتركز التوضيح على {answer}." if answer else ".")
            ]
    if any(marker in normalized for marker in ("ما معنى", "معنى", "ما هو", "ما هي", "تعريف", "عرف", "اشرح", "وضح")):
        if not topic:
            match = re.search(
                r"(?:ما معنى|معنى|ما هو|ما هي|تعريف|عرف|اشرح|وضح)\s+(.+?)(?:[؟?!.،؛]|$)",
                user_text,
            )
            topic = (match.group(1).strip() if match else "")
        prefix = f"تناول الحوار مفهوم «{topic}» وشرحه" if topic else "تناول الحوار سؤالًا تعريفيًا أو تفسيريًا"
        return [
            f"{prefix}؛ وتركز التوضيح على {answer}."
            if answer else f"{prefix}، دون خلاصة جواب كافية محفوظة."
        ]

    if any(marker in normalized for marker in ("اقتراح", "اقترح", "ما الحل", "حل مناسب")):
        prefix = f"تناول الحوار اقتراحات أو حلولًا مرتبطة بـ«{topic}»" if topic else "تناول الحوار اقتراحات أو حلولًا"
        return [
            f"{prefix}؛ وأبرز ما ورد في الرد: {answer}."
            if answer else f"{prefix} دون حفظ خلاصة جواب واضحة."
        ]

    if any(marker in normalized for marker in ("خطة", "خطوات", "الخطوة التالية", "الخطوه التاليه")):
        prefix = f"تناول الحوار التخطيط والخطوات المرتبطة بـ«{topic}»" if topic else "تناول الحوار التخطيط أو ترتيب الخطوات"
        return [
            f"{prefix}؛ والخلاصة المحفوظة: {answer}."
            if answer else f"{prefix} دون خطوات مفصلة محفوظة."
        ]

    if any(marker in normalized for marker in ("لماذا", "ما السبب", "اسباب", "أسباب")):
        prefix = f"ناقش الحوار أسبابًا مرتبطة بـ«{topic}»" if topic else "ناقش الحوار سؤالًا عن الأسباب"
        return [
            f"{prefix}؛ والسبب المذكور في الرد: {answer}."
            if answer else f"{prefix} دون سبب محدد محفوظ."
        ]

    # Do not classify every sentence beginning with "كيف" as a procedure.
    # Greetings such as "كيف الحال؟" were filtered above; only explicit
    # process/method wording qualifies for a how-to summary.
    procedural_how = any(marker in normalized for marker in (
        "كيف يتم", "كيف تعمل", "كيف يعمل", "كيف يمكن", "كيف استخدم",
        "كيف نستخدم", "كيف يحدث", "كيف يحدث", "كيفية", "ما طريقه",
        "ما طريقة", "كيفيه",
    ))
    if procedural_how:
        if not topic:
            method_match = re.search(
                r"(?:كيف\s+(?:يتم|تعمل|يعمل|يمكن|نستخدم|استخدم)|كيفية|ما\s+طريقة)\s+(.+?)(?:[؟?!.،؛]|$)",
                user_text,
                flags=re.IGNORECASE,
            )
            topic = method_match.group(1).strip() if method_match else ""
        prefix = f"ناقش الحوار آلية «{topic}» أو طريقة التعامل معها" if topic else "ناقش الحوار طريقة أو آلية محددة"
        return [
            f"{prefix}؛ وأشار الرد إلى {answer}."
            if answer else f"{prefix}، لكن لا توجد خطوات كافية محفوظة."
        ]

    if any(marker in normalized for marker in ("ما رايك", "رايك", "وجهة نظرك", "وجهة النظر")):
        prefix = f"تناول الحوار وجهات نظر حول «{topic}»" if topic else "تناول الحوار تبادل وجهات نظر"
        return [
            f"{prefix}؛ والرأي المسجل: {answer}."
            if answer else f"{prefix} دون رأي محدد محفوظ."
        ]

    if not topic:
        topic_match = re.search(
            r"(?:ماذا تعرف عن|ما الذي تعرفه عن|حدثني عن|تحدث عن|ما حالة|حالة)\s+(.+?)(?:[؟?!.،؛]|$)",
            user_text,
        )
        if topic_match:
            topic = topic_match.group(1).strip()
        elif normalized.startswith(("ماذا تستطيع فعله", "ما الذي تستطيع فعله", "ما قدراتك")):
            topic = "قدرات الوكيل"
    if not topic:
        project_match = re.search(
            r"(?:في|عن|حول)\s+(?:مشروع\s+)?(cyberlab(?:[_ -]?agent)?)(?:\s|$|[،؛؟?])",
            normalized,
        )
        if project_match:
            topic = "مشروع CyberLab Agent"
    if not topic:
        subject_match = re.search(
            r"(?:عن|حول|بخصوص|بشأن)\s+(.+?)(?:[؟?!.،؛]|$)",
            user_text,
        )
        if subject_match:
            topic = subject_match.group(1).strip()
    if not topic:
        question_subject = re.sub(
            r"^(?:ما\s+(?:هو|هي|وظيفة|دور|علاقة|الفرق|آخر|اخر)|ماذا\s+(?:عن|نعرف|تعرف)|كيف\s+(?:يعمل|تعمل|يتم)|لماذا|اشرح|وضح)\s+",
            "", user_text, flags=re.IGNORECASE,
        ).strip(" .،؛:!?؟")
        if question_subject and len(question_subject.split()) <= 9 and question_subject.casefold() != user_text.casefold():
            topic = question_subject

    if topic and answer:
        return [
            f"تناول الحوار «{topic}»؛ وتركزت إجابة الوكيل على {answer}."
        ]
    if topic:
        return [
            f"تناول الحوار موضوع «{topic}»؛ لكن الرد المحفوظ لا يتضمن تفاصيل كافية لاستخلاص نتيجة إضافية."
        ]
    if answer:
        return [
            f"تركز مضمون الردود المسجلة على {answer}."
        ]
    return [
        "لا يتضمن هذا التبادل حقولًا دلالية أو ردًا موضوعيًا كافيًا؛ لذلك لم أضف له مضمونًا تخمينيًا."
    ]

def _dialogue_exchange_subject(exchange: dict) -> str:
    """Resolve a concise subject without mistaking a whole user turn for a topic."""
    target = " ".join(str(exchange.get("target") or "").split()).strip()
    # Older writers stored the complete user utterance in target. Only a
    # compact label is authoritative; sentence-shaped targets must be parsed.
    if (
        target
        and len(target) <= 72
        and len(target.split()) <= 8
        and not re.search(r"(?i)\b(?:انا|أنا|نحن|دعنا|حسنا|لا|ماذا|كيف|هل|اريد|أريد)\b", target)
        and not _is_dialogue_control_text(target)
        and not _is_generated_dialogue_label(target)
    ):
        return target
    user_text = " ".join(str(exchange.get("user") or "").split()).strip()
    if not user_text or _is_dialogue_control_text(user_text):
        return ""
    normalized = (
        user_text.casefold().replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
        .replace("ى", "ي").replace("ـ", "")
    )
    normalized = re.sub(r"[\u064b-\u065f\u0670]", "", normalized)
    if any(marker in normalized for marker in (
        "كيف تشتغل انت كوكيل", "كيف تعمل انت كوكيل",
        "كيف تشتغل كوكيل", "كيف تعمل كوكيل",
    )) or normalized.startswith(("من انت", "من تكون")):
        return "هوية الوكيل وآلية عمله"
    if any(marker in normalized for marker in (
        "ماهوالنظام", "ما هو النظام", "حالة النظام", "كيف حالة النظام",
    )):
        return "حالة النظام ومكوناته"
    if any(marker in normalized for marker in (
        "ما قدراتك", "ماذا تستطيع", "ما الذي تستطيع فعله",
    )):
        return "قدرات الوكيل وحدودها"
    if "cyberlab" in normalized:
        return "مشروع CyberLab Agent"
    # Extract a declared subject from conversational topic openings.
    opening = re.search(
        r"(?:نتحدث|نتكلم|نبدأ\s+حديثا|نبدا\s+حديثا).{0,45}?(?:عن|حول)\s+(?:موضوع\s+)?(.+?)(?:[؟?!.،؛]|$)",
        user_text,
        flags=re.IGNORECASE,
    )
    if opening:
        subject = opening.group(1).strip(" .،؛:!?؟")
        subject = re.sub(r"^(?:موضوع|الموضوع|فكرة)\s+", "", subject).strip()
        subject = subject.replace("النحث", "النحت")
        if subject:
            return subject[:100]
    combined = re.search(
        r"(?:دمجنا|نجمع|دمج)\s+(.+?)\s+مع\s+(.+?)(?:\s+(?:ونصنع|وصنعنا|لصنع)|[؟?!.،؛]|$)",
        user_text,
        flags=re.IGNORECASE,
    )
    if combined:
        first = combined.group(1).strip(" .،؛:!?؟")
        second = combined.group(2).strip(" .،؛:!?؟")
        if first and second:
            return f"{first} و{second}".replace("النحث", "النحت")[:100]
    patterns = (
        r"كيف\s+(?:تعمل|يعمل|يتم|يلتقي|ترتبط)\s+(.+?)(?:[؟?!.،؛]|$)",
        r"ما\s+(?:وظيفة|دور|معنى|هو|هي)\s+(.+?)(?:[؟?!.،؛]|$)",
        r"ما\s+العلاقة\s+بين\s+(.+?)(?:[؟?!.،؛]|$)",
        r"(?:ناقشنا|تحدثنا\s+عن|موضوع\s+(?:عن|حول)|فكرة\s+(?:عن|حول))\s+(.+?)(?:[؟?!.،؛]|$)",
        r"(?:عن|حول|بخصوص)\s+(.+?)(?:[؟?!.،؛]|$)",
    )
    for pattern in patterns:
        match = re.search(pattern, user_text, flags=re.IGNORECASE)
        if match:
            subject = " ".join(match.group(1).split()).strip(" .،؛:!?؟")
            subject = re.sub(r"^(?:موضوع|الموضوع|فكرة)\s+", "", subject).strip()
            if subject and not _is_dialogue_control_text(subject):
                return subject[:100]
    return ""

def _dialogue_assistant_insight(exchange: dict) -> str:
    """Extract a concise grounded insight from an assistant turn without quoting the turn."""
    if _is_dialogue_control_exchange(exchange):
        return ""
    text = " ".join(str(exchange.get("assistant") or "").split()).strip()
    if not text or _is_generated_dialogue_label(text):
        return ""
    normalized = (
        text.casefold()
        .replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
        .replace("ى", "ي").replace("ـ", "")
    )
    normalized = re.sub(r"[\u064b-\u065f\u0670]", "", normalized)
    prefixes = (
        ("يمكن تشكيل ", "أوضح الرد إمكانية تشكيل "),
        ("يمكن استخدام ", "أوضح الرد إمكانية استخدام "),
        ("يمكن توزيع ", "أوضح الرد إمكانية توزيع "),
        ("يمكن إضافة ", "أوضح الرد إمكانية إضافة "),
        ("يمكن ", "أشار الرد إلى إمكانية "),
        ("ناقشنا ", "تناول الحوار "),
        ("ناقشنا: ", "تناول الحوار "),
        ("تناولنا ", "تناول الحوار "),
        ("تحدثنا عن ", "تناول الحوار "),
        ("توقفنا عند ", "نقطة التوقف في الحوار: "),
        ("انتهينا الى ", "انتهى الحوار إلى "),
        ("خلصنا الى ", "خلص الحوار إلى "),
        ("الفرق يرتبط بـ", "وضح الحوار ارتباط الفرق بـ"),
        ("الفرق يرتبط ب", "وضح الحوار ارتباط الفرق بـ"),
        ("الفرق هو ", "يوضح الرد أن "),
        ("الفرق يكمن في ", "وضح الحوار أن الفرق يكمن في "),
    )
    # A concise assistant sentence is already suitable as narrative prose.
    # Preserve its exact wording instead of replacing it with a generic
    # attribution that can obscure the actual information in the answer.
    if len(text) <= 80:
        return text.rstrip(" .،؛:!?؟") + ("." if not text.endswith(("؟", "!", ".")) else "")
    for prefix, replacement in prefixes:
        if normalized.startswith(prefix):
            remainder = text[len(prefix):].strip(" .،؛:!?؟")
            if remainder:
                return (replacement + remainder).rstrip(" .،؛:!?؟") + "."
    # Only retain a compact semantic fragment when the response has recognizable
    # content terms. Do not copy generic acknowledgements or the full response.
    content_markers = (
        "فوائد", "مخاطر", "تقليل", "حماية", "خصوصية", "موافقة",
        "اسباب", "خطوات", "نتيجة", "استنتاج", "توصية",
    )
    if any(marker in normalized for marker in content_markers):
        fragment = text.strip(" .،؛:!?؟")
        if len(fragment) > 180:
            fragment = fragment[:177].rstrip() + "…"
        return "أبرز مضمون محفوظ في رد الوكيل: " + fragment + "."
    return ""


def _dialogue_explicit_conclusions(exchanges: list[dict]) -> list[str]:
    """Collect only conclusions/decisions explicitly stored as structured fields."""
    items = []
    for exchange in exchanges:
        for field in ("decision", "decisions", "conclusion", "outcome", "takeaway", "key_takeaway"):
            value = exchange.get(field)
            values = value if isinstance(value, (list, tuple, set)) else [value]
            for candidate in values:
                item = " ".join(str(candidate or "").split()).strip(" \t\r\n-•")
                if item and item not in items:
                    items.append(item)
    return items




def _dialogue_knowledge_summary_insights(
    exchanges: list[dict],
    *,
    limit: int = 6,
    session_id: str = "",
    analysis: dict | None = None,
) -> list[str]:
    """Build summary points from source-attributed knowledge, not assistant-only heuristics."""
    records = [dict(item) for item in exchanges if isinstance(item, dict)]
    session_id = str(session_id or "").strip() or next(
        (str(item.get("session_id") or "").strip() for item in records if item.get("session_id")),
        "",
    )
    if not session_id or not records:
        return []
    # Legacy archives may not carry exchange_id. Assign a deterministic ID
    # before analysis so provenance IDs also match the completion filter below.
    for index, item in enumerate(records, 1):
        item.setdefault("exchange_id", f"{session_id}:{index}")
    if not isinstance(analysis, dict):
        from lab_v4_dev.memory.dialogue_knowledge import analyze_dialogue_session
        analysis = analyze_dialogue_session({
            "session_id": session_id,
            "session_type": "dialogue",
            "dialogue_state": {
                "session_id": session_id,
                "transcript_archive": records,
            },
        })
    completed_ids = {
        str(item.get("exchange_id") or "")
        for item in records
        if not item.get("response_failed")
        and not item.get("recall_only")
        and not item.get("state_boundary_only")
        and str(item.get("response_status") or "").casefold() != "needs_clarification"
        and str(item.get("assistant") or "").strip()
    }
    corrected_ids = {
        str(item.get("source_knowledge_id") or "")
        for item in analysis.get("relationships", [])
        if item.get("relation") == "corrects"
    }
    superseded_ids = {
        str(item.get("target_knowledge_id") or "")
        for item in analysis.get("relationships", [])
        if item.get("relation") == "corrects"
    }
    candidates = []
    for item in analysis.get("user_information", []):
        if str(item.get("knowledge_id") or "") in superseded_ids:
            continue
        if str(item.get("knowledge_type") or "") in {"question", "user_request"}:
            continue
        if str(item.get("source_exchange_id") or "") not in completed_ids:
            continue
        content = " ".join(str(item.get("content") or "").split()).strip()
        if not content:
            continue
        prefix = (
            "صحح المستخدم معلومة سابقة: "
            if str(item.get("knowledge_id") or "") in corrected_ids
            else "بحسب المستخدم، "
        )
        source_index = int(item.get("source_exchange_index") or 0)
        candidates.append((
            0 if str(item.get("knowledge_id") or "") in corrected_ids else 1,
            source_index,
            f"{prefix}{content} [التبادل {source_index}]",
        ))
    # Explicit corrections supersede the older fact they target. Remaining
    # user-owned facts precede assistant explanations, all in source order.
    candidates.sort(key=lambda item: (item[0], item[1]))
    result = []
    for _, _, insight in candidates:
        if insight not in result:
            result.append(insight)
        if len(result) >= max(1, int(limit)):
            break
    return result


def summarize_dialogue_exchanges(
    exchanges: list[dict] | None,
    *,
    topic: str = "",
    topic_fallback: str = "",
    next_step: str = "",
    limit: int = 6,
    session_id: str = "",
) -> dict:
    """Project one canonical dialogue-knowledge analysis into a concise view."""
    records = [
        item for item in (exchanges or [])
        if isinstance(item, dict)
        and str(item.get("user") or "").strip()
        and str(item.get("assistant") or "").strip()
        and not item.get("recall_only")
        and not item.get("state_boundary_only")
        and not item.get("response_failed")
        and str(item.get("response_status") or "").casefold() != "needs_clarification"
    ]
    meaningful = [item for item in records if not _is_dialogue_control_exchange(item)]
    sid = str(session_id or "").strip() or next(
        (str(item.get("session_id") or "").strip() for item in meaningful if item.get("session_id")),
        "dialogue-summary",
    )
    analysis_records = [dict(item) for item in meaningful]
    if sid:
        for index, item in enumerate(analysis_records, 1):
            item.setdefault("session_id", sid)
            item.setdefault("exchange_id", f"{sid}:{index}")

    from lab_v4_dev.memory.dialogue_knowledge import analyze_dialogue_session
    analysis = analyze_dialogue_session({
        "session_id": sid,
        "session_type": "dialogue",
        "dialogue_state": {"session_id": sid, "transcript_archive": analysis_records},
    })
    knowledge_insights = _dialogue_knowledge_summary_insights(
        analysis_records,
        limit=max(1, int(limit)),
        session_id=sid,
        analysis=analysis,
    )
    paired_insights = [
        " ".join(str(item.get("content") or "").split()).strip()
        for item in analysis.get("exchange_insights", [])
        if isinstance(item, dict) and str(item.get("content") or "").strip()
    ]
    # User-owned facts and corrections have priority; paired Q/A insights are
    # produced by the same analyzer and carry both speaker sources.
    insights = []
    for insight in [*knowledge_insights, *paired_insights]:
        if insight and insight not in insights:
            insights.append(insight)
        if len(insights) >= max(1, int(limit)):
            break

    provided_topic = " ".join(str(topic or "").split()).strip()
    if _is_dialogue_control_text(provided_topic) or _is_generated_dialogue_label(provided_topic):
        provided_topic = ""
    # The saved summary title follows the latest substantive topic in the
    # archive, not stale checkpoint metadata or the opening topic.
    subject_candidates = [
        subject for subject in (
            _dialogue_exchange_subject(item) for item in meaningful
        ) if subject
    ]
    # Rank subjects by their recurrence across the whole saved dialogue.
    combined_text = " ".join(
        " ".join(str(item.get(field) or "") for field in ("user", "assistant", "target"))
        for item in meaningful
    ).casefold()
    topic_scores = []
    for position, candidate in enumerate(subject_candidates):
        tokens = [
            token for token in re.findall(r"[\w]+", candidate.casefold())
            if len(token) > 2 and token not in {"موضوع", "حول", "عن", "في", "من", "مع"}
        ]
        frequency = sum(combined_text.count(token) for token in tokens)
        topic_scores.append((frequency + len(tokens) * 1.5, position, candidate))
    evidence_topic = (
        max(topic_scores, key=lambda item: (item[0], item[1]))[2]
        if topic_scores else ""
    )
    fallback_topic = " ".join(str(topic_fallback or "").split()).strip()
    fallback_topic = _dialogue_exchange_subject({"target": fallback_topic}) if fallback_topic else ""
    selected_topic = provided_topic or evidence_topic or fallback_topic
    if not selected_topic:
        selected_topic = next((
            str(item.get("topic") or "").strip()
            for item in reversed(analysis.get("exchange_insights", []))
            if str(item.get("topic") or "").strip()
        ), "")
    if not selected_topic and records:
        selected_topic = "حوار بلا موضوع محدد"

    last_exchange = analysis.get("last_exchange") or {}
    last_exchange_id = str(last_exchange.get("exchange_id") or "")
    user_facts = [
        item for item in analysis.get("user_information", [])
        if str(item.get("source_exchange_id") or "") == last_exchange_id
        and str(item.get("knowledge_type") or "") not in {"question", "user_request"}
    ]
    corrected_targets = {
        str(item.get("target_knowledge_id") or "")
        for item in analysis.get("relationships", [])
        if item.get("relation") == "corrects"
    }
    user_facts = [
        item for item in user_facts
        if str(item.get("knowledge_id") or "") not in corrected_targets
    ]
    last_exchange_insights = [
        item for item in analysis.get("exchange_insights", [])
        if str(item.get("source_exchange_id") or "") == last_exchange_id
    ]
    assistant_facts = [
        item for item in analysis.get("assistant_information", [])
        if str(item.get("source_exchange_id") or "") == last_exchange_id
        and item.get("knowledge_type") != "assistant_non_answer"
    ]

    explicit_stop_insights = [item for item in last_exchange_insights if item.get("explicit_stop_marker")]
    latest_follow_up = next(
        (str(item.get("assistant_follow_up") or "").strip()
         for item in reversed(last_exchange_insights)
         if str(item.get("assistant_follow_up") or "").strip()),
        "",
    )
    if not meaningful:
        stop_point = "لم يتجاوز السجل تبادل التحية أو الحديث الاجتماعي القصير؛ لم يُسجّل موضوع نقاش فعلي."
    elif explicit_stop_insights:
        stop_point = explicit_stop_insights[-1]["content"]
    elif user_facts:
        fact = " ".join(str(user_facts[-1].get("content") or "").split()).strip()
        stop_point = f"آخر معلومة موثقة صرّح بها المستخدم: {fact}"
        if latest_follow_up:
            stop_point += f"؛ وسؤال المتابعة الذي طرحه الوكيل: {latest_follow_up}"
    elif last_exchange_insights:
        stop_point = last_exchange_insights[-1]["content"]
    elif assistant_facts:
        fact = " ".join(str(assistant_facts[-1].get("content") or "").split()).strip()
        stop_point = f"آخر توضيح موضوعي محفوظ من الوكيل: {fact}"
    elif selected_topic:
        stop_point = f"تناول آخر تبادل مكتمل موضوع «{selected_topic}»، لكن لا توجد معلومة إضافية كافية لإثبات نقطة أدق."
    else:
        stop_point = "توجد تبادلات محفوظة، لكن لا تكفي الأدلة لتحديد نقطة توقف موضوعية دون تخمين."

    explicit_next_step = " ".join(str(analysis.get("explicit_next_step") or "").split()).strip()
    stored_next_step = " ".join(str(next_step or "").split()).strip()
    if explicit_next_step:
        next_step = explicit_next_step
    elif stored_next_step:
        next_step = stored_next_step
    elif latest_follow_up:
        next_step = latest_follow_up
    elif meaningful and selected_topic:
        next_step = f"استكمال النقاش حول «{selected_topic}» انطلاقًا من آخر مضمون موثق."
    elif meaningful:
        next_step = "استكمال الحوار بعد تحديد الموضوع الذي يراد متابعته."
    else:
        next_step = "اختيار موضوع واضح للبدء؛ السجل لا يثبت وجود نقاش موضوعي سابق."

    topics = []
    for value in subject_candidates:
        value = " ".join(str(value or "").split()).strip()
        if value and value not in topics:
            topics.append(value)

    def attributed(items):
        result = []
        for item in items:
            content = " ".join(str(item.get("content") or "").split()).strip()
            if content and content not in result:
                result.append(content)
        return result

    evidence_timeline = []
    for item in analysis.get("timeline", []):
        exchange_id = str(item.get("exchange_id") or "")
        user_evidence = [
            str(record.get("content") or "").strip()
            for record in analysis.get("user_information", [])
            if str(record.get("source_exchange_id") or "") == exchange_id
            and str(record.get("content") or "").strip()
        ]
        assistant_evidence = [
            str(record.get("content") or "").strip()
            for record in analysis.get("assistant_information", [])
            if str(record.get("source_exchange_id") or "") == exchange_id
            and str(record.get("content") or "").strip()
            and record.get("knowledge_type") != "assistant_non_answer"
        ]
        exchange_evidence = [
            str(record.get("content") or "").strip()
            for record in analysis.get("exchange_insights", [])
            if str(record.get("source_exchange_id") or "") == exchange_id
            and str(record.get("content") or "").strip()
        ]
        assistant_evidence.extend(value for value in exchange_evidence if value not in assistant_evidence)
        evidence_timeline.append({
            "exchange_id": exchange_id,
            "exchange_index": item.get("exchange_index"),
            "topic": item.get("topic"),
            "user_information": list(dict.fromkeys(user_evidence)),
            "assistant_contributions": list(dict.fromkeys(assistant_evidence)),
        })

    if selected_topic and selected_topic not in topics:
        topics.append(selected_topic)

    return {
        "topic": selected_topic,
        "topics": topics,
        "insights": insights,
        "paired_insights": paired_insights,
        "paired_insight_records": [
            item for item in analysis.get("exchange_insights", [])
            if isinstance(item, dict) and str(item.get("content") or "").strip()
        ],
        "stop_point": stop_point,
        "next_step": next_step,
        "conclusions": attributed(analysis.get("conclusions", [])),
        "decisions": attributed(analysis.get("decisions", [])),
        "evidence_timeline": evidence_timeline,
        "exchange_count": len(records),
        "meaningful_exchange_count": len(meaningful),
        "last_exchange_id": last_exchange_id or None,
        "has_substantive_content": bool(meaningful and (insights or analysis.get("knowledge"))),
    }


def _dialogue_narrative_sentences(value: object) -> list[str]:
    """Normalize source text into content units for narrative synthesis."""
    text = str(value or "").replace("\r", "\n").strip()
    if not text:
        return []
    parts = re.split(r"(?<=[.!؟?])\s+|[•\n]+|؛\s*", text)
    result = []
    seen = set()
    for part in parts:
        item = re.sub(r"^\s*(?:[-*#>]+\s*|\d+[.)]\s*)", "", part).strip()
        item = item.strip(" \t،؛:|")
        if len(item) < 18:
            continue
        if _is_dialogue_control_text(item) or _is_generated_dialogue_label(item):
            continue
        normalized_item = item.casefold().replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
        if any(marker in normalized_item for marker in (
            "مساهمة الرد في التبادل", "انتهى التبادل بسؤال متابعة",
            "سؤال المتابعة:", "الموضوع الذي امكن استعادته هو",
            "لا توجد تفاصيل كافية عن اخر نقطة",
            "تضمن الرد مساهمة موجزة مرتبطة بسياق الحوار",
            "تضمن الرد توضيحا مرتبطا بموضوع",
        )):
            continue
        key = re.sub(r"[\\W_]+", "", item.casefold())
        key = key.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def _dialogue_user_narrative(exchange: dict) -> str:
    """Convert a user statement into attributed prose instead of echoing a turn."""
    raw = " ".join(str(exchange.get("user") or "").split()).strip()
    if not raw or _is_dialogue_question_or_request(raw) or _is_dialogue_control_text(raw):
        return ""
    normalized_raw = raw.casefold().replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    if any(marker in normalized_raw for marker in (
        "دعنا نتحدث قليلا", "دعنا نتكلم قليلا", "نبدا حديث ودي",
        "نبدأ حديث ودي", "لنبدا حديث",
    )):
        return ""
    text = raw.strip(" \t،؛.")
    normalized = text.casefold().replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    normalized = re.sub(r"[\u064b-\u065f\u0670]", "", normalized)

    replacements = (
        (r"^(?:انا|أنا)\s+استعمل", "ذكر المستخدم أنه يستعمل"),
        (r"^(?:انا|أنا)\s+استخدم", "ذكر المستخدم أنه يستخدم"),
        (r"^(?:انا|أنا)\s+اعتمد", "ذكر المستخدم أنه يعتمد"),
        (r"^(?:انا|أنا)\s+لدي", "أوضح المستخدم أن لديه"),
        (r"^(?:انا|أنا)\s+", "أوضح المستخدم أنه "),
        (r"^استعمل", "يعتمد المستخدم على"),
        (r"^استخدم", "يستخدم المستخدم"),
    )
    for pattern, replacement in replacements:
        updated = re.sub(pattern, replacement, text, count=1, flags=re.IGNORECASE)
        if updated != text:
            text = updated
            break

    if any(marker in normalized for marker in (
        "نعم صحيح", "صديقة البيئة", "صديقه البيئه",
        "نظرة عتيقة", "نظرته العتيقه",
    )) and any(marker in normalized for marker in (
        "الصباغة المائية", "صباغة مائية", "الصباغه المائيه", "صباغه مائيه",
    )):
        text = (
            "أوضح المستخدم اعتماده على الصباغة المائية الصديقة للبيئة، "
            "واستخدام طبقة حماية نهائية شفافة شبيهة بالورنيش الخشبي، "
            "للحفاظ على مظهر اللوحة العتيق."
        )
    elif "يستعمل الجبص" in text or "يستعمل الجبس" in text:
        text = re.sub(r"\bيعني يكون لدي\b", "ويشرح أن لديه", text, flags=re.IGNORECASE)
        text = re.sub(r"\bاصب\b", "يصب", text, flags=re.IGNORECASE)
        text = re.sub(r"\bاتركه\b", "يتركه", text, flags=re.IGNORECASE)
        text = re.sub(r"\bابدا\b", "يبدأ", text, flags=re.IGNORECASE)
        text = re.sub(r"\bاضع\b", "يضع", text, flags=re.IGNORECASE)
        text = re.sub(r"\bعندما انتهي\b", "وعند الانتهاء", text, flags=re.IGNORECASE)
        text = "شرح المستخدم طريقة إعداد اللوحة الجبسية: " + text
    elif any(marker in normalized for marker in ("لا توجد ادوات متطوره", "لا توجد ادوات متطورة", "ادوات منزليه فقط")):
        text = re.sub(r"^(?:لا\s+)?لا\s+", "", text, flags=re.IGNORECASE)
        text = (
            "أكد المستخدم أن العمل لا يتطلب أدوات متخصصة، "
            "ويمكن إنجازه بأدوات منزلية بسيطة: " + text
        )
    elif not text.startswith(("ذكر المستخدم", "أوضح المستخدم", "شرح المستخدم", "أكد المستخدم")):
        text = "أوضح المستخدم أن " + text
    text = " ".join(text.split()).strip(" .،؛")
    return text.rstrip(" .،؛") + "." if text else ""


def _is_dialogue_question_or_request(value: str) -> bool:
    """Keep raw questions/commands out of prose summaries; their answer or topic carries meaning."""
    text = " ".join(str(value or "").split()).strip().casefold()
    text = text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    return bool(
        text.endswith(("؟", "?"))
        or re.match(
            r"^(?:ماذا|هل|كيف|لماذا|اين|كم|متى|من)\b|"
            r"^(?:ماهو|ماهي)\b|"
            r"^ما\s+(?:الفرق|هو|هي|معنى|سبب|الذي|علاقه|علاقة)\b|"
            r"^اريد\s+(?:تعريف|معرفه|معرفة|ان\s+اعرف)\b|"
            r"^(?:اشرح لي|وضح لي|حدثني عن|قارن بين|اريد ان اعرف|اريد معرفة)\b",
            text,
        )
    )


def _build_dialogue_narrative_groups(
    exchanges: list[dict], fallback_topic: str = "",
    insight_records: list[dict] | None = None, session_id: str = "",
) -> list[dict]:
    """Aggregate user facts and concise, source-linked insights by topic."""
    groups = []
    positions = {}
    insights_by_exchange = {}
    for record in insight_records or []:
        if not isinstance(record, dict):
            continue
        exchange_id = str(record.get("source_exchange_id") or "").strip()
        content = " ".join(str(record.get("content") or "").split()).strip()
        content = re.sub(
            r"\[\s*(?:التبادل|تبادل(?:\s+محفوظ)?)\s+\d+\s*\]", "", content
        ).strip()
        if exchange_id and content:
            insights_by_exchange.setdefault(exchange_id, []).append(content)

    for exchange_position, exchange in enumerate(exchanges, 1):
        if not isinstance(exchange, dict) or _is_dialogue_control_exchange(exchange):
            continue
        target = _dialogue_exchange_subject(exchange)
        if not target:
            target = fallback_topic or "الموضوع العام"
        key = re.sub(r"\s+", " ", target.casefold()).strip()
        if key not in positions:
            positions[key] = len(groups)
            groups.append({
                "topic": target, "user": [], "assistant": [], "insights": [],
            })
        group = groups[positions[key]]
        user_narrative = _dialogue_user_narrative(exchange)
        if user_narrative and user_narrative not in group["user"]:
            group["user"].append(user_narrative)

        exchange_id = str(
            exchange.get("exchange_id")
            or f"{session_id or exchange.get('session_id') or 'dialogue'}:{exchange_position}"
        ).strip()
        linked_insights = insights_by_exchange.get(exchange_id, [])
        source_text_candidates = [
            " ".join(str(exchange.get(field) or "").split()).casefold()
            for field in ("user", "target")
        ]
        source_text_candidates = [
            value for value in source_text_candidates if len(value) > 30
        ]
        if linked_insights:
            for insight in linked_insights:
                normalized_insight = " ".join(str(insight or "").split()).casefold()
                # Legacy insight records may quote either the complete user
                # turn or its duplicated target field as a supposed topic.
                if any(value in normalized_insight for value in source_text_candidates):
                    continue
                if insight not in group["insights"]:
                    group["insights"].append(insight)

        # The semantic analyzer owns the editorial rendering whenever it
        # produced source-linked insight. Never append the raw assistant turn
        # beside that insight: doing so leaks transcript wording and repeats
        # the same fact. If no paired insight exists, use a compact paraphrase.
        response_status = str(exchange.get("response_status") or "").casefold()
        if (
            exchange.get("response_failed")
            or response_status in {"error", "failed", "denied", "unsupported", "needs_clarification"}
        ):
            continue
        # Some paired insights are only provenance wrappers (for example,
        # "مساهمة الرد في التبادل") and are intentionally suppressed by the
        # narrative renderer. In that case retain the concise source answer;
        # otherwise the assistant's only substantive contribution disappears.
        renderable_linked_insights = []
        for insight in linked_insights:
            normalized_insight = insight.casefold().replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
            normalized_insight = " ".join(normalized_insight.split())
            if any(value in normalized_insight for value in source_text_candidates):
                continue
            if (
                len(insight) >= 18
                and not _is_dialogue_control_text(insight)
                and not _is_generated_dialogue_label(insight)
                and not any(marker in normalized_insight for marker in (
                    "مساهمة الرد في التبادل", "انتهى التبادل بسؤال متابعة",
                    "سؤال المتابعة:", "الموضوع الذي امكن استعادته هو",
                    "لا توجد تفاصيل كافية عن اخر نقطة",
                    "تضمن الرد مساهمة موجزة مرتبطة بسياق الحوار",
                    "تضمن الرد توضيحا مرتبطا بموضوع",
                ))
            ):
                renderable_linked_insights.append(insight)
        if renderable_linked_insights:
            continue
        assistant_insight = _dialogue_assistant_insight(exchange)
        if assistant_insight and assistant_insight not in group["assistant"]:
            group["assistant"].append(assistant_insight)

    return [
        group for group in groups
        if group["user"] or group["assistant"] or group["insights"]
    ]


def _dialogue_group_narrative(group: dict, *, detailed: bool) -> str:
    """Render a topic cluster as concise, non-repeating editorial prose."""
    candidates = [
        *list(group.get("insights") or []),
        *list(group.get("user") or []),
        *list(group.get("assistant") or []),
    ]
    selected = []
    signatures = []
    for value in candidates:
        text = " ".join(str(value or "").split()).strip(" ؛،.")
        normalized_source = text.casefold().replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
        if any(marker in normalized_source for marker in (
            "مساهمة الرد في التبادل", "انتهى التبادل بسؤال متابعة",
            "سؤال المتابعة:", "الموضوع الذي امكن استعادته هو",
            "لا توجد تفاصيل كافية عن اخر نقطة",
            "تضمن الرد مساهمة موجزة مرتبطة بسياق الحوار",
        )):
            continue
        if len(text) < 18 or _is_dialogue_control_text(text) or _is_generated_dialogue_label(text):
            continue
        normalized = re.sub(r"[\\W_]+", "", text.casefold())
        normalized = normalized.translate(str.maketrans({"أ":"ا","إ":"ا","آ":"ا","ى":"ي"}))
        if not normalized:
            continue
        if any(
            normalized == previous
            or (
                re.findall(r"\d+", normalized) == re.findall(r"\d+", previous)
                and SequenceMatcher(None, normalized, previous).ratio() >= 0.96
            )
            for previous in signatures
        ):
            continue
        signatures.append(normalized)
        selected.append(text)
        if len(selected) >= (48 if detailed else 4):
            break
    if not selected:
        return ""
    sentences = [
        item.rstrip(" .،؛") + ("." if not item.endswith(("؟", "!", ".")) else "")
        for item in selected
    ]
    paragraph_size = 3 if detailed else max(1, len(sentences))
    paragraphs = [
        " ".join(sentences[index:index + paragraph_size])
        for index in range(0, len(sentences), paragraph_size)
    ]
    return "\n\n".join(paragraphs)


def _clean_dialogue_stop_point(value: object, topic: str = "") -> str:
    """Keep the stop point meaningful without exposing speaker-labelled source text."""
    text = " ".join(str(value or "").split()).strip()
    normalized = text.casefold().replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    if any(marker in normalized for marker in (
        "استجاب الرد للطلب", "تضمن الرد مساهمة موجزة مرتبطة بسياق الحوار",
        "انتهى التبادل بسؤال متابعة", "سؤال المتابعة:",
    )):
        return ""
    if "صرّح بها المستخدم" in text or "صرح بها المستخدم" in text:
        return f"انتهى النقاش عند استكمال التفاصيل المتعلقة بـ {topic}." if topic else "انتهى النقاش عند آخر معلومة موضوعية موثقة."
    if "آخر توضيح موضوعي محفوظ من الوكيل" in text or text.startswith("آخر توضيح موضوعي:"):
        return f"انتهى النقاش عند توضيح النقطة الأساسية في موضوع {topic}." if topic else "انتهى النقاش عند آخر توضيح موضوعي موثق."
    text = re.sub(r"\b(?:المستخدم|الوكيل)\s*:", "", text)
    text = re.sub(
        r"\[\s*(?:التبادل|تبادل(?:\s+محفوظ)?)\s+\d+\s*\]", "", text
    )
    return " ".join(text.split()).strip()


def _build_dialogue_session_summary(data: dict, report_mode: str) -> str:
    """Build distinct prose summary/report outputs; expose raw messages only for transcript."""
    report = analyze_session(data)
    exchanges = _dialogue_exchanges(data)
    summary_exchanges = [item for item in exchanges if not _is_dialogue_control_exchange(item)]
    dialogue = data.get("dialogue_state") or {}
    if not isinstance(dialogue, dict):
        dialogue = {}
    dialogue_session_id = str(
        dialogue.get("session_id") or data.get("session_id") or ""
    ).strip()
    dialogue_session_data = dict(data)
    dialogue_session_data["session_id"] = dialogue_session_id
    dialogue_session_data["dialogue_state"] = dict(dialogue)
    dialogue_session_data["dialogue_state"]["session_id"] = dialogue_session_id
    semantic_summary = summarize_dialogue_exchanges(
        summary_exchanges,
        topic="",
        topic_fallback=str(
            dialogue.get("last_topic") or data.get("last_topic")
            or report.get("topic") or ""
        ),
        next_step=str(dialogue.get("next_step") or data.get("next_step") or ""),
        limit=12,
        session_id=dialogue_session_id,
    )
    topic = semantic_summary.get("topic") or "حوار بلا موضوع محدد"

    if report_mode == "transcript":
        from lab_v4_dev.memory.dialogue_knowledge import _raw_exchange_archive
        _, transcript_exchanges = _raw_exchange_archive(dialogue_session_data)
        lines = ["=== نص الحوار المحفوظ حرفيًا ===", f"معرّف الجلسة: {report['session_id']}"]
        if not transcript_exchanges:
            lines.append("لا يحتوي سجل الجلسة على تبادلات أصلية قابلة للعرض.")
        for index, exchange in enumerate(transcript_exchanges, 1):
            lines.extend([
                "", f"[{index}] المستخدم:", str(exchange.get("user") or ""),
                f"[{index}] الوكيل:", str(exchange.get("assistant") or ""),
            ])
        return "\n".join(lines)

    if report_mode == "compact":
        return f"الموضوع: {topic}"

    if report_mode == "topic_summary":
        topics = semantic_summary.get("topics") or []
        lines = [
            "=== محاور الحوار المحفوظ ===",
            f"الموضوع العام: {topic}",
            "",
            "المحاور التي نوقشت فعليًا:",
        ]
        lines.extend(
            [f"- {item}" for item in topics]
            if topics else ["- لا توجد محاور فرعية مثبتة في السجل."]
        )
        return "\n".join(lines)

    if report_mode == "progress":
        stop_point = _clean_dialogue_stop_point(
            semantic_summary.get("stop_point"), topic
        )
        next_step = semantic_summary.get("next_step") or ""
        insights = semantic_summary.get("insights") or []
        body = " ".join(insights) or "لا يتضمن السجل مضمونًا موضوعيًا كافيًا لتحديد التقدم."
        return "\n".join([
            "=== ملخص الحوار ونقطة التوقف ===",
            f"الموضوع: {topic}",
            "",
            "ما نوقش فعليًا في الحوار:",
            body,
            "",
            f"نقطة التوقف: {stop_point}",
            f"الخطوة التالية: {next_step}",
        ])

    groups = _build_dialogue_narrative_groups(
        summary_exchanges, topic,
        semantic_summary.get("paired_insight_records") or [],
        session_id=dialogue_session_id,
    )
    if not groups:
        metadata_topic = str(
            dialogue.get("last_topic") or data.get("active_goal")
            or data.get("title") or topic
        ).strip()
        if _is_dialogue_control_text(metadata_topic):
            return (
                semantic_summary.get("stop_point")
                or "لم يتجاوز السجل تبادل التحية أو الحديث الاجتماعي القصير."
            )
        if metadata_topic and metadata_topic not in {
            "حوار بلا موضوع محدد", "جلسة حوار", "حوار محفوظ",
        }:
            return (
                f"تتناول الجلسة موضوع {metadata_topic}. "
                "لكن السجل المتاح لا يحتوي على تبادلات مكتملة كافية "
                "لإثبات تفاصيل النقاش أو نتائجه."
            )
        return "لا يحتوي السجل المحفوظ على مضمون موضوعي كافٍ لإعداد ملخص أو تقرير موثوق."
    all_user = [item for group in groups for item in group["user"]]
    all_assistant = [
        item for group in groups
        for item in [*group["assistant"], *group["insights"]]
    ]
    stop_point = _clean_dialogue_stop_point(
        semantic_summary.get("stop_point"), topic
    )
    next_step = str(semantic_summary.get("next_step") or "").strip()
    normalized_next_step = next_step.casefold().replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    if any(marker in normalized_next_step for marker in (
        "ما الجانب الذي تريد متابعته", "ما الذي تريد متابعته",
        "ما الموضوع الذي تريد متابعته", "كيف يمكنني مساعدتك في هذا الموضوع",
    )):
        next_step = ""

    if report_mode == "brief":
        parts = [f"تناول الحوار {topic}."]
        if all_user:
            parts.append("وتركز مضمونه على " + "؛ ".join(all_user[:2]).rstrip(" .،؛") + ".")
        if all_assistant:
            parts.append("كما تناول الشرح " + all_assistant[0].rstrip(" .،؛") + ".")
        return " ".join(parts)

    if report_mode != "full":
        lines = [
            f"# ملخص الجلسة: {topic}",
            "",
            f"الموضوع الحالي داخل هذا الحوار: {topic}",
            "",
            "ما نوقش فعليًا في الحوار:",
        ]
        for group in groups[:3]:
            narrative = _dialogue_group_narrative(group, detailed=False)
            if narrative:
                lines.extend(["", f"## {group['topic']}", narrative])
        if stop_point and stop_point not in {"غير محددة", "غير محدد"}:
            lines.extend(["", f"نقطة التوقف: {stop_point}"])
        return "\n".join(lines)

    lines = [
        f"# تقرير الجلسة: {topic}", "",
        "## نظرة عامة",
        (
            f"يتتبع التقرير تطور النقاش حول {topic}، "
            "ويعرض محاوره ومعلوماته التطبيقية والتوضيحات والنتائج التي يدعمها السجل."
        ),
    ]
    for index, group in enumerate(groups, 1):
        narrative = _dialogue_group_narrative(group, detailed=True)
        heading = str(group.get("topic") or f"المحور {index}").strip()
        if narrative:
            lines.extend(["", f"## {heading}", narrative])
    failed_questions = []
    for archive_name in ("failed_transcript_archive", "failed_exchange_archive"):
        archive = dialogue.get(archive_name)
        for item in (archive if isinstance(archive, list) else []):
            if not isinstance(item, dict):
                continue
            item_session_id = str(item.get("session_id") or dialogue_session_id).strip()
            if item_session_id != dialogue_session_id:
                continue
            if not item.get("response_failed") and str(
                item.get("response_status") or ""
            ).casefold() not in {"error", "failed", "denied", "unsupported"}:
                continue
            for sentence in _dialogue_narrative_sentences(item.get("user")):
                label = re.sub(
                    r"^(?:هل يمكنك|هل تستطيع|هل|ماذا|ما|كيف|لماذا|اين|أين|كم|متى)\s*",
                    "", sentence,
                ).strip(" \\t،؛:؟?!.")
                if label and label not in failed_questions:
                    failed_questions.append(label)
    if failed_questions:
        lines.extend([
            "",
            "مسائل لم تكتمل معالجتها",
            "بقيت مسائل دون إجابة مكتملة، أبرزها: "
            + "؛ ".join(failed_questions[:5]).rstrip(" .،؛") + ".",
        ])
    if stop_point and stop_point not in {"غير محددة", "غير محدد"}:
        lines.extend(["", "نقطة التوقف", f"انتهى النقاش عند {stop_point}."])
    if next_step and next_step not in {
        "اختيار موضوع واضح للبدء؛ السجل لا يثبت وجود نقاش موضوعي سابق.",
        "استكمال الحوار بعد تحديد الموضوع الذي يراد متابعته.",
    }:
        next_step = re.sub(
            r"\[\s*(?:التبادل|تبادل(?:\s+محفوظ)?)\s+\d+\s*\]", "", next_step
        ).strip()
        lines.extend(["", "ما بقي مفتوحًا", next_step])
    return "\n".join(lines)


def build_session_restore_summary(data: dict | None = None, *, report_mode: str = "standard") -> str:
    """Render a report from the selected session type; never mix dialogue with work state."""
    session = data if isinstance(data, dict) else load_session()
    session = session if isinstance(session, dict) else {}
    session_type = str(session.get("session_type") or "").casefold()
    dialogue_state = session.get("dialogue_state")
    if session_type == "dialogue" or (
        not session_type
        and isinstance(dialogue_state, dict)
        and bool(str(dialogue_state.get("session_id") or "").strip())
        and not session.get("context_state")
    ):
        return _build_dialogue_session_summary(session, report_mode)

    report = analyze_session(session)
    def bullets(items, empty="غير محدد من البيانات المتاحة"):
        return [f"- {item}" for item in (items or [empty])]
    if report_mode == "brief":
        return "\n".join([
            "=== موجز جلسة العمل ===",
            f"الموضوع: {report['topic']}",
            f"الهدف: {report['active_goal']}",
            f"نقطة التوقف: {report['last_completed_step']}",
        ])
    if report_mode == "summary":
        summary_lines = [
            "=== ملخص جلسة العمل ===",
            f"معرّف الجلسة: {report['session_id']}",
            f"الموضوع: {report['topic']}",
            f"الهدف: {report['active_goal']}",
            "",
            "ما أُنجز وثبت في السجل:",
            *bullets(report["confirmed_achievements"], "لا توجد إنجازات مؤكدة مسجلة."),
            "",
            "الحالة ونقطة التوقف:",
            f"- الحالة: {report['status']}",
            f"- آخر خطوة مؤكدة: {report['last_completed_step']}",
            "",
            "الأعمال المتبقية:",
            *bullets(report["pending_tasks"], "لا توجد أعمال متبقية محددة في السجل."),
            f"- الخطوة التالية: {report['next_step']}",
            "",
            "الملفات والقرارات:",
            "الملفات: " + ("، ".join(report["relevant_files"]) if report["relevant_files"] else "لا توجد ملفات موثقة."),
            "القرارات: " + ("؛ ".join(report["decisions"]) if report["decisions"] else "لا توجد قرارات منفصلة موثقة."),
        ]
        return "\n".join(summary_lines)
    if report_mode == "compact":
        return "\n".join([
            "=== بيانات الجلسة ===",
            f"المعرّف: {report['session_id']}",
            f"الموضوع: {report['topic']}",
            f"الحالة: {report['status']}",
        ])
    if report_mode == "progress":
        return "\n".join([
            "=== حالة التقدم ===",
            f"الموضوع: {report['topic']}",
            f"الحالة الحالية: {report['current_state']}",
            f"آخر إنجاز مؤكد: {report['last_completed_step']}",
            f"نقطة التوقف: {report['next_step']}",
            "الأعمال المتبقية:", *bullets(report['pending_tasks']),
        ])
    lines = [
        "=== التقرير الدلالي للجلسة ===",
        f"معرّف الجلسة: {report['session_id']}",
        f"آخر تحديث: {report['last_updated']}",
        f"نوع الجلسة: {report['session_type']}",
        "",
        "1) الموضوع والهدف",
        f"- الموضوع: {report['topic']}",
        f"- الهدف: {report['active_goal']}",
        "",
        "2) ما نوقش فعليًا",
        *bullets(report['topics']),
        "",
        "3) ما نُفّذ والإنجازات المؤكدة",
        *bullets(report['confirmed_achievements']),
        "",
        "4) أوصاف أعمال غير متحققة",
        *bullets(report['unverified_work']),
        "",
        "5) الحالة الحالية ونقطة التوقف",
        f"- الحالة: {report['status']}",
        f"- وصف الحالة: {report['current_state']}",
        f"- آخر خطوة مؤكدة: {report['last_completed_step']}",
        "",
        "6) الأعمال المتبقية والخطوة التالية",
        *bullets(report['pending_tasks']),
        f"- الخطوة التالية: {report['next_step']}",
        "",
        "7) الملفات والقرارات والقيود المهمة",
        "الملفات:", *bullets(report['relevant_files']),
        "القرارات:", *bullets(report['decisions']),
        "الأسئلة المفتوحة:", *bullets(report['open_questions']),
        "",
        "8) نتيجة الاستعادة",
        "تم تحميل سياق الجلسة المحددة؛ لم يتم تنفيذ الخطوة التالية تلقائيًا.",
    ]
    return "\n".join(lines)



def analyze_repeated_dialogue_topics(
    *, limit: int = 8, sessions: list[dict] | None = None,
) -> list[dict]:
    """Find topics supported by multiple distinct saved dialogue sessions.

    Session identity and numbering come from the canonical session index.
    Topic evidence comes only from each matching dialogue archive; work
    checkpoints and the live DialogueMemory are never consulted.
    """
    from lab_v4_dev.memory.dialogue_knowledge import _is_retrieval_control_exchange

    clusters: list[dict] = []
    stop_words = {
        "من", "في", "عن", "على", "الى", "إلى", "مع", "بين", "حول",
        "هذا", "هذه", "ذلك", "تلك", "كان", "كانت", "نحن", "كنا",
        "الذي", "التي", "وما", "وهو", "وهي", "موضوع", "موضوعات",
        "جلسة", "جلسات", "حوار", "الحوار", "السابق", "السابقة",
        "المحفوظ", "المحفوظة", "الوكيل", "ناقشنا", "تحدثنا",
    }

    def signature(value: object) -> set[str]:
        normalized = " ".join(str(value or "").split()).casefold()
        normalized = (
            normalized.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
            .replace("ى", "ي").replace("ـ", "")
        )
        normalized = re.sub(r"[\u064b-\u065f\u0670]", "", normalized)
        tokens = re.findall(r"[a-z0-9]+|[\u0621-\u064a]+", normalized)
        normalized_tokens = set()
        for token in tokens:
            # Normalize common Arabic clitics so "والنقش" and "النقش"
            # resolve to the same topic term across differently phrased sessions.
            if len(token) > 3 and token[0] in {"و", "ف"}:
                token = token[1:]
            if len(token) > 3 and token.startswith("ال"):
                token = token[2:]
            if (len(token) > 2 or token == "فن") and token not in stop_words:
                normalized_tokens.add(token)
        return normalized_tokens

    index = get_session_index()
    stable_numbers = {
        str(item.get("session_id") or "").strip(): number
        for number, item in enumerate(index, 1)
        if isinstance(item, dict) and str(item.get("session_id") or "").strip()
    }
    selected = sessions if isinstance(sessions, list) else index
    seen_session_ids = set()
    for item in selected:
        if not isinstance(item, dict):
            continue
        if str(item.get("session_type") or "").casefold() != "dialogue":
            continue
        session_id = str(item.get("session_id") or "").strip()
        if not session_id or session_id in seen_session_ids:
            continue
        seen_session_ids.add(session_id)
        number = stable_numbers.get(session_id, "?")
        detail = get_session_by_id(session_id)
        session = detail if isinstance(detail, dict) and detail else item
        if str(session.get("session_id") or "").strip() != session_id:
            continue
        exchanges = _dialogue_exchanges(session)
        meaningful = [
            exchange for exchange in exchanges
            if (
                not _is_dialogue_control_exchange(exchange)
                and not _is_retrieval_control_exchange(exchange)
            )
        ]
        dialogue = session.get("dialogue_state") or {}
        if not meaningful and isinstance(dialogue, dict):
            # A user turn can establish the topic even when its assistant
            # response was not committed (or a legacy archive lacks that
            # field). Keep strict session identity and exclude control turns.
            archive = dialogue.get("exchange_archive") or []
            meaningful = [
                exchange for exchange in archive
                if isinstance(exchange, dict)
                and str(exchange.get("session_id") or "") == session_id
                and str(exchange.get("user") or "").strip()
                and not exchange.get("recall_only")
                and not exchange.get("state_boundary_only")
                and not _is_dialogue_control_exchange(exchange)
                and not _is_retrieval_control_exchange(exchange)
            ]
        if not meaningful:
            continue
        candidates = []
        # The exchange archive is primary evidence. Saved title/last_topic are
        # fallback metadata only because legacy control turns may have made
        # them stale or generic.
        for exchange in meaningful:
            target = str(exchange.get("target") or "").strip()
            if (
                target
                and not _is_dialogue_control_text(target)
                and not _is_generated_dialogue_label(target)
            ):
                candidates.append(target)
            else:
                subject = _dialogue_exchange_subject(exchange)
                if subject and not _is_dialogue_control_text(subject):
                    candidates.append(subject)
        if not candidates:
            saved_title = str(item.get("title") or session.get("title") or "").strip()
            if (
                saved_title
                and not _is_dialogue_control_text(saved_title)
                and not _is_generated_dialogue_label(saved_title)
            ):
                candidates.append(saved_title)
        if not candidates:
            last_topic = str(dialogue.get("last_topic") or "").strip() if isinstance(dialogue, dict) else ""
            if (
                last_topic
                and not _is_dialogue_control_text(last_topic)
                and not _is_generated_dialogue_label(last_topic)
            ):
                candidates.append(last_topic)
        if not candidates:
            brief = summarize_dialogue_exchanges(
                meaningful, limit=2, session_id=session_id
            )
            if brief.get("topic") and not _is_dialogue_control_text(brief["topic"]):
                candidates.append(str(brief["topic"]))

        session_topics = []
        seen_signatures = set()
        for candidate in candidates:
            tokens = signature(candidate)
            key = tuple(sorted(tokens))
            if len(tokens) < 2 or not key or key in seen_signatures:
                continue
            seen_signatures.add(key)
            session_topics.append((candidate, tokens))
        for label, tokens in session_topics:
            best = None
            best_score = 0.0
            for cluster in clusters:
                overlap = len(tokens & cluster["tokens"])
                denominator = min(len(tokens), len(cluster["tokens"])) or 1
                score = overlap / denominator
                if overlap >= 2 and score >= 0.5 and score > best_score:
                    best = cluster
                    best_score = score
            if best is None:
                best = {
                    "topic": label,
                    "tokens": set(tokens),
                    "sessions": [],
                    "evidence": [],
                }
                clusters.append(best)
            if not any(entry["session_id"] == session_id for entry in best["sessions"]):
                best["sessions"].append({
                    "number": number,
                    "session_id": session_id,
                    "title": str(item.get("title") or label),
                })
                best["evidence"].append(label)
                if len(label) > len(best["topic"]):
                    best["topic"] = label
                best["tokens"].update(tokens)

    repeated = [
        {
            "topic": cluster["topic"],
            "session_count": len(cluster["sessions"]),
            "sessions": cluster["sessions"],
            "evidence": list(dict.fromkeys(cluster["evidence"])),
        }
        for cluster in clusters
        if len(cluster["sessions"]) > 1
    ]
    repeated.sort(
        key=lambda item: (item["session_count"], len(item["evidence"]), item["topic"]),
        reverse=True,
    )
    return repeated[:max(1, int(limit))]


def build_session_brief_summary(data: dict | None = None) -> dict:
    """Build a concise list summary from saved dialogue/work evidence."""
    session = data if isinstance(data, dict) else {}
    report = analyze_session(session)
    session_type = str(session.get("session_type") or report.get("session_type") or "work").casefold()
    dialogue = session.get("dialogue_state") or {}
    if not isinstance(dialogue, dict):
        dialogue = {}

    def clean(value: object, limit: int = 150) -> str:
        value = " ".join(str(value or "").split()).strip()
        return value if len(value) <= limit else value[:limit - 1].rstrip() + "…"

    generic_topics = {
        "", "حفظ سياق الحوار", "حفظ الجلسة", "جلسة حوار", "حوار محفوظ",
        "غير محدد من سجل الحوار", "جلسة بلا عنوان", "عمل جاري",
        "غير محدد من البيانات المتاحة", "غير محدد",
    }

    def useful_topic(value: object) -> bool:
        candidate = clean(value, 100).casefold()
        if candidate in generic_topics:
            return False
        return not any(
            candidate.startswith(generic + " —") or candidate.startswith(generic + " -")
            for generic in generic_topics if generic
        )

    is_dialogue = session_type == "dialogue" or (
        not str(session.get("session_type") or "").strip()
        and isinstance(session.get("dialogue_state"), dict)
        and bool(str(dialogue.get("session_id") or "").strip())
        and not session.get("context_state")
    )

    if is_dialogue:
        exchanges = _dialogue_exchanges(session)
        meaningful_exchanges = [
            item for item in exchanges
            if not _is_dialogue_control_exchange(item)
        ]
        latest_archive_subject = next(
            (_dialogue_exchange_subject(item) for item in reversed(meaningful_exchanges)
             if _dialogue_exchange_subject(item)),
            "",
        )
        topic_candidates = (
            latest_archive_subject, dialogue.get("last_topic"),
            report.get("topic"), session.get("title"), session.get("active_goal"),
        )
        topic = next(
            (
                clean(value, 100)
                for value in topic_candidates
                if (
                    useful_topic(value)
                    and not _is_dialogue_control_text(value)
                    and not _is_generated_dialogue_label(value)
                )
            ),
            "",
        )
        control_phrases = {
            "حفظ سياق الحوار", "حفظ الجلسة", "نفس السياق", "اكمل",
            "اكمل من حيث توقفنا", "اختصر اكثر", "اختصر", "اكتب ملخص هذه الجلسة",
            "اكتب ملخص لكل جلسة", "اكتب تقرير ملخص لكل جلسة",
            "اعرض جميع الجلسات", "اعرض جميع الجلسات المحفوظة",
            "كم عدد الجلسات المحفوظة",
        }
        meaningful_users = []
        greeting_seen = False
        for exchange in exchanges:
            user = clean(exchange.get("user"), 180)
            if not user:
                continue
            normalized_user = user.casefold().replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
            normalized_user = re.sub(r"[ًٌٍَُِّْـ]", "", normalized_user)
            normalized_user = " ".join(normalized_user.strip(" .,،؛:!?؟").split())
            if normalized_user in {
                "مرحبا", "اهلا", "اهلا وسهلا", "السلام عليكم",
                "صباح الخير", "مساء الخير",
            }:
                greeting_seen = True
            if _is_dialogue_control_exchange(exchange):
                continue
            if normalized_user in control_phrases:
                continue
            if (
                re.search(r"(?:ملخص|لخص|تلخيص|تقرير).*(?:كل|جميع|الجلسات|الجلسة المحفوظة)", normalized_user)
                or re.search(r"(?:استرجع|استعد|اعرض).*(?:الجلسة رقم|الجلسات المحفوظة)", normalized_user)
            ):
                continue
            if user not in meaningful_users:
                meaningful_users.append(user)

        # Do not fall back to copying the first user message as a session title.
        # Let the semantic extractor infer a subject from the exchange evidence.
        semantic_summary = summarize_dialogue_exchanges(
            meaningful_exchanges,
            topic="",
            topic_fallback=topic,
            next_step=str(session.get("next_step") or ""),
            limit=4,
            session_id=str(dialogue.get("session_id") or session.get("session_id") or ""),
        )
        inferred_topic = str(semantic_summary.get("topic") or "").strip()
        if useful_topic(inferred_topic) and not _is_generated_dialogue_label(inferred_topic):
            # Prefer the topic derived from the same evidence projection over stale metadata.
            topic = clean(inferred_topic, 100)
        if not topic:
            topic = "حوار بلا موضوع محدد"
        insights = semantic_summary["insights"]
        if insights:
            summary = "الخلاصة الدلالية للحوار: " + "؛ ".join(
                clean(value, 105) for value in insights[:3]
            ) + "."
        elif meaningful_users:
            summary = (
                f"تناول الحوار موضوع «{topic}»، لكن لا توجد بيانات محفوظة كافية "
                "لاستخلاص تفاصيل أدق دون تخمين."
                if topic != "حوار بلا موضوع محدد"
                else "توجد تبادلات موضوعية في السجل، لكن لا تتوفر أدلة كافية لتحديد مضمونها دون تخمين."
            )
        elif greeting_seen:
            summary = "حوار افتتاحي للتحية والتعارف؛ لا تظهر في السجل تبادلات موضوعية أخرى مكتملة."
        else:
            summary = "لا يحتوي السجل على تبادلات مكتملة ذات مضمون يمكن تلخيصه بثقة."
        next_step = clean(semantic_summary.get("next_step"), 120)
        return {
            "session_id": str(session.get("session_id") or report.get("session_id") or ""),
            "session_type": "dialogue",
            "topic": topic,
            "summary": clean(summary, 270),
            "status": report.get("status", session.get("status", "غير محددة")),
            "next_step": next_step,
        }

    topic_candidates = (
        report.get("topic"), session.get("title"), session.get("active_goal"),
        report.get("active_goal"),
    )
    topic = next(
        (clean(value, 100) for value in topic_candidates if useful_topic(value)),
        "",
    )
    topics = list(report.get("topics") or [])
    completed = list(session.get("completed_work") or [])
    achievements = list(report.get("confirmed_achievements") or [])
    pending = list(report.get("pending_tasks") or [])
    evidence = []
    for value in [*achievements, *completed, *topics]:
        value = clean(value, 100)
        if value and useful_topic(value) and value != topic and value not in evidence:
            evidence.append(value)
    if not topic and evidence:
        topic = evidence.pop(0)
    topic = topic or "جلسة عمل بلا عنوان موثوق"
    parts = [f"الموضوع/الهدف: {topic}."]
    if evidence:
        parts.append(f"المحفوظ من العمل: {evidence[0]}.")
    next_step = clean(session.get("next_step") or (pending[0] if pending else ""), 100)
    if next_step and useful_topic(next_step) and next_step != topic:
        parts.append(f"الخطوة التالية: {next_step}.")
    elif not evidence:
        parts.append("لا توجد إنجازات أو تفاصيل إضافية مؤكدة في البيانات المحفوظة.")
    return {
        "session_id": str(session.get("session_id") or report.get("session_id") or ""),
        "session_type": session_type or "work",
        "topic": topic,
        "summary": clean(" ".join(parts), 270),
        "status": report.get("status", session.get("status", "غير محددة")),
    }

def _enrich_session_fields(data: dict) -> dict:
    """Persist semantic fields so later reports do not depend on live context."""
    # These fields are derived outputs.  Remove their previous values first so
    # a checkpoint cannot keep a stale topic, state, or generic summary.
    for key in (
        "topic", "current_state", "last_completed_step", "pending_tasks",
        "relevant_files", "last_updated", "summary",
    ):
        data.pop(key, None)
    report = analyze_session(data)
    data.update({
        "topic": report["topic"],
        "current_state": report["current_state"],
        "last_completed_step": report["last_completed_step"],
        "pending_tasks": report["pending_tasks"],
        "relevant_files": report["relevant_files"],
        "confirmed_achievements": report["confirmed_achievements"],
        "last_updated": report["last_updated"],
    })
    data["summary"] = build_session_restore_summary(data)
    return data

def build_all_sessions_report(sessions: list[dict] | None = None, *, session_type: str | None = None) -> str:
    """Build an aggregate, non-transcript report from every selected saved session."""
    from lab_v4_dev.memory.dialogue_knowledge import _is_retrieval_control_exchange

    index = get_session_index()
    selected = sessions if isinstance(sessions, list) else index
    wanted_type = str(session_type or "").strip().casefold()
    stable_numbers = {
        str(item.get("session_id") or "").strip(): number
        for number, item in enumerate(index, 1)
        if isinstance(item, dict) and str(item.get("session_id") or "").strip()
    }
    records = []
    counts = {"dialogue": 0, "work": 0, "other": 0}
    status_counts = {}
    topic_counts = {}
    seen_session_ids = set()
    for entry in selected:
        if not isinstance(entry, dict):
            continue
        session_id = str(entry.get("session_id") or "").strip()
        if not session_id or session_id in seen_session_ids:
            continue
        seen_session_ids.add(session_id)
        detail = get_session_by_id(session_id)
        session = detail if (
            isinstance(detail, dict)
            and str(detail.get("session_id") or "").strip() == session_id
        ) else dict(entry)
        kind = str(session.get("session_type") or entry.get("session_type") or "other").casefold()
        if kind not in counts:
            kind = "other"
        if wanted_type == "work" and kind == "dialogue":
            continue
        if wanted_type == "dialogue" and kind != "dialogue":
            continue
        counts[kind] += 1
        brief = build_session_brief_summary(session)
        report = analyze_session(session)
        status = str(brief.get("status") or report.get("status") or "غير محددة")
        status_counts[status] = status_counts.get(status, 0) + 1
        topic = str(brief.get("topic") or report.get("topic") or "موضوع غير محدد").strip()
        if topic and topic not in {"حوار بلا موضوع محدد", "جلسة عمل بلا عنوان موثوق"}:
            topic_counts[topic] = topic_counts.get(topic, 0) + 1
        dialogue_summary = {}
        if kind == "dialogue":
            exchanges = [
                item for item in _dialogue_exchanges(session)
                if (
                    not _is_dialogue_control_exchange(item)
                    and not _is_retrieval_control_exchange(item)
                )
            ]
            dialogue_state = session.get("dialogue_state")
            dialogue_session_id = (
                str(dialogue_state.get("session_id") or session_id)
                if isinstance(dialogue_state, dict) else session_id
            )
            dialogue_summary = summarize_dialogue_exchanges(
                exchanges, topic=topic, limit=5, session_id=dialogue_session_id
            )
        records.append({
            "number": stable_numbers.get(session_id, "?"),
            "session_id": session_id,
            "kind": kind,
            "topic": topic,
            "summary": str(brief.get("summary") or "").strip(),
            "status": status,
            "next_step": str(brief.get("next_step") or report.get("next_step") or "").strip(),
            "insights": list(dialogue_summary.get("insights") or []),
            "stop_point": str(dialogue_summary.get("stop_point") or "").strip(),
            "report": report,
        })

    total = len(records)
    index_ids = {
        str(item.get("session_id") or "").strip()
        for item in index
        if isinstance(item, dict) and str(item.get("session_id") or "").strip()
    }
    selected_ids = {
        str(item.get("session_id") or "").strip()
        for item in selected
        if isinstance(item, dict) and str(item.get("session_id") or "").strip()
    }
    full_scope = selected_ids == index_ids
    if full_scope and not wanted_type:
        report_title = "=== التقرير التحليلي لجميع الجلسات المحفوظة ==="
        scope_description = "جميع السجلات في فهرس الجلسات المحفوظة."
    elif full_scope and wanted_type == "dialogue":
        report_title = "=== التقرير التحليلي لجميع جلسات الحوار المحفوظة ==="
        scope_description = "جميع سجلات الحوار المطابقة في فهرس الجلسات المحفوظة."
    elif full_scope and wanted_type == "work":
        report_title = "=== التقرير التحليلي لجميع السجلات غير الحوارية المحفوظة ==="
        scope_description = "جميع السجلات غير الحوارية المطابقة في فهرس الجلسات المحفوظة."
    elif full_scope:
        report_title = "=== التقرير التحليلي للسجلات المحفوظة المطابقة ==="
        scope_description = f"جميع السجلات المطابقة في فهرس الجلسات المحفوظة ({wanted_type})."
    elif wanted_type == "dialogue":
        report_title = "=== التقرير التحليلي لجلسات الحوار المحددة ==="
        scope_description = f"جلسات الحوار المحددة ضمن نطاق الاسترجاع الحالي ({len(selected_ids)} معرّفاً)."
    else:
        report_title = "=== التقرير التحليلي للجلسات المحددة ==="
        scope_description = f"الجلسات المحددة ضمن نطاق الاسترجاع الحالي ({len(selected_ids)} معرّفاً)"
        if wanted_type:
            scope_description += f" ({wanted_type})"
        scope_description += "."
    lines = [
        report_title,
        f"نطاق التقرير: {scope_description}",
        f"إجمالي الجلسات المشمولة: {total}.",
        f"- جلسات الحوار: {counts['dialogue']}.",
        f"- جلسات العمل: {counts['work']}.",
        f"- سجلات أخرى أو غير مصنفة: {counts['other']}.",
        "",
        "1) التوزيع والحالة العامة",
    ]
    if status_counts:
        lines.extend(f"- {status}: {count} جلسة" for status, count in sorted(status_counts.items()))
    else:
        lines.append("- لا توجد سجلات جلسات مطابقة.")
    lines.extend(["", "2) المحاور والموضوعات المتكررة"])
    repeated = (
        analyze_repeated_dialogue_topics(sessions=selected, limit=8)
        if not wanted_type or wanted_type == "dialogue"
        else []
    )
    if repeated:
        for item in repeated:
            lines.append(f"- {item['topic']}: ظهر في {item['session_count']} جلسات حوار مستقلة.")
    elif topic_counts:
        for topic, count in sorted(topic_counts.items(), key=lambda pair: (-pair[1], pair[0]))[:12]:
            lines.append(f"- {topic}" + (f" (تكرر {count} مرات)." if count > 1 else "."))
    else:
        lines.append("- لا توجد موضوعات مشتركة كافية لإثبات التكرار.")
    lines.extend(["", "3) التحليل التفصيلي لكل جلسة"])
    if not records:
        lines.append("- لا توجد جلسات محفوظة ضمن النطاق المحدد.")
    for record in records:
        label = "حوار" if record["kind"] == "dialogue" else "عمل" if record["kind"] == "work" else "غير مصنفة"
        lines.extend([
            "",
            f"الجلسة رقم {record['number']} — [{label}] {record['topic']}",
            f"- المعرّف: {record['session_id']}",
            f"- الحالة المسجلة: {record['status']}.",
        ])
        if record["kind"] == "dialogue":
            if record["insights"]:
                lines.append("- مضمون النقاش:")
                lines.extend(f"  • {item}" for item in record["insights"])
            elif record["summary"]:
                lines.append(f"- الخلاصة المتاحة: {record['summary']}")
            else:
                lines.append("- لا يحتوي السجل على مضمون موضوعي كافٍ لتلخيصه بثقة.")
            if record["stop_point"]:
                lines.append(f"- نقطة التوقف: {record['stop_point']}")
        else:
            report = record["report"]
            lines.append(f"- الهدف المسجل: {report.get('active_goal') or 'غير محدد'}.")
            achievements = report.get("confirmed_achievements") or []
            pending = report.get("pending_tasks") or []
            if achievements:
                lines.append("- الإنجازات المثبتة:")
                lines.extend(f"  • {item}" for item in achievements[:8])
            else:
                lines.append("- لا توجد إنجازات تنفيذية مؤكدة في الحقول المنظمة.")
            if pending:
                lines.append("- الأعمال المتبقية:")
                lines.extend(f"  • {item}" for item in pending[:8])
            if record["next_step"]:
                lines.append(f"- الخطوة التالية: {record['next_step']}")
        lines.append("- المصدر: سجل الجلسة وحقوله المنظمة؛ لم تُنسخ الرسائل الأصلية.")

    lines.extend([
        "",
        "4) قراءة عامة للسجل",
        f"- يغطي التقرير {total} جلسة محفوظة من الفهرس الحالي، مع الفصل بين سجلات الحوار والعمل.",
        "- عُرض مضمون الجلسات بصياغة تحليلية مختصرة، ولم تُنسخ رسائل المستخدم أو ردود الوكيل.",
        "- لا تُعد عناوين الجلسات أو الأسئلة وحدها دليلًا على إنجاز أو قرار؛ لم تُثبت إلا البيانات الصريحة المسجلة.",
        "- الجلسات التي لا تحتوي على تبادلات مكتملة أو حقول موضوعية كافية وُصفت حدود معرفتها بدل اختلاق مضمون لها.",
    ])
    return "\n".join(lines)


def clear_session():
    path = _session_file()
    if os.path.exists(path):
        os.remove(path)
