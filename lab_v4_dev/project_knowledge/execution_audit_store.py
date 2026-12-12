"""Canonical, append-safe adapter for the shared execution audit journal."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from lab_v4_dev.core.audit import (
    _load_audit_file,
    _write_audit_file,
    audit_file_path,
    emit_event,
)


_DEFAULT_PATH = object()


class ExecutionAuditStore:
    """Use the repository audit path and canonical event schema by default.

    Explicit paths remain caller-owned for isolated tests and integrations.
    Legacy {event, data} records are accepted on save and normalized without
    discarding their payload.
    """

    def __init__(self, path=_DEFAULT_PATH):
        self._explicit_path = path is not _DEFAULT_PATH
        self.path = Path(audit_file_path() if path is _DEFAULT_PATH else path)

    @staticmethod
    def _canonical_record(item):
        if not isinstance(item, dict):
            item = {"value": item}
        if all(key in item for key in (
            "timestamp", "event", "source", "context", "details",
        )):
            return dict(item)
        data = item.get("data")
        details = data if isinstance(data, dict) else (
            {"value": data} if data is not None else {
                key: value for key, value in item.items() if key != "event"
            }
        )
        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": str(item.get("event") or "legacy.audit_record"),
            "source": "execution_audit_logger",
            "context": {},
            "details": details,
        }

    def append_event(self, event, data):
        """Append one event without replacing records written by other callers."""
        details = data if isinstance(data, dict) else {"value": data}
        if not self._explicit_path:
            return emit_event(
                str(event),
                source="execution_audit_logger",
                context={},
                details=details,
            ).to_dict()

        entries = _load_audit_file(str(self.path))
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": str(event),
            "source": "execution_audit_logger",
            "context": {},
            "details": details,
        }
        entries.append(record)
        _write_audit_file(str(self.path), entries)
        return record

    def save(self, logs):
        """Compatibility API: merge records instead of replacing the journal."""
        entries = _load_audit_file(str(self.path))
        count_before = len(entries)
        items = logs if isinstance(logs, (list, tuple)) else []
        for item in items:
            record = self._canonical_record(item)
            if record not in entries:
                entries.append(record)
        _write_audit_file(str(self.path), entries)
        return {
            "status": "saved",
            "count": len(entries),
            "appended": len(entries) - count_before,
        }

    def load(self):
        return _load_audit_file(str(self.path))
