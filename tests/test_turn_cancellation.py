import sys
import threading
import time
from types import SimpleNamespace

from lab_v4_dev.core.agent import Agent
from lab_v4_dev.core.turn_control import current_turn_control
from lab_v4_dev.executor.shell_runner import run_shell


def test_agent_cancellation_is_cooperative_and_terminal():
    entered = threading.Event()
    results = []

    def wait_for_cancel(_text):
        control = current_turn_control()
        assert control is not None
        entered.set()
        control.cancel_event.wait(timeout=3)
        return {
            "status": "aborted" if control.cancelled else "success",
            "source": "test",
            "executed": False,
        }

    agent = object.__new__(Agent)
    agent.loop = object()
    agent.state = SimpleNamespace(mode="normal")
    agent.conv_manager = SimpleNamespace(process=wait_for_cancel)
    agent.dialogue_memory = None
    agent.memory = None
    agent.context = None
    agent.session = None

    worker = threading.Thread(target=lambda: results.append(agent.run("wait")))
    worker.start()
    assert entered.wait(timeout=2)
    assert agent.cancel_current_turn() is True
    worker.join(timeout=3)

    assert not worker.is_alive()
    assert results[0]["status"] == "aborted"
    assert agent._last_turn_lifecycle.phase == "aborted"
    assert agent.cancel_current_turn() is False


def test_shell_runner_terminates_a_running_process_on_cancellation():
    cancelled = threading.Event()

    def request_cancel():
        time.sleep(0.2)
        cancelled.set()

    worker = threading.Thread(target=request_cancel)
    worker.start()
    result = run_shell(
        f'{sys.executable} -c "import time; time.sleep(10)"',
        timeout=12,
        cancel_event=cancelled,
    )
    worker.join(timeout=2)

    assert result["status"] == "aborted"
    assert result["code"] == -1


def test_agent_marks_keyboard_interrupt_as_aborted():
    import pytest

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
        agent.run("interrupt")

    assert agent._last_turn_lifecycle.phase == "aborted"



def test_turn_control_enforces_runtime_iteration_budget():
    from lab_v4_dev.core.turn_control import TurnControl

    control = TurnControl("bounded-turn", max_iterations=1, timeout_sec=5)
    assert control.begin_wait("waiting_for_model") is True
    assert control.resume() is True
    assert control.lifecycle.iteration == 1

    assert control.begin_wait("tool_pending") is False
    assert control.budget_exhausted is True
    assert control.lifecycle.phase == "budget_exhausted"


def test_turn_control_enforces_overall_monotonic_deadline():
    from lab_v4_dev.core.turn_control import TurnControl

    control = TurnControl("timed-turn", timeout_sec=0.01)
    time.sleep(0.03)

    assert control.begin_wait("waiting_for_model") is False
    assert control.lifecycle.phase == "budget_exhausted"
    assert control.cancelled is True


def test_gateway_cancellation_during_provider_wait_blocks_fallback(monkeypatch):
    from lab_v4_dev.core.turn_control import TurnControl, activate_turn_control
    from lab_v4_dev.llm import gateway
    from lab_v4_dev.llm.contracts import LLMError, LLMResponse

    entered = threading.Event()
    release = threading.Event()
    result_holder = []
    provider_calls = []
    control = TurnControl("provider-wait", max_iterations=2, timeout_sec=5)

    class BlockingProvider:
        def execute(self, _request):
            entered.set()
            release.wait(timeout=2)
            return LLMResponse.failure(
                LLMError(
                    code="TEST_PROVIDER_FAILURE",
                    message="primary failed after cancellation",
                    provider="groq",
                    retryable=True,
                ),
                provider="groq",
            )

    monkeypatch.setattr(gateway, "get_timeout", lambda: 4000)
    monkeypatch.setattr(gateway, "route", lambda _text: SimpleNamespace(provider="groq"))
    monkeypatch.setattr(gateway, "get_active_provider", lambda: "groq")
    monkeypatch.setattr(gateway, "get_fallback_provider", lambda: "gemini")
    monkeypatch.setattr(gateway, "is_provider_available", lambda _name: True)
    monkeypatch.setattr(gateway, "is_provider_enabled", lambda _name: True)
    monkeypatch.setattr(
        gateway,
        "get_provider",
        lambda name: (provider_calls.append(name) or BlockingProvider()),
    )

    def invoke():
        with activate_turn_control(control):
            result_holder.append(gateway.ask("hello", provider_allowed=True))
            control.finish(
                "aborted" if result_holder[0]["status"] == "aborted" else "completed"
            )

    worker = threading.Thread(target=invoke)
    worker.start()
    assert entered.wait(timeout=2)
    assert control.cancel() is True
    release.set()
    worker.join(timeout=3)

    assert not worker.is_alive()
    assert result_holder[0]["status"] == "aborted"
    assert control.lifecycle.phase == "aborted"
    assert provider_calls == ["groq"]



def test_gateway_caps_provider_timeout_to_remaining_turn_deadline(monkeypatch):
    from lab_v4_dev.core.turn_control import TurnControl, activate_turn_control
    from lab_v4_dev.llm import gateway
    from lab_v4_dev.llm.contracts import LLMResponse

    seen = []
    control = TurnControl("provider-deadline", timeout_sec=10)

    class Provider:
        def execute(self, request):
            seen.append(request.timeout_ms)
            return LLMResponse.success("bounded answer", provider="groq")

    monkeypatch.setattr(gateway, "get_timeout", lambda: 20000)
    monkeypatch.setattr(gateway, "route", lambda _text: SimpleNamespace(provider="groq"))
    monkeypatch.setattr(gateway, "get_active_provider", lambda: "groq")
    monkeypatch.setattr(gateway, "get_fallback_provider", lambda: None)
    monkeypatch.setattr(gateway, "is_provider_available", lambda _name: True)
    monkeypatch.setattr(gateway, "is_provider_enabled", lambda _name: True)
    monkeypatch.setattr(gateway, "get_provider", lambda _name: Provider())

    with activate_turn_control(control):
        result = gateway.ask("hello", provider_allowed=True)
        control.finish("completed")

    assert result["status"] == "success"
    assert len(seen) == 1
    assert 0 < seen[0] <= 10000


def test_executor_caps_shell_timeout_to_remaining_turn_deadline(monkeypatch):
    from lab_v4_dev.core.turn_control import TurnControl, activate_turn_control
    from lab_v4_dev.executor.contracts import ExecutionRequest
    from lab_v4_dev.executor.executor import Executor

    seen = []

    class State:
        mode = "normal"

        def can_execute(self):
            return True

        def can_edit_files(self):
            return True

        def record_success(self):
            pass

        def record_failure(self):
            pass

    def fake_shell(command, timeout=None, cancel_event=None):
        seen.append(timeout)
        return {"status": "ok", "stdout": "OK", "stderr": "", "code": 0}

    monkeypatch.setattr("lab_v4_dev.executor.executor.check_resources", lambda: {"ok": True, "ram_mb": 0})
    monkeypatch.setattr("lab_v4_dev.executor.executor.run_shell", fake_shell)

    executor = Executor(State(), None)
    request = ExecutionRequest(
        plan_id="turn-budget",
        step_id="step-1",
        action="run_command",
        parameters={"command": "printf OK"},
    )
    control = TurnControl("shell-deadline", timeout_sec=5)

    with activate_turn_control(control):
        assert control.begin_wait("tool_pending") is True
        result = executor.execute(request)
        assert control.resume() is True

    assert result.status == "success"
    assert len(seen) == 1
    assert 0 < seen[0] <= 5



def test_event_loop_propagates_cancellation_during_tool_wait(monkeypatch):
    from lab_v4_dev.core.contracts import PreparedExecutionRequest, RouteDecision
    from lab_v4_dev.core.turn_control import TurnControl, activate_turn_control
    from lab_v4_dev.loop.event_loop import EventLoop

    entered = threading.Event()
    results = []

    class State:
        mode = "normal"

        def can_execute(self):
            return True

        def can_edit_files(self):
            return True

        def record_success(self):
            pass

        def record_failure(self):
            pass

    class Memory:
        tasks = None
        lessons = None

    def blocking_shell(_command, timeout=None, cancel_event=None):
        entered.set()
        cancel_event.wait(timeout=2)
        return {
            "status": "aborted" if cancel_event.is_set() else "ok",
            "stdout": "",
            "stderr": "",
            "code": -1 if cancel_event.is_set() else 0,
        }

    monkeypatch.setattr(
        "lab_v4_dev.loop.event_loop.check_health",
        lambda _state: {"healthy": True},
    )
    monkeypatch.setattr(
        "lab_v4_dev.executor.executor.check_resources",
        lambda: {"ok": True, "ram_mb": 0},
    )
    monkeypatch.setattr(
        "lab_v4_dev.executor.executor.run_shell",
        blocking_shell,
    )

    loop = EventLoop(State(), None, memory=Memory())
    loop.budget.can_run_task = lambda: {"ok": True}
    request = PreparedExecutionRequest(
        intent={"intent": "run_command", "target": "shell", "context": "system"},
        route_decision=RouteDecision(
            route="L-EXEC",
            evidence_scope="work_state",
            intent="run_command",
            provider_allowed=False,
        ),
        request_id="tool-wait-cancel",
        metadata={
            "execution": {
                "action": "run_command",
                "parameters": {"command": "sleep 10"},
            }
        },
    )
    loop.submit_prepared(request)
    control = TurnControl("tool-wait-cancel", timeout_sec=5)

    def invoke():
        with activate_turn_control(control):
            results.append(loop.tick())
            control.finish(
                "aborted" if results[0]["status"] == "aborted" else "completed"
            )

    worker = threading.Thread(target=invoke)
    worker.start()
    assert entered.wait(timeout=2)
    assert control.cancel() is True
    worker.join(timeout=3)

    assert not worker.is_alive()
    assert results[0]["status"] == "aborted"
    assert results[0]["executed"] is False
    assert control.lifecycle.phase == "aborted"
