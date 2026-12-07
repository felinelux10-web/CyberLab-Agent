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
