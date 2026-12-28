import json

from lab_v4_dev.memory import session_state


def test_session_index_deduplicates_legacy_ids_without_reordering(tmp_path, monkeypatch):
    archive_path = tmp_path / "session_archive.json"
    archive_path.write_text(
        json.dumps(
            [
                {"session_id": "dialogue-a", "title": "قديم", "updated_at": "2026-10-20"},
                {"session_id": "dialogue-b", "title": "الفن", "updated_at": "2026-10-21"},
                {"session_id": "dialogue-a", "title": "أحدث نسخة", "updated_at": "2026-10-22"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    details_dir = tmp_path / "sessions"
    details_dir.mkdir()
    monkeypatch.setattr(session_state, "_archive_file", lambda: str(archive_path))
    monkeypatch.setattr(session_state, "_details_dir", lambda: str(details_dir))
    monkeypatch.setattr(session_state, "_SESSION_INDEX_RECOVERY_ATTEMPTED", False)
    monkeypatch.setattr(session_state, "_SESSION_INDEX_RECOVERY_SIGNATURE", None)

    index = session_state.get_session_index()

    assert [item["session_id"] for item in index] == ["dialogue-a", "dialogue-b"]
    assert [item["title"] for item in index] == ["أحدث نسخة", "الفن"]


def test_updating_session_metadata_does_not_change_its_number(tmp_path, monkeypatch):
    archive_path = tmp_path / "session_archive.json"
    archive_path.write_text(
        json.dumps(
            [
                {
                    "session_id": "dialogue-a",
                    "title": "الفن",
                    "created_at": "2026-10-20",
                    "updated_at": "2026-10-20",
                },
                {"session_id": "dialogue-b", "title": "التحية", "updated_at": "2026-10-21"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    details_dir = tmp_path / "sessions"
    details_dir.mkdir()
    monkeypatch.setattr(session_state, "_archive_file", lambda: str(archive_path))
    monkeypatch.setattr(session_state, "_details_dir", lambda: str(details_dir))
    monkeypatch.setattr(session_state, "_SESSION_INDEX_RECOVERY_ATTEMPTED", False)
    monkeypatch.setattr(session_state, "_SESSION_INDEX_RECOVERY_SIGNATURE", None)

    session_state._append_recent_archive(
        {
            "session_id": "dialogue-a",
            "session_type": "dialogue",
            "title": "الفن والنقش البارز",
            "updated_at": "2026-10-23",
        }
    )

    index = session_state.get_session_index()
    assert [item["session_id"] for item in index] == ["dialogue-a", "dialogue-b"]
    assert index[0]["title"] == "الفن والنقش البارز"
    assert index[0]["created_at"] == "2026-10-20"


def test_recent_sessions_are_ordered_by_update_time_not_numbering(tmp_path, monkeypatch):
    archive_path = tmp_path / "session_archive.json"
    archive_path.write_text(
        json.dumps(
            [
                {"session_id": "dialogue-a", "updated_at": "2026-10-23"},
                {"session_id": "dialogue-b", "updated_at": "2026-10-21"},
                {"session_id": "dialogue-c", "updated_at": "2026-10-24"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    details_dir = tmp_path / "sessions"
    details_dir.mkdir()
    monkeypatch.setattr(session_state, "_archive_file", lambda: str(archive_path))
    monkeypatch.setattr(session_state, "_details_dir", lambda: str(details_dir))
    monkeypatch.setattr(session_state, "_SESSION_INDEX_RECOVERY_ATTEMPTED", False)
    monkeypatch.setattr(session_state, "_SESSION_INDEX_RECOVERY_SIGNATURE", None)

    recent = session_state.get_recent_sessions()

    assert [item["session_id"] for item in recent] == [
        "dialogue-c",
        "dialogue-a",
        "dialogue-b",
    ]


def test_explicit_saved_session_count_has_a_local_selector():
    assert session_state.session_selector("كم عدد الجلسات المحفوظة؟") == {
        "kind": "count",
        "report_mode": "compact",
    }


def test_other_saved_dialogue_with_topic_routes_to_search():
    selected = session_state.session_selector(
        "في جلسة أخرى كنا نتحدث عن موضوع الفن التجريدي"
    )
    assert selected["kind"] == "search"
    assert "الفن التجريدي" in selected["query"]


def test_partial_topic_search_finds_broader_saved_dialogue_title(tmp_path, monkeypatch):
    archive_path = tmp_path / "session_archive.json"
    archive_path.write_text(
        json.dumps(
            [
                {
                    "session_id": "art-session",
                    "session_type": "dialogue",
                    "title": "حوار: الفن والرسم والنحت والنقش",
                    "topic": "الفن والرسم والنحت والنقش",
                    "active_goal": "الفن والرسم والنحت والنقش",
                    "updated_at": "2026-10-22",
                },
                {
                    "session_id": "greeting-session",
                    "session_type": "dialogue",
                    "title": "حوار: مرحبا",
                    "topic": "مرحبا",
                    "active_goal": "مرحبا",
                    "updated_at": "2026-10-27",
                },
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    details_dir = tmp_path / "sessions"
    details_dir.mkdir()
    monkeypatch.setattr(session_state, "_archive_file", lambda: str(archive_path))
    monkeypatch.setattr(session_state, "_details_dir", lambda: str(details_dir))
    monkeypatch.setattr(session_state, "_SESSION_INDEX_RECOVERY_ATTEMPTED", False)
    monkeypatch.setattr(session_state, "_SESSION_INDEX_RECOVERY_SIGNATURE", None)

    results = session_state.search_sessions("الفن التجريدي", limit=5)

    assert results
    assert results[0]["session_id"] == "art-session"



def test_dialogue_checkpoint_materializes_index_fallback_without_persisting_marker(tmp_path, monkeypatch):
    session_id = "dialogue-index-fallback"
    def exchange(number):
        return {
            "session_id": session_id,
            "exchange_id": f"exchange-{number}",
            "timestamp": f"2026-11-09T08:{number:02d}:00",
            "target": "الفن التجريدي",
            "user": f"تفصيل أصلي رقم {number}",
            "assistant": f"رد محفوظ رقم {number}",
            "context_kind": "dialogue",
            "conversation_domain": "general",
        }

    prior_transcript = [exchange(number) for number in range(1, 41)]
    index_record = {
        "session_id": session_id,
        "session_type": "dialogue",
        "title": "حوار: الفن",
        "dialogue_state": {
            "session_id": session_id,
            "transcript_archive": prior_transcript,
            "exchange_archive": prior_transcript[-32:],
        },
        "_record_source": "index",
        "_detail_available": False,
    }
    failed_exchange = {
        "session_id": session_id,
        "exchange_id": "failed-1",
        "timestamp": "2026-11-09T08:00:00",
        "user": "ما السؤال الذي لم يحصل على إجابة؟",
        "assistant": "",
        "context_kind": "dialogue",
        "conversation_domain": "general",
        "response_failed": True,
        "recall_only": True,
    }
    captured = []
    monkeypatch.setattr(session_state, "get_session_index", lambda: [dict(index_record)])
    monkeypatch.setattr(session_state, "load_session", lambda: {})
    monkeypatch.setattr(
        session_state,
        "get_session_by_id",
        lambda _session_id: dict(index_record),
    )
    monkeypatch.setattr(
        session_state,
        "_write_session_detail",
        lambda data: captured.append(dict(data)) or True,
    )
    monkeypatch.setattr(session_state, "_append_recent_archive", lambda _data: None)
    monkeypatch.setattr(session_state, "_enrich_session_fields", lambda data: data)

    state = {
        "session_id": session_id,
        "last_topic": "الفن التجريدي",
        "history": [],
        "exchange_archive": [exchange(number) for number in range(10, 42)],
        "failed_exchange_archive": [failed_exchange],
    }
    session_state.save_dialogue_checkpoint(dialogue_state=state, version="test")

    assert captured
    assert "_record_source" not in captured[0]
    assert "_detail_available" not in captured[0]
    saved_dialogue = captured[0]["dialogue_state"]
    assert saved_dialogue["failed_exchange_archive"] == [failed_exchange]
    assert len(saved_dialogue["transcript_archive"]) == 41
    assert saved_dialogue["transcript_archive"][0]["exchange_id"] == "exchange-1"
    assert saved_dialogue["transcript_archive"][-1]["exchange_id"] == "exchange-41"
    assert saved_dialogue["exchange_archive"][0]["exchange_id"] == "exchange-10"



def test_saved_dialogue_search_includes_topics_older_than_live_exchange_window(monkeypatch):
    session_id = "long-searchable-dialogue"
    transcript = [
        {
            "session_id": session_id,
            "exchange_id": f"{session_id}:{index}",
            "target": "موضوع عام",
            "user": f"رسالة عادية رقم {index}",
            "assistant": f"رد عادي رقم {index}",
        }
        for index in range(1, 41)
    ]
    transcript[0]["target"] = "الترميم الفسيفسائي البيزنطي"
    transcript[0]["user"] = "ناقشنا تقنية الترميم الفسيفسائي البيزنطي بالتفصيل."
    detail = {
        "session_id": session_id,
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": session_id,
            "transcript_archive": transcript,
            "exchange_archive": transcript[-32:],
        },
    }
    index_record = {
        "session_id": session_id,
        "session_type": "dialogue",
        "title": "حوار قديم",
        "topic": "موضوع عام",
    }
    monkeypatch.setattr(session_state, "get_session_index", lambda: [index_record])
    monkeypatch.setattr(
        session_state,
        "_load_session_detail",
        lambda requested_id: detail if requested_id == session_id else {},
    )

    matches = session_state.search_sessions("الترميم الفسيفسائي البيزنطي")

    assert matches
    assert matches[0]["session_id"] == session_id



def test_legacy_mixed_work_dialogue_checkpoint_is_split_without_overwriting_work(tmp_path, monkeypatch):
    session_id = "legacy-shared-work-dialogue"
    legacy_exchange = {
        "session_id": session_id,
        "exchange_id": "legacy-exchange-1",
        "user": "ناقشنا الفن التجريدي.",
        "assistant": "تحدثنا عن الألوان والتكوين.",
        "context_kind": "dialogue",
        "conversation_domain": "general",
    }
    work_record = {
        "session_id": session_id,
        "session_type": "work",
        "active_goal": "مهمة تنفيذية محفوظة",
        "context_state": {"current_file": "run.py"},
        "dialogue_state": {
            "session_id": session_id,
            "last_topic": "الفن التجريدي",
            "transcript_archive": [legacy_exchange],
            "exchange_archive": [legacy_exchange],
        },
    }
    index_record = {
        "session_id": session_id,
        "session_type": "dialogue",
        "title": "حوار قديم",
    }
    captured = []
    monkeypatch.setattr(session_state, "get_session_index", lambda: [index_record])
    monkeypatch.setattr(session_state, "load_session", lambda: work_record)
    monkeypatch.setattr(
        session_state,
        "get_session_by_id",
        lambda requested_id: work_record if requested_id == session_id else {},
    )
    monkeypatch.setattr(
        session_state,
        "_write_session_detail",
        lambda data: captured.append(data) or True,
    )
    monkeypatch.setattr(session_state, "_append_recent_archive", lambda _data: None)
    monkeypatch.setattr(session_state, "_enrich_session_fields", lambda data: data)

    saved = session_state.save_dialogue_checkpoint(
        dialogue_state={
            "session_id": session_id,
            "last_topic": "الفن التجريدي",
            "history": [],
            "exchange_archive": [legacy_exchange],
            "failed_exchange_archive": [],
        },
        version="test",
    )

    assert saved["session_id"] != session_id
    assert saved["dialogue_state"]["session_id"] == saved["session_id"]
    assert saved["dialogue_state"]["transcript_archive"][0]["session_id"] == saved["session_id"]
    assert work_record["session_id"] == session_id
    assert work_record["session_type"] == "work"
    assert work_record["context_state"]["current_file"] == "run.py"
    assert captured[0]["session_id"] == saved["session_id"]



def test_session_index_retains_more_than_one_hundred_sessions(tmp_path, monkeypatch):
    archive_path = tmp_path / "session_archive.json"
    details_dir = tmp_path / "sessions"
    details_dir.mkdir()
    original = [
        {"session_id": f"session-{number}", "title": f"جلسة {number}", "updated_at": f"2026-11-{number:03d}"}
        for number in range(1, 101)
    ]
    archive_path.write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(session_state, "_archive_file", lambda: str(archive_path))
    monkeypatch.setattr(session_state, "_details_dir", lambda: str(details_dir))
    monkeypatch.setattr(session_state, "_SESSION_INDEX_RECOVERY_ATTEMPTED", False)
    monkeypatch.setattr(session_state, "_SESSION_INDEX_RECOVERY_SIGNATURE", None)
    monkeypatch.setattr(
        "lab_v4_dev.memory.intelligence.atomic_write_json",
        lambda path, value: archive_path.write_text(
            json.dumps(value, ensure_ascii=False), encoding="utf-8"
        ),
    )

    session_state._append_recent_archive({
        "session_id": "session-101",
        "title": "جلسة 101",
        "session_type": "dialogue",
        "updated_at": "2026-12-01",
    })

    index = session_state.get_session_index()
    assert len(index) == 101
    assert index[0]["session_id"] == "session-1"
    assert index[-1]["session_id"] == "session-101"


def test_latest_three_saved_sessions_are_a_limited_collection_request():
    selected = session_state.session_selector("اكتب ملخص لآخر 3 جلسات محفوظة")
    assert selected == {
        "kind": "list",
        "report_mode": "summaries",
        "limit": 3,
    }


def test_natural_saved_session_count_question_routes_locally():
    selected = session_state.session_selector("هل يوجد جلسات محفوظة كم عددهم")
    assert selected == {"kind": "count", "report_mode": "compact"}


def test_search_inside_saved_sessions_routes_to_topic_search():
    selected = session_state.session_selector(
        "ابحث داخل الجلسات المحفوظة عن موضوع الفن التشكيلي"
    )
    assert selected["kind"] == "search"
    assert selected["query"] == "الفن التشكيلي"


def test_legacy_capped_index_recovers_evicted_sessions_from_detail_files(tmp_path, monkeypatch):
    archive_path = tmp_path / "session_archive.json"
    details_dir = tmp_path / "sessions"
    details_dir.mkdir()
    existing = [
        {
            "session_id": f"session-{number}",
            "created_at": f"2026-01-{number:02d}T00:00:00",
            "title": f"جلسة {number}",
            "session_type": "dialogue",
        }
        for number in range(1, 101)
    ]
    archive_path.write_text(json.dumps(existing, ensure_ascii=False), encoding="utf-8")
    for number in (0, -1):
        detail = {
            "session_id": f"evicted-{abs(number)}",
            "created_at": f"2025-12-{31 if number == 0 else 30:02d}T00:00:00",
            "title": f"جلسة مستعادة {abs(number)}",
            "session_type": "dialogue",
        }
        (details_dir / f"{detail['session_id']}.json").write_text(
            json.dumps(detail, ensure_ascii=False), encoding="utf-8"
        )

    monkeypatch.setattr(session_state, "_archive_file", lambda: str(archive_path))
    monkeypatch.setattr(session_state, "_details_dir", lambda: str(details_dir))
    monkeypatch.setattr(session_state, "_SESSION_INDEX_RECOVERY_ATTEMPTED", False)
    monkeypatch.setattr(session_state, "_SESSION_INDEX_RECOVERY_SIGNATURE", None)
    monkeypatch.setattr(
        "lab_v4_dev.memory.intelligence.atomic_write_json",
        lambda path, value: archive_path.write_text(
            json.dumps(value, ensure_ascii=False), encoding="utf-8"
        ),
    )

    index = session_state.get_session_index()

    assert len(index) == 102
    assert index[0]["session_id"] == "evicted-1"
    assert index[1]["session_id"] == "evicted-0"
    assert index[2]["session_id"] == "session-1"
    assert json.loads(archive_path.read_text(encoding="utf-8"))[0]["session_id"] == "evicted-1"



def test_legacy_index_retries_recovery_when_detail_files_appear_after_initial_scan(tmp_path, monkeypatch):
    archive_path = tmp_path / "session_archive.json"
    details_dir = tmp_path / "sessions"
    details_dir.mkdir()
    existing = [
        {
            "session_id": f"session-{number}",
            "created_at": f"2026-01-{number:02d}T00:00:00",
            "title": f"جلسة {number}",
            "session_type": "dialogue",
        }
        for number in range(1, 101)
    ]
    archive_path.write_text(json.dumps(existing, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(session_state, "_archive_file", lambda: str(archive_path))
    monkeypatch.setattr(session_state, "_details_dir", lambda: str(details_dir))
    monkeypatch.setattr(session_state, "_SESSION_INDEX_RECOVERY_ATTEMPTED", False)
    monkeypatch.setattr(session_state, "_SESSION_INDEX_RECOVERY_SIGNATURE", None)
    monkeypatch.setattr(
        "lab_v4_dev.memory.intelligence.atomic_write_json",
        lambda path, value: archive_path.write_text(
            json.dumps(value, ensure_ascii=False), encoding="utf-8"
        ),
    )

    initial_index = session_state.get_session_index()
    assert len(initial_index) == 100

    recovered_detail = {
        "session_id": "late-evicted-session",
        "created_at": "2025-12-31T00:00:00",
        "title": "جلسة قديمة ظهرت متأخرة",
        "session_type": "dialogue",
    }
    (details_dir / "late-evicted-session.json").write_text(
        json.dumps(recovered_detail, ensure_ascii=False), encoding="utf-8"
    )

    recovered_index = session_state.get_session_index()

    assert len(recovered_index) == 101
    assert recovered_index[0]["session_id"] == "late-evicted-session"
    assert recovered_index[1]["session_id"] == "session-1"



def test_exact_session_detail_overrides_stale_current_checkpoint(monkeypatch):
    session_id = "same-id-detail-authority"
    stale_current = {
        "session_id": session_id,
        "session_type": "dialogue",
        "title": "نسخة قديمة من الذاكرة المؤقتة",
    }
    current_detail = {
        "session_id": session_id,
        "session_type": "dialogue",
        "title": "التفاصيل المحفوظة الأحدث",
        "dialogue_state": {"session_id": session_id, "transcript_archive": []},
    }
    monkeypatch.setattr(session_state, "load_session", lambda: stale_current)
    monkeypatch.setattr(
        session_state,
        "_load_session_detail",
        lambda requested_id: current_detail if requested_id == session_id else {},
    )
    monkeypatch.setattr(
        session_state,
        "_attach_sqlite_dialogue_transcript",
        lambda record, _session_id: record,
    )

    resolved = session_state.get_session_by_id(session_id)

    assert resolved["title"] == "التفاصيل المحفوظة الأحدث"
    assert resolved["dialogue_state"]["session_id"] == session_id



def test_append_only_dialogue_merge_preserves_repeated_exchange_ids():
    session_id = "repeated-identical-exchanges"
    first = {
        "session_id": session_id,
        "exchange_id": "exchange-one",
        "timestamp": "2026-12-07T04:00:00.000000",
        "user": "كرر هذا السؤال.",
        "assistant": "هذا هو الرد نفسه.",
        "target": "موضوع متكرر",
    }
    second = {
        **first,
        "exchange_id": "exchange-two",
    }

    merged = session_state._merge_append_only_dialogue_archive([first], [second])

    assert [item["exchange_id"] for item in merged] == [
        "exchange-one", "exchange-two",
    ]


def test_sqlite_transcript_merge_preserves_distinct_identical_exchange_ids(monkeypatch):
    session_id = "repeated-sqlite-exchanges"
    timestamp = "2026-12-07T04:00:00.000000"
    exchanges = [
        {
            "session_id": session_id,
            "exchange_id": exchange_id,
            "exchange_index": index,
            "timestamp": timestamp,
            "user": "كرر هذا السؤال.",
            "assistant": "هذا هو الرد نفسه.",
            "target": "موضوع متكرر",
        }
        for index, exchange_id in enumerate(("exchange-one", "exchange-two"), 1)
    ]
    monkeypatch.setattr(
        session_state,
        "_load_sqlite_dialogue_exchanges",
        lambda requested_id: exchanges if requested_id == session_id else [],
    )
    record = {
        "session_id": session_id,
        "session_type": "dialogue",
        "dialogue_state": {"session_id": session_id, "transcript_archive": []},
    }

    merged = session_state._attach_sqlite_dialogue_transcript(record, session_id)
    transcript = merged["dialogue_state"]["transcript_archive"]

    assert [item["exchange_id"] for item in transcript] == [
        "exchange-one", "exchange-two",
    ]



def test_append_only_dialogue_merge_reconciles_regenerated_id_by_exchange_index():
    session_id = "regenerated-exchange-id"
    legacy = {
        "session_id": session_id,
        "exchange_id": "legacy-json-id",
        "exchange_index": 7,
        "timestamp": "2026-12-07T04:00:00.000000",
        "user": "صببت الجبس بسماكة ثلاثة سنتيمترات.",
        "assistant": "تم تسجيل السماكة.",
        "target": "الجبس",
    }
    sqlite_writer = {
        **legacy,
        "exchange_id": "sqlite-generated-id",
    }

    merged = session_state._merge_append_only_dialogue_archive(
        [legacy], [sqlite_writer]
    )

    assert len(merged) == 1
    assert merged[0]["exchange_index"] == 7



def test_session_index_recovers_late_orphan_detail_below_legacy_cap(tmp_path, monkeypatch):
    archive_path = tmp_path / "session_archive.json"
    details_dir = tmp_path / "sessions"
    details_dir.mkdir()
    existing = [
        {
            "session_id": f"existing-{number}",
            "created_at": f"2026-11-0{number}T00:00:00",
            "title": f"جلسة موجودة {number}",
            "session_type": "dialogue",
        }
        for number in (1, 2)
    ]
    archive_path.write_text(
        json.dumps(existing, ensure_ascii=False), encoding="utf-8"
    )
    monkeypatch.setattr(session_state, "_archive_file", lambda: str(archive_path))
    monkeypatch.setattr(session_state, "_details_dir", lambda: str(details_dir))
    monkeypatch.setattr(session_state, "_SESSION_INDEX_RECOVERY_ATTEMPTED", False)
    monkeypatch.setattr(session_state, "_SESSION_INDEX_RECOVERY_SIGNATURE", None)
    monkeypatch.setattr(
        "lab_v4_dev.memory.intelligence.atomic_write_json",
        lambda path, value: open(path, "w", encoding="utf-8").write(
            json.dumps(value, ensure_ascii=False)
        ),
    )

    initial_index = session_state.get_session_index()
    assert len(initial_index) == 2

    orphan = {
        "session_id": "orphan-detail-session",
        "created_at": "2026-11-03T00:00:00",
        "title": "جلسة فقدت من الفهرس",
        "session_type": "dialogue",
    }
    (details_dir / "orphan-detail-session.json").write_text(
        json.dumps(orphan, ensure_ascii=False), encoding="utf-8"
    )

    recovered_index = session_state.get_session_index()

    assert len(recovered_index) == 3
    assert [item["session_id"] for item in recovered_index] == [
        "existing-1", "existing-2", "orphan-detail-session",
    ]
