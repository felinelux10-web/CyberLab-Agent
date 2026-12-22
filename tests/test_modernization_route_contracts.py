from dataclasses import FrozenInstanceError

import pytest

from lab_v4_dev.core.contracts import (
    PreparedExecutionRequest,
    RequestContext,
    RouteDecision,
    ToolContract,
)
from lab_v4_dev.core.orchestrator_handlers.context import HandlerContext
from lab_v4_dev.core.orchestrator import Orchestrator
from lab_v4_dev.intent.intents import Intent
from lab_v4_dev.loop.event_loop import EventLoop


class _State:
    mode = "normal"


class _Memory:
    tasks = None
    lessons = None


def test_route_decision_is_the_immutable_downstream_authority():
    decision = RouteDecision(
        route="L-EXEC",
        evidence_scope="work_state",
        intent=Intent.STATUS,
        metadata={"owner": "ConversationManager"},
    )

    with pytest.raises(FrozenInstanceError):
        decision.route = "L-FACT"
    with pytest.raises(TypeError):
        decision.metadata["owner"] = "Orchestrator"

    assert decision.route == "L-EXEC"
    assert decision.metadata["owner"] == "ConversationManager"


def test_prepared_execution_requires_the_authorized_route_and_matching_intent():
    with pytest.raises(ValueError, match="L-EXEC work_state"):
        PreparedExecutionRequest(
            intent=Intent.STATUS,
            route_decision=RouteDecision(
                route="L-FACT",
                evidence_scope="project_state",
                intent=Intent.STATUS,
            ),
        )

    with pytest.raises(ValueError, match="does not match RouteDecision"):
        PreparedExecutionRequest(
            intent=Intent.HEALTH,
            route_decision=RouteDecision(
                route="L-EXEC",
                evidence_scope="work_state",
                intent=Intent.STATUS,
            ),
        )


def test_orchestrator_rejects_raw_operational_input_without_route_decision():
    orchestrator = object.__new__(Orchestrator)

    result = orchestrator.handle(
        "status",
        parsed={"intent": Intent.STATUS},
    )

    assert result == {
        "status": "denied",
        "intent": Intent.STATUS,
        "source": "route_decision_required",
        "executed": False,
        "failure_reason": "final_route_unavailable",
        "text": "تعذّر اختيار المعالج المناسب لهذا الطلب.",
    }


def test_orchestrator_rejects_a_downstream_intent_mismatch():
    orchestrator = object.__new__(Orchestrator)
    decision = RouteDecision(
        route="L-EXEC",
        evidence_scope="work_state",
        intent=Intent.STATUS,
    )

    result = orchestrator.handle(
        "health",
        parsed={"intent": Intent.HEALTH},
        route_decision=decision,
    )

    assert result["status"] == "denied"
    assert result["source"] == "route_decision_intent_mismatch"
    assert result["executed"] is False


def test_event_loop_accepts_only_prepared_execution_requests():
    loop = EventLoop(_State(), None, memory=_Memory())

    with pytest.raises(TypeError, match="PreparedExecutionRequest"):
        loop.submit_prepared("run status")


def test_tool_contract_is_immutable_and_explicit_about_scope():
    contract = ToolContract(
        name="read_file",
        input_schema={"path": {"type": "string"}},
        allowed_scopes=frozenset({"project_state"}),
    )

    assert contract.allows_scope("project_state") is True
    assert contract.allows_scope("saved_session") is False
    with pytest.raises(TypeError):
        contract.input_schema["path"] = {"type": "integer"}


@pytest.mark.parametrize(
    "kwargs",
    [
        {"name": ""},
        {"name": "read_file", "risk_level": "unknown"},
        {"name": "read_file", "allowed_scopes": {"project_files"}},
    ],
)
def test_tool_contract_rejects_invalid_security_metadata(kwargs):
    with pytest.raises((TypeError, ValueError)):
        ToolContract(**kwargs)


def test_request_context_crosses_agent_and_handler_boundaries():
    from types import SimpleNamespace

    captured = {}

    def process(_text, *, _request_context):
        captured["request_context"] = _request_context
        return {"status": "success", "text": "ok"}

    from lab_v4_dev.core.agent import Agent

    agent = object.__new__(Agent)
    agent.loop = object()
    agent.state = SimpleNamespace(mode="normal")
    agent.conv_manager = SimpleNamespace(process=process)
    agent.dialogue_memory = SimpleNamespace(
        state=SimpleNamespace(session_id="session-1"),
        snapshot=lambda: {"session_id": "session-1"},
    )
    agent.memory = None
    agent.context = None
    agent.session = None

    result = agent.run("hello")

    assert result["status"] == "success"
    request_context = captured["request_context"]
    assert isinstance(request_context, RequestContext)
    assert request_context.session_id == "session-1"
    handler_context = HandlerContext(intent="status", request_context=request_context)
    assert handler_context.request_context is request_context


def test_route_request_enriches_scope_with_final_route(monkeypatch):
    from types import SimpleNamespace

    import lab_v4_dev.core.orchestrator_handlers.dispatch as dispatch_module

    captured = {}

    def fake_dispatch(_orchestrator, _intent, **kwargs):
        captured["request_context"] = kwargs["request_context"]
        return {"status": "success", "executed": False}

    monkeypatch.setattr(dispatch_module, "dispatch", fake_dispatch)
    decision = RouteDecision(
        route="L-EXEC",
        evidence_scope="work_state",
        intent=Intent.STATUS,
    )
    initial = RequestContext(request_id="turn-1")

    result = dispatch_module.route_request(
        SimpleNamespace(agent=SimpleNamespace(memory=None)),
        Intent.STATUS,
        "",
        "status",
        route_decision=decision,
        request_context=initial,
    )

    assert result["status"] == "success"
    assert captured["request_context"].route == "L-EXEC"
    assert captured["request_context"].evidence_scope == "work_state"


def test_turn_lifecycle_allows_bounded_model_tool_cycles():
    from lab_v4_dev.core.contracts import TurnLifecycle

    lifecycle = TurnLifecycle(request_id="turn-1", max_iterations=2)
    lifecycle = lifecycle.transition("running")
    lifecycle = lifecycle.transition("waiting_for_model")
    lifecycle = lifecycle.transition("running")
    lifecycle = lifecycle.transition("tool_pending")
    lifecycle = lifecycle.transition("running")
    lifecycle = lifecycle.transition("completed")

    assert lifecycle.phase == "completed"
    assert lifecycle.iteration == 2


def test_turn_lifecycle_rejects_invalid_and_late_transitions():
    from lab_v4_dev.core.contracts import TurnLifecycle

    lifecycle = TurnLifecycle(request_id="turn-2")
    with pytest.raises(ValueError, match="invalid turn transition"):
        lifecycle.transition("completed")

    completed = lifecycle.transition("running").transition("completed")
    with pytest.raises(ValueError, match="invalid turn transition"):
        completed.transition("running")


def test_turn_lifecycle_enforces_iteration_budget():
    from lab_v4_dev.core.contracts import TurnLifecycle

    lifecycle = TurnLifecycle(request_id="turn-3", max_iterations=1)
    lifecycle = (
        lifecycle.transition("running")
        .transition("waiting_for_model")
        .transition("running")
        .transition("waiting_for_model")
    )
    with pytest.raises(RuntimeError, match="iteration budget exhausted"):
        lifecycle.transition("running")


def test_agent_tracks_one_completed_turn_without_reinterpreting_result():
    from types import SimpleNamespace

    from lab_v4_dev.core.agent import Agent

    agent = object.__new__(Agent)
    agent.loop = object()
    agent.state = SimpleNamespace(mode="normal")
    agent.conv_manager = SimpleNamespace(
        process=lambda text: {"status": "success", "text": f"echo:{text}"}
    )
    agent.dialogue_memory = None
    agent.memory = None
    agent.context = None
    agent.session = None

    result = agent.run("hello")

    assert result == {"status": "success", "text": "echo:hello"}
    assert agent._last_turn_lifecycle.phase == "completed"
    assert agent._last_turn_lifecycle.iteration == 0



@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("iteration", True),
        ("iteration", 1.5),
        ("iteration", "1"),
        ("max_iterations", False),
        ("max_iterations", 2.5),
        ("max_iterations", "2"),
    ],
)
def test_turn_lifecycle_rejects_non_integer_budgets(field, value):
    from lab_v4_dev.core.contracts import TurnLifecycle

    with pytest.raises(ValueError):
        TurnLifecycle(request_id="turn-invalid", **{field: value})


def test_turn_lifecycle_requires_a_real_request_id_and_string_phase():
    from lab_v4_dev.core.contracts import TurnLifecycle

    with pytest.raises(ValueError, match="request_id"):
        TurnLifecycle(request_id=None)
    with pytest.raises(ValueError, match="request_id"):
        TurnLifecycle(request_id="   ")
    with pytest.raises(ValueError, match="invalid turn phase"):
        TurnLifecycle(request_id="turn-invalid", phase=[])


def test_agent_marks_keyboard_interrupt_as_aborted():
    from types import SimpleNamespace

    import pytest

    from lab_v4_dev.core.agent import Agent

    def interrupt(_text):
        raise KeyboardInterrupt

    agent = object.__new__(Agent)
    agent.loop = object()
    agent.state = SimpleNamespace(mode="normal")
    agent.conv_manager = SimpleNamespace(process=interrupt)
    agent.dialogue_memory = None
    agent.memory = None
    agent.context = None
    agent.session = None

    with pytest.raises(KeyboardInterrupt):
        agent.run("cancel this turn")

    assert agent._last_turn_lifecycle.phase == "aborted"



def test_agent_records_runtime_budget_exhaustion_as_terminal_phase():
    from types import SimpleNamespace

    from lab_v4_dev.core.agent import Agent

    agent = object.__new__(Agent)
    agent.loop = object()
    agent.state = SimpleNamespace(mode="normal")
    agent.conv_manager = SimpleNamespace(
        process=lambda _text: {
            "status": "budget_exhausted",
            "text": "budget exhausted",
            "executed": False,
        }
    )
    agent.dialogue_memory = None
    agent.memory = None
    agent.context = None
    agent.session = None

    result = agent.run("bounded request")

    assert result["status"] == "budget_exhausted"
    assert agent._last_turn_lifecycle.phase == "budget_exhausted"



def test_agent_enforces_deadline_for_local_turns_without_model_or_tool_wait(monkeypatch):
    import time
    from types import SimpleNamespace

    from lab_v4_dev.core.agent import Agent
    from lab_v4_dev.core.config import HARD_LIMITS

    monkeypatch.setitem(HARD_LIMITS, "turn_timeout_sec", 0.01)

    def slow_local_response(_text):
        time.sleep(0.03)
        return {"status": "success", "text": "late local response"}

    agent = object.__new__(Agent)
    agent.loop = object()
    agent.state = SimpleNamespace(mode="normal")
    agent.conv_manager = SimpleNamespace(process=slow_local_response)
    agent.dialogue_memory = None
    agent.memory = None
    agent.context = None
    agent.session = None

    result = agent.run("local-only request")

    assert result["status"] == "budget_exhausted"
    assert agent._last_turn_lifecycle.phase == "budget_exhausted"

def test_request_context_keeps_request_scope_explicit_and_restricted_by_default():
    from lab_v4_dev.core.contracts import RequestContext

    context = RequestContext(
        request_id="request-1",
        session_id="session-1",
        project_scope="project-1",
        route="L-LIVE",
        evidence_scope="live_exchanges",
    )

    assert context.permission_profile == "restricted"
    assert context.session_id == "session-1"
    assert context.project_scope == "project-1"


def test_request_context_rejects_invalid_route_and_evidence_scope():
    from lab_v4_dev.core.contracts import RequestContext

    with pytest.raises(ValueError, match="invalid request route"):
        RequestContext(request_id="request-2", route="L-UNKNOWN")
    with pytest.raises(ValueError, match="invalid request evidence_scope"):
        RequestContext(request_id="request-3", evidence_scope="all_memory")
