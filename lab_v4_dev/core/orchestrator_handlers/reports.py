"""Report and work-tracking handlers migrated from Orchestrator._route."""

import os
from datetime import datetime

from lab_v4_dev.intent.intents import Intent


def handle_session_report(orchestrator, intent, *, target=None, raw=None):
    summary = orchestrator.services.session.summary()
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    return {
        "status": "success",
        "intent": intent,
        "time": now,
        "session": summary,
    }


def handle_project_reports(orchestrator, intent, *, target=None, raw=None, authorized_ask=None):
    """Prefer grounded local facts; use a provider only through an authorized callback."""
    if callable(authorized_ask):
        from lab_v4_dev.awareness.project_memory import load_memory
        from lab_v4_dev.awareness.knowledge_retriever import resolve_project_scope
        from lab_v4_dev.config.provider_config import get_active_provider
        from lab_v4_dev.llm.prompt_builder import build_project_context
        try:
            system = build_project_context(
                question=raw,
                intent=intent,
                project_scope=resolve_project_scope(raw, intent=intent),
            )
            provider_result = authorized_ask(raw, system=system, max_tokens=400)
        except Exception:
            provider_result = {}
        if (
            isinstance(provider_result, dict)
            and provider_result.get("status") == "success"
            and str(provider_result.get("text") or "").strip()
        ):
            return {
                "status": "success",
                "intent": intent,
                "source": provider_result.get("provider_used") or get_active_provider(),
                "text": provider_result["text"],
            }

    from lab_v4_dev.core.project_context import get_active_project
    from lab_v4_dev.core.project_metadata import ProjectMetadata
    from lab_v4_dev.awareness.project_index import get_layer_map
    from lab_v4_dev.awareness.dependency_engine import (
        get_entry_points, get_critical_files, index_missing,
    )

    project = get_active_project()
    metadata = ProjectMetadata()
    phase = metadata.get_current_phase() or {}
    try:
        layers = get_layer_map() or {}
    except Exception:
        layers = {}
    try:
        missing_index = bool(index_missing())
    except Exception:
        missing_index = not bool(layers)
    try:
        entries = list(get_entry_points() or []) if not missing_index else []
    except Exception:
        entries = []
    try:
        critical = list(get_critical_files() or [])[:8] if not missing_index else []
    except Exception:
        critical = []
    try:
        memory_service = getattr(
            getattr(orchestrator, "services", None), "memory", None
        ) or getattr(getattr(orchestrator, "agent", None), "memory", None)
        tasks = memory_service.recent_tasks(8) if memory_service else []
    except Exception:
        tasks = []

    indexed_files = {
        str(path)
        for group in layers.values()
        for path in (group or [])
    }
    lines = [
        "=== تقرير المشروع المحلي ===",
        f"المشروع: {project.name}",
        f"المسار النشط: {project.root}",
        f"الإصدار: {metadata.get_version()}",
        f"المرحلة: {phase.get('name', 'غير محددة') if isinstance(phase, dict) else str(phase or 'غير محددة')}",
        f"الملفات المفهرسة: {len(indexed_files)}" if layers else "الملفات المفهرسة: لا يوجد فهرس متاح حالياً",
    ]
    if layers:
        lines.append("الطبقات:")
        for layer, files in sorted(layers.items(), key=lambda item: str(item[0])):
            lines.append(f"- {layer}: {len(files or [])} ملف")
    if entries:
        lines.append("نقاط الدخول:")
        lines.extend(f"- {item}" for item in entries[:8])
    if critical:
        lines.append("الملفات الحرجة:")
        lines.extend(f"- {item}" for item in critical)
    if tasks:
        lines.append("آخر عمليات العمل المسجلة:")
        for task in tasks:
            lines.append(
                f"- [{task.get('status', 'unknown')}] "
                f"{str(task.get('intent') or task.get('plan') or '')[:100]}"
            )
    else:
        lines.append("لا توجد عمليات عمل حديثة مسجلة في مخزن الجلسة.")
    lines.append("مصدر التقرير: بيانات المشروع المحلية والفهرس والسجل؛ لم يُستدعَ مزوّد خارجي.")
    return {
        "status": "success",
        "intent": intent,
        "source": "local_project_report",
        "text": "\n".join(lines),
        "files_count": len(indexed_files),
        "entry_points": entries,
        "critical_files": critical,
    }


def handle_context_report(orchestrator, intent, *, target=None, raw=None):
    from lab_v4_dev.core.project_context import CYBERLAB_ROOT
    from lab_v4_dev.core.project_metadata import ProjectMetadata

    metadata = ProjectMetadata()
    tasks = orchestrator.services.memory.recent_tasks(10)
    releases_dir = os.path.join(CYBERLAB_ROOT, "releases")
    releases = sorted([
        name for name in os.listdir(releases_dir)
        if os.path.isdir(os.path.join(releases_dir, name))
    ]) if os.path.exists(releases_dir) else []
    current_phase = metadata.get_current_phase()
    return {
        "status": "success",
        "intent": intent,
        "version": metadata.get_version(),
        "focus": metadata.get_project_name(),
        "phases": [current_phase.get("name", "?")] if current_phase else [],
        "releases": releases,
        "tasks": [
            {"status": task["status"], "intent": task["intent"][:60]}
            for task in tasks
        ],
    }


def handle_history(orchestrator, intent, *, target=None, raw=None):
    tasks = orchestrator.services.memory.recent_tasks(10)
    return {
        "status": "success",
        "intent": intent,
        "tasks": [
            {"status": task["status"], "intent": task["intent"][:50]}
            for task in tasks
        ],
    }


def handle_work_tracking(orchestrator, intent, *, target=None, raw=None):
    from lab_v4_dev.data.work_tracker import get_status, get_next_task, get_remaining

    status = get_status()
    if intent == Intent.NEXT_TASK:
        return {
            "status": "success",
            "intent": intent,
            "text": f"المهمة التالية: {get_next_task()}",
        }
    if intent == Intent.REMAINING_TASKS:
        remaining = get_remaining()
        text = "المتبقي:\n" + "\n".join(f"  - {task}" for task in remaining)
        return {"status": "success", "intent": intent, "text": text}

    lines = [
        f"الإصدار: {status['version']}",
        f"التركيز: {status['current_focus']}",
        f"مكتمل  : {', '.join(status['completed']) or 'لا شيء'}",
        f"نشط    : {', '.join(status['active']) or 'لا شيء'}",
        f"مخطط   : {', '.join(status['planned']) or 'لا شيء'}",
    ]
    if status["blocked"]:
        lines.append(f"محظور  : {', '.join(status['blocked'])}")
    return {"status": "success", "intent": intent, "text": chr(10).join(lines)}


def handle_work_context(orchestrator, intent, *, target=None, raw=None):
    lines = ["=== سجل العمل الحالي ==="]
    tasks = orchestrator.services.memory.recent_tasks(8)
    if tasks:
        lines.append("\n📋 العمليات المسجلة فعليًا:")
        for task in tasks:
            detail = str(task.get("plan") or task.get("intent") or "").strip()
            lines.append(f"  [{task['status']}] {detail[:120]}")
    else:
        lines.append("\nلا توجد عمليات عمل مسجلة في هذه الجلسة.")

    from lab_v4_dev.core.repair.diff_approval import list_pending
    pending = list_pending()
    if pending:
        lines.append(f"\n⏳ إصلاحات معلقة ({len(pending)}):")
        for item in pending:
            lines.append(f"  - {item['fix']}")

    return {"status": "success", "intent": intent, "text": chr(10).join(lines)}


def handle_show_last_result(orchestrator, intent, *, target=None, raw=None):
    data = orchestrator.context.last_result
    if not data:
        return {
            "status": "success",
            "intent": intent,
            "text": "لا يوجد نتيجة سابقة",
        }
    output = data.get("text") or data.get("output") or str(data)[:300]
    return {"status": "success", "intent": intent, "text": output}


def handle_show_changes(orchestrator, intent, *, target=None, raw=None):
    tasks = orchestrator.services.memory.recent_tasks(10)
    lines = ["آخر التعديلات:"]
    for t in tasks:
        icon = "✅" if t["status"] == "success" else "❌"
        lines.append(f"  {icon} {t['intent'][:40]}")
    return {
        "status": "success",
        "intent": intent,
        "text"  : chr(10).join(lines),
        "tasks" : [{"intent": t["intent"][:40],
                    "status": t["status"]} for t in tasks],
    }


__all__ = [
    "handle_session_report",
    "handle_project_reports",
    "handle_context_report",
    "handle_history",
    "handle_work_tracking",
    "handle_work_context",
    "handle_show_last_result",
]
