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

    assert control.begin_wait("tool_pending") is True
    assert control.resume() is False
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
