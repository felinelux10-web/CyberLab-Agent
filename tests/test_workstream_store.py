import sqlite3
from types import SimpleNamespace

import pytest

from lab_v4_dev.memory.conversation_archive import ConversationArchive
from lab_v4_dev.memory.workstream_store import WorkstreamStore


def make_stores():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    database = SimpleNamespace(conn=connection)
    archive = ConversationArchive(database)
    workstreams = WorkstreamStore(database)
    return archive, workstreams


def test_candidate_workstream_is_exact_project_scoped_and_requires_user_confirmation():
    archive, workstreams = make_stores()
    archive.append_exchange(
        session_id="work-session-1",
        exchange_id="work-exchange-1",
        user_text="أريد متابعة إصلاح استرجاع الذاكرة.",
        assistant_text="سأتعامل معه كهدف عمل جارٍ.",
    )

    first_id = workstreams.ensure_candidate_workstream(
        project_key="/projects/cyberlab",
        title="إصلاح استرجاع الذاكرة",
        session_id="work-session-1",
        exchange_id="work-exchange-1",
    )
    first = workstreams.get_workstream(first_id)
    assert first["workstream"]["identity_status"] == "candidate"
    assert first["workstream"]["lifecycle_status"] == "proposed"
    assert first["sessions"][0]["link_status"] == "candidate"

    archive.append_exchange(
        session_id="work-session-2",
        exchange_id="work-exchange-2",
        user_text="تابع نفس العمل الخاص بإصلاح استرجاع الذاكرة.",
        assistant_text="سأربط الجلسة بالعمل السابق بعد تأكيدك.",
    )
    second_id = workstreams.ensure_candidate_workstream(
        project_key="/projects/cyberlab",
        title="إصلاح استرجاع الذاكرة",
        session_id="work-session-2",
        exchange_id="work-exchange-2",
    )
    assert second_id == first_id
    assert workstreams.confirm_workstream(
        workstream_id=first_id,
        session_id="work-session-2",
        exchange_id="work-exchange-2",
    )

    confirmed = workstreams.get_workstream(first_id)
    assert confirmed["workstream"]["identity_status"] == "confirmed"
    assert confirmed["workstream"]["lifecycle_status"] == "active"
    assert len(confirmed["sessions"]) == 2
    assert confirmed["sessions"][1]["link_status"] == "confirmed"


def test_workstream_confirmation_rejects_implicit_or_assistant_only_evidence():
    archive, workstreams = make_stores()
    archive.append_exchange(
        session_id="work-session",
        exchange_id="work-start",
        user_text="أريد إصلاح مسار استرجاع الجلسات.",
        assistant_text="سأراجع المسار.",
    )
    workstream_id = workstreams.ensure_candidate_workstream(
        project_key="/projects/cyberlab",
        title="إصلاح مسار استرجاع الجلسات",
        session_id="work-session",
        exchange_id="work-start",
    )
    archive.append_exchange(
        session_id="work-session",
        exchange_id="work-implicit",
        user_text="أكمل من حيث توقفنا.",
        assistant_text="هذا هو نفس العمل السابق.",
    )
    workstreams.ensure_candidate_workstream(
        project_key="/projects/cyberlab",
        title="إصلاح مسار استرجاع الجلسات",
        session_id="work-session",
        exchange_id="work-implicit",
    )
    with pytest.raises(ValueError, match="explicit user continuity"):
        workstreams.confirm_workstream(
            workstream_id=workstream_id,
            session_id="work-session",
            exchange_id="work-implicit",
        )


def test_task_lifecycle_separates_suggestion_approval_execution_and_testing():
    archive, workstreams = make_stores()
    archive.append_exchange(
        session_id="task-session",
        exchange_id="task-origin",
        user_text="أريد إصلاح استرجاع الذاكرة.",
        assistant_text="سأقترح خطوة تالية.",
    )
    workstream_id = workstreams.ensure_candidate_workstream(
        project_key="/projects/cyberlab",
        title="إصلاح استرجاع الذاكرة",
        session_id="task-session",
        exchange_id="task-origin",
    )
    archive.append_exchange(
        session_id="task-session",
        exchange_id="task-suggestion",
        user_text="ما الخطوة المقترحة؟",
        assistant_text="إضافة اختبار استرجاع محفوظ.",
    )
    task_id = workstreams.create_task(
        workstream_id=workstream_id,
        title="إضافة اختبار استرجاع محفوظ",
        initial_status="suggested",
        actor="assistant",
        session_id="task-session",
        exchange_id="task-suggestion",
    )

    with pytest.raises(ValueError, match="explicit user approval"):
        workstreams.transition_task(
            task_id=task_id,
            to_status="approved",
            actor="assistant",
            session_id="task-session",
            exchange_id="task-suggestion",
        )

    archive.append_exchange(
        session_id="task-session",
        exchange_id="task-approval",
        user_text="أوافق على إضافة اختبار استرجاع محفوظ.",
        assistant_text="تم تسجيل موافقتك.",
    )
    assert workstreams.transition_task(
        task_id=task_id,
        to_status="approved",
        actor="user",
        session_id="task-session",
        exchange_id="task-approval",
    )

    archive.append_exchange(
        session_id="task-session",
        exchange_id="task-start",
        user_text="ابدأ تنفيذ إضافة اختبار استرجاع محفوظ.",
        assistant_text="سأبدأ التنفيذ.",
    )
    assert workstreams.transition_task(
        task_id=task_id,
        to_status="started",
        actor="user",
        session_id="task-session",
        exchange_id="task-start",
    )

    archive.append_exchange(
        session_id="task-session",
        exchange_id="task-complete",
        user_text="نفذت المهمة.",
        assistant_text="تم تنفيذ المهمة بنجاح.",
        metadata={"executed": True, "response_status": "success"},
    )
    assert workstreams.transition_task(
        task_id=task_id,
        to_status="completed",
        actor="assistant",
        session_id="task-session",
        exchange_id="task-complete",
    )

    archive.append_exchange(
        session_id="task-session",
        exchange_id="task-tested",
        user_text="تحققت من الاختبارات.",
        assistant_text="اختبارات المهمة نجحت.",
        metadata={"test_status": "passed", "response_status": "success"},
    )
    assert workstreams.transition_task(
        task_id=task_id,
        to_status="tested",
        actor="assistant",
        session_id="task-session",
        exchange_id="task-tested",
        verification_kind="test",
    )

    state = workstreams.get_workstream(workstream_id)
    assert state["tasks"][0]["lifecycle_status"] == "tested"
    events = archive.conn.execute(
        "SELECT to_status FROM workstream_task_events WHERE task_id=? ORDER BY id",
        (task_id,),
    ).fetchall()
    assert [row["to_status"] for row in events] == [
        "suggested", "approved", "started", "completed", "tested",
    ]


def test_task_cannot_be_marked_completed_without_executed_success_evidence():
    archive, workstreams = make_stores()
    archive.append_exchange(
        session_id="task-fail-session",
        exchange_id="task-fail-origin",
        user_text="أريد إصلاح تنظيف الهاتف.",
        assistant_text="سأراجع الوظيفة.",
    )
    workstream_id = workstreams.ensure_candidate_workstream(
        project_key="/projects/cyberlab",
        title="إصلاح تنظيف الهاتف",
        session_id="task-fail-session",
        exchange_id="task-fail-origin",
    )
    archive.append_exchange(
        session_id="task-fail-session",
        exchange_id="task-fail-suggestion",
        user_text="ما الخطوة؟",
        assistant_text="إضافة اختبار تنظيف مؤكد.",
    )
    task_id = workstreams.create_task(
        workstream_id=workstream_id,
        title="إضافة اختبار تنظيف مؤكد",
        initial_status="suggested",
        actor="assistant",
        session_id="task-fail-session",
        exchange_id="task-fail-suggestion",
    )
    archive.append_exchange(
        session_id="task-fail-session",
        exchange_id="task-fail-approval",
        user_text="أوافق على إضافة اختبار تنظيف مؤكد.",
        assistant_text="تمت الموافقة.",
    )
    workstreams.transition_task(
        task_id=task_id,
        to_status="approved",
        actor="user",
        session_id="task-fail-session",
        exchange_id="task-fail-approval",
    )
    archive.append_exchange(
        session_id="task-fail-session",
        exchange_id="task-fail-start",
        user_text="ابدأ إضافة اختبار تنظيف مؤكد.",
        assistant_text="بدأت.",
    )
    workstreams.transition_task(
        task_id=task_id,
        to_status="started",
        actor="user",
        session_id="task-fail-session",
        exchange_id="task-fail-start",
    )
    archive.append_exchange(
        session_id="task-fail-session",
        exchange_id="task-fail-result",
        user_text="هل انتهيت؟",
        assistant_text="قد تكون المهمة جاهزة.",
        metadata={"response_status": "success", "executed": False},
    )
    with pytest.raises(ValueError, match="successful executed result"):
        workstreams.transition_task(
            task_id=task_id,
            to_status="completed",
            actor="assistant",
            session_id="task-fail-session",
            exchange_id="task-fail-result",
        )



def test_execution_checkpoint_link_keeps_raw_request_without_polluting_dialogue_messages():
    archive, workstreams = make_stores()
    workstream_id = workstreams.ensure_candidate_workstream(
        project_key="/projects/cyberlab",
        title="اختبارات استرجاع الذاكرة",
        session_id="dialogue-session-for-execution",
        exchange_id="execution-request-1",
        work_checkpoint_session_id="work-checkpoint-1",
        source_text="شغل اختبارات استرجاع الذاكرة على الفرع التجريبي.",
        source_kind="work_checkpoint_request",
    )

    state = workstreams.get_workstream(workstream_id)
    link = state["sessions"][0]
    assert link["work_checkpoint_session_id"] == "work-checkpoint-1"
    assert link["evidence_message_id"] is None
    assert link["evidence_kind"] == "work_checkpoint_request"
    assert link["evidence_text"] == "شغل اختبارات استرجاع الذاكرة على الفرع التجريبي."
    assert archive.conn.execute(
        "SELECT COUNT(*) FROM conversation_messages"
    ).fetchone()[0] == 0



def test_confirmed_workstream_continuity_propagates_only_within_same_session():
    archive, workstreams = make_stores()
    archive.append_exchange(
        session_id="same-session",
        exchange_id="first-link",
        user_text="أريد متابعة إصلاح استرجاع الذاكرة.",
        assistant_text="سجلت الهدف.",
    )
    workstream_id = workstreams.ensure_candidate_workstream(
        project_key="/projects/cyberlab",
        title="إصلاح استرجاع الذاكرة",
        session_id="same-session",
        exchange_id="first-link",
    )
    archive.append_exchange(
        session_id="same-session",
        exchange_id="explicit-continuation",
        user_text="تابع نفس العمل.",
        assistant_text="سأستعيد نقطة العمل.",
    )
    workstreams.ensure_candidate_workstream(
        project_key="/projects/cyberlab",
        title="إصلاح استرجاع الذاكرة",
        session_id="same-session",
        exchange_id="explicit-continuation",
    )
    workstreams.confirm_workstream(
        workstream_id=workstream_id,
        session_id="same-session",
        exchange_id="explicit-continuation",
    )

    workstreams.ensure_candidate_workstream(
        project_key="/projects/cyberlab",
        title="إصلاح استرجاع الذاكرة",
        session_id="same-session",
        exchange_id="execution-follow-up",
        source_text="شغلت اختبارات استرجاع الذاكرة.",
        source_kind="work_checkpoint_request",
    )
    workstreams.ensure_candidate_workstream(
        project_key="/projects/cyberlab",
        title="إصلاح استرجاع الذاكرة",
        session_id="another-session",
        exchange_id="new-session-execution",
        source_text="شغلت اختبارات استرجاع الذاكرة.",
        source_kind="work_checkpoint_request",
    )

    state = workstreams.get_workstream(workstream_id)
    links = {item["exchange_id"]: item["link_status"] for item in state["sessions"]}
    assert links["execution-follow-up"] == "confirmed"
    assert links["new-session-execution"] == "candidate"



def test_task_completion_and_testing_can_be_proven_by_saved_work_checkpoints(monkeypatch):
    from lab_v4_dev.memory import session_state

    archive, workstreams = make_stores()
    archive.append_exchange(
        session_id="checkpoint-task-session",
        exchange_id="checkpoint-task-origin",
        user_text="أريد متابعة اختبارات الاسترجاع.",
        assistant_text="سأقترح تشغيل اختبار استرجاع محفوظ.",
    )
    workstream_id = workstreams.ensure_candidate_workstream(
        project_key="/projects/cyberlab",
        title="اختبارات الاسترجاع",
        session_id="checkpoint-task-session",
        exchange_id="checkpoint-task-origin",
    )
    archive.append_exchange(
        session_id="checkpoint-task-session",
        exchange_id="checkpoint-task-suggestion",
        user_text="ما الخطوة المقترحة؟",
        assistant_text="تشغيل اختبار استرجاع محفوظ.",
    )
    task_id = workstreams.create_task(
        workstream_id=workstream_id,
        title="تشغيل اختبار استرجاع محفوظ",
        initial_status="suggested",
        actor="assistant",
        session_id="checkpoint-task-session",
        exchange_id="checkpoint-task-suggestion",
    )
    archive.append_exchange(
        session_id="checkpoint-task-session",
        exchange_id="checkpoint-task-approval",
        user_text="أوافق على تشغيل اختبار استرجاع محفوظ.",
        assistant_text="تم تسجيل الموافقة.",
    )
    workstreams.transition_task(
        task_id=task_id,
        to_status="approved",
        actor="user",
        session_id="checkpoint-task-session",
        exchange_id="checkpoint-task-approval",
    )
    archive.append_exchange(
        session_id="checkpoint-task-session",
        exchange_id="checkpoint-task-start",
        user_text="ابدأ تشغيل اختبار استرجاع محفوظ.",
        assistant_text="بدأ التنفيذ.",
    )
    workstreams.transition_task(
        task_id=task_id,
        to_status="started",
        actor="user",
        session_id="checkpoint-task-session",
        exchange_id="checkpoint-task-start",
    )

    checkpoints = {
        "checkpoint-completed": {
            "session_id": "checkpoint-completed",
            "session_type": "work",
            "context_state": {
                "last_result": {"executed": True, "status": "success"}
            },
        },
        "checkpoint-tested": {
            "session_id": "checkpoint-tested",
            "session_type": "work",
            "context_state": {
                "last_result": {
                    "executed": True,
                    "status": "success",
                    "test_status": "passed",
                }
            },
        },
    }
    monkeypatch.setattr(
        session_state,
        "get_session_by_id",
        lambda session_id: checkpoints.get(session_id),
    )

    assert workstreams.transition_task_from_checkpoint(
        task_id=task_id,
        to_status="completed",
        work_checkpoint_session_id="checkpoint-completed",
    )
    assert workstreams.transition_task_from_checkpoint(
        task_id=task_id,
        to_status="tested",
        work_checkpoint_session_id="checkpoint-tested",
        verification_kind="test",
    )

    state = workstreams.get_workstream(workstream_id)
    assert state["tasks"][0]["lifecycle_status"] == "tested"
    checkpoint_events = [
        event for event in state["task_events"]
        if event["evidence_kind"] == "work_checkpoint"
    ]
    assert [event["to_status"] for event in checkpoint_events] == [
        "completed", "tested",
    ]
    assert all(event["evidence_message_id"] is None for event in checkpoint_events)
    assert checkpoint_events[0]["work_checkpoint_session_id"] == "checkpoint-completed"



def test_early_workstream_schema_migrates_without_losing_links_or_task_events():
    import hashlib
    from lab_v4_dev.memory.topic_identity import normalize_topic_label

    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    database = SimpleNamespace(conn=connection)
    archive = ConversationArchive(database)
    archive.append_exchange(
        session_id="legacy-work-session",
        exchange_id="legacy-work-exchange",
        user_text="أريد متابعة إصلاح الذاكرة.",
        assistant_text="سجلت الهدف.",
    )
    evidence_id = connection.execute(
        """SELECT id FROM conversation_messages
           WHERE session_id=? AND exchange_id=? AND speaker='user'""",
        ("legacy-work-session", "legacy-work-exchange"),
    ).fetchone()["id"]
    project_key = "/projects/legacy-cyberlab"
    title = "إصلاح الذاكرة"
    normalized = normalize_topic_label(title)
    digest = hashlib.sha256(
        (project_key + chr(0) + normalized).encode("utf-8")
    ).hexdigest()[:24]
    workstream_id = f"workstream_{digest}"

    connection.executescript("""
        CREATE TABLE workstreams (
            workstream_id TEXT PRIMARY KEY,
            project_key TEXT NOT NULL,
            normalized_key TEXT NOT NULL,
            canonical_label TEXT NOT NULL,
            identity_status TEXT NOT NULL,
            lifecycle_status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(project_key,normalized_key)
        );
        CREATE TABLE workstream_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workstream_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            exchange_id TEXT NOT NULL,
            evidence_message_id INTEGER NOT NULL,
            link_status TEXT NOT NULL,
            confidence REAL NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(workstream_id,session_id,exchange_id)
        );
        CREATE TABLE workstream_tasks (
            task_id TEXT PRIMARY KEY,
            workstream_id TEXT NOT NULL,
            canonical_label TEXT NOT NULL,
            lifecycle_status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE workstream_task_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id TEXT NOT NULL,
            from_status TEXT,
            to_status TEXT NOT NULL,
            actor TEXT NOT NULL,
            session_id TEXT NOT NULL,
            exchange_id TEXT NOT NULL,
            evidence_message_id INTEGER NOT NULL,
            verification_kind TEXT,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            UNIQUE(task_id,to_status,session_id,exchange_id)
        );
    """)
    connection.execute(
        """INSERT INTO workstreams VALUES (?,?,?,?,?,?,?,?)""",
        (
            workstream_id, project_key, normalized, title, "candidate",
            "proposed", "2026-12-01", "2026-12-01",
        ),
    )
    connection.execute(
        """INSERT INTO workstream_sessions
           (workstream_id,session_id,exchange_id,evidence_message_id,
            link_status,confidence,created_at)
           VALUES (?,?,?,?,?,?,?)""",
        (
            workstream_id, "legacy-work-session", "legacy-work-exchange",
            evidence_id, "candidate", 0.65, "2026-12-01",
        ),
    )
    connection.execute(
        "INSERT INTO workstream_tasks VALUES (?,?,?,?,?,?)",
        (
            "legacy-task", workstream_id, "اختبار الذاكرة",
            "suggested", "2026-12-01", "2026-12-01",
        ),
    )
    connection.execute(
        """INSERT INTO workstream_task_events
           (task_id,from_status,to_status,actor,session_id,exchange_id,
            evidence_message_id,notes,created_at)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (
            "legacy-task", None, "suggested", "assistant",
            "legacy-work-session", "legacy-work-exchange",
            evidence_id, "legacy event", "2026-12-01",
        ),
    )
    connection.commit()

    workstreams = WorkstreamStore(database)
    session_columns = {
        row["name"]: row for row in connection.execute(
            "PRAGMA table_info(workstream_sessions)"
        ).fetchall()
    }
    event_columns = {
        row["name"]: row for row in connection.execute(
            "PRAGMA table_info(workstream_task_events)"
        ).fetchall()
    }
    assert session_columns["evidence_message_id"]["notnull"] == 0
    assert event_columns["evidence_message_id"]["notnull"] == 0
    assert "work_checkpoint_session_id" in session_columns
    assert "evidence_kind" in session_columns
    assert "work_checkpoint_session_id" in event_columns
    assert "evidence_kind" in event_columns
    assert connection.execute(
        "SELECT COUNT(*) FROM workstream_sessions WHERE workstream_id=?",
        (workstream_id,),
    ).fetchone()[0] == 1
    assert connection.execute(
        "SELECT COUNT(*) FROM workstream_task_events WHERE task_id='legacy-task'"
    ).fetchone()[0] == 1

    workstreams.ensure_candidate_workstream(
        project_key=project_key,
        title=title,
        session_id="new-work-session",
        exchange_id="checkpoint-only-link",
        source_text="شغلت اختبار الذاكرة.",
        source_kind="work_checkpoint_request",
    )
    assert connection.execute(
        """SELECT evidence_message_id,evidence_kind FROM workstream_sessions
           WHERE session_id='new-work-session'"""
    ).fetchone()["evidence_message_id"] is None



def test_failed_work_checkpoint_records_failure_without_promoting_completion(monkeypatch):
    from lab_v4_dev.memory import session_state

    archive, workstreams = make_stores()
    archive.append_exchange(
        session_id="failed-task-session",
        exchange_id="failed-task-origin",
        user_text="أريد إصلاح مسار تنظيف الهاتف.",
        assistant_text="سأقترح فحص مسار التنظيف.",
    )
    workstream_id = workstreams.ensure_candidate_workstream(
        project_key="/projects/cyberlab",
        title="إصلاح مسار تنظيف الهاتف",
        session_id="failed-task-session",
        exchange_id="failed-task-origin",
    )
    archive.append_exchange(
        session_id="failed-task-session",
        exchange_id="failed-task-suggestion",
        user_text="ما الخطوة؟",
        assistant_text="إضافة اختبار تنظيف مؤكد.",
    )
    task_id = workstreams.create_task(
        workstream_id=workstream_id,
        title="إضافة اختبار تنظيف مؤكد",
        initial_status="suggested",
        actor="assistant",
        session_id="failed-task-session",
        exchange_id="failed-task-suggestion",
    )
    archive.append_exchange(
        session_id="failed-task-session",
        exchange_id="failed-task-approval",
        user_text="أوافق على إضافة اختبار تنظيف مؤكد.",
        assistant_text="تمت الموافقة.",
    )
    workstreams.transition_task(
        task_id=task_id,
        to_status="approved",
        actor="user",
        session_id="failed-task-session",
        exchange_id="failed-task-approval",
    )
    archive.append_exchange(
        session_id="failed-task-session",
        exchange_id="failed-task-start",
        user_text="ابدأ إضافة اختبار تنظيف مؤكد.",
        assistant_text="بدأ التنفيذ.",
    )
    workstreams.transition_task(
        task_id=task_id,
        to_status="started",
        actor="user",
        session_id="failed-task-session",
        exchange_id="failed-task-start",
    )
    monkeypatch.setattr(
        session_state,
        "get_session_by_id",
        lambda session_id: {
            "session_id": session_id,
            "session_type": "work",
            "context_state": {
                "last_result": {
                    "executed": True,
                    "status": "failed",
                    "response_failed": True,
                }
            },
        },
    )

    with pytest.raises(ValueError, match="successful executed result"):
        workstreams.transition_task_from_checkpoint(
            task_id=task_id,
            to_status="completed",
            work_checkpoint_session_id="failed-work-checkpoint",
        )
    assert workstreams.transition_task_from_checkpoint(
        task_id=task_id,
        to_status="failed",
        work_checkpoint_session_id="failed-work-checkpoint",
    )
    state = workstreams.get_workstream(workstream_id)
    assert state["tasks"][0]["lifecycle_status"] == "failed"



def test_task_approval_requires_the_user_to_name_the_specific_suggestion():
    archive, workstreams = make_stores()
    archive.append_exchange(
        session_id="named-approval-session",
        exchange_id="named-approval-origin",
        user_text="أريد إصلاح استرجاع الذاكرة.",
        assistant_text="سأقترح إضافة اختبار استرجاع محفوظ.",
    )
    workstream_id = workstreams.ensure_candidate_workstream(
        project_key="/projects/cyberlab",
        title="إصلاح استرجاع الذاكرة",
        session_id="named-approval-session",
        exchange_id="named-approval-origin",
    )
    archive.append_exchange(
        session_id="named-approval-session",
        exchange_id="named-approval-suggestion",
        user_text="ما الاقتراح؟",
        assistant_text="إضافة اختبار استرجاع محفوظ.",
    )
    task_id = workstreams.create_task(
        workstream_id=workstream_id,
        title="إضافة اختبار استرجاع محفوظ",
        initial_status="suggested",
        actor="assistant",
        session_id="named-approval-session",
        exchange_id="named-approval-suggestion",
    )
    archive.append_exchange(
        session_id="named-approval-session",
        exchange_id="named-approval-vague",
        user_text="أوافق على ذلك.",
        assistant_text="تم.",
    )

    with pytest.raises(ValueError, match="naming the task"):
        workstreams.transition_task(
            task_id=task_id,
            to_status="approved",
            actor="user",
            session_id="named-approval-session",
            exchange_id="named-approval-vague",
        )
