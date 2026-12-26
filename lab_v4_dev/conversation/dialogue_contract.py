"""
P05 — Dialogue State Contract.

Conversation-owned state only.
No routing, execution, provider, or persistence logic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
import uuid


@dataclass
class DialogueTurn:
    role: str
    content: str
    mode: str | None = None
    intent: str | None = None
    target: str | None = None
    confidence: float = 0.0
    conversation_domain: str = "general"
    conversation_act: str = "NONE"
    context_kind: str = "unknown"
    session_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "content": self.content,
            "mode": self.mode,
            "intent": self.intent,
            "target": self.target,
            "confidence": self.confidence,
            "conversation_domain": self.conversation_domain,
            "conversation_act": self.conversation_act,
            "context_kind": self.context_kind,
            "session_id": self.session_id,
        }


@dataclass
class DialogueState:
    """
    Canonical conversation-owned dialogue state.

    Ownership boundary:
        - Conversation layer may create/update/read dialogue state.
        - Intent, NLU, Orchestrator, Executor and LLM must not own it.
        - Persistence is intentionally outside this contract.
        - Runtime/Project context are separate state domains.
    """
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    last_topic: str | None = None
    pending_topic: str | None = None
    pending_context: dict[str, Any] | None = None
    last_mode: str | None = None
    last_intent: str | None = None
    last_target: str | None = None
    last_entity_type: str | None = None
    last_confidence: float = 0.0
    # Durable first/last response anchors survive the bounded 8-turn/32-exchange windows.
    first_assistant_response: str | None = None
    last_assistant_response: str | None = None
    pending_clarification: dict[str, Any] | None = None
    # Explicit saved-dialogue reference. It remains separate from the live
    # conversation identity so follow-up requests can keep the selected saved
    # session as their owner until the user starts or closes another session.
    active_restored_session_id: str | None = None
    active_restored_topic: str | None = None
    active_restored_checkpoint_id: str | None = None
    turns: list[DialogueTurn] = field(default_factory=list)
    last_items: list[Any] = field(default_factory=list)
    context_history: list[dict[str, str]] = field(default_factory=list)
    # Compact exchange archive used for recall; prompt history remains bounded
    # separately so long conversations do not leak unbounded context.
    exchange_archive: list[dict[str, Any]] = field(default_factory=list)
    # Monotonic per-session sequence, independent of the bounded 32-exchange window.
    exchange_sequence: int = 0
    # Failed turns are preserved separately as raw unresolved evidence; they
    # must never enter the successful-answer retrieval or live prompt archive.
    failed_exchange_archive: list[dict[str, Any]] = field(default_factory=list)

    def add_turn(
        self,
        *,
        role: str,
        content: str,
        mode: str | None = None,
        intent: str | None = None,
        target: str | None = None,
        confidence: float = 0.0,
        conversation_domain: str = "general",
        conversation_act: str = "NONE",
        context_kind: str = "unknown",
        session_id: str | None = None,
    ) -> None:
        if role == "assistant" and str(content or "").strip():
            response = str(content)
            if not self.first_assistant_response:
                self.first_assistant_response = response
            self.last_assistant_response = response
        self.turns.append(
            DialogueTurn(
                role=role,
                content=content,
                mode=mode,
                intent=intent,
                target=target,
                confidence=float(confidence),
                conversation_domain=conversation_domain,
                conversation_act=conversation_act,
                context_kind=context_kind,
                session_id=session_id or self.session_id,
            )
        )
        self.turns = self.turns[-8:]

    @property
    def history(self) -> list[dict[str, Any]]:
        return [turn.to_dict() for turn in self.turns]

    def snapshot(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "last_topic": self.last_topic,
            "pending_topic": self.pending_topic,
            "pending_context": dict(self.pending_context or {}) if self.pending_context else None,
            "last_mode": self.last_mode,
            "last_intent": self.last_intent,
            "last_target": self.last_target,
            "last_entity_type": self.last_entity_type,
            "last_confidence": self.last_confidence,
            "first_assistant_response": self.first_assistant_response,
            "last_assistant_response": self.last_assistant_response,
            "pending_clarification": self.pending_clarification,
            "active_restored_session_id": self.active_restored_session_id,
            "active_restored_topic": self.active_restored_topic,
            "active_restored_checkpoint_id": self.active_restored_checkpoint_id,
            "messages": len(self.turns),
            "history": self.history,
            "last_items": list(self.last_items),
            "context_history": [dict(item) for item in self.context_history],
            "exchange_archive": [dict(item) for item in self.exchange_archive],
            "exchange_sequence": int(self.exchange_sequence or 0),
            "failed_exchange_archive": [dict(item) for item in self.failed_exchange_archive],
        }
