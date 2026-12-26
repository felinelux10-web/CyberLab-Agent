from lab_v4_dev.intent.intent_parser import parse
from lab_v4_dev.intent.intents import Intent
from lab_v4_dev.core.orchestrator_handlers.project_inspection import handle_project_index


def test_external_project_directory_path_is_extracted_and_kept_as_target():
    result = parse("اقرأ مشروع ~/external_projects/dynamic-lab-app")

    assert result["intent"] == Intent.READ_EXTERNAL_PROJECT
    assert result["target"] == "~/external_projects/dynamic-lab-app"


def test_project_map_falls_back_to_read_only_index_build(monkeypatch):
    import lab_v4_dev.awareness.project_index as project_index

    monkeypatch.setattr(
        project_index,
        "get_layer_map",
        lambda: (_ for _ in ()).throw(OSError("index unavailable")),
    )
    monkeypatch.setattr(
        project_index,
        "build_index",
        lambda: {
            "core/agent.py": {"layer": "core"},
            "memory/db.py": {"layer": "memory"},
        },
    )

    result = handle_project_index(
        object(), Intent.PROJECT_INDEX, raw="خريطة المشروع"
    )

    assert result["status"] == "success"
    assert result["source"] == "local_index_fallback"
    assert "core" in result["text"]
    assert "memory" in result["text"]



def test_file_dependency_impact_and_risk_phrases_resolve_to_local_intents():
    cases = (
        ("اعتماديات lab_v4_dev/memory/db.py", Intent.DEPENDENCIES),
        ("تأثير شامل lab_v4_dev/memory/db.py", Intent.IMPACT_CHAIN_QUERY),
        ("خطورة lab_v4_dev/memory/db.py", Intent.CRITICALITY_QUERY),
    )
    for text, expected in cases:
        result = parse(text)
        assert result["intent"] == expected, (text, result)
        assert result["target"] == "lab_v4_dev/memory/db.py", (text, result)



def test_file_dependency_impact_and_risk_phrases_resolve_to_local_intents():
    cases = (
        ("اعتماديات lab_v4_dev/memory/db.py", Intent.DEPENDENCIES),
        ("تأثير شامل lab_v4_dev/memory/db.py", Intent.IMPACT_CHAIN_QUERY),
        ("خطورة lab_v4_dev/memory/db.py", Intent.CRITICALITY_QUERY),
    )
    for text, expected in cases:
        result = parse(text)
        assert result["intent"] == expected, (text, result)
        assert result["target"] == "lab_v4_dev/memory/db.py", (text, result)



def test_dependency_and_impact_handlers_request_a_file_when_target_is_missing():
    from lab_v4_dev.core.orchestrator_handlers.project_analysis import (
        handle_dependencies, handle_impact_chain_query, handle_criticality_query,
    )

    assert handle_dependencies(object(), Intent.DEPENDENCIES, raw="اعتماديات")["status"] == "needs_target"
    assert handle_impact_chain_query(object(), Intent.IMPACT_CHAIN_QUERY, raw="تأثير شامل")["status"] == "needs_target"
    assert handle_criticality_query(object(), Intent.CRITICALITY_QUERY, raw="خطورة")["status"] == "needs_target"



def test_read_file_denies_forbidden_paths_before_auditing(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from lab_v4_dev.core import project_context, audit
    from lab_v4_dev.core.orchestrator_handlers.project_inspection import handle_read_file

    source = tmp_path / "sensitive.txt"
    source.write_text("must not be read", encoding="utf-8")
    events = []

    monkeypatch.setattr(project_context, "is_safe_project_path", lambda _path: False)
    monkeypatch.setattr(audit, "emit_event", lambda *args, **kwargs: events.append(args))

    result = handle_read_file(
        SimpleNamespace(),
        Intent.READ_FILE,
        target=str(source),
        raw=f"اقرأ {source}",
    )

    assert result["status"] == "denied"
    assert result["failure_reason"] == "forbidden_system_path"
    assert events == []


def test_read_file_rejects_directory_targets(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from lab_v4_dev.core.orchestrator_handlers.project_inspection import handle_read_file
    from lab_v4_dev.awareness import project_index

    monkeypatch.setattr(project_index, "search_index", lambda _query: [])
    result = handle_read_file(
        SimpleNamespace(),
        Intent.READ_FILE,
        target=str(tmp_path),
        raw=f"اقرأ {tmp_path}",
    )

    assert result["status"] == "failed"
    assert result["failure_reason"] == "file_not_found"



def test_dependency_impact_handler_tolerates_missing_map_result(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from lab_v4_dev.awareness import dependency_map
    from lab_v4_dev.core import project_context
    from lab_v4_dev.core.orchestrator_handlers.project_analysis import handle_file_impact

    index_dir = tmp_path / "index"
    index_dir.mkdir()
    (index_dir / "dependency_map.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(project_context, "get_active_project_root", lambda: str(tmp_path))
    monkeypatch.setattr(project_context, "project_index_dir", lambda _root: str(index_dir))
    monkeypatch.setattr(dependency_map, "get_impact", lambda _path: None)

    result = handle_file_impact(
        SimpleNamespace(),
        Intent.FILE_IMPACT,
        target="sample.py",
        raw="من يعتمد على sample.py",
    )

    assert result["status"] == "success"
    assert "لا يوجد ملف يعتمد" in result["text"]



def test_external_project_scan_failure_restores_previous_project(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from lab_v4_dev.core import project_context
    from lab_v4_dev.awareness import ts_reader
    from lab_v4_dev.core.orchestrator_handlers.project_inspection import handle_read_external_project

    calls = []
    previous = SimpleNamespace(root="/workspace/original-project")
    monkeypatch.setattr(project_context, "get_active_project", lambda: previous)

    def fake_set_active_project(path):
        calls.append(path)
        return {"status": "success"}

    monkeypatch.setattr(project_context, "set_active_project", fake_set_active_project)
    monkeypatch.setattr(
        ts_reader,
        "scan_project",
        lambda _path: (_ for _ in ()).throw(OSError("scan failed")),
    )

    result = handle_read_external_project(
        SimpleNamespace(),
        Intent.READ_EXTERNAL_PROJECT,
        target=str(tmp_path),
        raw=f"اقرأ مشروع {tmp_path}",
    )

    assert result["status"] == "failed"
    assert result["failure_reason"] == "external_project_scan_failed"
    assert result["rollback_status"] == "success"
    assert calls == [str(tmp_path), previous.root]
