from types import SimpleNamespace

import lab_v4_dev.conversation.conversation_manager as manager_module
from lab_v4_dev.awareness.knowledge_retriever import KnowledgeRetriever, QuestionClassifier
from lab_v4_dev.awareness.project_knowledge import (
    ProjectKnowledgeEntity,
    ProjectKnowledgeModel,
)
from lab_v4_dev.context.context_store import ContextStore
from lab_v4_dev.conversation.conversation_manager import ConversationManager
from lab_v4_dev.conversation.dialogue_memory import DialogueMemory
from lab_v4_dev.intent.intent_parser import parse
from lab_v4_dev.intent.intents import Intent
from lab_v4_dev.core.orchestrator_handlers.maintenance import handle_clean_device
import lab_v4_dev.core.cleaner as cleaner_module
from lab_v4_dev.memory.session_state import (
    search_sessions,
    session_route_contract,
    session_selector,
)
import lab_v4_dev.memory.session_state as session_state_module


class LocalOnlyOrchestrator:
    def __init__(self):
        self.context = ContextStore()
        self.calls = []

    def handle(self, text, parsed=None, **kwargs):
        self.calls.append((text, parsed, kwargs))
        raise AssertionError("project-memory knowledge must not enter operational execution")


def _memory_model():
    model = ProjectKnowledgeModel(repository_path="/tmp/project")
    for path, functions, classes in (
        (
            "lab_v4_dev/conversation/dialogue_memory.py",
            ["restore_snapshot", "update", "active_context_entity", "snapshot"],
            ["DialogueMemory"],
        ),
        (
            "lab_v4_dev/memory/session_state.py",
            ["get_session_index", "get_session_by_id", "save_dialogue_checkpoint"],
            [],
        ),
        (
            "lab_v4_dev/memory/conversation_archive.py",
            ["append_exchange", "search_messages", "load_exchanges"],
            ["ConversationArchive"],
        ),
        (
            "lab_v4_dev/memory/evidence_retriever.py",
            ["retrieve", "_retrieve_live"],
            ["EvidenceRetriever"],
        ),
        (
            "lab_v4_dev/core/agent.py",
            ["boot", "run"],
            ["Agent"],
        ),
        (
            "lab_v4_dev/conversation/conversation_manager.py",
            ["process", "finalize_route", "_handle_chat"],
            ["ConversationManager"],
        ),
        (
            "lab_v4_dev/core/orchestrator.py",
            ["handle", "route_request"],
            ["Orchestrator"],
        ),
    ):
        name = path.rsplit("/", 1)[-1].removesuffix(".py")
        model.add_entity(ProjectKnowledgeEntity(
            id=path,
            name=name,
            type="file",
            path=path,
            layer=path.split("/")[1],
            metadata={"functions": functions, "classes": classes, "imports": [], "calls": []},
        ))
    return model


def test_saved_dialogue_search_reads_partial_legacy_and_sqlite_archives(monkeypatch):
    session_id = "saved-art-session"
    compact_index = {
        "session_id": session_id,
        "session_type": "dialogue",
        "status": "completed",
        "title": "جلسة فنية",
    }
    detail = {
        "session_id": session_id,
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": session_id,
            "last_topic": "الفن التشكيلي",
            "transcript_archive": [
                {
                    "session_id": session_id,
                    "user": "كيف نختار الألوان؟",
                    "assistant": "بحسب التكوين والهدف التعبيري.",
                },
            ],
            "exchange_archive": [
                {
                    "session_id": session_id,
                    "user": "ناقشنا الفن التشكيلي والنقش البارز وتقنيات تشكيل السطح.",
                    "assistant": "توقفنا عند العلاقة بين الخامة والطبقات.",
                },
            ],
            "history": [
                {
                    "session_id": session_id,
                    "role": "user",
                    "content": "كان إطار العمل الخشبي جزءاً من المثال.",
                },
                {
                    "session_id": session_id,
                    "role": "system",
                    "content": "system-only instruction must not be searchable",
                },
            ],
        },
    }
    monkeypatch.setattr(session_state_module, "get_session_index", lambda: [compact_index])
    monkeypatch.setattr(session_state_module, "_load_session_detail", lambda _sid: detail)
    monkeypatch.setattr(
        session_state_module,
        "_load_sqlite_dialogue_exchanges",
        lambda _sid: [
            {
                "session_id": session_id,
                "user": "النقش البارز يحتاج إلى بناء طبقات متدرجة.",
                "assistant": "يمكن تحليل ذلك عبر مراحل التشكيل.",
            },
        ],
    )

    results = search_sessions("الفن التشكيلي والنقش البارز", limit=5)

    assert results
    assert results[0]["session_id"] == session_id
    evidence = " ".join(results[0]["_dialogue_content"])
    assert "النقش البارز" in evidence
    assert "الخامة والطبقات" in evidence
    assert "إطار العمل الخشبي" in evidence
    assert "system-only instruction" not in evidence


def test_named_topic_recall_selects_saved_dialogue_search():
    first = session_selector("اريد استرجاع موضوع الفن التشكيلي والنقش البارز")
    second = session_selector(
        "انا قلت نسترجع سياق الحوار الذي كنا نناقش فيه موضوع الفن التشكيلي والنقش البارز"
    )

    assert first["kind"] == "search"
    assert first["query"] == "الفن التشكيلي والنقش البارز"
    assert second["kind"] == "search"
    assert second["query"] == "الفن التشكيلي والنقش البارز"
    assert session_route_contract(
        "اريد استرجاع موضوع الفن التشكيلي والنقش البارز"
    )["output_kind"] == "summary"


def test_unnamed_interrupted_topic_does_not_become_search_for_last_topic():
    selected = session_selector(
        "استرجع النقاش الذي انقطع عندما انتقلنا إلى موضوع آخر، ثم واصل من آخر نقطة توقفنا عندها، دون أن أذكر اسم الموضوع أو ألخص ما قيل."
    )

    assert selected["kind"] == "none"


def test_named_topic_recall_reaches_saved_session_owner(monkeypatch):
    calls = []
    orchestrator = SimpleNamespace(
        context=ContextStore(),
        handle=lambda text, parsed=None, **kwargs: (
            calls.append((text, parsed, kwargs))
            or {"status": "success", "text": "SAVED DIALOGUE OWNER"}
        ),
    )
    manager = ConversationManager(orchestrator, DialogueMemory(orchestrator.context))

    result = manager.process("اريد استرجاع موضوع الفن التشكيلي والنقش البارز")

    assert result["status"] == "success"
    assert result["text"] == "SAVED DIALOGUE OWNER"
    assert calls
    parsed = calls[-1][1]
    assert parsed["intent"] == Intent.SESSION_RESTORE
    assert parsed["session_selector"]["kind"] == "search"
    assert parsed["session_selector"]["query"] == "الفن التشكيلي والنقش البارز"
    route_decision = calls[-1][2].get("route_decision")
    assert route_decision.route == "L-SESSION"
    assert route_decision.evidence_scope in {"saved_session", "saved_sessions"}


def test_saved_dialogue_topic_inventory_lists_dialogue_summaries():
    selected = session_selector(
        "ماهي مواضيع الجلسات المحفظة التي تظهر عندك اكتب قائمة فيها عناوين المواضيع التي ناقشنا"
    )

    assert selected["kind"] == "list"
    assert selected["session_type"] == "dialogue"
    assert selected["report_mode"] == "summaries"
    contract = session_route_contract(
        "ماهي مواضيع الجلسات المحفظة التي تظهر عندك اكتب قائمة فيها عناوين المواضيع التي ناقشنا"
    )
    assert contract["output_kind"] == "list"


def test_exact_saved_session_live_test_phrases_keep_their_selectors():
    count = session_selector("هل يوجد جلسات محفوظة كم عددهم")
    latest_three = session_selector("اكتب ملخص لآخر 3 جلسات محفوظة")
    numbered = session_selector("استرجاع الجلسة المحفوظة رقم 7")

    assert count["kind"] == "count"
    assert latest_three["kind"] == "list"
    assert latest_three["limit"] == 3
    assert latest_three["report_mode"] == "summaries"
    assert numbered["kind"] == "number"
    assert numbered["number"] == 7


def test_project_memory_question_keeps_current_project_scope():
    parsed = parse("اشرح ذاكرة المشروع")

    assert parsed["intent"] == Intent.PERSONAL_CHAT
    assert parsed["conversation_domain"] == "project"
    assert parsed["context"] == "project_level"
    assert parsed["semantic_pattern"] == "PROJECT_MEMORY_KNOWLEDGE"


def test_project_memory_scope_is_not_dependent_on_word_order():
    parsed = parse("كيف تعمل الذاكرة في مشروعنا؟")
    device_memory = parse("اشرح ذاكرة الهاتف")

    assert parsed["conversation_domain"] == "project"
    assert parsed["semantic_pattern"] == "PROJECT_MEMORY_KNOWLEDGE"
    assert device_memory["conversation_domain"] == "general"
    assert device_memory["semantic_pattern"] == "DEVICE_MEMORY_KNOWLEDGE"


def test_project_memory_correction_is_not_reinterpreted_as_device_ram():
    parsed = parse("لا أقصد RAM، أقصد ذاكرات المشروع")

    assert parsed["intent"] == Intent.PERSONAL_CHAT
    assert parsed["conversation_domain"] == "project"
    assert parsed["semantic_pattern"] == "PROJECT_MEMORY_KNOWLEDGE"


def test_clean_device_handler_reports_termux_scope_without_claiming_android_ram(monkeypatch):
    monkeypatch.setattr(
        cleaner_module,
        "run_full_clean",
        lambda: {
            "status": "success",
            "before_mb": 100.0,
            "after_mb": 101.0,
            "freed_mb": 1.0,
            "freed_kb": 1024.0,
            "details": [
                {"type": "tmp", "removed": 2, "size_kb": 1024.0},
            ],
        },
    )

    result = handle_clean_device(None, Intent.CLEAN_DEVICE)

    assert result["status"] == "success"
    assert result["scope"] == "termux_user_storage"
    assert "لا يحرر RAM" in result["text"]
    assert "التطبيقات الأخرى في Android" in result["text"]


def test_explicit_device_cleanup_wins_over_ram_status_guard():
    parsed = parse("الآن أريد تنظيف الذاكرة، نظف ذاكرة الهاتف")

    assert parsed["intent"] == Intent.CLEAN_DEVICE
    assert parsed["semantic_pattern"] == "EXPLICIT_DEVICE_CLEANUP"


def test_negated_device_cleanup_does_not_authorize_execution():
    parsed = parse("لا أريد تنظيف ذاكرة الهاتف")

    assert parsed["intent"] != Intent.CLEAN_DEVICE


def test_other_project_memory_does_not_claim_current_project_scope():
    parsed = parse("اشرح ذاكرة مشروع آخر")

    assert parsed["conversation_domain"] == "general"
    assert parsed["semantic_pattern"] == "DEVICE_MEMORY_KNOWLEDGE"


def test_neutral_opinion_about_this_project_is_project_scoped():
    parsed = parse(
        "بما أنك أنت نظام ذكي كيف ترى هذا المشروع يعني رأيك الخاص بكل حيادية"
    )

    assert parsed["intent"] == Intent.PERSONAL_CHAT
    assert parsed["conversation_domain"] == "project"
    assert parsed["semantic_pattern"] == "PROJECT_OPINION_QUERY"


def test_memory_questions_have_a_dedicated_retrieval_class():
    assert QuestionClassifier.classify("اشرح ذاكرة المشروع") == "memory"
    assert QuestionClassifier.classify("كيف نسترجع الذاكرة المحفوظة؟") == "memory"


def test_memory_retrieval_returns_source_paths_and_real_symbols():
    result = KnowledgeRetriever(_memory_model()).retrieve(
        "اشرح ذاكرة المشروع",
        authorized_current_project=True,
        evidence_scope="project_state",
    )

    assert result["type"] == "memory"
    assert result["memory_focus"] == "architecture"
    paths = {item["path"] for item in result["components"]}
    assert "lab_v4_dev/conversation/dialogue_memory.py" in paths
    assert "lab_v4_dev/memory/session_state.py" in paths
    assert "lab_v4_dev/memory/conversation_archive.py" in paths
    dialogue = next(
        item for item in result["components"]
        if item["path"] == "lab_v4_dev/conversation/dialogue_memory.py"
    )
    assert "restore_snapshot" in dialogue["functions"]


def test_project_opinion_retrieval_is_grounded_in_current_source_inventory():
    result = KnowledgeRetriever(_memory_model()).retrieve(
        "كيف ترى هذا المشروع",
        authorized_current_project=True,
        evidence_scope="project_state",
    )

    assert result["type"] == "opinion"
    assert result["evidence_count"] >= 3
    paths = {item["path"] for item in result["components"]}
    assert "lab_v4_dev/conversation/conversation_manager.py" in paths
    assert "lab_v4_dev/memory/session_state.py" in paths


def test_project_opinion_answer_uses_local_evidence_without_provider(monkeypatch):
    evidence = {
        "type": "opinion",
        "components": [
            {"path": "lab_v4_dev/conversation/conversation_manager.py"},
            {"path": "lab_v4_dev/core/orchestrator.py"},
            {"path": "lab_v4_dev/memory/conversation_archive.py"},
        ],
        "evidence_count": 3,
        "provenance": {"source": "project knowledge model"},
    }
    monkeypatch.setattr(manager_module, "retrieve_for_question", lambda *_a, **_k: evidence)
    monkeypatch.setattr(
        manager_module,
        "gateway_ask",
        lambda *_a, **_k: (_ for _ in ()).throw(
            AssertionError("project opinion must not require an external provider")
        ),
    )
    orchestrator = LocalOnlyOrchestrator()
    manager = ConversationManager(orchestrator, DialogueMemory(orchestrator.context))

    result = manager.process(
        "بما أنك أنت نظام ذكي كيف ترى هذا المشروع يعني رأيك الخاص بكل حيادية"
    )

    assert result["status"] == "success"
    assert result["source"] == "local_project_opinion_evidence"
    assert result["provider_used"] is False
    assert "نقاط القوة" in result["text"]
    assert "نقاط الضعف" in result["text"]
    assert orchestrator.calls == []


def test_project_memory_answer_uses_local_evidence_without_provider(monkeypatch):
    evidence = {
        "type": "memory",
        "memory_focus": "architecture",
        "components": [
            {
                "path": "lab_v4_dev/conversation/dialogue_memory.py",
                "classes": ["DialogueMemory"],
                "functions": ["restore_snapshot", "update", "snapshot"],
            },
            {
                "path": "lab_v4_dev/memory/session_state.py",
                "classes": [],
                "functions": ["get_session_index", "get_session_by_id"],
            },
        ],
        "evidence_count": 2,
        "provenance": {"source": "project knowledge model"},
    }
    monkeypatch.setattr(manager_module, "retrieve_for_question", lambda *_a, **_k: evidence)
    monkeypatch.setattr(
        manager_module,
        "gateway_ask",
        lambda *_a, **_k: (_ for _ in ()).throw(
            AssertionError("project-memory answer must not require an external provider")
        ),
    )
    orchestrator = LocalOnlyOrchestrator()
    memory = DialogueMemory(orchestrator.context)
    memory.state.last_topic = "CyberLab Agent"
    memory.state.last_entity_type = "PROJECT"
    manager = ConversationManager(orchestrator, memory)

    result = manager.process("اشرح ذاكرة المشروع")

    assert result["status"] == "success"
    assert result["source"] == "local_project_memory_evidence"
    assert result["provider_used"] is False
    assert "lab_v4_dev/conversation/dialogue_memory.py" in result["text"]
    assert "restore_snapshot" in result["text"]
    assert orchestrator.calls == []
