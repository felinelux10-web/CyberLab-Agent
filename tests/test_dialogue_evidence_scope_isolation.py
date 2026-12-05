from lab_v4_dev.memory.dialogue_knowledge import (
    analyze_dialogue_session,
    retrieve_completed_dialogue_exchanges,
    retrieve_dialogue_evidence,
)


def _mixed_dialogue_session():
    session_id = "mixed-dialogue-scope"
    return {
        "session_id": session_id,
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": session_id,
            "transcript_archive": [
                {
                    "session_id": session_id,
                    "exchange_id": "dialogue-general",
                    "exchange_index": 1,
                    "context_kind": "dialogue",
                    "conversation_domain": "general",
                    "user": "ناقشنا الحضارة الرافدية وتاريخ مدنها.",
                    "assistant": "تضمنت الحضارة الرافدية مدنًا وممالك متعددة.",
                },
                {
                    "session_id": session_id,
                    "exchange_id": "dialogue-technical",
                    "exchange_index": 2,
                    "context_kind": "dialogue",
                    "conversation_domain": "technical",
                    "user": "شرحنا مفهوم تشفير البيانات الطرفي.",
                    "assistant": "يحمي التشفير الطرفي محتوى الاتصال.",
                },
                {
                    "session_id": session_id,
                    "exchange_id": "work-only",
                    "exchange_index": 3,
                    "context_kind": "work",
                    "conversation_domain": "work",
                    "user": "نفذ عملية أرشفة سجلات القمر الصناعي.",
                    "assistant": "تم تجهيز عملية أرشفة سجلات القمر الصناعي.",
                },
                {
                    "session_id": session_id,
                    "exchange_id": "system-only",
                    "exchange_index": 4,
                    "context_kind": "system",
                    "conversation_domain": "system",
                    "user": "تحقق من حساس الحرارة في المحطة الفضائية.",
                    "assistant": "حساس الحرارة في المحطة الفضائية يعمل بصورة مستقرة.",
                },
                {
                    "session_id": session_id,
                    "exchange_id": "clarification-only",
                    "exchange_index": 5,
                    "context_kind": "dialogue",
                    "conversation_domain": "general",
                    "response_status": "needs_clarification",
                    "response_failed": False,
                    "user": "ما الأداة التي استخدمتها في هذه الخطوة؟",
                    "assistant": "أي خطوة تقصد تحديدًا؟",
                },
            ],
        },
    }


def test_completed_dialogue_evidence_excludes_work_system_and_clarification():
    session = _mixed_dialogue_session()

    owner, exchanges = retrieve_completed_dialogue_exchanges(session)

    assert owner == "mixed-dialogue-scope"
    assert [item["exchange_id"] for item in exchanges] == [
        "dialogue-general",
        "dialogue-technical",
    ]


def test_saved_dialogue_retrieval_cannot_return_work_or_system_exchanges():
    session = _mixed_dialogue_session()

    work_evidence = retrieve_dialogue_evidence(
        session, "أرشفة سجلات القمر الصناعي"
    )
    system_evidence = retrieve_dialogue_evidence(
        session, "حساس الحرارة في المحطة الفضائية"
    )
    dialogue_evidence = retrieve_dialogue_evidence(
        session, "الحضارة الرافدية وتاريخ مدنها"
    )

    assert work_evidence == []
    assert system_evidence == []
    assert dialogue_evidence
    assert all(
        item["exchange_id"] == "dialogue-general"
        for item in dialogue_evidence
    )


def test_clarification_is_preserved_in_timeline_but_not_completed_evidence():
    session = _mixed_dialogue_session()

    analysis = analyze_dialogue_session(session)
    _, evidence = retrieve_completed_dialogue_exchanges(session)

    timeline_ids = {
        item["exchange_id"] for item in analysis["timeline"]
    }
    evidence_ids = {
        item["exchange_id"] for item in evidence
    }

    assert "clarification-only" in timeline_ids
    assert "clarification-only" not in evidence_ids
    assert any(
        item.get("content") == "ما الأداة التي استخدمتها في هذه الخطوة؟"
        for item in analysis["unresolved_questions"]
    )
    assert "work-only" not in timeline_ids
    assert "system-only" not in timeline_ids
