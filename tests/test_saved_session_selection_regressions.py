from types import SimpleNamespace

from lab_v4_dev.context.context_store import ContextStore
from lab_v4_dev.conversation.conversation_manager import ConversationManager
from lab_v4_dev.conversation.dialogue_memory import DialogueMemory
from lab_v4_dev.core.orchestrator import Orchestrator
from lab_v4_dev.core.contracts import RouteDecision, SessionRef
from lab_v4_dev.core.contracts import RouteDecision, SessionRef
from lab_v4_dev.intent.intents import Intent
from lab_v4_dev.memory.session_state import session_selector, session_route_contract, build_session_restore_summary
from lab_v4_dev.memory.dialogue_knowledge import retrieve_dialogue_evidence


def _saved_session_decision(selector, *, intent=Intent.SESSION_RESTORE, session_id=None):
    kind = str(selector.get("kind") or "none")
    report_mode = str(selector.get("report_mode") or "standard")
    if kind == "list":
        output_kind = "report" if report_mode == "full" else "summary"
        return RouteDecision(
            route="L-SESSION", output_kind=output_kind,
            evidence_scope="saved_sessions", intent=intent,
        )
    if kind == "number":
        number = int(selector["number"])
        output_kind = selector.get("output_kind") or (
            "summary" if report_mode in {"full", "summary", "brief", "recall", "progress", "topic_summary", "transcript"}
            else "none"
        )
        return RouteDecision(
            route="L-SESSION", session_scope="saved_number",
            session_ref=SessionRef(session_id=session_id or f"session-{number}", number=number),
            output_kind=output_kind,
            evidence_scope="saved_session" if output_kind != "none" else "none",
            intent=intent,
        )
    if kind == "previous_dialogue":
        return RouteDecision(
            route="L-SESSION", session_scope="previous_saved",
            session_ref=SessionRef(session_id=session_id or "prior-dialogue-record"),
            output_kind="summary", evidence_scope="saved_session", intent=intent,
        )
    raise AssertionError(f"unsupported saved-session selector in test: {selector!r}")


def test_session_selector_keeps_explicit_number_and_saved_session_list():
    assert session_selector("استرجع الجلسة 3") == {
        "kind": "number", "number": 3, "report_mode": "standard"
    }
    assert session_selector("استرجع سياق حوار الجلسة المحفوظة")["kind"] == "list"


def test_saved_session_topic_question_accepts_common_arabic_typing_errors():
    request = "ماهي المواضيع ااتي ناقشناها في الحلسة رقم 70"
    selected = session_selector(request)
    contract = session_route_contract(request)

    assert selected["kind"] == "number"
    assert selected["number"] == 70
    assert selected["report_mode"] == "topic_summary"
    assert contract["kind"] == "number"
    assert contract["number"] == 70
    assert contract["report_mode"] == "topic_summary"


def test_session_selector_extracts_numbers_after_saved_session_descriptors():
    cases = (
        ("اكتب ملخص الجلسة المحفوظة رقم 30", 30, "summary"),
        ("اعرض ملخص الجلسة المحفوظة رقم 1", 1, "summary"),
        ("اكتب تقرير الجلسة المحفوظة رقم 22", 22, "full"),
        ("استرجع جلسة العمل المحفوظة رقم 3", 3, "standard"),
    )
    for request, number, report_mode in cases:
        selected = session_selector(request)
        assert selected["kind"] == "number", (request, selected)
        assert selected["number"] == number, (request, selected)
        assert selected["report_mode"] == report_mode, (request, selected)


def test_orchestrator_restores_the_selected_number_not_the_latest(monkeypatch):
    sessions = [
        {"session_id": "session-1", "session_type": "dialogue", "status": "completed",
         "active_goal": "الفن", "dialogue_state": {"session_id": "dialogue-1"}},
        {"session_id": "session-2", "session_type": "dialogue", "status": "completed",
         "active_goal": "Python", "dialogue_state": {"session_id": "dialogue-2"}},
        {"session_id": "session-3", "session_type": "work", "status": "paused",
         "active_goal": "عمل آخر", "next_step": "متابعة"},
    ]
    selected = []
    agent = SimpleNamespace(
        restore_session_snapshot=lambda data: selected.append(data) or True,
        restore_session_context=lambda: False,
        runtime=None,
        _meta=SimpleNamespace(get_version=lambda: "test"),
    )
    orchestrator = Orchestrator(agent)
    monkeypatch.setattr("lab_v4_dev.memory.session_state.get_session_index", lambda: sessions)
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_by_id",
        lambda session_id: next((item for item in sessions if item["session_id"] == session_id), {}),
    )
    monkeypatch.setattr("lab_v4_dev.memory.session_state.load_session", lambda: sessions[-1])
    monkeypatch.setattr("lab_v4_dev.memory.session_state.recoverable_work_checkpoint", lambda data: None)

    result = orchestrator.handle(
        "استرجع الجلسة 1",
        parsed={
            "intent": Intent.SESSION_RESTORE,
            "target": "",
            "context": "system",
            "session_selector": {"kind": "number", "number": 1, "report_mode": "standard"},
        },
        route_decision=_saved_session_decision({"kind": "number", "number": 1}, session_id="session-1"),
    )

    assert result["status"] == "success"
    assert selected and selected[0]["session_id"] == "session-1"
    assert "الفن" in result["text"]


def test_dialogue_topic_survives_example_and_ordinal_return(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "lab_v4_dev.conversation.conversation_manager.gateway_ask",
        lambda prompt, **kwargs: calls.append(prompt) or {
            "status": "success", "text": "رد حواري", "provider_used": "test"
        },
    )
    manager = ConversationManager(
        SimpleNamespace(context=ContextStore()),
        DialogueMemory(ContextStore()),
    )
    manager.process("عن موضوع الفن")
    manager.process("الرسم والنحت والنقش البارز")
    manager.process("مثلا اعطيني مثال")
    result = manager.process("عن الموضوع الذي كنا نتحدث فيه قبل ردين")

    assert result["status"] == "success"
    assert result.get("source") != "dialogue_memory"
    assert calls
    assert "الرسم والنحت والنقش البارز" in calls[-1]


def test_saved_dialogue_is_not_loaded_implicitly_by_a_new_dialogue_memory():
    memory = DialogueMemory(ContextStore())
    assert memory.state.last_topic is None
    assert memory.state.exchange_archive == []


def test_named_social_switch_and_correction_stay_in_dialogue_route(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "lab_v4_dev.conversation.conversation_manager.gateway_ask",
        lambda prompt, **kwargs: {"status": "success", "text": "رد حواري", "provider_used": "test"},
    )
    orchestrator = SimpleNamespace(
        context=ContextStore(),
        handle=lambda *args, **kwargs: calls.append(kwargs.get("parsed")) or {
            "status": "success", "text": "ORCHESTRATOR"
        },
    )
    memory = DialogueMemory(orchestrator.context)
    manager = ConversationManager(orchestrator, memory)

    manager.process("دعنا نتحدث عن الكتب")
    switched = manager.process("حسنا دعنا ننتقل لكتب علم النفس")
    corrected = manager.process("لا قلت موضوع الكتب الذي كنا نناقشه")
    continued = manager.process("اجل اكمل")

    assert getattr(switched["intent"], "value", switched["intent"]) == "personal_chat"
    assert corrected["source"] != "dialogue_memory"
    assert continued["source"] != "dialogue_memory"
    assert not calls
    assert memory.state.last_topic == "الكتب"

def test_previous_saved_dialogue_selector_is_distinct_from_latest_work_session():
    selected = session_selector("حسنا ماذا كنا نقول في الجلسة السابقة")
    assert selected == {"kind": "previous_dialogue", "report_mode": "standard"}
    saved_dialogue = session_selector("هل تستطيع استرجاع حوار الجلسة السابقة المحفوظة")
    assert saved_dialogue == {"kind": "previous_dialogue", "report_mode": "standard"}
    # Generic continuity remains owned by the current dialogue layer.
    assert session_selector("استرجع الجلسة السابقة")["kind"] == "latest"


def test_previous_dialogue_report_skips_live_dialogue_and_work_checkpoint(monkeypatch):
    from lab_v4_dev.memory.session_state import session_selector

    sessions = [
        {
            "session_id": "prior-dialogue-record",
            "session_type": "dialogue",
            "status": "completed",
            "active_goal": "النحت البارز",
            "dialogue_state": {
                "session_id": "prior-dialogue-state",
                "last_topic": "النحت البارز",
                "history": [{"role": "user", "content": "كنا نتحدث عن النحت البارز"}],
                "exchange_archive": [],
            },
        },
        {
            "session_id": "live-dialogue-record",
            "session_type": "dialogue",
            "status": "active",
            "active_goal": "التحية",
            "dialogue_state": {
                "session_id": "live-dialogue-state",
                "last_topic": "التحية",
                "history": [],
                "exchange_archive": [],
            },
        },
        {
            "session_id": "latest-work-record",
            "session_type": "work",
            "status": "paused",
            "active_goal": "إصلاح الكود",
            "context_state": {"current_file": "agent.py"},
        },
    ]
    restored = []
    agent = SimpleNamespace(
        dialogue_memory=SimpleNamespace(
            state=SimpleNamespace(session_id="live-dialogue-state")
        ),
        restore_session_snapshot=lambda data: restored.append(data) or True,
        restore_session_context=lambda: False,
        runtime=None,
        _meta=SimpleNamespace(get_version=lambda: "test"),
    )
    orchestrator = Orchestrator(agent)
    monkeypatch.setattr("lab_v4_dev.memory.session_state.get_session_index", lambda: sessions)
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_by_id",
        lambda session_id: next(
            (item for item in sessions if item["session_id"] == session_id), {}
        ),
    )
    monkeypatch.setattr("lab_v4_dev.memory.session_state.load_session", lambda: sessions[-1])
    monkeypatch.setattr("lab_v4_dev.memory.session_state.recoverable_work_checkpoint", lambda data: None)

    result = orchestrator.handle(
        "حسنا ماذا كنا نقول في الجلسة السابقة",
        parsed={
            "intent": Intent.SESSION_RESTORE,
            "target": "",
            "context": "general",
            "session_selector": session_selector("حسنا ماذا كنا نقول في الجلسة السابقة"),
        },
        route_decision=_saved_session_decision(session_selector("حسنا ماذا كنا نقول في الجلسة السابقة"), session_id="prior-dialogue-record"),
    )

    assert result["status"] == "success"
    assert result["source"] == "saved_session_report"
    assert result["context_action"] == "read_only_report"
    assert result["context_restored"] is None
    assert not restored, "a content-summary request must not mutate active dialogue/work context"
    assert "النحت البارز" in result["text"]
    assert "agent.py" not in result["text"]

def test_session_selector_recognizes_all_saved_session_summary_requests():
    for request in (
        "اعرض ملخصات كل الجلسات",
        "أعطني ملخصات جميع الجلسات المحفوظة",
        "لخص كل الجلسات",
        "اعرض كل الجلسات وملخصاتها",
        "اكتب ملخصات الجلسات المحفوظة كلها",
        "اعرض نلخصات الجلسات السابقة كلها",
        "اعرض ملخصات الجلسة المحفوظة",
    ):
        selected = session_selector(request)
        assert selected["kind"] == "list", (request, selected)
        assert selected["report_mode"] == "summaries", (request, selected)


def test_explicit_previous_session_request_is_not_downgraded_to_live_history():
    # Joined words are common in mobile terminal input and must still select
    # persisted-session restoration instead of the live dialogue archive.
    assert session_selector("ماذاكنا نقول في اخر جلسة")["kind"] == "previous_dialogue"
    for request in (
        "ماذا كنا نقول في اخر جلسة",
        "تحقق اولا ثم اكتب ملخص ماذا كنا نقول في الجلسة السابقة",
        "اعرض سياق الجلسة السابقة",
        "عن اي موضوع كنا نتحدث في الجلسة المحفوظة اكتب تقرير",
    ):
        selected = session_selector(request)
        assert selected["kind"] in {"previous_dialogue", "latest", "list"}, (request, selected)


def test_session_selector_routes_saved_session_summary_wording_to_summary_report():
    for request in (
        "اعرض ملخصات الجلسة المحفوظة",
        "اكتب ملخص الجلسة المحفوظة",
        "قلت لك اكتب ملخصات الجلسات المحفوظة كلها",
    ):
        selected = session_selector(request)
        assert selected["kind"] in {"list", "latest"}, (request, selected)
        assert selected["report_mode"] in {"summaries", "summary"}, (request, selected)


def test_explicit_previous_session_request_reaches_orchestrator(monkeypatch):
    calls = []
    orchestrator = SimpleNamespace(
        context=ContextStore(),
        handle=lambda text, parsed=None, **kwargs: (
            calls.append((text, parsed, kwargs))
            or {"status": "success", "text": "SAVED SESSION PATH"}
        ),
    )
    manager = ConversationManager(orchestrator, DialogueMemory(orchestrator.context))

    result = manager.process("ماذا كنا نقول في اخر جلسة")

    assert result["status"] == "success"
    assert calls, "explicit saved-session request must reach the orchestrator"
    parsed = calls[-1][1]
    assert parsed["intent"] == Intent.SESSION_RESTORE
    assert parsed["session_selector"]["kind"] == "previous_dialogue"
    assert result["text"] == "SAVED SESSION PATH"


def test_all_saved_session_summaries_request_reaches_orchestrator(monkeypatch):
    calls = []
    orchestrator = SimpleNamespace(
        context=ContextStore(),
        handle=lambda text, parsed=None, **kwargs: (
            calls.append((text, parsed, kwargs))
            or {"status": "success", "text": "ALL SAVED SESSION SUMMARIES"}
        ),
    )
    manager = ConversationManager(orchestrator, DialogueMemory(orchestrator.context))

    result = manager.process("قلت لك اكتب ملخصات الجلسات المحفوظة كلها")

    assert result["status"] == "success"
    assert calls, "all-session summary request must reach the orchestrator"
    parsed = calls[-1][1]
    assert parsed["intent"] == Intent.SESSION_RESTORE
    assert parsed["session_selector"]["kind"] == "list"
    assert parsed["session_selector"]["report_mode"] == "summaries"
    assert result["text"] == "ALL SAVED SESSION SUMMARIES"


def test_orchestrator_returns_semantic_summary_for_each_saved_session(monkeypatch):
    sessions = [
        {
            "session_id": "dialogue-art-001",
            "session_type": "dialogue",
            "status": "completed",
            "active_goal": "الرسم والنحت",
            "next_step": "متابعة النقش البارز",
            "dialogue_state": {
                "session_id": "dialogue-art-001",
                "last_topic": "الرسم والنحت",
                "history": [],
                "exchange_archive": [],
            },
        },
        {
            "session_id": "work-tests-002",
            "session_type": "work",
            "status": "paused",
            "active_goal": "إصلاح الاختبارات",
            "next_step": "تشغيل الاختبارات المستهدفة",
            "completed_work": ["إضافة اختبار ارتدادي"],
            "context_state": {"subject": "إصلاح الاختبارات"},
        },
    ]
    agent = SimpleNamespace(
        restore_session_snapshot=lambda _data: True,
        restore_session_context=lambda: False,
        runtime=None,
        _meta=SimpleNamespace(get_version=lambda: "test"),
    )
    orchestrator = Orchestrator(agent)
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_index",
        lambda: sessions,
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_by_id",
        lambda session_id: next(
            (item for item in sessions if item["session_id"] == session_id), {}
        ),
    )

    request = "اعرض ملخصات كل الجلسات"
    result = orchestrator.handle(
        request,
        parsed={
            "intent": Intent.SESSION_RESTORE,
            "target": "",
            "context": "system",
            "session_selector": session_selector(request),
        },
        route_decision=_saved_session_decision(session_selector(request)),
    )

    assert result["status"] == "success"
    assert "ملخصات الجلسات المحفوظة" in result["text"]
    assert "الرسم والنحت" in result["text"]
    assert "متابعة النقش البارز" in result["text"]
    assert "إصلاح الاختبارات" in result["text"]
    assert "تشغيل الاختبارات المستهدفة" in result["text"]
    assert len(result["sessions"]) == 2


def test_dialogue_restore_summary_uses_saved_topic_and_stop_point():
    from lab_v4_dev.memory.session_state import build_session_restore_summary

    sid = "dialogue-summary-test"
    saved = {
        "session_id": sid,
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": sid,
            "last_topic": "النحت البارز",
            "exchange_archive": [
                {
                    "session_id": sid,
                    "user": "ما الفرق بين النحت البارز والغائر؟",
                    "assistant": "الفرق هو اتجاه بروز الشكل عن السطح.",
                    "target": "النحت البارز",
                }
            ],
        },
    }
    summary = build_session_restore_summary(saved)
    assert summary.startswith("# ملخص الجلسة: النحت البارز")
    assert "النحت البارز" in summary
    assert "نقطة التوقف:" in summary
    assert "قارن الحوار بين" in summary
    assert "يوضح الرد أن اتجاه بروز الشكل عن السطح" in summary
    assert "ما الفرق بين النحت البارز والغائر؟" not in summary
    assert "الفرق هو اتجاه بروز الشكل عن السطح." not in summary


def test_explicit_saved_transcript_request_selects_transcript_mode():
    from lab_v4_dev.memory.session_state import build_session_restore_summary, session_selector

    sid = "dialogue-transcript-test"
    saved = {
        "session_id": sid,
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": sid,
            "last_topic": "الرسم",
            "exchange_archive": [
                {"session_id": sid, "user": "رسالة أصلية 1", "assistant": "رد أصلي 1"},
                {"session_id": sid, "user": "رسالة أصلية 2", "assistant": "رد أصلي 2"},
            ],
        },
    }
    selected = session_selector("اعرض نص الحوار المحفوظ حرفيًا")
    transcript = build_session_restore_summary(saved, report_mode=selected["report_mode"])
    assert selected["kind"] == "previous_dialogue"
    assert selected["report_mode"] == "transcript"
    assert transcript.index("رسالة أصلية 1") < transcript.index("رد أصلي 1")
    assert transcript.index("رد أصلي 1") < transcript.index("رسالة أصلية 2")


def test_explicit_saved_transcript_request_is_not_downgraded_to_live_dialogue():
    calls = []
    orchestrator = SimpleNamespace(
        context=ContextStore(),
        handle=lambda text, parsed=None, **kwargs: (
            calls.append((text, parsed)) or {"status": "success", "text": "TRANSCRIPT PATH"}
        ),
    )
    manager = ConversationManager(orchestrator, DialogueMemory(orchestrator.context))
    result = manager.process("اعرض نص الحوار المحفوظ حرفيًا")

    assert result["status"] == "success"
    assert calls
    parsed = calls[-1][1]
    assert parsed["intent"] == Intent.SESSION_RESTORE
    assert parsed["session_selector"]["kind"] == "previous_dialogue"
    assert parsed["session_selector"]["report_mode"] == "transcript"

def test_work_session_summary_request_selects_work_only_summaries():
    selected = session_selector("ما مضمون جلسات العمل؟")
    assert selected == {
        "kind": "list",
        "session_type": "work",
        "report_mode": "summaries",
    }


def test_unspecified_previously_discussed_topic_selects_saved_dialogue():
    selected = session_selector("ما الموضوع الذي ناقشناه سابقًا؟")
    assert selected["kind"] == "previous_dialogue"
    assert selected["report_mode"] == "standard"

def test_work_session_summary_lists_work_records_without_dialogues(monkeypatch):
    sessions = [
        {
            "session_id": "dialogue-art-filter",
            "session_type": "dialogue",
            "status": "completed",
            "active_goal": "الرسم والنحت",
            "dialogue_state": {
                "session_id": "dialogue-art-filter",
                "last_topic": "الرسم والنحت",
                "history": [],
                "exchange_archive": [],
            },
        },
        {
            "session_id": "work-project-filter",
            "session_type": "work",
            "status": "paused",
            "active_goal": "إصلاح الاختبارات",
            "next_step": "تشغيل الاختبارات المستهدفة",
            "context_state": {"subject": "إصلاح الاختبارات"},
        },
    ]
    agent = SimpleNamespace(
        restore_session_snapshot=lambda _data: True,
        restore_session_context=lambda: False,
        runtime=None,
        _meta=SimpleNamespace(get_version=lambda: "test"),
    )
    orchestrator = Orchestrator(agent)
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_index",
        lambda: sessions,
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_by_id",
        lambda session_id: next(
            (item for item in sessions if item["session_id"] == session_id), {}
        ),
    )

    request = "ما مضمون جلسات العمل؟"
    result = orchestrator.handle(
        request,
        parsed={
            "intent": Intent.SESSION_RESTORE,
            "target": "",
            "context": "system",
            "session_selector": session_selector(request),
        },
        route_decision=_saved_session_decision(session_selector(request)),
    )

    assert result["status"] == "success"
    assert "إصلاح الاختبارات" in result["text"]
    assert "تشغيل الاختبارات المستهدفة" in result["text"]
    assert "الرسم والنحت" not in result["text"]
    assert len(result["sessions"]) == 1

def test_prior_session_content_questions_select_saved_dialogue_semantically():
    for request in (
        "نعم اريد ان نتحدث عن موضوع في الجلسة السابقة",
        "ما مظمون الجلسة السابقة",
        "ماذا كنا نقول في اخر جلسة اكتب ملخص الجلسة السابقة",
        "ماهو اخر موضوع ناقشناه سابقا",
    ):
        selected = session_selector(request)
        assert selected["kind"] == "previous_dialogue", (request, selected)

    # A generic restore command remains deliberately ambiguous without a
    # content question; do not silently change its established meaning.
    assert session_selector("استرجع الجلسة السابقة")["kind"] == "latest"


def test_previous_topic_recall_cannot_be_downgraded_to_live_history(monkeypatch):
    calls = []
    orchestrator = SimpleNamespace(
        context=ContextStore(),
        handle=lambda text, parsed=None, **kwargs: (
            calls.append((text, parsed))
            or {"status": "success", "text": "SAVED DIALOGUE OWNER"}
        ),
    )
    memory = DialogueMemory(orchestrator.context)
    # A populated live archive used to trigger a second routing decision that
    # stole this already-classified saved-dialogue request.
    memory.state.exchange_archive = [
        {
            "session_id": memory.state.session_id,
            "user": "نتحدث الآن عن التحية",
            "assistant": "هذا تبادل من الحوار الحي",
            "target": "التحية",
            "context_kind": "dialogue",
        }
    ]
    manager = ConversationManager(orchestrator, memory)
    result = manager.process("ماهو اخر موضوع ناقشناه سابقا")

    assert result["status"] == "success"
    assert result["text"] == "SAVED DIALOGUE OWNER"
    assert calls, "previous saved-dialogue requests must reach the session restore owner"
    parsed = calls[-1][1]
    assert parsed["intent"] == Intent.SESSION_RESTORE
    assert parsed["session_selector"]["kind"] == "previous_dialogue"

def test_live_dialogue_recall_is_not_mistaken_for_a_saved_session():
    for request in (
        "ماذا كنا نقول؟",
        "ماذا كنا نقول في الردود السابقة؟",
        "اكتب ملخص الحوار السابق عن الموضوع",
    ):
        selected = session_selector(request)
        assert selected["kind"] == "none", (request, selected)

    # Explicit session identity still routes to persisted-dialogue restoration.
    assert session_selector("ما مظمون الجلسة السابقة")["kind"] == "previous_dialogue"
    assert session_selector(
        "نعم اريد ان نتحدث عن موضوع في الجلسة السابقة"
    )["kind"] == "previous_dialogue"

def test_numbered_saved_session_summary_is_read_only_and_reports_the_selected_record(monkeypatch):
    sessions = [
        {
            "session_id": "dialogue-art-record",
            "session_type": "dialogue",
            "active_goal": "الفن التجريدي",
            "dialogue_state": {
                "session_id": "dialogue-art-record",
                "last_topic": "الفن التجريدي",
                "exchange_archive": [
                    {
                        "session_id": "dialogue-art-record",
                        "user": "كيف نستخدم اللون في الفن التجريدي؟",
                        "assistant": "تختلف المعالجة بحسب التكوين والهدف التعبيري.",
                        "target": "الفن التجريدي وتقنيات اللون",
                    }
                ],
            },
        },
        {
            "session_id": "dialogue-python-record",
            "session_type": "dialogue",
            "active_goal": "Python",
            "dialogue_state": {
                "session_id": "dialogue-python-record",
                "last_topic": "Python",
                "exchange_archive": [
                    {
                        "session_id": "dialogue-python-record",
                        "user": "ما الفرق بين القائمة والقاموس؟",
                        "assistant": "القائمة تحفظ ترتيب العناصر، والقاموس يربط مفاتيح بقيم.",
                        "target": "هياكل البيانات في Python",
                    }
                ],
            },
        },
    ]
    restore_calls = []
    agent = SimpleNamespace(
        restore_session_snapshot=lambda data: restore_calls.append(data) or True,
        restore_session_context=lambda: restore_calls.append("current-context") or True,
        runtime=None,
        _meta=SimpleNamespace(get_version=lambda: "test"),
    )
    orchestrator = Orchestrator(agent)
    context_before = getattr(orchestrator.context, "last_result", None)
    monkeypatch.setattr("lab_v4_dev.llm.gateway.ask", lambda *args, **kwargs: {"status": "error", "text": ""})
    monkeypatch.setattr("lab_v4_dev.memory.session_state.get_session_index", lambda: sessions)
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_by_id",
        lambda session_id: next(
            (item for item in sessions if item["session_id"] == session_id), {}
        ),
    )
    monkeypatch.setattr("lab_v4_dev.memory.session_state.load_session", lambda: {})
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.recoverable_work_checkpoint",
        lambda data: None,
    )

    request = "اكتب ملخص الجلسة المحفوظة رقم 2"
    selected = session_selector(request)
    assert selected == {"kind": "number", "number": 2, "report_mode": "summary"}

    decision = RouteDecision(
        route="L-SESSION",
        session_scope="saved_number",
        session_ref=SessionRef(session_id="dialogue-python-record", number=2),
        output_kind="summary",
        evidence_scope="saved_session",
        provider_allowed=True,
        intent=Intent.SESSION_RESTORE,
    )
    result = orchestrator.handle(
        request,
        parsed={
            "intent": Intent.SESSION_RESTORE,
            "target": "",
            "context": "system",
            "session_selector": selected,
        },
        route_decision=decision,
    )

    assert result["status"] == "success"
    assert result["source"] == "saved_session_report"
    assert result["context_action"] == "read_only_report"
    assert result["context_restored"] is None
    assert result["session_id"] == "dialogue-python-record"
    assert "Python" in result["text"]
    assert "هياكل البيانات في Python" in result["text"]
    assert "الفن التجريدي" not in result["text"]
    assert "ما الفرق بين القائمة والقاموس؟" not in result["text"]
    assert not restore_calls
    assert getattr(orchestrator.context, "last_result", None) is context_before

def test_numbered_saved_dialogue_summary_uses_only_selected_records_for_provider(monkeypatch):
    sessions = [
        {
            "session_id": "art-saved-1",
            "session_type": "dialogue",
            "active_goal": "الفن التجريدي",
            "dialogue_state": {
                "session_id": "art-saved-1",
                "last_topic": "الفن التجريدي",
                "exchange_archive": [
                    {"session_id": "art-saved-1", "user": "كيف نختار الألوان؟",
                     "assistant": "تؤثر العلاقة بين الألوان في التكوين التعبيري.",
                     "target": "تقنيات اللون"},
                ],
            },
        },
        {
            "session_id": "python-saved-2",
            "session_type": "dialogue",
            "active_goal": "هياكل البيانات",
            "dialogue_state": {
                "session_id": "python-saved-2",
                "last_topic": "هياكل البيانات في Python",
                "exchange_archive": [
                    {"session_id": "python-saved-2", "user": "ما الفرق بين القائمة والقاموس؟",
                     "assistant": "القائمة تحفظ ترتيبًا؛ القاموس يربط المفاتيح بالقيم.",
                     "target": "هياكل البيانات في Python"},
                ],
            },
        },
    ]
    observed = []
    restore_calls = []
    def fake_gateway(prompt, **kwargs):
        observed.append((prompt, kwargs))
        return {"status": "success", "text": "تناول الحوار الفرق البنيوي بين القوائم والقواميس واستخدام كل نوع. [تبادل محفوظ 1]"}

    monkeypatch.setattr("lab_v4_dev.llm.gateway.ask", fake_gateway)
    agent = SimpleNamespace(
        restore_session_snapshot=lambda data: restore_calls.append(data) or True,
        restore_session_context=lambda: restore_calls.append("current-context") or True,
        runtime=None,
        _meta=SimpleNamespace(get_version=lambda: "test"),
    )
    orchestrator = Orchestrator(agent)
    monkeypatch.setattr("lab_v4_dev.memory.session_state.get_session_index", lambda: sessions)
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_by_id",
        lambda session_id: next((item for item in sessions if item["session_id"] == session_id), {}),
    )
    monkeypatch.setattr("lab_v4_dev.memory.session_state.load_session", lambda: {})
    monkeypatch.setattr("lab_v4_dev.memory.session_state.recoverable_work_checkpoint", lambda data: None)

    request = "اكتب ملخص الجلسة المحفوظة رقم 2"
    selected = session_selector(request)
    decision = RouteDecision(
        route="L-SESSION",
        session_scope="saved_number",
        session_ref=SessionRef(session_id="python-saved-2", number=2),
        output_kind="summary",
        evidence_scope="saved_session",
        provider_allowed=True,
        intent=Intent.SESSION_RESTORE,
    )
    result = orchestrator.handle(
        request,
        parsed={
            "intent": Intent.SESSION_RESTORE,
            "target": "",
            "context": "system",
            "session_selector": selected,
        },
        route_decision=decision,
    )

    assert result["source"] == "saved_session_report"
    assert result["session_id"] == "python-saved-2"
    assert "الفرق البنيوي بين القوائم والقواميس" in result["text"]
    assert observed and "هياكل البيانات في Python" in observed[0][0]
    assert "الفن التجريدي" not in observed[0][0]
    assert "تؤثر العلاقة بين الألوان" not in observed[0][0]
    assert result["provider_synthesis_used"] is True
    assert "لا تكرر الفكرة نفسها" in observed[0][0]
    assert "ستُحذف قبل العرض" in observed[0][0]
    assert "لا تعرض الرسائل الأصلية" in observed[0][0]
    assert result["output_kind"] == "summary"
    assert result["evidence_exchange_ids"] == ["python-saved-2:1"]
    assert not restore_calls



def test_explicit_session_number_never_falls_back_to_current_when_identity_mismatches(monkeypatch):
    selected = {
        "session_id": "saved-session-1",
        "session_type": "dialogue",
        "status": "completed",
        "active_goal": "الفن التجريدي",
        "dialogue_state": {"session_id": "saved-session-1", "last_topic": "الفن التجريدي"},
    }
    wrong_detail = {
        "session_id": "live-current-session",
        "session_type": "dialogue",
        "status": "active",
        "active_goal": "التحية الحالية",
        "dialogue_state": {"session_id": "live-current-session", "last_topic": "التحية الحالية"},
    }
    agent = SimpleNamespace(
        restore_session_snapshot=lambda _data: True,
        restore_session_context=lambda: False,
        runtime=None,
        _meta=SimpleNamespace(get_version=lambda: "test"),
    )
    orchestrator = Orchestrator(agent)
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_index",
        lambda: [selected],
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_by_id",
        lambda session_id: wrong_detail if session_id == "saved-session-1" else {},
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.load_session",
        lambda: wrong_detail,
    )

    result = orchestrator.handle(
        "اكتب ملخص الجلسة المحفوظة رقم 1",
        parsed={
            "intent": Intent.SESSION_RESTORE,
            "target": "",
            "context": "system",
            "session_selector": {
                "kind": "number",
                "number": 1,
                "report_mode": "summary",
            },
        },
        route_decision=_saved_session_decision({"kind": "number", "number": 1}, session_id="saved-session-1"),
    )

    assert result["status"] == "needs_clarification"
    assert result["source"] == "saved_session_identity_guard"
    assert result["requested_session_id"] == "saved-session-1"
    assert result["resolved_session_id"] == "live-current-session"
    assert "لم أستبدلها" in result["text"]
    assert "التحية الحالية" not in result["text"]


def test_semantic_dialogue_summary_excludes_greetings_and_session_commands():
    from lab_v4_dev.memory.session_state import build_session_restore_summary

    sid = "dialogue-summary-control-filter"
    saved = {
        "session_id": sid,
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": sid,
            "last_topic": "حفظ سياق الحوار",
            "exchange_archive": [
                {
                    "session_id": sid,
                    "user": "كيفك ايها الوكيل",
                    "assistant": "أنا بخير، شكرًا لسؤالك.",
                    "target": "حفظ سياق الحوار",
                },
                {
                    "session_id": sid,
                    "user": "دعنا نتحدث عن الفن التجريدي وتقنيات اللون",
                    "assistant": "يمكن تناول الفن التجريدي من خلال اللون والتكوين.",
                    "target": "الفن التجريدي وتقنيات اللون",
                },
                {
                    "session_id": sid,
                    "user": "اكتب ملخص الجلسة المحفوظة رقم 1",
                    "assistant": "سأراجع الجلسة المحددة.",
                    "target": "حفظ سياق الحوار",
                },
            ],
        },
    }

    summary = build_session_restore_summary(saved)

    assert "الفن التجريدي وتقنيات اللون" in summary
    assert "كيفك ايها الوكيل" not in summary
    assert "اكتب ملخص الجلسة المحفوظة رقم 1" not in summary
    assert "نص الحوار المحفوظ حرفيًا" not in summary


def test_literal_transcript_keeps_control_turns_while_semantic_summary_filters_them():
    from lab_v4_dev.memory.session_state import build_session_restore_summary

    sid = "dialogue-summary-vs-transcript"
    saved = {
        "session_id": sid,
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": sid,
            "last_topic": "الرسم",
            "exchange_archive": [
                {
                    "session_id": sid,
                    "user": "اعرض ملخص الجلسة المحفوظة",
                    "assistant": "سأحلل الجلسة.",
                    "target": "حفظ سياق الحوار",
                },
                {
                    "session_id": sid,
                    "user": "دعنا نتحدث عن الرسم",
                    "assistant": "الرسم يستخدم الخط واللون والتكوين.",
                    "target": "الرسم",
                },
            ],
        },
    }

    semantic = build_session_restore_summary(saved)
    transcript = build_session_restore_summary(saved, report_mode="transcript")

    assert "اعرض ملخص الجلسة المحفوظة" not in semantic
    assert "اعرض ملخص الجلسة المحفوظة" in transcript
    assert "دعنا نتحدث عن الرسم" in transcript


def test_session_lookup_rejects_detail_file_with_mismatched_embedded_identity(monkeypatch):
    from lab_v4_dev.memory.session_state import get_session_by_id

    wanted = {
        "session_id": "saved-session-requested",
        "session_type": "dialogue",
        "title": "الفن التجريدي",
        "summary": "حوار عن الفن التجريدي",
    }
    wrong_detail = {
        "session_id": "live-current-session",
        "session_type": "dialogue",
        "title": "التحية الحالية",
        "dialogue_state": {
            "session_id": "live-current-session",
            "last_topic": "التحية الحالية",
        },
    }
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.load_session",
        lambda: wrong_detail,
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state._load_session_detail",
        lambda _session_id: wrong_detail,
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_index",
        lambda: [wanted],
    )

    result = get_session_by_id("saved-session-requested")

    assert result["session_id"] == "saved-session-requested"
    assert result["title"] == "الفن التجريدي"
    assert "dialogue_state" not in result

def test_get_session_by_number_resolves_the_stable_index_identity(monkeypatch):
    from lab_v4_dev.memory.session_state import get_session_by_number

    sessions = [
        {"session_id": "saved-dialogue-01", "session_type": "dialogue", "active_goal": "الفن"},
        {"session_id": "saved-work-10", "session_type": "work", "active_goal": "اختبارات"},
        {"session_id": "saved-dialogue-22", "session_type": "dialogue", "active_goal": "النحت"},
    ]
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_index",
        lambda: sessions,
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_by_id",
        lambda session_id: next(
            (item for item in sessions if item["session_id"] == session_id), {}
        ),
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.load_session",
        lambda: {"session_id": "unrelated-live-session", "session_type": "dialogue"},
    )

    assert get_session_by_number(1)["session_id"] == "saved-dialogue-01"
    assert get_session_by_number(2)["session_id"] == "saved-work-10"
    assert get_session_by_number(3)["session_id"] == "saved-dialogue-22"
    assert get_session_by_number(0) == {}
    assert get_session_by_number(4) == {}
    assert get_session_by_number("not-a-number") == {}


def test_dialogue_brief_summary_is_semantic_and_ignores_control_turn_as_topic():
    from lab_v4_dev.memory.session_state import build_session_brief_summary

    sid = "saved-art-semantic-01"
    saved = {
        "session_id": sid,
        "session_type": "dialogue",
        "active_goal": "حفظ سياق الحوار",
        "dialogue_state": {
            "session_id": sid,
            "last_topic": "كيفك ايها الوكيل",
            "exchange_archive": [
                {
                    "session_id": sid,
                    "user": "كيفك ايها الوكيل",
                    "assistant": "أنا بخير، شكرًا لسؤالك.",
                    "target": "",
                },
                {
                    "session_id": sid,
                    "user": "ما الفرق بين النحت البارز والنحت الغائر؟",
                    "assistant": "الفرق يرتبط ببروز الشكل عن سطح الخلفية.",
                    "target": "النحت البارز والنحت الغائر",
                },
            ],
        },
    }

    brief = build_session_brief_summary(saved)

    assert brief["session_id"] == sid
    assert brief["topic"] == "النحت البارز والنحت الغائر"
    assert "الخلاصة الدلالية" in brief["summary"]
    assert "ما الفرق بين النحت البارز والنحت الغائر؟" not in brief["summary"]
    assert "أنا بخير" not in brief["summary"]

def test_offline_dialogue_insights_preserve_both_sides_of_comparison():
    from lab_v4_dev.memory.session_state import _dialogue_exchange_insights

    insights = _dialogue_exchange_insights({
        "user": "ما الفرق بين القائمة والقاموس؟",
        "assistant": "القائمة تحفظ ترتيب العناصر؛ القاموس يربط المفاتيح بالقيم.",
        "target": "هياكل البيانات في Python",
    })
    combined = " ".join(insights)
    assert "القائمة تحفظ ترتيب العناصر" in combined
    assert "القاموس يربط المفاتيح بالقيم" in combined
    assert "ما الفرق بين القائمة والقاموس؟" not in combined




def test_explicit_numbered_factual_question_selects_exact_saved_session():
    request = "ما الأدوات التي ذكرتها لك في الجلسة 72؟"
    selected = session_selector(request)
    assert selected["kind"] == "number"
    assert selected["number"] == 72
    contract = session_route_contract(request)
    assert contract["kind"] == "number"
    assert contract["report_mode"] == "recall"
    assert contract["output_kind"] == "summary"


def test_saved_dialogue_evidence_retrieval_finds_user_details_and_preserves_attribution():
    session = {
        "session_id": "saved-72",
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": "saved-72",
            "exchange_archive": [
                {
                    "session_id": "saved-72",
                    "user": "سأستخدم سكينًا ومفك براغٍ وملعقة لتشكيل الجبس.",
                    "assistant": "هذه أدوات منزلية بسيطة يمكن استخدامها لتشكيل السطح.",
                },
                {
                    "session_id": "saved-72",
                    "user": "سأضيف الذهبي والأبيض والأزرق بعد الطلاء الأسود.",
                    "assistant": "يمكن تنسيق هذه الألوان بنسب متوازنة.",
                },
            ],
        },
    }
    evidence = retrieve_dialogue_evidence(session, "ما الأدوات التي ذكرتها؟")
    assert evidence
    assert "سكين" in evidence[0]["user"]
    assert evidence[0]["session_id"] == "saved-72"


def test_full_dialogue_report_keeps_user_and_assistant_evidence_separate():
    session = {
        "session_id": "saved-72",
        "session_type": "dialogue",
        "updated_at": "2026-11-08T10:00:00",
        "dialogue_state": {
            "session_id": "saved-72",
            "last_topic": "الفن التجريدي والنقش البارز",
            "exchange_archive": [
                {
                    "session_id": "saved-72",
                    "user": "صببت الجبس بسماكة ثلاثة سنتيمترات داخل إطار خشبي.",
                    "assistant": "يمكن تشكيل الجبس بعد جفافه.",
                },
                {
                    "session_id": "saved-72",
                    "user": "سأستخدم الذهبي والأبيض والأزرق.",
                    "assistant": "يمكن توزيع الألوان بصورة متوازنة.",
                },
            ],
        },
    }
    report = build_session_restore_summary(session, report_mode="full")
    assert "ملحق الأدلة الأصلية المرتبة زمنيًا" not in report
    assert "مساهمة المستخدم:" not in report
    assert "رد الوكيل:" not in report
    assert "[التبادل" not in report
    assert "ثلاثة سنتيمترات" in report
    assert "يمكن تشكيل الجبس بعد جفافه." in report


def test_numbered_factual_question_uses_read_only_evidence_retrieval(monkeypatch):
    session = {
        "session_id": "saved-72",
        "session_type": "dialogue",
        "status": "completed",
        "dialogue_state": {
            "session_id": "saved-72",
            "last_topic": "الفن التجريدي",
            "exchange_archive": [
                {
                    "session_id": "saved-72",
                    "user": "استخدمت سكينًا ومفك براغٍ وملعقة لتشكيل الجبس.",
                    "assistant": "هذه أدوات مناسبة للتشكيل اليدوي.",
                },
            ],
        },
    }
    restored = []
    agent = SimpleNamespace(
        restore_session_snapshot=lambda data: restored.append(data) or True,
        restore_session_context=lambda: False,
        runtime=None,
        _meta=SimpleNamespace(get_version=lambda: "test"),
    )
    orchestrator = Orchestrator(agent)
    indexed_sessions = [
        {"session_id": f"older-session-{number}", "session_type": "dialogue"}
        for number in range(1, 72)
    ] + [session]
    monkeypatch.setattr("lab_v4_dev.memory.session_state.get_session_index", lambda: indexed_sessions)
    monkeypatch.setattr("lab_v4_dev.memory.session_state.get_session_by_number", lambda number: session if number == 72 else {})
    monkeypatch.setattr("lab_v4_dev.memory.session_state.get_session_by_id", lambda session_id: session if session_id == "saved-72" else {})
    monkeypatch.setattr("lab_v4_dev.memory.session_state.load_session", lambda: {})
    monkeypatch.setattr("lab_v4_dev.memory.session_state.recoverable_work_checkpoint", lambda data: None)

    request = "ما الأدوات التي ذكرتها لك في الجلسة 72؟"
    result = orchestrator.handle(
        request,
        parsed={
            "intent": Intent.SESSION_RESTORE,
            "target": "",
            "context": "system",
            "session_selector": session_route_contract(request),
        },
        route_decision=_saved_session_decision(session_route_contract(request), session_id="saved-72"),
    )
    assert result["status"] == "success"
    assert result["source"] == "saved_session_evidence_retrieval"
    assert "سكينًا" in result["text"]
    assert result["context_restored"] is None
    assert not restored



def test_saved_dialogue_evidence_rejects_mismatched_nested_session_identity():
    session = {
        "session_id": "outer-session",
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": "different-session",
            "exchange_archive": [
                {
                    "session_id": "different-session",
                    "user": "المعلومة التي لا تخص الجلسة المحددة.",
                    "assistant": "رد غير تابع للسجل الخارجي.",
                },
            ],
        },
    }
    assert retrieve_dialogue_evidence(session, "المعلومة") == []



def test_numbered_factual_question_without_terminal_punctuation_is_still_recall():
    request = "ما الأدوات التي ذكرتها لك في الجلسة 72"
    selected = session_route_contract(request)
    assert selected["kind"] == "number"
    assert selected["number"] == 72
    assert selected["report_mode"] == "recall"



def test_numbered_factual_session_question_selects_evidence_recall_without_action_verb():
    selected = session_selector("ما الأدوات التي ذكرتها لك في الجلسة 72؟")

    assert selected == {
        "kind": "number",
        "number": 72,
        "report_mode": "recall",
    }


def test_numbered_factual_session_question_accepts_arabic_indic_digits():
    selected = session_selector("ما الألوان التي ذكرتها في الجلسة ٧٢؟")

    assert selected == {
        "kind": "number",
        "number": 72,
        "report_mode": "recall",
    }


def test_explicit_numbered_session_summary_is_not_misrouted_to_factual_recall():
    selected = session_selector("ما ملخص الجلسة 72؟")

    assert selected["kind"] == "number"
    assert selected["number"] == 72
    assert selected["report_mode"] != "recall"



def test_numbered_restore_capability_question_is_not_reclassified_as_factual_recall():
    contract = session_route_contract("هل يمكنك استرجاع الجلسة 72؟")

    assert contract["kind"] == "number"
    assert contract["number"] == 72
    assert contract["report_mode"] != "recall"
    assert contract["output_kind"] == "capability"



def test_numbered_session_reports_accept_attached_arabic_prepositions():
    prompts = (
        "اكتب تقريرًا تحليليًا للجلسة 72",
        "اكتب تقريرًا تحليليًا بالجلسة 72",
        "اكتب تقريرًا تحليليًا في الجلسة 72",
        "اكتب تقريرًا تحليليًا من الجلسة 72",
    )
    for prompt in prompts:
        selected = session_selector(prompt)
        assert selected["kind"] == "number", (prompt, selected)
        assert selected["number"] == 72, (prompt, selected)
        assert selected["report_mode"] == "full", (prompt, selected)



def test_saved_dialogue_report_uses_full_transcript_not_only_live_window(monkeypatch):
    session_id = "long-dialogue-session"
    transcript = [
        {
            "exchange_id": f"{session_id}:{index}",
            "session_id": session_id,
            "user": f"تفصيل محفوظ قديم رقم {index} عن موضوع البحث الكامل",
            "assistant": f"شرح موثق للتفصيل رقم {index} ضمن النقاش.",
            "target": "موضوع البحث الكامل",
            "timestamp": f"2026-01-01T00:{index:02d}:00",
        }
        for index in range(1, 41)
    ]
    session = {
        "session_id": session_id,
        "session_type": "dialogue",
        "active_goal": "موضوع البحث الكامل",
        "dialogue_state": {
            "session_id": session_id,
            "last_topic": "موضوع البحث الكامل",
            "transcript_archive": transcript,
            "exchange_archive": transcript[-32:],
        },
    }
    observed = []
    def fake_gateway(prompt, **kwargs):
        observed.append(prompt)
        import re
        first_ref = re.search(r"\[تبادل محفوظ (\d+)\]", prompt)
        citation = first_ref.group(0) if first_ref else "[تبادل محفوظ 1]"
        return {
            "status": "success",
            "text": f"## محور النقاش\nتناول السجل التفاصيل المتتابعة للموضوع. {citation}",
        }

    monkeypatch.setattr("lab_v4_dev.llm.gateway.ask", fake_gateway)
    agent = SimpleNamespace(
        restore_session_snapshot=lambda _data: True,
        restore_session_context=lambda: True,
        runtime=None,
        _meta=SimpleNamespace(get_version=lambda: "test"),
    )
    orchestrator = Orchestrator(agent)
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_index",
        lambda: [session],
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_by_id",
        lambda _session_id: session if _session_id == session_id else {},
    )
    monkeypatch.setattr("lab_v4_dev.memory.session_state.load_session", lambda: {})
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.recoverable_work_checkpoint",
        lambda _data: None,
    )

    request = "اكتب ملخص الجلسة المحفوظة رقم 1"
    decision = RouteDecision(
        route="L-SESSION",
        session_scope="saved_number",
        session_ref=SessionRef(session_id=session_id, number=1),
        output_kind="summary",
        evidence_scope="saved_session",
        provider_allowed=True,
        intent=Intent.SESSION_RESTORE,
    )
    result = orchestrator.handle(
        request,
        parsed={
            "intent": Intent.SESSION_RESTORE,
            "target": "",
            "context": "system",
            "session_selector": session_selector(request),
        },
        route_decision=decision,
    )

    assert result["status"] == "success"
    assert len(result["evidence_exchange_ids"]) == 40
    assert result["evidence_exchange_ids"][0] == f"{session_id}:1"
    assert result["evidence_exchange_ids"][-1] == f"{session_id}:40"
    assert len(observed) > 1
    assert any("تفصيل محفوظ قديم رقم 1" in prompt for prompt in observed)
    assert any("تفصيل محفوظ قديم رقم 40" in prompt for prompt in observed)
    assert result["provider_synthesis_used"] is True
    assert "[تبادل محفوظ" not in result["text"]
    assert "رسالة المستخدم:" not in result["text"]


def test_saved_dialogue_provider_synthesis_never_silently_truncates_full_evidence(monkeypatch):
    session_id = "oversized-dialogue-session"
    transcript = [
        {
            "exchange_id": f"{session_id}:{index}",
            "session_id": session_id,
            "user": f"معلومة محفوظة رقم {index}: " + ("تفصيل أصلي " * 70),
            "assistant": f"رد محفوظ رقم {index}: " + ("شرح موثق " * 70),
            "target": "موضوع طويل",
            "timestamp": f"2026-01-01T00:{index:02d}:00",
        }
        for index in range(1, 45)
    ]
    session = {
        "session_id": session_id,
        "session_type": "dialogue",
        "active_goal": "موضوع طويل",
        "dialogue_state": {
            "session_id": session_id,
            "last_topic": "موضوع طويل",
            "transcript_archive": transcript,
            "exchange_archive": transcript[-32:],
        },
    }
    provider_calls = []
    monkeypatch.setattr(
        "lab_v4_dev.llm.gateway.ask",
        lambda prompt, **kwargs: provider_calls.append(prompt) or {
            "status": "success",
            "text": "ملخص غير مكتمل. [تبادل محفوظ 1]",
        },
    )
    agent = SimpleNamespace(
        restore_session_snapshot=lambda _data: True,
        restore_session_context=lambda: True,
        runtime=None,
        _meta=SimpleNamespace(get_version=lambda: "test"),
    )
    orchestrator = Orchestrator(agent)
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_index",
        lambda: [session],
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_by_id",
        lambda _session_id: session if _session_id == session_id else {},
    )
    monkeypatch.setattr("lab_v4_dev.memory.session_state.load_session", lambda: {})
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.recoverable_work_checkpoint",
        lambda _data: None,
    )

    request = "اكتب ملخص الجلسة المحفوظة رقم 1"
    decision = RouteDecision(
        route="L-SESSION",
        session_scope="saved_number",
        session_ref=SessionRef(session_id=session_id, number=1),
        output_kind="summary",
        evidence_scope="saved_session",
        provider_allowed=True,
        intent=Intent.SESSION_RESTORE,
    )
    result = orchestrator.handle(
        request,
        parsed={
            "intent": Intent.SESSION_RESTORE,
            "target": "",
            "context": "system",
            "session_selector": session_selector(request),
        },
        route_decision=decision,
    )

    assert result["status"] == "success"
    assert provider_calls
    assert result["provider_synthesis_allowed"] is True
    assert result["provider_synthesis_attempted"] is True
    assert len(result["evidence_exchange_ids"]) == 44
    assert any("معلومة محفوظة رقم 1" in prompt for prompt in provider_calls)
    assert any("معلومة محفوظة رقم 44" in prompt for prompt in provider_calls)



def test_saved_session_stop_point_uses_summary_output_contract():
    contract = session_route_contract("أين توقفنا في الجلسة رقم 72؟")

    assert contract["kind"] == "number"
    assert contract["report_mode"] == "progress"
    assert contract["output_kind"] == "summary"
    assert contract["output_kind"] in {
        "none", "brief", "summary", "report", "topic_summary",
        "transcript", "list", "continue_topic", "capability",
    }



def test_literal_transcript_includes_clarification_and_failed_raw_turns():
    sid = "literal-raw-transcript"
    session = {
        "session_id": sid,
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": sid,
            "transcript_archive": [
                {
                    "session_id": sid,
                    "exchange_id": "complete-1",
                    "timestamp": "2026-11-01T10:00:00",
                    "user": "بدأنا النقاش عن الفن.",
                    "assistant": "ناقشنا الفن التجريدي.",
                },
                {
                    "session_id": sid,
                    "exchange_id": "clarify-2",
                    "timestamp": "2026-11-01T10:01:00",
                    "user": "ما المادة التي استخدمتها؟",
                    "assistant": "هل تقصد مادة الطلاء أم الحماية؟",
                    "response_status": "needs_clarification",
                    "recall_only": True,
                },
            ],
            "exchange_archive": [],
            "failed_transcript_archive": [
                {
                    "session_id": sid,
                    "exchange_id": "failed-3",
                    "timestamp": "2026-11-01T10:02:00",
                    "user": "ما التفصيل الذي لم تتمكن من الإجابة عنه؟",
                    "assistant": "",
                    "response_failed": True,
                    "recall_only": True,
                },
            ],
        },
    }

    transcript = build_session_restore_summary(session, report_mode="transcript")

    assert "بدأنا النقاش عن الفن." in transcript
    assert "هل تقصد مادة الطلاء أم الحماية؟" in transcript
    assert "ما التفصيل الذي لم تتمكن من الإجابة عنه؟" in transcript



def test_saved_session_search_excludes_live_identity_before_ranking(monkeypatch):
    from lab_v4_dev.memory import intelligence, session_state

    records = [
        {"session_id": "live-dialogue", "session_type": "dialogue"},
        {"session_id": "saved-dialogue", "session_type": "dialogue"},
    ]
    loaded = []
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_index",
        lambda: records,
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state._saved_dialogue_search_content",
        lambda item: loaded.append(item["session_id"]) or item["session_id"],
    )
    monkeypatch.setattr(
        intelligence,
        "rank_memory_records",
        lambda query, candidates, **kwargs: candidates,
    )

    result = session_state.search_sessions(
        "topic",
        exclude_session_id="live-dialogue",
    )

    assert [item["session_id"] for item in result] == ["saved-dialogue"]
    assert loaded == ["saved-dialogue"]


def test_saved_search_handler_excludes_live_identity_without_route_autoselection(monkeypatch):
    from lab_v4_dev.memory import session_state
    from lab_v4_dev.core.orchestrator_handlers.sessions import handle_session_restore
    from lab_v4_dev.conversation.semantic_contract import ContextTransition

    context = ContextStore()
    memory = DialogueMemory(context)
    live_session_id = memory.state.session_id
    manager = ConversationManager(
        SimpleNamespace(context=context),
        memory,
    )
    calls = []

    def capture_search(query, **kwargs):
        calls.append(kwargs.get("exclude_session_id"))
        return []

    monkeypatch.setattr(session_state, "search_sessions", capture_search)

    search_decision = manager.finalize_route(
        parsed={"intent": Intent.SESSION_RESTORE},
        selected_session={"kind": "search", "query": "موضوع محفوظ"},
        saved_session_request=True,
        selected_saved_session_id=None,
        transition=ContextTransition.NEW_INDEPENDENT,
    )
    assert search_decision.session_ref is None
    assert search_decision.evidence_scope == "saved_sessions"
    assert not search_decision.context_lock.active

    orchestrator = SimpleNamespace(
        services=SimpleNamespace(dialogue_memory=memory),
    )
    handle_session_restore(
        orchestrator,
        Intent.SESSION_RESTORE,
        raw="ابحث عن جلسة موضوع محفوظ",
        session_selector={"kind": "search", "query": "موضوع محفوظ"},
    )

    assert calls == [live_session_id]



def test_explicit_same_work_request_selects_workstream_continuity_contract():
    from lab_v4_dev.memory.session_state import session_route_contract, session_selector

    raw = "تابع نفس العمل الخاص بإصلاح استرجاع الذاكرة"
    selector = session_selector(raw)
    contract = session_route_contract(raw)

    assert selector["kind"] == "workstream"
    from lab_v4_dev.memory.topic_identity import normalize_topic_label
    assert normalize_topic_label(selector["query"]) == normalize_topic_label(
        "إصلاح استرجاع الذاكرة"
    )
    assert contract["kind"] == "workstream"
    assert contract["output_kind"] == "continue_topic"
    assert session_selector("استكمل العمل السابق")["kind"] == "workstream"


def test_workstream_continuity_route_is_local_saved_collection_without_session_ref():
    from lab_v4_dev.conversation.semantic_contract import ContextTransition

    context = ContextStore()
    memory = DialogueMemory(context)
    manager = ConversationManager(SimpleNamespace(context=context), memory)
    decision = manager.finalize_route(
        parsed={
            "intent": Intent.PERSONAL_CHAT,
            "confidence": 1.0,
            "output_kind": "continue_topic",
        },
        selected_session={
            "kind": "workstream",
            "output_kind": "continue_topic",
            "report_mode": "progress",
        },
        saved_session_request=True,
        selected_saved_session_id=None,
        transition=ContextTransition.NEW_INDEPENDENT,
    )

    assert decision.route == "L-SESSION"
    assert decision.intent == Intent.SESSION_RESTORE
    assert decision.session_scope == "none"
    assert decision.session_ref is None
    assert decision.output_kind == "continue_topic"
    assert decision.evidence_scope == "saved_sessions"
    assert decision.provider_allowed is False


def test_workstream_continuity_restores_only_one_explicit_candidate(monkeypatch):
    from lab_v4_dev.core.orchestrator_handlers.sessions import handle_session_restore

    workstream = {
        "workstream_id": "workstream-one",
        "project_key": "/project/cyberlab",
        "canonical_label": "إصلاح استرجاع الذاكرة",
        "identity_status": "candidate",
        "lifecycle_status": "proposed",
    }

    class FakeWorkstreams:
        def search_workstreams(self, **kwargs):
            return [workstream]

        def get_workstream(self, workstream_id):
            return {
                "workstream": workstream,
                "sessions": [{
                    "work_checkpoint_session_id": "work-checkpoint-1",
                    "created_at": "2026-12-12T10:00:00",
                }],
                "tasks": [],
            }

    restored = []
    agent = SimpleNamespace(
        memory=SimpleNamespace(workstreams=FakeWorkstreams()),
        restore_session_snapshot=lambda checkpoint, **kwargs: restored.append(
            checkpoint
        ) or True,
    )
    orchestrator = SimpleNamespace(agent=agent)
    checkpoint = {
        "session_id": "work-checkpoint-1",
        "session_type": "work",
        "active_goal": "إصلاح استرجاع الذاكرة",
        "next_step": "تشغيل اختبارات الاسترجاع",
        "status": "paused",
    }
    monkeypatch.setattr(
        "lab_v4_dev.core.project_context.get_active_project_root",
        lambda: "/project/cyberlab",
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.get_session_by_id",
        lambda session_id: checkpoint if session_id == "work-checkpoint-1" else None,
    )
    monkeypatch.setattr(
        "lab_v4_dev.memory.session_state.recoverable_work_checkpoint",
        lambda value: {
            "checkpoint": value,
            "goal": value["active_goal"],
            "next_step": value["next_step"],
            "file": None,
            "intent": "run_tests",
        },
    )

    result = handle_session_restore(
        orchestrator,
        Intent.SESSION_RESTORE,
        raw="تابع نفس العمل",
        session_selector={"kind": "workstream", "query": ""},
    )

    assert result["status"] == "success"
    assert result["workstream_id"] == "workstream-one"
    assert result["confirm_workstream_id"] == "workstream-one"
    assert result["executed"] is False
    assert len(restored) == 1
    assert "لم أبدأ تنفيذ الخطوة التالية" in result["text"]


def test_workstream_continuity_asks_when_multiple_candidates_are_unresolved(monkeypatch):
    from lab_v4_dev.core.orchestrator_handlers.sessions import handle_session_restore

    class FakeWorkstreams:
        def search_workstreams(self, **kwargs):
            return [
                {
                    "workstream_id": "workstream-one",
                    "canonical_label": "إصلاح استرجاع الذاكرة",
                    "identity_status": "candidate",
                },
                {
                    "workstream_id": "workstream-two",
                    "canonical_label": "إصلاح تنظيف الهاتف",
                    "identity_status": "candidate",
                },
            ]

    restored = []
    orchestrator = SimpleNamespace(
        agent=SimpleNamespace(
            memory=SimpleNamespace(workstreams=FakeWorkstreams()),
            restore_session_snapshot=lambda *args, **kwargs: restored.append(True),
        )
    )
    monkeypatch.setattr(
        "lab_v4_dev.core.project_context.get_active_project_root",
        lambda: "/project/cyberlab",
    )

    result = handle_session_restore(
        orchestrator,
        Intent.SESSION_RESTORE,
        raw="تابع نفس العمل",
        session_selector={"kind": "workstream", "query": ""},
    )

    assert result["status"] == "needs_clarification"
    assert "أكثر من مسار عمل" in result["text"]
    assert restored == []


def test_saved_search_does_not_use_summary_when_transcript_has_no_matching_evidence(monkeypatch):
    from lab_v4_dev.memory import session_state
    from lab_v4_dev.memory.evidence_retriever import EvidenceRetriever
    from lab_v4_dev.core.orchestrator_handlers.sessions import handle_session_restore

    context = ContextStore()
    dialogue_memory = DialogueMemory(context)
    candidate = {
        "session_id": "saved-unrelated-transcript",
        "session_type": "dialogue",
        "status": "completed",
        "title": "جلسة محفوظة",
    }
    detail = {
        **candidate,
        "summary": "الذكاء الاصطناعي والروبوتات.",
        "dialogue_state": {
            "session_id": candidate["session_id"],
            "exchange_archive": [{
                "session_id": candidate["session_id"],
                "exchange_id": "unrelated-exchange",
                "user": "ناقشنا الفخار والنحت اليدوي.",
                "assistant": "تحدثنا عن الطين وتقنيات التشكيل.",
            }],
        },
    }
    monkeypatch.setattr(
        session_state, "search_sessions", lambda *args, **kwargs: [candidate],
    )
    monkeypatch.setattr(
        session_state, "get_session_index", lambda: [candidate],
    )
    monkeypatch.setattr(
        session_state, "get_session_by_id",
        lambda session_id: detail if session_id == candidate["session_id"] else {},
    )
    monkeypatch.setattr(
        EvidenceRetriever, "retrieve", lambda *args, **kwargs: [],
    )
    orchestrator = SimpleNamespace(
        services=SimpleNamespace(dialogue_memory=dialogue_memory),
    )

    result = handle_session_restore(
        orchestrator,
        Intent.SESSION_RESTORE,
        raw="استرجع موضوع الذكاء الاصطناعي",
        session_selector={
            "kind": "search",
            "query": "الذكاء الاصطناعي",
            "report_mode": "summary",
        },
    )

    assert result["status"] == "success"
    assert result["sessions"] == []
    assert "لم أعثر على تبادل محفوظ" in result["text"]
    assert "الذكاء الاصطناعي والروبوتات" not in result["text"]


def test_saved_search_keeps_metadata_fallback_when_no_transcript_exists(monkeypatch):
    from lab_v4_dev.memory import session_state
    from lab_v4_dev.memory.evidence_retriever import EvidenceRetriever
    from lab_v4_dev.core.orchestrator_handlers.sessions import handle_session_restore

    context = ContextStore()
    dialogue_memory = DialogueMemory(context)
    candidate = {
        "session_id": "legacy-metadata-only",
        "session_type": "dialogue",
        "status": "completed",
        "title": "جلسة الفن التشكيلي",
        "summary": "الفن التشكيلي والنحت البارز.",
    }
    monkeypatch.setattr(
        session_state, "search_sessions", lambda *args, **kwargs: [candidate],
    )
    monkeypatch.setattr(
        session_state, "get_session_index", lambda: [candidate],
    )
    monkeypatch.setattr(
        session_state, "get_session_by_id",
        lambda session_id: candidate if session_id == candidate["session_id"] else {},
    )
    monkeypatch.setattr(
        EvidenceRetriever, "retrieve", lambda *args, **kwargs: [],
    )
    orchestrator = SimpleNamespace(
        services=SimpleNamespace(dialogue_memory=dialogue_memory),
    )

    result = handle_session_restore(
        orchestrator,
        Intent.SESSION_RESTORE,
        raw="استرجع موضوع الفن التشكيلي",
        session_selector={
            "kind": "search",
            "query": "الفن التشكيلي",
            "report_mode": "summary",
        },
    )

    assert result["status"] == "needs_clarification"
    assert len(result["sessions"]) == 1
    assert "الفن التشكيلي والنحت البارز" in result["text"]

def test_saved_session_restore_recognizes_common_mobile_arabic_typos():
    selected = session_selector("غصترجع الجلسة المحفوضة رقم 70")
    contract = session_route_contract("غصترجع الجلسة المحفوضة رقم 70")

    assert selected["kind"] == "number"
    assert selected["number"] == 70
    assert contract["kind"] == "number"
    assert contract["number"] == 70

def test_active_saved_dialogue_followups_keep_anaphoric_questions_on_selected_session():
    from lab_v4_dev.conversation.conversation_manager import (
        _matches_active_saved_report_followup,
    )

    cases = (
        "ماذا كنا نقول فيها",
        "ماهي اهم النقاط التي ناقشناها فيها",
        "ما آخر ما قلته لي فيها",
        "اكمل النقاش من اخر نقطة توقفنا فيها",
    )
    for request in cases:
        assert _matches_active_saved_report_followup(request, "reference"), request


def test_active_saved_dialogue_followup_does_not_capture_unrelated_or_new_session_requests():
    from lab_v4_dev.conversation.conversation_manager import (
        _matches_active_saved_report_followup,
    )

    assert not _matches_active_saved_report_followup("مرحبا", "none")
    assert not _matches_active_saved_report_followup(
        "ماهي اهم النقاط التي ناقشناها فيها", "id"
    )

