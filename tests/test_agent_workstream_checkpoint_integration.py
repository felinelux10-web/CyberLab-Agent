from types import SimpleNamespace

from lab_v4_dev.core.agent import Agent


def test_agent_persists_executed_outcome_and_candidate_workstream_link(monkeypatch):
    checkpoint_calls = []
    workstream_calls = []

    def save_checkpoint(**kwargs):
        checkpoint_calls.append(kwargs)
        return {"session_id": "work-checkpoint-42"}

    class FakeWorkstreams:
        def ensure_candidate_workstream(self, **kwargs):
            workstream_calls.append(kwargs)
            return "workstream-candidate"

    agent = Agent.__new__(Agent)
    agent.context = SimpleNamespace(
        get_last=lambda: {
            "subject": "إصلاح استرجاع الذاكرة",
            "file": "lab_v4_dev/memory/session_state.py",
        }
    )
    agent._meta = SimpleNamespace(get_version=lambda: "v-test")
    agent.dialogue_memory = SimpleNamespace(
        snapshot=lambda: {
            "session_id": "dialogue-session-42",
            "exchange_archive": [],
        }
    )
    agent.memory = SimpleNamespace(workstreams=FakeWorkstreams())

    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.save_recoverable_checkpoint",
        save_checkpoint,
    )
    monkeypatch.setattr(
        "lab_v4_dev.core.project_context.get_active_project_root",
        lambda: "/projects/cyberlab",
    )

    Agent._save_recoverable_checkpoint(
        agent,
        request_text="شغل اختبارات استرجاع الذاكرة.",
        request_id="request-42",
        result_data={
            "executed": True,
            "status": "success",
            "test_status": "passed",
        },
    )

    assert checkpoint_calls[0]["context_state"]["last_result"] == {
        "executed": True,
        "status": "success",
        "execution_status": "success",
        "test_status": "passed",
        "response_failed": False,
    }
    assert workstream_calls == [{
        "project_key": "/projects/cyberlab",
        "title": "إصلاح استرجاع الذاكرة",
        "session_id": "dialogue-session-42",
        "exchange_id": "request-42",
        "work_checkpoint_session_id": "work-checkpoint-42",
        "source_text": "شغل اختبارات استرجاع الذاكرة.",
        "source_kind": "work_checkpoint_request",
        "confidence": 0.65,
    }]


def test_agent_persists_executed_failure_as_checkpoint_evidence(monkeypatch):
    checkpoint_calls = []

    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.save_recoverable_checkpoint",
        lambda **kwargs: checkpoint_calls.append(kwargs) or {
            "session_id": "failed-work-checkpoint"
        },
    )
    monkeypatch.setattr(
        "lab_v4_dev.core.project_context.get_active_project_root",
        lambda: "/projects/cyberlab",
    )
    agent = Agent.__new__(Agent)
    agent.context = SimpleNamespace(
        get_last=lambda: {"subject": "إصلاح تنظيف الهاتف"}
    )
    agent._meta = SimpleNamespace(get_version=lambda: "v-test")
    agent.dialogue_memory = SimpleNamespace(
        snapshot=lambda: {"session_id": "dialogue-failure", "exchange_archive": []}
    )
    agent.memory = SimpleNamespace(
        workstreams=SimpleNamespace(
            ensure_candidate_workstream=lambda **kwargs: "candidate"
        )
    )

    Agent._save_recoverable_checkpoint(
        agent,
        request_text="نفذ فحص تنظيف الهاتف.",
        request_id="request-failure",
        result_data={
            "executed": True,
            "status": "failed",
            "response_failed": True,
        },
    )

    assert checkpoint_calls[0]["context_state"]["last_result"]["executed"] is True
    assert checkpoint_calls[0]["context_state"]["last_result"]["status"] == "failed"
