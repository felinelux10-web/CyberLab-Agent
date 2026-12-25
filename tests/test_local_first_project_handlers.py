from types import SimpleNamespace

from lab_v4_dev.intent.intents import Intent
from lab_v4_dev.core.orchestrator_handlers.project_analysis import handle_compare_files
from lab_v4_dev.core.orchestrator_handlers.reports import handle_project_reports
from lab_v4_dev.core.orchestrator_handlers.knowledge import handle_cyber_explain


def test_compare_files_is_local_and_does_not_require_provider(tmp_path, monkeypatch):
    first = tmp_path / "first.py"
    second = tmp_path / "second.py"
    first.write_text(
        '"""First module."""\nimport os\ndef load(path):\n    return path\n',
        encoding="utf-8",
    )
    second.write_text(
        '"""Second module."""\nimport json\nclass Store:\n    def save(self, value):\n        return value\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "lab_v4_dev.core.project_context.get_active_project_root",
        lambda: str(tmp_path),
    )
    monkeypatch.setattr(
        "lab_v4_dev.awareness.project_index.search_index",
        lambda _name: [],
    )

    result = handle_compare_files(
        SimpleNamespace(),
        Intent.COMPARE_FILES,
        raw="قارن first.py و second.py",
        authorized_ask=None,
    )

    assert result["status"] == "success"
    assert result["source"] == "local_static_analysis"
    assert result["executed"] is False
    assert "load" in result["text"]
    assert "Store" in result["text"]
    assert "لم يُستخدم مزوّد خارجي" in result["text"]


def test_project_report_is_local_without_provider(monkeypatch):
    from lab_v4_dev.core import project_context, project_metadata
    from lab_v4_dev.awareness import project_index, dependency_engine

    class Metadata:
        def get_current_phase(self):
            return {"name": "Phase-Test"}

        def get_version(self):
            return "v-test"

    monkeypatch.setattr(
        project_context,
        "get_active_project",
        lambda: SimpleNamespace(name="FixtureProject", root="/fixture/project"),
    )
    monkeypatch.setattr(project_metadata, "ProjectMetadata", Metadata)
    monkeypatch.setattr(
        project_index,
        "get_layer_map",
        lambda: {"core": ["agent.py", "orchestrator.py"], "memory": ["db.py"]},
    )
    monkeypatch.setattr(dependency_engine, "index_missing", lambda: False)
    monkeypatch.setattr(dependency_engine, "get_entry_points", lambda: ["run.py"])
    monkeypatch.setattr(dependency_engine, "get_critical_files", lambda: ["core/agent.py"])

    orchestrator = SimpleNamespace(
        services=SimpleNamespace(
            memory=SimpleNamespace(
                recent_tasks=lambda _limit: [
                    {"status": "success", "intent": "read_file"}
                ]
            )
        )
    )
    result = handle_project_reports(
        orchestrator, Intent.PROJECT_REPORT, raw="تقرير المشروع", authorized_ask=None
    )

    assert result["status"] == "success"
    assert result["source"] == "local_project_report"
    assert "FixtureProject" in result["text"]
    assert "run.py" in result["text"]
    assert "لم يُستدعَ مزوّد خارجي" in result["text"]


def test_file_explanation_uses_local_ast_when_provider_is_not_authorized(tmp_path, monkeypatch):
    from lab_v4_dev.awareness import knowledge_base

    source = tmp_path / "sample.py"
    source.write_text(
        '"""Sample module."""\nimport pathlib\n'
        'class Sample:\n    def run(self, value):\n        return value\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(knowledge_base, "search", lambda _query: None)
    monkeypatch.setattr(knowledge_base, "hit", lambda _query: None)
    context = SimpleNamespace(current_subject=None)
    orchestrator = SimpleNamespace(context=context)

    result = handle_cyber_explain(
        orchestrator,
        Intent.CYBER_EXPLAIN,
        target=str(source),
        raw="ما وظيفة sample.py",
        authorized_ask=None,
    )

    assert result["status"] == "success"
    assert result["source"] == "local_static_analysis"
    assert "Sample" in result["text"]
    assert "run" in result["text"]
    assert orchestrator.context.current_subject == "ما وظيفة sample.py"
