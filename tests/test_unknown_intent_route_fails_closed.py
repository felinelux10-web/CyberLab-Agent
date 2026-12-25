from types import SimpleNamespace

from lab_v4_dev.conversation.conversation_manager import (
    ConversationManager,
    ContextTransition,
)
from lab_v4_dev.intent.intents import Intent


def _manager():
    return ConversationManager(
        SimpleNamespace(agent=SimpleNamespace()),
    )


def test_unknown_intent_without_dialogue_signal_fails_closed_to_clarify():
    manager = _manager()

    decision = manager.finalize_route(
        parsed={
            "intent": Intent.UNKNOWN,
            "conversation_domain": "general",
            "conversation_act": "NONE",
            "confidence": 0.0,
        },
        selected_session={"kind": "none"},
        saved_session_request=False,
        selected_saved_session_id=None,
        transition=ContextTransition.NEW_INDEPENDENT,
    )

    assert decision.route == "CLARIFY"
    assert decision.provider_allowed is False
    assert decision.evidence_scope == "none"
    assert decision.session_scope == "none"


def test_unknown_intent_with_explicit_dialogue_continuation_stays_dialogue_owned():
    manager = _manager()

    decision = manager.finalize_route(
        parsed={
            "intent": Intent.UNKNOWN,
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_CONTINUATION",
            "confidence": 0.4,
        },
        selected_session={"kind": "none"},
        saved_session_request=False,
        selected_saved_session_id=None,
        transition=ContextTransition.CONTINUE,
    )

    assert decision.route == "L-LIVE"
    assert decision.provider_allowed is True
    assert decision.evidence_scope in {"live_exchanges", "none"}



def test_unrecognized_nonconversational_input_remains_unclear_and_clarifies():
    from lab_v4_dev.intent.intent_parser import parse

    parsed = parse("شيء غير مفهوم xyz123")

    assert parsed["intent"] == Intent.UNCLEAR
    assert parsed["conversation_act"] == "NONE"

    manager = _manager()
    decision = manager.finalize_route(
        parsed=parsed,
        selected_session={"kind": "none"},
        saved_session_request=False,
        selected_saved_session_id=None,
        transition=ContextTransition.NEW_INDEPENDENT,
    )

    assert decision.route == "CLARIFY"
    assert decision.provider_allowed is False
    assert decision.evidence_scope == "none"


def test_clear_greeting_is_not_downgraded_to_unclear():
    from lab_v4_dev.intent.intent_parser import parse

    parsed = parse("مرحبا")

    assert parsed["intent"] == Intent.PERSONAL_CHAT
    assert parsed["conversation_act"] == "SOCIAL_GREETING"



def test_ordinary_open_ended_chat_keeps_its_existing_route():
    from lab_v4_dev.intent.intent_parser import parse

    parsed = parse("حديث عادي")

    assert parsed["intent"] == Intent.PERSONAL_CHAT
