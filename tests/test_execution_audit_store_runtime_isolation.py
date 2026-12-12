import json
from pathlib import Path

from lab_v4_dev.core import audit
from lab_v4_dev.project_knowledge.execution_audit_logger import (
    ExecutionAuditLogger,
)
from lab_v4_dev.project_knowledge.execution_audit_store import (
    ExecutionAuditStore,
)


def test_default_store_uses_test_runtime_directory(tmp_path, monkeypatch):
    runtime_dir = tmp_path / "runtime"
    runtime_dir.mkdir()
    monkeypatch.setenv("CYBERLAB_TEST_RUNTIME_DIR", str(runtime_dir))
    monkeypatch.chdir(tmp_path)

    store = ExecutionAuditStore()
    store.save([{"event": "isolated"}])

    assert store.path == runtime_dir / "execution_audit.json"
    records = store.load()
    assert records[0]["event"] == "isolated"
    assert records[0]["source"] == "execution_audit_logger"
    assert records[0]["details"] == {}
    assert not (tmp_path / "execution_audit.json").exists()


def test_explicit_store_path_is_not_redirected(tmp_path, monkeypatch):
    runtime_dir = tmp_path / "runtime"
    runtime_dir.mkdir()
    explicit_path = tmp_path / "caller-owned" / "audit.json"
    explicit_path.parent.mkdir()
    monkeypatch.setenv("CYBERLAB_TEST_RUNTIME_DIR", str(runtime_dir))

    store = ExecutionAuditStore(path=explicit_path)
    store.save([{"event": "explicit", "data": {"preserve": True}}])

    assert store.path == explicit_path
    records = json.loads(explicit_path.read_text(encoding="utf-8"))
    assert records[0]["event"] == "explicit"
    assert records[0]["details"] == {"preserve": True}
    assert not (runtime_dir / "execution_audit.json").exists()


def test_p10_factory_does_not_overwrite_project_audit_during_tests(
    tmp_path, monkeypatch
):
    from lab_v4_dev.dni.knowledge_router import create_p10_plan_from_change

    runtime_dir = tmp_path / "runtime"
    runtime_dir.mkdir()
    monkeypatch.setenv("CYBERLAB_TEST_RUNTIME_DIR", str(runtime_dir))
    monkeypatch.chdir(tmp_path)

    original_audit = tmp_path / "execution_audit.json"
    original_content = json.dumps(
        [{"event": "pre-existing", "data": {"preserve": True}}],
        indent=2,
        ensure_ascii=False,
    )
    original_audit.write_text(original_content, encoding="utf-8")

    # This test covers audit-path isolation, not project-graph initialization.
    # Keep the impact-analysis dependency empty and deterministic so the P10
    # factory can reach the audit logger in a clean CI checkout.
    monkeypatch.setattr(
        "lab_v4_dev.project_knowledge.impact_analyzer.get_importers",
        lambda target: [],
    )

    result = create_p10_plan_from_change("example.py")

    assert result.steps
    assert original_audit.read_text(encoding="utf-8") == original_content
    runtime_audit = runtime_dir / "execution_audit.json"
    assert runtime_audit.exists()
    runtime_records = json.loads(runtime_audit.read_text(encoding="utf-8"))
    assert runtime_records
    assert all("timestamp" in item and "details" in item for item in runtime_records)


def test_logger_appends_without_resetting_existing_audit_records(
    tmp_path, monkeypatch
):
    runtime_dir = tmp_path / "runtime"
    runtime_dir.mkdir()
    monkeypatch.setenv("CYBERLAB_TEST_RUNTIME_DIR", str(runtime_dir))
    monkeypatch.chdir(tmp_path)

    audit.emit_event(
        "pre-existing",
        source="core_audit",
        details={"keep": True},
    )
    logger = ExecutionAuditLogger()
    logger.record("simulation", {"plan": "safe"})

    records = ExecutionAuditStore().load()
    assert [item["event"] for item in records] == ["pre-existing", "simulation"]
    assert records[0]["details"] == {"keep": True}
    assert records[1]["source"] == "execution_audit_logger"
    assert records[1]["details"] == {"plan": "safe"}
    assert all(
        {"timestamp", "event", "source", "context", "details"} <= set(item)
        for item in records
    )


def test_default_path_is_repository_rooted_even_when_cwd_changes(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("CYBERLAB_TEST_RUNTIME_DIR", raising=False)
    monkeypatch.chdir(tmp_path)

    store = ExecutionAuditStore()

    assert store.path == Path(audit.AUDIT_FILE)
    assert store.path.is_absolute()
    assert store.path != tmp_path / "execution_audit.json"
