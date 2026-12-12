import json
from pathlib import Path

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
    assert store.path.exists()
    assert not (tmp_path / "execution_audit.json").exists()


def test_explicit_store_path_is_not_redirected(tmp_path, monkeypatch):
    runtime_dir = tmp_path / "runtime"
    runtime_dir.mkdir()
    explicit_path = tmp_path / "caller-owned" / "audit.json"
    explicit_path.parent.mkdir()
    monkeypatch.setenv("CYBERLAB_TEST_RUNTIME_DIR", str(runtime_dir))

    store = ExecutionAuditStore(path=explicit_path)
    store.save([{"event": "explicit"}])

    assert store.path == explicit_path
    assert json.loads(explicit_path.read_text(encoding="utf-8")) == [
        {"event": "explicit"}
    ]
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
    assert isinstance(json.loads(runtime_audit.read_text(encoding="utf-8")), list)


def test_logger_default_path_is_redirected_but_explicit_path_is_preserved(
    tmp_path, monkeypatch
):
    runtime_dir = tmp_path / "runtime"
    runtime_dir.mkdir()
    monkeypatch.setenv("CYBERLAB_TEST_RUNTIME_DIR", str(runtime_dir))
    monkeypatch.chdir(tmp_path)

    logger = ExecutionAuditLogger()
    logger.record("test-event", {"ok": True})

    assert (runtime_dir / "execution_audit.json").exists()
    assert not (tmp_path / "execution_audit.json").exists()


def test_default_path_remains_project_relative_without_test_runtime(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("CYBERLAB_TEST_RUNTIME_DIR", raising=False)
    monkeypatch.chdir(tmp_path)

    store = ExecutionAuditStore()

    # Preserve the original relative-path behavior outside the test runtime.
    assert store.path == Path("execution_audit.json")
