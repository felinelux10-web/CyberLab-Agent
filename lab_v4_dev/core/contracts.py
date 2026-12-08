"""
CyberLab Agent — P00 Foundation Contracts

Stable architectural boundaries.

P00 introduces typed internal contracts while preserving the existing
legacy dictionary runtime representation. No routing semantics are
changed by this module.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Mapping, Dict
from collections.abc import Mapping as MappingABC


class FrozenList(list):
    """List-compatible immutable container for frozen contracts."""

    def __init__(self, values=()):
        list.__init__(self, (freeze_contract_value(value) for value in values))

    def _immutable(self, *_args, **_kwargs):
        raise TypeError("FrozenList does not support mutation")

    __setitem__ = _immutable
    __delitem__ = _immutable
    append = _immutable
    clear = _immutable
    extend = _immutable
    insert = _immutable
    pop = _immutable
    remove = _immutable
    reverse = _immutable
    sort = _immutable
    __iadd__ = _immutable
    __imul__ = _immutable

    def __deepcopy__(self, memo):
        return self


class FrozenDict(dict):
    """JSON/deepcopy-compatible immutable mapping with recursively frozen values."""

    def __init__(self, value=()):
        items = value.items() if isinstance(value, MappingABC) else value
        dict.__init__(
            self,
            ((key, freeze_contract_value(item)) for key, item in items),
        )

    def _immutable(self, *_args, **_kwargs):
        raise TypeError("FrozenDict does not support mutation")

    __setitem__ = _immutable
    __delitem__ = _immutable
    clear = _immutable
    pop = _immutable
    popitem = _immutable
    setdefault = _immutable
    update = _immutable
    __ior__ = _immutable

    def __deepcopy__(self, memo):
        return self


def freeze_contract_value(value):
    """Recursively freeze JSON-like values crossing immutable contracts."""
    if isinstance(value, (FrozenDict, FrozenList)):
        return value
    if isinstance(value, MappingABC):
        return FrozenDict(value)
    if isinstance(value, list):
        return FrozenList(value)
    if isinstance(value, tuple):
        return tuple(freeze_contract_value(item) for item in value)
    if isinstance(value, set):
        return frozenset(freeze_contract_value(item) for item in value)
    return value


@dataclass(frozen=True)
class Request:
    """Canonical representation of incoming user input."""

    raw_text: str
    request_id: str | None = None
    source: str = "user"
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", FrozenDict(self.metadata or {}))

    @classmethod
    def from_input(cls, value: Any) -> "Request":
        if isinstance(value, cls):
            return value

        if isinstance(value, Mapping):
            return cls(
                raw_text=str(
                    value.get(
                        "raw_text",
                        value.get("request", value.get("text", "")),
                    )
                ),
                request_id=value.get("request_id"),
                source=str(value.get("source", "user")),
                metadata=dict(value.get("metadata", {})),
            )

        return cls(raw_text=str(value))


@dataclass(frozen=True)
class RequestContext:
    """Explicit per-request scope carried for diagnostics and tool boundaries."""

    request_id: str
    source: str = "user"
    session_id: str | None = None
    project_scope: str | None = None
    permission_profile: str = "restricted"
    route: str | None = None
    evidence_scope: str = "none"

    def __post_init__(self) -> None:
        if not str(self.request_id).strip():
            raise ValueError("request_id must be non-empty")
        if self.route is not None and self.route not in ROUTES:
            raise ValueError(f"invalid request route: {self.route}")
        if self.evidence_scope not in EVIDENCE_SCOPES:
            raise ValueError(f"invalid request evidence_scope: {self.evidence_scope}")
        if not str(self.permission_profile).strip():
            raise ValueError("permission_profile must be non-empty")


TOOL_RISK_LEVELS = frozenset({
    "read_only",
    "safe_write",
    "unreliable",
    "dangerous",
})


@dataclass(frozen=True)
class ToolContract:
    """Declarative boundary for one tool before policy or execution."""

    name: str
    input_schema: Mapping[str, Any] = field(default_factory=dict)
    risk_level: str = "read_only"
    allowed_scopes: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("tool name must be a non-empty string")
        if not isinstance(self.input_schema, MappingABC):
            raise TypeError("tool input_schema must be a mapping")
        if self.risk_level not in TOOL_RISK_LEVELS:
            raise ValueError(f"invalid tool risk_level: {self.risk_level}")
        scopes = frozenset(self.allowed_scopes or ())
        if any(scope not in EVIDENCE_SCOPES for scope in scopes):
            raise ValueError("tool allowed_scopes contains an invalid evidence scope")
        object.__setattr__(self, "input_schema", FrozenDict(self.input_schema))
        object.__setattr__(self, "allowed_scopes", scopes)

    def allows_scope(self, evidence_scope: str) -> bool:
        """Return whether this tool explicitly accepts the requested scope."""
        return evidence_scope in self.allowed_scopes


@dataclass
class Context:
    """Operational context boundary."""

    subject: Any = None
    version: Any = None
    file: Any = None
    analysis: Any = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_store(cls, store: Any) -> "Context":
        return cls(
            subject=getattr(store, "current_subject", None),
            version=getattr(store, "current_version", None),
            file=getattr(store, "current_file", None),
            analysis=getattr(store, "current_analysis", None),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "subject": self.subject,
            "version": self.version,
            "file": self.file,
            "analysis": self.analysis,
            "metadata": dict(self.metadata),
        }


@dataclass
class Result:
    """Canonical internal execution result."""

    status: str
    data: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_legacy(cls, value: Any) -> "Result":
        if isinstance(value, cls):
            return value

        if isinstance(value, Mapping):
            data = dict(value)
            status = str(data.pop("status", "unknown"))
            return cls(status=status, data=data)

        return cls(status="success", data={"value": value})

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, **self.data}


@dataclass
class Response:
    """Public response boundary."""

    result: Result
    request_id: str | None = None

    @classmethod
    def from_legacy(
        cls,
        value: Any,
        request_id: str | None = None,
    ) -> "Response":
        return cls(
            result=Result.from_legacy(value),
            request_id=request_id,
        )

    def to_dict(self) -> dict[str, Any]:
        data = self.result.to_dict()

        if self.request_id is not None and "request_id" not in data:
            data["request_id"] = self.request_id

        return data


@dataclass(frozen=True)
class RoutingDecision:
    """Explicit boundary between interpretation and orchestration."""

    intent: Any = None
    target: Any = None
    route: str | None = None
    confidence: float | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", FrozenDict(self.metadata or {}))

ROUTES = frozenset({
    "L-SOCIAL",
    "L-LIVE",
    "L-SESSION",
    "L-FACT",
    "L-EXEC",
    "P-TOOL",
    "CLARIFY",
    "DENY",
})

SESSION_SCOPES = frozenset({
    "none",
    "live_current",
    "saved_id",
    "saved_number",
    "previous_saved",
})

OUTPUT_KINDS = frozenset({
    "none",
    "brief",
    "summary",
    "report",
    "topic_summary",
    "transcript",
    "list",
    "continue_topic",
    "capability",
    "session_number",
    "session_identity",
})

EVIDENCE_SCOPES = frozenset({
    "none",
    "live_exchanges",
    "saved_session",
    "saved_sessions",
    "project_state",
    "work_state",
    "user_memory",
})


TURN_PHASES = frozenset({
    "accepted",
    "running",
    "waiting_for_model",
    "tool_pending",
    "completed",
    "aborted",
    "error",
    "budget_exhausted",
})

_TURN_TRANSITIONS = {
    "accepted": frozenset({"running", "aborted", "error", "budget_exhausted"}),
    "running": frozenset({
        "waiting_for_model", "tool_pending", "completed", "aborted", "error", "budget_exhausted",
    }),
    "waiting_for_model": frozenset({"running", "completed", "aborted", "error", "budget_exhausted"}),
    "tool_pending": frozenset({"running", "completed", "aborted", "error", "budget_exhausted"}),
    "completed": frozenset(),
    "aborted": frozenset(),
    "error": frozenset(),
    "budget_exhausted": frozenset(),
}


@dataclass(frozen=True)
class TurnLifecycle:
    """Bounded, immutable state machine for one request turn.

    This contract describes a turn without owning routing, model calls, tools,
    or persistence. The runtime may carry it later, but no downstream phase
    may use it to issue a second RouteDecision.
    """

    request_id: str
    phase: str = "accepted"
    session_id: str | None = None
    exchange_id: str | None = None
    iteration: int = 0
    max_iterations: int = 8

    def __post_init__(self) -> None:
        if not isinstance(self.request_id, str) or not self.request_id.strip():
            raise ValueError("request_id must be a non-empty string")
        if not isinstance(self.phase, str) or self.phase not in TURN_PHASES:
            raise ValueError(f"invalid turn phase: {self.phase}")
        if (
            isinstance(self.iteration, bool)
            or not isinstance(self.iteration, int)
            or self.iteration < 0
        ):
            raise ValueError("iteration must be a non-negative integer")
        if (
            isinstance(self.max_iterations, bool)
            or not isinstance(self.max_iterations, int)
            or self.max_iterations < 1
        ):
            raise ValueError("max_iterations must be a positive integer")
        if self.iteration > self.max_iterations:
            raise ValueError("iteration cannot exceed max_iterations")

    def transition(self, next_phase: str) -> "TurnLifecycle":
        """Return the next state or reject an invalid/late transition."""
        if not isinstance(next_phase, str) or next_phase not in TURN_PHASES:
            raise ValueError(f"invalid turn phase: {next_phase}")
        if next_phase not in _TURN_TRANSITIONS[self.phase]:
            raise ValueError(
                f"invalid turn transition: {self.phase} -> {next_phase}"
            )
        next_iteration = self.iteration
        if next_phase == "running" and self.phase in {"waiting_for_model", "tool_pending"}:
            next_iteration += 1
            if next_iteration > self.max_iterations:
                raise RuntimeError("turn iteration budget exhausted")
        return replace(self, phase=next_phase, iteration=next_iteration)


@dataclass(frozen=True)
class SessionRef:
    """Explicit identity of a selected saved session."""

    session_id: str
    number: int | None = None

    def __post_init__(self) -> None:
        if not str(self.session_id).strip():
            raise ValueError("session_id must be non-empty")
        if self.number is not None and (
            isinstance(self.number, bool) or int(self.number) < 1
        ):
            raise ValueError("session number must be a positive integer")


@dataclass(frozen=True)
class ContextLock:
    """Output/session ownership retained across compatible follow-up turns."""

    active: bool = False
    session_id: str | None = None
    topic: str | None = None
    output_kind: str | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.output_kind is not None and self.output_kind not in OUTPUT_KINDS:
            raise ValueError(f"invalid locked output_kind: {self.output_kind}")
        if self.active and not any((
            self.session_id,
            self.topic,
            self.output_kind,
        )):
            raise ValueError("an active context lock requires an owner or output")


@dataclass(frozen=True)
class RouteDecision:
    """Frozen, authoritative routing/output/ownership decision.

    ConversationManager is the sole runtime issuer. Downstream layers consume
    this value; SemanticRequest remains an interpretation input, not a route.
    Diagnostic metadata must never be used to override these fields.
    """

    route: str
    session_scope: str = "none"
    session_ref: SessionRef | None = None
    output_kind: str = "none"
    topic_filter: str | None = None
    context_lock: ContextLock = field(default_factory=ContextLock)
    evidence_scope: str = "none"
    provider_allowed: bool = False
    intent: Any = None
    confidence: float = 0.0
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # frozen=True protects attributes; freeze the metadata mapping too so
        # a downstream owner cannot mutate the supposedly authoritative decision.
        object.__setattr__(self, "metadata", FrozenDict(self.metadata or {}))
        if self.route not in ROUTES:
            raise ValueError(f"invalid route: {self.route}")
        if self.session_scope not in SESSION_SCOPES:
            raise ValueError(f"invalid session_scope: {self.session_scope}")
        if self.output_kind not in OUTPUT_KINDS:
            raise ValueError(f"invalid output_kind: {self.output_kind}")
        if self.evidence_scope not in EVIDENCE_SCOPES:
            raise ValueError(f"invalid evidence_scope: {self.evidence_scope}")
        if not isinstance(self.provider_allowed, bool):
            raise TypeError("provider_allowed must be bool")
        if not 0.0 <= float(self.confidence) <= 1.0:
            raise ValueError("confidence must be between 0 and 1")
        if self.session_scope in {"saved_id", "saved_number", "previous_saved"}:
            if self.session_ref is None:
                raise ValueError("saved session scope requires session_ref")
        elif self.session_ref is not None:
            raise ValueError("session_ref is only valid for a saved session scope")
        if self.session_scope == "saved_id" and self.session_ref and self.session_ref.number is not None:
            raise ValueError("saved_id scope must not carry a session number")
        if self.session_scope == "saved_number" and self.session_ref and self.session_ref.number is None:
            raise ValueError("saved_number scope requires a session number")
        if self.evidence_scope == "saved_session" and self.session_ref is None:
            raise ValueError("saved_session evidence requires an explicit session_ref")
        if self.output_kind in {"summary", "brief", "report", "topic_summary", "transcript"}:
            if self.evidence_scope == "none":
                raise ValueError("dialogue output requires an explicit evidence_scope")


@dataclass(frozen=True)
class PreparedExecutionRequest:
    """Resolved execution handoff from orchestration to the execution path.

    Carries already-resolved execution inputs. Raw conversation text and
    planning actions are intentionally excluded so downstream execution
    cannot re-parse input or take ownership of planning.
    """

    intent: Any
    route_decision: RouteDecision
    target: Any = None
    context: Context = field(default_factory=Context)
    request_id: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", FrozenDict(self.metadata or {}))
        decision = self.route_decision
        if not isinstance(decision, RouteDecision):
            raise TypeError("route_decision must be a RouteDecision")
        if decision.route != "L-EXEC" or decision.evidence_scope != "work_state":
            raise ValueError("prepared execution requires L-EXEC work_state authorization")

        def intent_value(value):
            if isinstance(value, MappingABC):
                value = value.get("intent") or value.get("action")
            return str(getattr(value, "value", value) or "").casefold()

        request_intent = intent_value(self.intent)
        authorized_intent = intent_value(decision.intent)
        if not request_intent or request_intent != authorized_intent:
            raise ValueError("prepared execution intent does not match RouteDecision")


@dataclass(frozen=True)
class AuditEvent:
    """Minimal contract for P014 audit events (compatible with EventRecord)."""
    timestamp: str
    event: str
    source: str
    context: Dict[str, Any]
    details: Dict[str, Any]

    def __post_init__(self) -> None:
        object.__setattr__(self, "context", FrozenDict(self.context or {}))
        object.__setattr__(self, "details", FrozenDict(self.details or {}))


__all__ = [
    "FrozenDict",
    "FrozenList",
    "freeze_contract_value",
    "Request",
    "Context",
    "Result",
    "Response",
    "RoutingDecision",
    "RouteDecision",
    "SessionRef",
    "ContextLock",
    "ROUTES",
    "SESSION_SCOPES",
    "OUTPUT_KINDS",
    "EVIDENCE_SCOPES",
    "PreparedExecutionRequest",
    "AuditEvent",
]
