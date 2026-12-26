import sqlite3
from types import SimpleNamespace

from lab_v4_dev.context.context_store import ContextStore
from lab_v4_dev.conversation.conversation_manager import ConversationManager
from lab_v4_dev.conversation.dialogue_memory import DialogueMemory
from lab_v4_dev.core.orchestrator_handlers.sessions import handle_session_restore
from lab_v4_dev.intent.intents import Intent
from lab_v4_dev.memory import db as memory_db
from lab_v4_dev.memory.session_state import _attach_sqlite_dialogue_transcript, session_route_contract


def test_session_route_contract_distinguishes_reopen_view_and_topic_search():
    reopen = session_route_contract("استرجع الجلسة المحفوظة رقم 70")
    assert reopen["kind"] == "number"
    assert reopen["number"] == 70
    assert reopen["operation"] == "reopen"

    view = session_route_contract("اعرض ملخص الجلسة المحفوظة رقم 70")
    assert view["kind"] == "number"
    assert view["operation"] == "view"

    search = session_route_contract("استرجع موضوع الفن التشكيلي")
    assert search["kind"] == "search"
    assert search["operation"] == "search_topic"

    capability = session_route_contract("هل تستطيع استرجاع الجلسة رقم 70؟")
    assert capability.get("operation") != "reopen"

    mobile_typo = session_route_contract("غصترجع الجلسة المحفوضة رقم 70")
    assert mobile_typo["kind"] == "number"
    assert mobile_typo["operation"] == "reopen"


def test_explicit_reopen_loads_the_selected_dialogue_snapshot(monkeypatch):
    from lab_v4_dev.memory import session_state

    session_id = "saved-dialogue-reopen-70"
    saved = {
        "session_id": session_id,
        "session_type": "dialogue",
        "title": "الفن التشكيلي والنحت البارز",
        "dialogue_state": {
            "session_id": session_id,
            "last_topic": "النحت البارز",
            "transcript_archive": [],
            "exchange_archive": [],
        },
    }
    monkeypatch.setattr(session_state, "get_session_index", lambda: [saved])
    monkeypatch.setattr(session_state, "get_session_by_number", lambda number: saved if number == 1 else {})
    monkeypatch.setattr(session_state, "get_session_by_id", lambda wanted: saved if wanted == session_id else {})
    monkeypatch.setattr(session_state, "build_session_restore_summary", lambda *_a, **_k: "نقطة التوقف: النحت البارز")
    monkeypatch.setattr(session_state, "recoverable_work_checkpoint", lambda _record: None)

    restored = []
    services = SimpleNamespace(
        restore_session_snapshot=lambda record: restored.append(record["session_id"]) or True,
        restore_session_context=lambda: False,
    )
    orchestrator = SimpleNamespace(services=services)
    request = "استرجع الجلسة المحفوظة رقم 1"
    selector = session_route_contract(request)

    result = handle_session_restore(
        orchestrator,
        Intent.SESSION_RESTORE,
        raw=request,
        session_selector=selector,
    )

    assert restored == [session_id]
    assert result["context_action"] == "restore"
    assert result["context_restored"] is True
    assert result["session_id"] == session_id


def test_legacy_json_and_sqlite_transcript_merge_by_exchange_sequence(tmp_path, monkeypatch):
    database_path = tmp_path / "archive.db"
    connection = sqlite3.connect(database_path)
    connection.execute(
        """CREATE TABLE conversation_messages (
            id INTEGER PRIMARY KEY,
            session_id TEXT,
            exchange_id TEXT,
            exchange_index INTEGER,
            speaker TEXT,
            content TEXT,
            source TEXT,
            intent TEXT,
            topic TEXT,
            metadata_json TEXT,
            created_at TEXT
        )"""
    )
    connection.executemany(
        """INSERT INTO conversation_messages
           (session_id,exchange_id,exchange_index,speaker,content,source,intent,
            topic,metadata_json,created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        [
            ("legacy-70", "sqlite-exchange-2", 2, "user", "استخدمت الصباغة المائية.", "conversation",
             "personal_chat", "النحت البارز", "{}", "2026-12-01T10:02:00"),
            ("legacy-70", "sqlite-exchange-2", 2, "assistant", "نناقش طبقة الحماية الشفافة.", "conversation",
             "personal_chat", "النحت البارز", "{}", "2026-12-01T10:02:00"),
        ],
    )
    connection.commit()
    connection.close()
    monkeypatch.setattr(memory_db, "DB_PATH", str(database_path))

    record = {
        "session_id": "legacy-70",
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": "legacy-70",
            "transcript_archive": [
                {
                    "session_id": "legacy-70",
                    "exchange_index": 1,
                    "user": "بدأنا مشروع النحت البارز.",
                    "assistant": "ناقشنا تشكيل الجبس.",
                },
                {
                    "session_id": "legacy-70",
                    "exchange_index": 2,
                    "user": "استخدمت الصباغة المائية.",
                    "assistant": "نناقش طبقة الحماية الشفافة.",
                },
            ],
        },
    }

    merged = _attach_sqlite_dialogue_transcript(record, "legacy-70")
    transcript = merged["dialogue_state"]["transcript_archive"]

    assert len(transcript) == 2
    assert [item["exchange_index"] for item in transcript] == [1, 2]
    assert transcript[1]["exchange_id"] == "sqlite-exchange-2"
    assert transcript[1]["user"] == "استخدمت الصباغة المائية."


def test_saved_dialogue_continuation_reopens_and_appends_to_original_identity(monkeypatch):
    import lab_v4_dev.conversation.conversation_manager as manager_module
    from lab_v4_dev.memory import session_state

    session_id = "saved-dialogue-continuation-42"
    transcript = [
        {
            "session_id": session_id,
            "exchange_id": f"{session_id}:1",
            "exchange_index": 1,
            "timestamp": "2026-12-01T10:00:00",
            "user": "ناقشنا الفن التشكيلي.",
            "assistant": "انتقلنا إلى النحت البارز.",
            "target": "الفن التشكيلي",
            "context_kind": "dialogue",
            "conversation_domain": "general",
            "intent": "personal_chat",
        },
        {
            "session_id": session_id,
            "exchange_id": f"{session_id}:2",
            "exchange_index": 2,
            "timestamp": "2026-12-01T10:01:00",
            "user": "استخدمت الجبس والصباغة المائية.",
            "assistant": "يمكننا متابعة طبقة الحماية النهائية.",
            "target": "النحت البارز",
            "context_kind": "dialogue",
            "conversation_domain": "general",
            "intent": "personal_chat",
        },
    ]
    saved = {
        "session_id": session_id,
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": session_id,
            "last_topic": "النحت البارز",
            "transcript_archive": transcript,
            "exchange_archive": transcript,
            "exchange_sequence": 2,
            "history": [],
        },
    }
    monkeypatch.setattr(session_state, "get_session_by_id", lambda wanted: saved if wanted == session_id else {})
    monkeypatch.setattr(
        manager_module,
        "answer_local_response",
        lambda *_a, **_k: {
            "status": "success",
            "text": "نكمل من طبقة الحماية النهائية.",
            "source": "test_local",
        },
    )

    memory = DialogueMemory(ContextStore())
    manager = ConversationManager(
        SimpleNamespace(context=memory.context),
        memory,
    )
    result = manager._continue_saved_dialogue(
        "أكمل الحديث من آخر نقطة",
        session_id,
    )

    snapshot = memory.snapshot()
    assert result["status"] == "success"
    assert result["session_id"] == session_id
    assert result["context_action"] == "reopen_and_continue"
    assert snapshot["session_id"] == session_id
    assert snapshot["active_restored_session_id"] == session_id
    assert snapshot["exchange_archive"][-1]["session_id"] == session_id
    assert snapshot["exchange_archive"][-1]["exchange_index"] == 3
    assert snapshot["exchange_archive"][-1]["user"] == "أكمل الحديث من آخر نقطة"
    assert snapshot["exchange_archive"][-1]["assistant"] == "نكمل من طبقة الحماية النهائية."



def test_sqlite_transcript_merge_accepts_proven_nested_dialogue_identity(tmp_path, monkeypatch):
    database_path = tmp_path / "nested-archive.db"
    connection = sqlite3.connect(database_path)
    connection.execute(
        """CREATE TABLE conversation_messages (
            id INTEGER PRIMARY KEY,
            session_id TEXT,
            exchange_id TEXT,
            exchange_index INTEGER,
            speaker TEXT,
            content TEXT,
            source TEXT,
            intent TEXT,
            topic TEXT,
            metadata_json TEXT,
            created_at TEXT
        )"""
    )
    connection.executemany(
        """INSERT INTO conversation_messages
           (session_id,exchange_id,exchange_index,speaker,content,source,intent,
            topic,metadata_json,created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        [
            ("dialogue-inner", "inner-exchange-1", 1, "user", "تفصيل من SQLite.", "conversation",
             "personal_chat", "النحت البارز", "{}", "2026-12-02T10:00:00"),
            ("dialogue-inner", "inner-exchange-1", 1, "assistant", "رد محفوظ من SQLite.", "conversation",
             "personal_chat", "النحت البارز", "{}", "2026-12-02T10:00:00"),
        ],
    )
    connection.commit()
    connection.close()
    monkeypatch.setattr(memory_db, "DB_PATH", str(database_path))

    record = {
        "session_id": "checkpoint-outer",
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": "dialogue-inner",
            "transcript_archive": [{
                "session_id": "dialogue-inner",
                "exchange_index": 1,
                "user": "تفصيل من SQLite.",
                "assistant": "رد محفوظ من SQLite.",
                "context_kind": "dialogue",
                "conversation_domain": "general",
            }],
        },
    }
    merged = _attach_sqlite_dialogue_transcript(record, "checkpoint-outer")
    transcript = merged["dialogue_state"]["transcript_archive"]

    assert merged["session_id"] == "checkpoint-outer"
    assert merged["dialogue_state"]["session_id"] == "dialogue-inner"
    assert len(transcript) == 1
    assert transcript[0]["exchange_id"] == "inner-exchange-1"


def test_saved_dialogue_search_uses_proven_nested_dialogue_identity(monkeypatch):
    from lab_v4_dev.memory import session_state

    record = {
        "session_id": "checkpoint-outer",
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": "dialogue-inner",
            "transcript_archive": [{
                "session_id": "dialogue-inner",
                "exchange_index": 1,
                "user": "ناقشنا طبقة الحماية الشفافة.",
                "assistant": "هذه معلومة محفوظة داخل الجلسة.",
                "context_kind": "dialogue",
                "conversation_domain": "general",
                "intent": "personal_chat",
            }],
        },
    }
    loaded_ids = []
    monkeypatch.setattr(session_state, "_load_session_detail", lambda _sid: record)
    def load_sqlite(wanted):
        loaded_ids.append(wanted)
        return [{
            "session_id": wanted,
            "exchange_id": "inner-exchange-2",
            "exchange_index": 2,
            "user": "تفصيل آخر من الأرشيف الداخلي.",
            "assistant": "رد آخر محفوظ.",
            "context_kind": "dialogue",
            "conversation_domain": "general",
            "intent": "personal_chat",
        }]
    monkeypatch.setattr(session_state, "_load_sqlite_dialogue_exchanges", load_sqlite)

    content = session_state._saved_dialogue_search_content({
        "session_id": "checkpoint-outer",
        "session_type": "dialogue",
    })

    assert loaded_ids == ["dialogue-inner"]
    assert any("تفصيل آخر من الأرشيف الداخلي" in item for item in content)
