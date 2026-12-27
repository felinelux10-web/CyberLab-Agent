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

    natural_topic = session_route_contract(
        "أريد استرجاع الجلسة المحفوظة الخاصة بالفن التشكيلي والنحت البارز "
        "ونكمل نقاشنا من آخر نقطة توقفنا فيها"
    )
    assert natural_topic["kind"] == "search"
    assert natural_topic["query"] == "الفن التشكيلي والنحت البارز"
    assert natural_topic["operation"] == "search_topic"
    assert natural_topic["on_selection"] == "reopen"

    current_conversation_meta = session_route_contract(
        "هل عرضت أنت تقرير الجلسة المحفوظة رقم 70 هنا في هذه الجلسة؟"
    )
    assert current_conversation_meta["kind"] == "reference"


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



def test_append_only_merge_reconciles_legacy_rows_when_sequence_is_added():
    from lab_v4_dev.memory.session_state import _merge_append_only_dialogue_archive

    session_id = "legacy-append-only"
    timestamp = "2026-12-03T10:00:00"
    legacy = [{
        "session_id": session_id,
        "timestamp": timestamp,
        "user": "ناقشنا طبقة الحماية.",
        "assistant": "توقفنا عند اختيار الورنيش.",
        "target": "النحت البارز",
    }]
    current = [{
        "session_id": session_id,
        "exchange_id": "canonical-exchange-1",
        "exchange_index": 1,
        "timestamp": timestamp,
        "user": "ناقشنا طبقة الحماية.",
        "assistant": "توقفنا عند اختيار الورنيش.",
        "target": "النحت البارز",
    }]

    merged = _merge_append_only_dialogue_archive(legacy, current)

    assert len(merged) == 1
    assert merged[0]["exchange_id"] == "canonical-exchange-1"
    assert merged[0]["exchange_index"] == 1


def test_append_only_merge_keeps_repeated_identical_turns_at_different_times():
    from lab_v4_dev.memory.session_state import _merge_append_only_dialogue_archive

    session_id = "repeated-append-only"
    legacy = [
        {
            "session_id": session_id,
            "timestamp": "2026-12-03T10:00:00",
            "user": "نعم، أكمل.",
            "assistant": "حسنًا.",
        },
        {
            "session_id": session_id,
            "timestamp": "2026-12-03T10:05:00",
            "user": "نعم، أكمل.",
            "assistant": "حسنًا.",
        },
    ]
    current = [
        {
            "session_id": session_id,
            "exchange_id": f"canonical-{index}",
            "exchange_index": index,
            "timestamp": f"2026-12-03T10:{(index - 1) * 5:02d}:00",
            "user": "نعم، أكمل.",
            "assistant": "حسنًا.",
        }
        for index in (1, 2)
    ]

    merged = _merge_append_only_dialogue_archive(legacy, current)

    assert len(merged) == 2
    assert [item["exchange_index"] for item in merged] == [1, 2]


def test_dialogue_checkpoint_save_preserves_outer_and_nested_identity(monkeypatch):
    from lab_v4_dev.memory import session_state

    outer_id = "checkpoint-outer-save"
    inner_id = "dialogue-inner-save"
    old_exchange = {
        "session_id": inner_id,
        "exchange_id": "inner-save-1",
        "exchange_index": 1,
        "timestamp": "2026-12-04T10:00:00",
        "user": "بدأنا مشروع النحت.",
        "assistant": "توقفنا عند طبقة الحماية.",
        "target": "النحت البارز",
        "context_kind": "dialogue",
        "conversation_domain": "general",
        "intent": "personal_chat",
    }
    saved_record = {
        "session_id": outer_id,
        "session_type": "dialogue",
        "created_at": "2026-12-04T09:00:00",
        "dialogue_state": {
            "session_id": inner_id,
            "last_topic": "النحت البارز",
            "transcript_archive": [old_exchange],
            "exchange_archive": [old_exchange],
            "exchange_sequence": 1,
        },
    }
    monkeypatch.setattr(session_state, "get_session_index", lambda: [saved_record])
    monkeypatch.setattr(session_state, "load_session", lambda: {})
    monkeypatch.setattr(
        session_state,
        "get_session_by_id",
        lambda wanted: saved_record if wanted == outer_id else {},
    )
    monkeypatch.setattr(session_state, "_write_session_detail", lambda _record: None)
    monkeypatch.setattr(session_state, "_append_recent_archive", lambda _record: None)
    monkeypatch.setattr(session_state, "_enrich_session_fields", lambda _record: None)

    state = {
        "session_id": inner_id,
        "active_restored_session_id": inner_id,
        "active_restored_topic": "النحت البارز",
        "active_restored_checkpoint_id": outer_id,
        "last_topic": "النحت البارز",
        "exchange_sequence": 2,
        "history": [],
        "exchange_archive": [
            old_exchange,
            {
                "session_id": inner_id,
                "exchange_id": "inner-save-2",
                "exchange_index": 2,
                "timestamp": "2026-12-04T10:01:00",
                "user": "أكمل من النقطة السابقة.",
                "assistant": "نواصل من طبقة الحماية.",
                "target": "النحت البارز",
                "context_kind": "dialogue",
                "conversation_domain": "general",
                "intent": "personal_chat",
            },
        ],
        "failed_exchange_archive": [],
    }

    result = session_state.save_dialogue_checkpoint(dialogue_state=state)

    assert result["session_id"] == outer_id
    assert result["dialogue_state"]["session_id"] == inner_id
    assert len(result["dialogue_state"]["transcript_archive"]) == 2
    assert result["dialogue_state"]["transcript_archive"][-1]["exchange_id"] == "inner-save-2"



def test_agent_restore_tracks_outer_checkpoint_identity():
    from lab_v4_dev.core.agent import Agent

    outer_id = "outer-checkpoint-agent"
    inner_id = "inner-dialogue-agent"
    memory = DialogueMemory(ContextStore())
    agent = Agent.__new__(Agent)
    agent.dialogue_memory = memory
    agent.context = None
    agent._pending_session = None
    saved = {
        "session_id": outer_id,
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": inner_id,
            "last_topic": "النحت البارز",
            "transcript_archive": [{
                "session_id": inner_id,
                "exchange_index": 1,
                "user": "ناقشنا النحت البارز.",
                "assistant": "توقفنا عند طبقة الحماية.",
                "context_kind": "dialogue",
                "conversation_domain": "general",
            }],
        },
    }

    assert agent.restore_session_snapshot(saved) is True
    snapshot = memory.snapshot()
    assert snapshot["session_id"] == inner_id
    assert snapshot["active_restored_session_id"] == inner_id
    assert snapshot["active_restored_checkpoint_id"] == outer_id



def test_clear_restored_reference_keeps_checkpoint_persistence_anchor():
    memory = DialogueMemory(ContextStore())
    assert memory.restore_snapshot(
        {
            "session_id": "dialogue-inner-clear",
            "last_topic": "النحت البارز",
            "exchange_archive": [],
        },
        checkpoint_session_id="checkpoint-outer-clear",
    )
    memory.clear_restored_session()
    snapshot = memory.snapshot()

    assert snapshot["active_restored_session_id"] is None
    assert snapshot["active_restored_topic"] is None
    assert snapshot["active_restored_checkpoint_id"] == "checkpoint-outer-clear"



def test_reopened_dialogue_continuation_is_archived_but_report_is_read_only():
    from lab_v4_dev.core.agent import _should_archive_dialogue_exchange

    assert _should_archive_dialogue_exchange(
        "L-SESSION",
        {"context_action": "reopen_and_continue"},
    )
    assert _should_archive_dialogue_exchange(
        "L-SESSION",
        {"confirm_workstream_id": "workstream-1"},
    )
    assert not _should_archive_dialogue_exchange(
        "L-SESSION",
        {"context_action": "restore"},
    )
    assert not _should_archive_dialogue_exchange(
        "L-SESSION",
        {"output_kind": "summary"},
    )


def test_topic_search_keeps_reopen_intent_pending_until_user_selects(monkeypatch):
    from lab_v4_dev.core.orchestrator_handlers.sessions import handle_session_restore
    from lab_v4_dev.memory import dialogue_knowledge, retrieval_contracts, session_state

    saved_id = "saved-topic-candidate-70"
    saved = {
        "session_id": saved_id,
        "session_type": "dialogue",
        "title": "الفن التشكيلي والنحت البارز",
        "summary": "جلسة عن النحت البارز.",
        "dialogue_state": {
            "session_id": saved_id,
            "last_topic": "النحت البارز",
            "transcript_archive": [],
        },
    }
    memory = SimpleNamespace(
        state=SimpleNamespace(session_id="live-dialogue", pending_clarification=None)
    )
    orchestrator = SimpleNamespace(
        services=SimpleNamespace(
            dialogue_memory=memory,
            restore_session_snapshot=lambda *_a, **_k: (_ for _ in ()).throw(
                AssertionError("topic search must not activate a session")
            ),
        ),
        agent=SimpleNamespace(memory=SimpleNamespace(conversations=None)),
    )
    candidate_hit = SimpleNamespace(metadata={
        "session_id": saved_id,
        "match_score": 0.93,
        "title": saved["title"],
        "summary": saved["summary"],
    })
    evidence_hit = SimpleNamespace(metadata={
        "session_id": saved_id,
        "exchange_id": "saved-topic-exchange-1",
        "user": "ناقشنا تشكيل الجبس في النحت البارز.",
        "assistant": "توقفنا عند طبقة الحماية النهائية.",
        "matched_terms": ["النحت البارز", "الجبس"],
    })
    monkeypatch.setattr(
        retrieval_contracts,
        "search_saved_sessions",
        lambda *_a, **_k: SimpleNamespace(hits=[candidate_hit]),
    )
    monkeypatch.setattr(
        retrieval_contracts,
        "retrieve_dialogue_evidence",
        lambda *_a, **_k: SimpleNamespace(hits=[evidence_hit]),
    )
    monkeypatch.setattr(
        dialogue_knowledge,
        "retrieve_completed_dialogue_exchanges",
        lambda _record: ("", []),
    )
    monkeypatch.setattr(session_state, "get_session_index", lambda: [saved])
    monkeypatch.setattr(
        session_state,
        "get_session_by_id",
        lambda wanted: saved if wanted == saved_id else {},
    )

    result = handle_session_restore(
        orchestrator,
        Intent.SESSION_RESTORE,
        raw="أريد استرجاع الجلسة المحفوظة الخاصة بالفن التشكيلي والنحت البارز",
        session_selector={
            "kind": "search",
            "query": "الفن التشكيلي والنحت البارز",
            "report_mode": "summary",
            "output_kind": "summary",
            "operation": "search_topic",
            "on_selection": "reopen",
        },
    )

    assert result["status"] == "needs_clarification"
    assert memory.state.pending_clarification["kind"] == "saved_session_choice"
    assert memory.state.pending_clarification["on_selection"] == "reopen"
    assert memory.state.pending_clarification["candidates"][0]["session_id"] == saved_id



def test_misspelled_saved_session_questions_are_control_not_semantic_topics():
    from lab_v4_dev.memory.session_state import (
        _dialogue_exchange_insights,
        _dialogue_exchange_subject,
        _is_dialogue_control_text,
    )

    misspelled_summary_question = "ماعي اهم المخغور التي تناولناها في الحلسة 70"
    misspelled_topic_question = "ملذا ناقشنا في الجلسة رقم 70"

    assert _is_dialogue_control_text(misspelled_summary_question)
    assert _is_dialogue_control_text(misspelled_topic_question)
    for question in (misspelled_summary_question, misspelled_topic_question):
        exchange = {"user": question, "assistant": "هذا رد استرجاع.", "target": ""}
        assert _dialogue_exchange_subject(exchange) == ""
        assert _dialogue_exchange_insights(exchange) == []


def test_restore_filters_control_turns_from_live_history_but_preserves_archive():
    session_id = "dialogue-control-filter-70"
    substantive = {
        "session_id": session_id,
        "exchange_id": f"{session_id}:9",
        "exchange_index": 9,
        "user": "انا استعمل الصباغة المائية وأضع طبقة نهائية للوقاية.",
        "assistant": "توقفنا عند اختيار طبقة الحماية الشفافة.",
        "target": "النحت البارز",
        "context_kind": "dialogue",
        "conversation_domain": "general",
        "intent": "personal_chat",
    }
    control_one = {
        "session_id": session_id,
        "exchange_id": f"{session_id}:15",
        "exchange_index": 15,
        "user": "ماعي اهم المخغور التي تناولناها في الحلسة 70",
        "assistant": "هذا رد تقرير قديم.",
        "target": "ماعي اهم المخغور في الحلسة",
        "context_kind": "dialogue",
        "conversation_domain": "general",
        "intent": "session_restore",
    }
    control_two = {
        "session_id": session_id,
        "exchange_id": f"{session_id}:16",
        "exchange_index": 16,
        "user": "ملذا ناقشنا في الجلسة رقم 70",
        "assistant": "هذا رد استرجاع آخر.",
        "target": "ملذا ناقشنا في الجلسة",
        "context_kind": "dialogue",
        "conversation_domain": "general",
        "intent": "session_restore",
    }
    history = []
    for exchange in (substantive, control_one, control_two):
        history.extend([
            {"role": "user", "content": exchange["user"], "session_id": session_id},
            {"role": "assistant", "content": exchange["assistant"], "session_id": session_id},
        ])
    memory = DialogueMemory(ContextStore())

    assert memory.restore_snapshot({
        "session_id": session_id,
        "last_topic": "مرحبا",
        "transcript_archive": [substantive, control_one, control_two],
        "exchange_archive": [substantive, control_one, control_two],
        "exchange_sequence": 16,
        "history": history,
    })

    snapshot = memory.snapshot()
    assert snapshot["session_id"] == session_id
    assert snapshot["last_topic"] == "النحت البارز"
    assert snapshot["active_restored_topic"] == "النحت البارز"
    assert len(snapshot["exchange_archive"]) == 3
    assert len(snapshot["history"]) == 2
    assert snapshot["history"][0]["content"] == substantive["user"]
    assert snapshot["history"][1]["content"] == substantive["assistant"]
    assert snapshot["first_assistant_response"] == substantive["assistant"]
    assert snapshot["last_assistant_response"] == substantive["assistant"]



def test_saved_session_search_maps_nested_fts_ids_to_outer_checkpoint(monkeypatch):
    from lab_v4_dev.memory import session_state

    outer_id = "fts-outer-checkpoint"
    inner_id = "fts-inner-dialogue"
    exchange = {
        "session_id": inner_id,
        "exchange_id": "fts-exchange-1",
        "exchange_index": 1,
        "user": "ناقشنا طبقة الحماية الشفافة.",
        "assistant": "توقفنا عند اختيار الورنيش.",
        "target": "النحت البارز",
        "context_kind": "dialogue",
        "conversation_domain": "general",
        "intent": "personal_chat",
    }
    record = {
        "session_id": outer_id,
        "session_type": "dialogue",
        "title": "الفن التشكيلي والنحت البارز",
        "dialogue_state": {
            "session_id": inner_id,
            "transcript_archive": [exchange],
        },
    }
    monkeypatch.setattr(
        session_state,
        "get_session_index",
        lambda: [{"session_id": outer_id, "session_type": "dialogue", "title": record["title"]}],
    )
    monkeypatch.setattr(session_state, "_load_session_detail", lambda _sid: record)
    monkeypatch.setattr(session_state, "_load_sqlite_dialogue_exchanges", lambda _sid: [])

    class Archive:
        def search_session_matches(self, _query, **_kwargs):
            return [{
                "session_id": inner_id,
                "matched_exchanges": 2,
                "user_hits": 1,
                "best_rank": -1.2,
            }]

    results = session_state.search_sessions(
        "طبقة الحماية الشفافة",
        archive=Archive(),
        session_type="dialogue",
    )

    assert results
    assert results[0]["session_id"] == outer_id
    assert results[0]["_fts_matched_exchanges"] == 2


def test_saved_session_search_recovers_fts_candidate_missing_from_index(monkeypatch):
    from lab_v4_dev.memory import session_state

    outer_id = "fts-only-outer"
    inner_id = "fts-only-inner"
    exchange = {
        "session_id": inner_id,
        "exchange_id": "fts-only-exchange",
        "exchange_index": 1,
        "user": "ناقشنا طبقة الحماية الشفافة.",
        "assistant": "توقفنا عند اختيار الورنيش.",
        "target": "النحت البارز",
        "context_kind": "dialogue",
        "conversation_domain": "general",
        "intent": "personal_chat",
    }
    record = {
        "session_id": outer_id,
        "session_type": "dialogue",
        "title": "الفن التشكيلي والنحت البارز",
        "dialogue_state": {
            "session_id": inner_id,
            "transcript_archive": [exchange],
        },
    }
    monkeypatch.setattr(session_state, "get_session_index", lambda: [])
    monkeypatch.setattr(
        session_state,
        "get_session_by_id",
        lambda wanted: record if wanted == outer_id else {},
    )
    monkeypatch.setattr(session_state, "_load_session_detail", lambda _sid: record)
    monkeypatch.setattr(session_state, "_load_sqlite_dialogue_exchanges", lambda _sid: [])

    class Archive:
        def search_session_matches(self, _query, **_kwargs):
            return [{
                "session_id": inner_id,
                "checkpoint_session_id": outer_id,
                "matched_exchanges": 1,
                "user_hits": 1,
                "best_rank": -0.8,
            }]

    results = session_state.search_sessions(
        "طبقة الحماية الشفافة",
        archive=Archive(),
        session_type="dialogue",
    )

    assert results
    assert results[0]["session_id"] == outer_id


def test_conversation_archive_fts_exposes_outer_checkpoint_identity():
    import sqlite3
    from types import SimpleNamespace
    from lab_v4_dev.memory.conversation_archive import ConversationArchive

    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    archive = ConversationArchive(SimpleNamespace(conn=connection))
    archive.append_exchange(
        session_id="dialogue-inner-fts",
        user_text="ناقشنا طبقة الحماية الشفافة.",
        assistant_text="توقفنا عند اختيار الورنيش.",
        exchange_id="dialogue-inner-fts:1",
        exchange_index=1,
        metadata={"checkpoint_session_id": "checkpoint-outer-fts"},
    )

    matches = archive.search_session_matches("طبقة الحماية الشفافة")

    assert matches
    assert matches[0]["session_id"] == "dialogue-inner-fts"
    assert matches[0]["checkpoint_session_id"] == "checkpoint-outer-fts"



def test_saved_dialogue_report_uses_last_substantive_exchange_not_recall_noise():
    from lab_v4_dev.memory.session_state import build_session_restore_summary

    session_id = "saved-dialogue-report-control-filter"
    substantive = {
        "session_id": session_id,
        "exchange_id": f"{session_id}:9",
        "exchange_index": 9,
        "user": "انا استعمل الصباغة المائية وأضع طبقة نهائية للوقاية.",
        "assistant": "توقفنا عند اختيار طبقة الحماية الشفافة.",
        "target": "النحت البارز",
        "context_kind": "dialogue",
        "conversation_domain": "general",
        "intent": "personal_chat",
    }
    control_one = {
        "session_id": session_id,
        "exchange_id": f"{session_id}:15",
        "exchange_index": 15,
        "user": "ماعي اهم المخغور التي تناولناها في الحلسة 70",
        "assistant": "هذا رد تقرير قديم لا يمثل موضوع الجلسة.",
        "target": "ماعي اهم المخغور في الحلسة",
        "context_kind": "dialogue",
        "conversation_domain": "general",
        "intent": "session_restore",
    }
    control_two = {
        "session_id": session_id,
        "exchange_id": f"{session_id}:16",
        "exchange_index": 16,
        "user": "ملذا ناقشنا في الجلسة رقم 70",
        "assistant": "هذا رد استرجاع آخر لا يمثل موضوع الجلسة.",
        "target": "ملذا ناقشنا في الجلسة",
        "context_kind": "dialogue",
        "conversation_domain": "general",
        "intent": "session_restore",
    }
    record = {
        "session_id": session_id,
        "session_type": "dialogue",
        "title": "الفن التشكيلي والنحت البارز",
        "dialogue_state": {
            "session_id": session_id,
            "last_topic": "مرحبا",
            "transcript_archive": [substantive, control_one, control_two],
            "exchange_archive": [substantive, control_one, control_two],
        },
    }

    report = build_session_restore_summary(record, report_mode="standard")

    assert "طبقة الحماية الشفافة" in report
    assert "ماعي اهم المخغور" not in report
    assert "ملذا ناقشنا" not in report
    assert "هذا رد تقرير قديم" not in report



def test_saved_scope_retrieval_finds_exchange_outside_live_window(monkeypatch):
    from lab_v4_dev.memory import session_state
    from lab_v4_dev.memory.dialogue_knowledge import retrieve_dialogue_evidence

    outer_id = "saved-full-transcript-outer"
    inner_id = "saved-full-transcript-inner"
    exchanges = []
    for index in range(1, 41):
        exchanges.append({
            "session_id": inner_id,
            "exchange_id": f"{inner_id}:{index}",
            "exchange_index": index,
            "timestamp": f"2026-12-01T10:{index % 60:02d}:00",
            "user": (
                "ما اللون الأزرق الداكن الذي اخترناه للخلفية؟"
                if index == 1
                else f"تبادل حواري عادي رقم {index}."
            ),
            "assistant": (
                "وثقنا اختيار الأزرق الداكن للخلفية."
                if index == 1
                else f"رد حواري عادي رقم {index}."
            ),
            "target": "تصميم المشروع",
            "context_kind": "dialogue",
            "conversation_domain": "general",
            "intent": "personal_chat",
        })
    record = {
        "session_id": outer_id,
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": inner_id,
            "last_topic": "تصميم المشروع",
            "transcript_archive": exchanges,
            "exchange_archive": exchanges[-32:],
        },
    }
    monkeypatch.setattr(
        session_state,
        "get_session_by_id",
        lambda wanted: record if wanted == outer_id else {},
    )

    evidence = retrieve_dialogue_evidence(
        {},
        "ما اللون الأزرق الداكن الذي اخترناه للخلفية؟",
        scope="saved",
        session_id=outer_id,
        limit=8,
    )

    assert evidence
    assert any(item["exchange_id"] == f"{inner_id}:1" for item in evidence)
    assert all(item["source_session_id"] == outer_id for item in evidence)



def test_json_sqlite_attach_reconciles_legacy_partial_exchange_identity(monkeypatch):
    from lab_v4_dev.memory import session_state

    outer_id = "attach-outer-checkpoint"
    inner_id = "attach-inner-dialogue"
    timestamp = "2026-12-05T12:00:00"
    legacy = {
        "session_id": inner_id,
        "timestamp": timestamp,
        "user": "ناقشنا طبقة الحماية الشفافة.",
        "assistant": "توقفنا عند اختيار الورنيش.",
        "target": "",
        "context_kind": "dialogue",
        "conversation_domain": "general",
    }
    sqlite_exchange = {
        "session_id": inner_id,
        "exchange_id": "attach-canonical-exchange",
        "exchange_index": 1,
        "timestamp": timestamp,
        "user": "ناقشنا طبقة الحماية الشفافة.",
        "assistant": "توقفنا عند اختيار الورنيش.",
        "target": "النحت البارز",
        "context_kind": "dialogue",
        "conversation_domain": "general",
    }
    record = {
        "session_id": outer_id,
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": inner_id,
            "transcript_archive": [legacy],
        },
    }
    monkeypatch.setattr(
        session_state,
        "_load_sqlite_dialogue_exchanges",
        lambda wanted: [sqlite_exchange] if wanted == inner_id else [],
    )

    attached = session_state._attach_sqlite_dialogue_transcript(record, outer_id)
    transcript = attached["dialogue_state"]["transcript_archive"]

    assert len(transcript) == 1
    assert transcript[0]["exchange_id"] == "attach-canonical-exchange"
    assert transcript[0]["exchange_index"] == 1
    assert transcript[0]["target"] == "النحت البارز"


def test_reopened_dialogue_remains_owner_of_unqualified_followups(monkeypatch):
    from lab_v4_dev.conversation.conversation_manager import (
        ConversationManager,
        _is_saved_dialogue_history_followup,
        _matches_active_saved_report_followup,
        _matches_active_saved_session_reanchor,
    )
    from lab_v4_dev.core.contracts import ContextLock
    from lab_v4_dev.memory import session_state

    dialogue_id = "restored-dialogue-inner-70"
    checkpoint_id = "restored-dialogue-outer-70"
    memory = DialogueMemory(ContextStore())
    assert memory.restore_snapshot(
        {
            "session_id": dialogue_id,
            "last_topic": "النحت البارز",
            "transcript_archive": [],
        },
        explicit_saved_session=True,
        checkpoint_session_id=checkpoint_id,
    )
    manager = ConversationManager.__new__(ConversationManager)
    manager.dialogue_memory = memory
    manager.context_lock = ContextLock()
    manager.active_report_session_id = None

    assert manager._active_saved_report_owner_id() == ""
    assert manager._active_restored_checkpoint_id() == checkpoint_id
    axes_question = "ماهي اهم المحاور التي ناقشناها في الجلسة"
    assert _is_saved_dialogue_history_followup(axes_question)
    assert _matches_active_saved_report_followup(axes_question, "none")
    assert not _is_saved_dialogue_history_followup("اختصر أكثر")

    monkeypatch.setattr(
        session_state,
        "get_session_by_number",
        lambda number: {
            "session_id": checkpoint_id,
            "dialogue_state": {"session_id": dialogue_id},
        } if number == 70 else {},
    )
    correction = (
        "ليس الحوار الحالي، نحن نناقش الجلسة رقم 70 فقط؛ "
        "لا تخرج عن سياق هذا الموضوع وارجع إليه"
    )
    assert _matches_active_saved_session_reanchor(
        correction,
        {"kind": "number", "number": 70},
        dialogue_id,
    )
    assert _matches_active_saved_session_reanchor(
        correction,
        {"kind": "none"},
        checkpoint_id,
    )
    assert not _matches_active_saved_session_reanchor(
        correction,
        {"kind": "number", "number": 71},
        dialogue_id,
    )


def test_reopened_dialogue_history_question_routes_to_original_checkpoint(monkeypatch):
    from lab_v4_dev.core.contracts import ContextLock

    dialogue_id = "reopened-dialogue-inner-70"
    checkpoint_id = "reopened-dialogue-checkpoint-70"
    transcript = [
        {
            "session_id": dialogue_id,
            "exchange_id": f"{dialogue_id}:1",
            "exchange_index": 1,
            "user": "ناقشنا الفن التشكيلي والنحت البارز.",
            "assistant": "توقفنا عند تشكيل الجبس بالأدوات المنزلية.",
            "target": "النحت البارز",
            "intent": "personal_chat",
            "context_kind": "dialogue",
            "conversation_domain": "general",
        },
        {
            "session_id": dialogue_id,
            "exchange_id": f"{dialogue_id}:2",
            "exchange_index": 2,
            "user": "أستخدم الجبس ثم أضيف الأسود والذهبي والأبيض والأزرق.",
            "assistant": "وصلنا إلى طبقة الحماية النهائية الشفافة.",
            "target": "النحت البارز",
            "intent": "personal_chat",
            "context_kind": "dialogue",
            "conversation_domain": "general",
        },
    ]
    memory = DialogueMemory(ContextStore())
    assert memory.restore_snapshot(
        {
            "session_id": dialogue_id,
            "last_topic": "النحت البارز",
            "transcript_archive": transcript,
            "exchange_archive": transcript,
            "history": [],
        },
        explicit_saved_session=True,
        checkpoint_session_id=checkpoint_id,
    )

    calls = []
    def handle(_text, **kwargs):
        calls.append(kwargs)
        return {
            "status": "success",
            "intent": Intent.SESSION_RESTORE,
            "source": "test_saved_session_owner",
            "text": "محاور الجلسة المحفوظة: تشكيل الجبس، الأدوات المنزلية، التدرج اللوني، وطبقة الحماية.",
            "executed": False,
        }

    manager = ConversationManager(
        SimpleNamespace(context=ContextStore(), handle=handle),
        memory,
    )
    manager.context_lock = ContextLock(
        active=True,
        session_id=checkpoint_id,
        output_kind="report",
        reason="saved_session_selection",
    )
    manager.active_report_session_id = checkpoint_id

    result = manager.process("ماهي اهم المحاور التي ناقشناها في الجلسة")

    assert result["status"] == "success"
    assert calls, "history follow-up must be dispatched to the saved-session owner"
    parsed = calls[-1]["parsed"]
    selector = parsed["session_selector"]
    assert selector["kind"] == "id"
    assert selector["session_id"] == checkpoint_id
    assert selector["report_mode"] == "topic_summary"
    assert selector["output_kind"] == "topic_summary"
    assert calls[-1]["route_decision"].route == "L-SESSION"
    assert calls[-1]["route_decision"].output_kind == "topic_summary"
    assert calls[-1]["route_decision"].evidence_scope == "saved_session"
    assert result["source"] == "test_saved_session_owner"
    assert memory.active_restored_session()["session_id"] == dialogue_id

    import lab_v4_dev.conversation.conversation_manager as manager_module
    monkeypatch.setattr(
        manager_module,
        "gateway_ask",
        lambda prompt, **kwargs: {
            "status": "success",
            "text": "نواصل باختصار من النقطة المحفوظة.",
            "provider_used": "test",
        },
    )
    style_result = manager.process("اختصر أكثر")
    assert style_result["status"] == "success"
    assert style_result["route_decision"].route == "L-LIVE"
    assert style_result["semantic_request"]["context_transition"] == "continue"


def test_same_session_correction_reopens_original_dialogue_instead_of_reprinting_report(monkeypatch):
    from lab_v4_dev.memory import session_state

    dialogue_id = "reanchor-dialogue-inner-70"
    checkpoint_id = "reanchor-dialogue-checkpoint-70"
    record = {
        "session_id": checkpoint_id,
        "dialogue_state": {"session_id": dialogue_id},
    }
    monkeypatch.setattr(
        session_state,
        "get_session_by_number",
        lambda number: record if number == 70 else {},
    )

    memory = DialogueMemory(ContextStore())
    assert memory.restore_snapshot(
        {
            "session_id": dialogue_id,
            "last_topic": "النحت البارز",
            "transcript_archive": [
                {
                    "session_id": dialogue_id,
                    "exchange_index": 1,
                    "user": "ناقشنا تشكيل الجبس.",
                    "assistant": "توقفنا عند طبقة الحماية النهائية.",
                    "target": "النحت البارز",
                    "intent": "personal_chat",
                    "context_kind": "dialogue",
                    "conversation_domain": "general",
                }
            ],
            "history": [],
        },
        explicit_saved_session=True,
        checkpoint_session_id=checkpoint_id,
    )
    saved_owner_calls = []
    def saved_owner_handle(_text, **kwargs):
        saved_owner_calls.append(kwargs)
        return {
            "status": "success",
            "source": "saved_dialogue_owner_after_live_turn",
            "text": "محاور الجلسة الأصلية.",
            "executed": False,
        }

    manager = ConversationManager(
        SimpleNamespace(context=ContextStore(), handle=saved_owner_handle),
        memory,
    )
    continued = []
    manager._continue_saved_dialogue = (
        lambda text, session_id: continued.append((text, session_id)) or {
            "status": "success",
            "source": "saved_dialogue_continuation",
            "text": "نواصل من طبقة الحماية النهائية.",
            "executed": False,
        }
    )

    result = manager.process(
        "ليس الحوار الحالي؛ نحن نناقش الجلسة رقم 70 فقط، "
        "لا تخرج عن سياق هذا الموضوع وارجع إليه"
    )

    assert result["status"] == "success"
    assert continued == [(
        "ليس الحوار الحالي؛ نحن نناقش الجلسة رقم 70 فقط، "
        "لا تخرج عن سياق هذا الموضوع وارجع إليه",
        checkpoint_id,
    )]
    assert result["source"] == "saved_dialogue_continuation"
    assert result["route_decision"].route == "L-SESSION"
    assert result["route_decision"].output_kind == "continue_topic"
    assert memory.active_restored_session()["session_id"] == dialogue_id
    assert not manager.context_lock.active
    assert manager.active_report_session_id is None

    import lab_v4_dev.conversation.conversation_manager as manager_module
    monkeypatch.setattr(
        manager_module,
        "gateway_ask",
        lambda prompt, **kwargs: {
            "status": "success",
            "text": "نواصل باختصار من طبقة الحماية النهائية.",
            "provider_used": "test",
        },
    )
    style_result = manager.process("اختصر أكثر")
    assert style_result["status"] == "success"
    assert style_result["route_decision"].route == "L-LIVE"
    assert style_result["semantic_request"]["context_transition"] == "continue"

    history_result = manager.process("ماهي اهم المحاور التي ناقشناها في الجلسة")
    assert history_result["status"] == "success"
    assert saved_owner_calls
    history_selector = saved_owner_calls[-1]["parsed"]["session_selector"]
    assert history_selector["session_id"] == checkpoint_id
    assert history_selector["output_kind"] == "topic_summary"
    assert saved_owner_calls[-1]["route_decision"].route == "L-SESSION"


def test_reopen_and_reanchor_control_turns_do_not_pollute_saved_dialogue_report():
    from lab_v4_dev.memory.session_state import (
        _is_dialogue_control_text,
        build_session_restore_summary,
    )

    session_id = "dialogue-control-filter-70"
    reopen_request = (
        "سنكمل نقاشنا في الجلسة رقم 70 من اخر نقطة توقفنا فيها"
    )
    correction_request = (
        "ليس الحوار الحالي نحن نناقش الجلسة رقم 70 فقط "
        "لا تخرج عن سياق هذا الموضوع الان ارجع الى هذا الموضوع"
    )
    repeated_open_request = (
        "انا قلت افتح الجلسة رقم 70 ونكمل نقاشنا في الجلسة رقم 70 "
        "من اخر نقطة توقفنا فيها"
    )

    assert _is_dialogue_control_text(reopen_request)
    assert _is_dialogue_control_text(correction_request)
    assert _is_dialogue_control_text(repeated_open_request)

    transcript = [
        {
            "session_id": session_id,
            "exchange_index": 1,
            "user": "أشرح لك أنني أصب الجبس في إطار خشبي ثم أشكل سطح اللوحة.",
            "assistant": "يمكن تشكيل الجبس بأدوات منزلية بسيطة مثل السكين والملعقة.",
            "target": "النحت البارز",
            "intent": "personal_chat",
            "context_kind": "dialogue",
            "conversation_domain": "general",
        },
        {
            "session_id": session_id,
            "exchange_index": 2,
            "user": reopen_request,
            "assistant": "تم تحميل السياق المحفوظ بنجاح.",
            "target": "النحت البارز",
            "intent": "session_restore",
            "context_kind": "dialogue",
            "conversation_domain": "general",
        },
        {
            "session_id": session_id,
            "exchange_index": 3,
            "user": correction_request,
            "assistant": "أعتذر، سأعود إلى الجلسة المحددة.",
            "target": "النحت البارز",
            "intent": "session_restore",
            "context_kind": "dialogue",
            "conversation_domain": "general",
        },
        {
            "session_id": session_id,
            "exchange_index": 4,
            "user": repeated_open_request,
            "assistant": "تم استرجاع الجلسة.",
            "target": "النحت البارز",
            "intent": "session_restore",
            "context_kind": "dialogue",
            "conversation_domain": "general",
        },
    ]
    record = {
        "session_id": session_id,
        "session_type": "dialogue",
        "title": "الفن التشكيلي والنحت البارز",
        "dialogue_state": {
            "session_id": session_id,
            "last_topic": "النحت البارز",
            "transcript_archive": transcript,
            "exchange_archive": transcript,
            "failed_exchange_archive": [
                {
                    "session_id": session_id,
                    "user": correction_request,
                    "assistant": "تعذر استرجاع الجلسة في هذه المحاولة.",
                    "response_failed": True,
                    "response_status": "error",
                }
            ],
        },
    }

    report = build_session_restore_summary(record, report_mode="full")

    assert "تشكيل الجبس" in report or "أدوات منزلية بسيطة" in report
    assert reopen_request not in report
    assert correction_request not in report
    assert repeated_open_request not in report
    assert "مسائل لم تكتمل معالجتها" not in report
