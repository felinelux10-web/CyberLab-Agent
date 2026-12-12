"""Execution audit facade backed by the canonical durable audit journal."""

from .execution_audit_store import ExecutionAuditStore


class ExecutionAuditLogger:
    """Record per-plan events without resetting the repository audit history."""

    def __init__(self, fresh=True):
        self.store = ExecutionAuditStore()
        persisted = [] if fresh else self.store.load()
        self.logs = [
            {
                "event": str(item.get("event") or ""),
                "data": item.get("details", {}),
            }
            for item in persisted
            if isinstance(item, dict)
        ]

    def record(self, event, data):
        self.store.append_event(event, data)
        self.logs.append({
            "event": event,
            "data": data,
        })
        return {
            "status": "recorded",
            "count": len(self.logs),
        }

    def get_logs(self):
        return list(self.logs)
