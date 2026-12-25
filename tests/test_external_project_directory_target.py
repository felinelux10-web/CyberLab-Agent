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
