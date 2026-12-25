import sqlite3
from types import SimpleNamespace

from lab_v4_dev.core.contracts import RouteDecision, SessionRef
from lab_v4_dev.core.orchestrator_handlers.sessions import handle_session_restore
from lab_v4_dev.intent.intents import Intent
from lab_v4_dev.memory import session_state
from lab_v4_dev.memory.conversation_archive import ConversationArchive
from lab_v4_dev.memory.dialogue_knowledge import (
    analyze_dialogue_session,
    format_dialogue_analysis_report,
)


def _report_session():
    session_id = "saved-dialogue-report-72"
    exchanges = [
        {
            "session_id": session_id,
            "exchange_id": "report-exchange-1",
            "target": "لوحة جبسية بارزة",
            "user": "أستخدم إطارًا خشبيًا قديمًا لصنع اللوحة.",
            "assistant": "يمكن تثبيت قاعدة العمل داخل الإطار قبل إضافة الجبس.",
        },
        {
            "session_id": session_id,
            "exchange_id": "report-exchange-2",
            "target": "لوحة جبسية بارزة",
            "user": "أصب الجبس بسماكة 3 سم وأنتظر حتى يجف.",
            "assistant": "يمكن الانتظار حتى تجف الطبقة قبل نحت التفاصيل.",
        },
        {
            "session_id": session_id,
            "exchange_id": "report-exchange-3",
            "target": "لوحة جبسية بارزة",
            "user": "أشكّل السطح بسكين ومفك براغ وملعقة.",
            "assistant": "يمكن تجربة أدوات مختلفة للحصول على relief متنوع.",
        },
        {
            "session_id": session_id,
            "exchange_id": "report-exchange-4",
            "target": "لوحة جبسية بارزة",
            "user": "أضع طبقة أساس سوداء ثم أضيف الذهبي والأبيض والأزرق.",
            "assistant": "يمكن توزيع الألوان بتدرجات متناسقة.",
        },
        {
            "session_id": session_id,
            "exchange_id": "report-exchange-5",
            "target": "لوحة جبسية بارزة",
            "user": "أستعمل صباغة مائية ثم أضع طبقة حماية شفافة تشبه ورنيش الخشب.",
            "assistant": "هذه الطبقة تحمي السطح النهائي.",
        },
    ]
    return {
        "session_id": session_id,
        "session_type": "dialogue",
        "title": "لوحة جبسية بارزة",
        "dialogue_state": {
            "session_id": session_id,
            "last_topic": "لوحة جبسية بارزة",
            "exchange_archive": exchanges,
            "transcript_archive": exchanges,
        },
    }


def test_full_saved_dialogue_report_uses_original_exchanges_and_exact_session_scope(monkeypatch):
    session = _report_session()
    session_id = session["session_id"]
    monkeypatch.setattr(session_state, "get_session_index", lambda: [session])
    monkeypatch.setattr(
        session_state, "get_session_by_number",
        lambda number: session if number == 72 else {},
    )
    monkeypatch.setattr(
        session_state, "get_session_by_id",
        lambda value: session if value == session_id else {},
    )
    monkeypatch.setattr(session_state, "load_session", lambda: {})
    monkeypatch.setattr(
        session_state, "recoverable_work_checkpoint", lambda _record: None
    )

    decision = RouteDecision(
        route="L-SESSION",
        session_scope="saved_number",
        session_ref=SessionRef(session_id=session_id, number=72),
        # A generic route label must not downgrade the user's explicit full report.
        output_kind="summary",
        evidence_scope="saved_session",
        provider_allowed=False,
        intent=Intent.SESSION_RESTORE,
    )
    result = handle_session_restore(
        SimpleNamespace(services=SimpleNamespace()),
        Intent.SESSION_RESTORE,
        raw="اكتب تقريرًا تحليليًا عن الجلسة رقم 72",
        route_decision=decision,
        session_selector={
            "kind": "number",
            "number": 72,
            "report_mode": "full",
            "output_kind": "report",
        },
    )

    assert result["status"] == "success", result
    assert result["source"] == "saved_session_report"
    assert result["session_id"] == session_id
    assert result["output_kind"] == "report"
    assert "# تقرير الجلسة" in result["text"]
    assert result["evidence_exchange_ids"] == [
        "report-exchange-1", "report-exchange-2", "report-exchange-3",
        "report-exchange-4", "report-exchange-5",
    ]
    assert "معلومات المستخدم المستخرجة" not in result["text"]
    assert "مساهمات الوكيل واقتراحاته" not in result["text"]
    assert "[التبادل" not in result["text"]
    assert "المستخدم:" not in result["text"]
    assert "الوكيل:" not in result["text"]
    assert "إطارًا خشبيًا" in result["text"]
    assert "3 سم" in result["text"]
    assert "مفك براغ" in result["text"]
    assert "طبقة حماية شفافة" in result["text"]
    assert result["provider_synthesis_attempted"] is False




def test_brief_summary_and_detailed_report_are_distinct_narratives():
    session = _report_session()
    brief = session_state.build_session_restore_summary(session, report_mode="brief")
    summary = session_state.build_session_restore_summary(session, report_mode="summary")
    report = session_state.build_session_restore_summary(session, report_mode="full")

    assert len(brief) < len(summary) < len(report)
    assert "لوحة جبسية بارزة" in brief
    assert "إطارًا خشبيًا" in brief
    assert "طبقة حماية شفافة" not in brief
    assert "مفك براغ" in summary
    assert "# ملخص الجلسة" in summary
    assert "## لوحة جبسية بارزة" in summary
    assert "وتشمل المعطيات التي تناولها هذا المحور" not in summary
    assert "كما تناولت الإجابات" not in summary
    assert "طبقة حماية شفافة" not in summary
    assert "طبقة حماية شفافة" in report
    assert "الذهبي" in report
    assert "معلومات المستخدم المستخرجة" not in report
    assert "مساهمات الوكيل واقتراحاته" not in report
    assert "[التبادل" not in report
    assert "المستخدم:" not in report
    assert "الوكيل:" not in report


def test_full_report_uses_editorial_provider_prompt_and_hides_internal_citations(monkeypatch):
    session = _report_session()
    session_id = session["session_id"]
    prompts = []

    def fake_gateway(prompt, **kwargs):
        prompts.append(prompt)
        return {
            "status": "success",
            "text": "# تقرير اللوحة\\n\\n## المواد والتشكيل\\nاستُخدم الجبس والأدوات اليدوية لتشكيل السطح. [تبادل محفوظ 1]",
        }

    monkeypatch.setattr("lab_v4_dev.llm.gateway.ask", fake_gateway)
    monkeypatch.setattr(session_state, "get_session_index", lambda: [session])
    monkeypatch.setattr(session_state, "get_session_by_id", lambda value: session if value == session_id else {})
    monkeypatch.setattr(session_state, "load_session", lambda: {})
    monkeypatch.setattr(session_state, "recoverable_work_checkpoint", lambda _record: None)

    decision = RouteDecision(
        route="L-SESSION",
        session_scope="saved_number",
        session_ref=SessionRef(session_id=session_id, number=1),
        output_kind="summary",
        evidence_scope="saved_session",
        provider_allowed=True,
        intent=Intent.SESSION_RESTORE,
    )
    result = handle_session_restore(
        SimpleNamespace(services=SimpleNamespace()),
        Intent.SESSION_RESTORE,
        raw="اكتب تقرير الجلسة المحفوظة رقم 1",
        route_decision=decision,
        session_selector={
            "kind": "number", "number": 1, "report_mode": "full",
            "output_kind": "report",
        },
        authorized_ask=fake_gateway,
    )

    assert result["status"] == "success"
    assert result["output_kind"] == "report"
    assert result["provider_synthesis_attempted"] is True
    assert result["provider_synthesis_used"] is True
    assert "لا تكرر الفكرة نفسها" in prompts[0]
    assert "## المواد والتشكيل" in result["text"]
    assert "[تبادل محفوظ" not in result["text"]
    assert "رسالة المستخدم:" not in result["text"]


def test_detailed_local_narrative_splits_long_topic_into_paragraphs_without_repetition():
    group = {
        "topic": "موضوع فني",
        "user": [f"تفصيل فني أصلي رقم {index} يشرح جانبًا مختلفًا من العمل." for index in range(1, 8)],
        "assistant": [],
        "insights": [],
    }
    narrative = session_state._dialogue_group_narrative(group, detailed=True)

    assert narrative.count("\n\n") >= 2
    assert "تفصيل فني أصلي رقم 1" in narrative
    assert "تفصيل فني أصلي رقم 7" in narrative


def test_raw_transcript_is_the_only_mode_that_renders_original_turn_labels():
    session = _report_session()
    transcript = session_state.build_session_restore_summary(
        session, report_mode="transcript"
    )
    assert "=== نص الحوار المحفوظ حرفيًا ===" in transcript
    assert "[1] المستخدم:" in transcript
    assert "[1] الوكيل:" in transcript
    assert "أستخدم إطارًا خشبيًا قديمًا لصنع اللوحة." in transcript

def test_user_requests_are_not_misreported_as_user_facts_and_report_sources_are_visible():
    session_id = "dialogue-request-fact-separation"
    session = {
        "session_id": session_id,
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": session_id,
            "exchange_archive": [{
                "session_id": session_id,
                "exchange_id": "request-source-1",
                "target": "تشكيل الجبس",
                "user": "اشرح لي كيفية تشكيل الجبس بعد الجفاف.",
                "assistant": "يمكنك تشكيل السطح بأداة يدوية مناسبة.",
            }],
        },
    }

    analysis = analyze_dialogue_session(session)
    report = format_dialogue_analysis_report(session)

    assert analysis["user_requests"]
    assert all(item["knowledge_type"] == "user_request" for item in analysis["user_requests"])
    assert not any(
        item["knowledge_type"] == "user_request"
        for item in analysis["user_information"]
    )
    assert "طلبات المستخدم" in report
    assert "request-source-1" in report
    assert "الثقة" in report

def test_saved_report_accepts_nested_dialogue_id_only_with_consistent_provenance(monkeypatch):
    session = _report_session()
    saved_id = "saved-checkpoint-72"
    dialogue_id = "live-dialogue-72"
    session["session_id"] = saved_id
    dialogue = session["dialogue_state"]
    dialogue["session_id"] = dialogue_id
    for archive_name in ("transcript_archive", "exchange_archive"):
        for exchange in dialogue[archive_name]:
            exchange["session_id"] = dialogue_id
            exchange["context_kind"] = "dialogue"
            exchange["conversation_domain"] = "general"

    monkeypatch.setattr(session_state, "get_session_index", lambda: [session])
    monkeypatch.setattr(
        session_state, "get_session_by_number",
        lambda number: session if number == 72 else {},
    )
    monkeypatch.setattr(
        session_state, "get_session_by_id",
        lambda value: session if value == saved_id else {},
    )
    monkeypatch.setattr(session_state, "load_session", lambda: {})
    monkeypatch.setattr(
        session_state, "recoverable_work_checkpoint", lambda _record: None
    )

    decision = RouteDecision(
        route="L-SESSION",
        session_scope="saved_number",
        session_ref=SessionRef(session_id=saved_id, number=72),
        output_kind="report",
        evidence_scope="saved_session",
        provider_allowed=False,
        intent=Intent.SESSION_RESTORE,
    )
    result = handle_session_restore(
        SimpleNamespace(services=SimpleNamespace()),
        Intent.SESSION_RESTORE,
        raw="اكتب تقريرًا تحليليًا عن الجلسة رقم 72",
        route_decision=decision,
        session_selector={
            "kind": "number",
            "number": 72,
            "report_mode": "full",
            "output_kind": "report",
        },
    )

    assert result["status"] == "success", result
    assert result["session_id"] == saved_id
    assert result["evidence_exchange_ids"] == [
        "report-exchange-1", "report-exchange-2", "report-exchange-3",
        "report-exchange-4", "report-exchange-5",
    ]
    assert "3 سم" in result["text"]
    assert "مفك براغ" in result["text"]
    assert "معرّف الجلسة: live-dialogue-72" not in result["text"]
    assert result["provider_synthesis_attempted"] is False

def test_full_saved_report_merges_sqlite_history_beyond_bounded_checkpoint(monkeypatch):
    session = _report_session()
    session_id = session["session_id"]
    dialogue_id = "live-dialogue-sqlite-72"
    session["dialogue_state"]["session_id"] = dialogue_id
    for archive_name in ("transcript_archive", "exchange_archive"):
        for exchange in session["dialogue_state"][archive_name]:
            exchange["session_id"] = dialogue_id
            exchange["context_kind"] = "dialogue"
            exchange["conversation_domain"] = "general"
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    archive = ConversationArchive(SimpleNamespace(conn=connection))

    migration = archive.migrate_legacy_dialogue_sessions([session])
    assert migration["imported_exchanges"] == 5
    new_exchange_id = archive.append_exchange(
        session_id=dialogue_id,
        user_text="أستخدم ورق صنفرة ناعمًا لتسوية بعض الحواف بعد الجفاف.",
        assistant_text="يمكن استخدامه بحذر لتنعيم الحواف دون إزالة تفاصيل البروز.",
        source="conversation",
        intent="personal_chat",
        topic="لوحة جبسية بارزة",
        status="success",
        metadata={"route": "L-LIVE", "evidence_scope": "live_exchanges"},
    )
    failed_exchange_id = archive.append_exchange(
        session_id=dialogue_id,
        user_text="هل يمكنك تأكيد نوع الورنيش؟",
        assistant_text="provider_exception: upstream unavailable",
        source="conversation",
        intent="cyber_explain",
        topic="لوحة جبسية بارزة",
        status="error",
        metadata={
            "route": "P-TOOL",
            "evidence_scope": "none",
            "failure_message": "upstream unavailable",
        },
    )

    monkeypatch.setattr(session_state, "get_session_index", lambda: [session])
    monkeypatch.setattr(
        session_state, "get_session_by_number",
        lambda number: session if number == 72 else {},
    )
    monkeypatch.setattr(
        session_state, "get_session_by_id",
        lambda value: session if value == session_id else {},
    )
    monkeypatch.setattr(session_state, "load_session", lambda: {})
    monkeypatch.setattr(
        session_state, "recoverable_work_checkpoint", lambda _record: None
    )

    decision = RouteDecision(
        route="L-SESSION",
        session_scope="saved_number",
        session_ref=SessionRef(session_id=session_id, number=72),
        output_kind="report",
        evidence_scope="saved_session",
        provider_allowed=False,
        intent=Intent.SESSION_RESTORE,
    )
    result = handle_session_restore(
        SimpleNamespace(services=SimpleNamespace(
            memory=SimpleNamespace(conversations=archive),
        )),
        Intent.SESSION_RESTORE,
        raw="اكتب تقريرًا تحليليًا عن الجلسة رقم 72",
        route_decision=decision,
        session_selector={
            "kind": "number",
            "number": 72,
            "report_mode": "full",
            "output_kind": "report",
        },
    )

    assert result["status"] == "success", result
    assert result["session_id"] == session_id
    assert len(result["evidence_exchange_ids"]) == 7
    assert new_exchange_id in result["evidence_exchange_ids"]
    assert failed_exchange_id in result["evidence_exchange_ids"]
    assert "ورق صنفرة ناعمًا" in result["text"]
    assert "عدد التبادلات الأصلية:" not in result["text"]
    assert "التبادلات التي تعذر إكمال الرد عليها:" not in result["text"]
    assert "نوع الورنيش" in result["text"]
    assert "هل يمكنك تأكيد نوع الورنيش؟" not in result["text"]
    assert "[التبادل" not in result["text"]

    transcript_decision = RouteDecision(
        route="L-SESSION",
        session_scope="saved_number",
        session_ref=SessionRef(session_id=session_id, number=72),
        output_kind="transcript",
        evidence_scope="saved_session",
        provider_allowed=True,
        intent=Intent.SESSION_RESTORE,
    )
    transcript = handle_session_restore(
        SimpleNamespace(services=SimpleNamespace(
            memory=SimpleNamespace(conversations=archive),
        )),
        Intent.SESSION_RESTORE,
        raw="اعرض النص الكامل للجلسة رقم 72",
        route_decision=transcript_decision,
        session_selector={
            "kind": "number",
            "number": 72,
            "report_mode": "transcript",
            "output_kind": "transcript",
        },
    )

    assert transcript["status"] == "success", transcript
    assert transcript["output_kind"] == "transcript"
    assert len(transcript["evidence_exchange_ids"]) == 7
    assert "أستخدم ورق صنفرة ناعمًا" in transcript["text"]
    assert "حالة الرد: تعذر إكماله" in transcript["text"]
    assert transcript["provider_synthesis_attempted"] is False

def test_saved_session_route_rejects_number_mismatch_even_when_id_matches(monkeypatch):
    session = _report_session()
    session_id = session["session_id"]
    monkeypatch.setattr(session_state, "get_session_index", lambda: [session])
    monkeypatch.setattr(
        session_state, "get_session_by_number",
        lambda number: session if number == 72 else {},
    )
    monkeypatch.setattr(
        session_state, "get_session_by_id",
        lambda value: session if value == session_id else {},
    )
    decision = RouteDecision(
        route="L-SESSION",
        session_scope="saved_number",
        session_ref=SessionRef(session_id=session_id, number=73),
        output_kind="report",
        evidence_scope="saved_session",
        provider_allowed=False,
        intent=Intent.SESSION_RESTORE,
    )

    result = handle_session_restore(
        SimpleNamespace(services=SimpleNamespace()),
        Intent.SESSION_RESTORE,
        raw="اكتب تقريرًا عن الجلسة رقم 72",
        route_decision=decision,
        session_selector={
            "kind": "number",
            "number": 72,
            "report_mode": "full",
            "output_kind": "report",
        },
    )

    assert result["status"] == "denied"
    assert result["source"] == "route_decision_session_number_guard"
    assert result["requested_session_number"] == 72
    assert result["authorized_session_number"] == 73



def test_session_72_style_thirteen_exchange_report_preserves_all_user_details(monkeypatch):
    session = _report_session()
    session_id = "7ccd0498d634430080dcf5d4c27ceb96"
    session["session_id"] = session_id
    session["dialogue_state"]["session_id"] = session_id
    details = [
        "أستعمل إطارًا خشبيًا قديمًا للعمل على اللوحة.",
        "أصب الجبس بسماكة تقارب 3 سم داخل الإطار.",
        "أنتظر حتى تجف طبقة الجبس قبل تشكيلها.",
        "أستعمل سكينًا لتشكيل سطح الجبس.",
        "أستعمل مفك براغٍ لإضافة تفاصيل بارزة.",
        "أستعمل ملعقة لتشكيل أجزاء أخرى من السطح.",
        "أضع طبقة أساس سوداء على اللوحة.",
        "أضيف اللون الذهبي فوق القاعدة السوداء.",
        "أضيف الأبيض والأزرق بتدرجات متناسقة.",
        "أستعمل صباغة مائية.",
        "أختار الصباغة المائية لأنها صديقة للبيئة.",
        "أريد أن يظهر العمل بمظهر عتيق.",
        "أضع في النهاية طبقة كولا شفافة تشبه ورنيش الخشب للحماية.",
    ]
    exchanges = [
        {
            "session_id": session_id,
            "exchange_id": f"session-72-evidence-{index:02d}",
            "target": "لوحة الجبس البارزة",
            "user": detail,
            "assistant": (
                "هذه معلومة ذكرتها عن طريقة تنفيذ اللوحة."
                if index % 2
                else "يمكن التفكير في هذه الخطوة مع الحفاظ على تفاصيل العمل."
            ),
            "context_kind": "dialogue",
            "conversation_domain": "general",
        }
        for index, detail in enumerate(details, 1)
    ]
    session["dialogue_state"]["transcript_archive"] = exchanges
    session["dialogue_state"]["exchange_archive"] = exchanges

    monkeypatch.setattr(
        session_state,
        "get_session_index",
        lambda: [
            session,
            {"session_id": "unrelated-session-73", "session_type": "dialogue",
             "title": "موضوع غير متعلق", "number": 73},
        ],
    )
    monkeypatch.setattr(
        session_state, "get_session_by_number",
        lambda number: session if number == 72 else {},
    )
    monkeypatch.setattr(
        session_state, "get_session_by_id",
        lambda value: session if value == session_id else {},
    )
    monkeypatch.setattr(session_state, "load_session", lambda: {})
    monkeypatch.setattr(
        session_state, "recoverable_work_checkpoint", lambda _record: None
    )

    decision = RouteDecision(
        route="L-SESSION",
        session_scope="saved_number",
        session_ref=SessionRef(session_id=session_id, number=72),
        output_kind="report",
        evidence_scope="saved_session",
        provider_allowed=False,
        intent=Intent.SESSION_RESTORE,
    )
    result = handle_session_restore(
        SimpleNamespace(services=SimpleNamespace()),
        Intent.SESSION_RESTORE,
        raw="اكتب تقريرًا تحليليًا عن الجلسة رقم 72",
        route_decision=decision,
        session_selector={
            "kind": "number",
            "number": 72,
            "report_mode": "full",
            "output_kind": "report",
        },
    )

    assert result["status"] == "success", result
    assert result["session_id"] == session_id
    assert result["evidence_exchange_ids"] == [
        f"session-72-evidence-{index:02d}" for index in range(1, 14)
    ]
    assert "unrelated-session-73" not in result["evidence_exchange_ids"]
    for detail in details:
        assert detail in result["text"]
    assert result["provider_synthesis_attempted"] is False

def test_saved_abstract_art_dialogue_uses_session_topic_and_editorial_prose():
    session_id = "saved-abstract-art-dialogue"
    exchanges = [
        {
            "session_id": session_id, "exchange_id": "abstract-1",
            "target": "حسنا دعنا نتحدث قليلا عن موضوع الفن التشكيلي المجرد",
            "user": "حسنا دعنا نتحدث قليلا عن موضوع الفن التشكيلي المجرد",
            "assistant": "الفن التشكيلي المجرد يعتمد على التكوينات والألوان والأشكال بعيدًا عن النقل الحرفي للواقع.",
        },
        {
            "session_id": session_id, "exchange_id": "abstract-2",
            "target": "لا قلت لك نبدا حديث ودي عن موضوع الفن التشكيلي المجرد",
            "user": "لا قلت لك نبدا حديث ودي عن موضوع الفن التشكيلي المجرد",
            "assistant": "يمكن أن ننطلق من الفكرة العامة ثم ننتقل إلى أساليب التكوين.",
        },
        {
            "session_id": session_id, "exchange_id": "abstract-3",
            "target": "ماهو الفن التشكيلي المجرد اولا اريد تعريف عام غنه",
            "user": "ماهو الفن التشكيلي المجرد اولا اريد تعريف عام غنه",
            "assistant": "هو اتجاه فني يركز على العناصر البصرية والعلاقات بين اللون والخط والشكل.",
        },
        {
            "session_id": session_id, "exchange_id": "abstract-4",
            "target": "ماذا لو دمجنا الفن التشكيلي المجرد مع النحت البارز وصنعنا لوحة فنية",
            "user": "ماذا لو دمجنا الفن التشكيلي المجرد مع النحت البارز وصنعنا لوحة فنية",
            "assistant": "يمكن الجمع بين التكوين التجريدي والبروز المادي لصنع سطح فني متعدد المستويات.",
        },
        {
            "session_id": session_id, "exchange_id": "abstract-5",
            "target": "لا لا توجد ادوات متطورة لانه هنا يمكن ان يكون النحت بالادوات البسيطة",
            "user": "لا لا توجد ادوات متطورة لانه هنا يمكن ان يكون النحت بالادوات البسيطة التقليدية مثلا سكين مفك براغي ملعقة",
            "assistant": "يمكن استخدام الأدوات المنزلية البسيطة لتشكيل السطح.",
        },
        {
            "session_id": session_id, "exchange_id": "abstract-6",
            "target": "انا استعمل الجبص يعني يكون لدي ايطار خشبي للوحة قديمة",
            "user": "انا استعمل الجبص يعني يكون لدي ايطار خشبي للوحة قديمة اصب الجبص داخل الايطار على سمك مثلا 3سنتم اتركه يجف ثم ابدا بالتشكيل",
            "assistant": "يمكن تشكيل الجبس بعد جفافه.",
        },
        {
            "session_id": session_id, "exchange_id": "abstract-7",
            "target": "انا استعمل الصباغة المائية نعم صحيح اضع طبقة نهائية للوقاية",
            "user": "انا استعمل الصباغة المائية نعم صحيح اضع طبقة نهائية للوقاية من مادة تسمى كولا مثل البرنيس الخشي الشفاف لكن انا استعمل الصباغة المائية صديقة البيئة لا تضر وفيها نظرة عتيقة",
            "assistant": "تحافظ طبقة الحماية النهائية على السطح وتمنحه مظهرًا متماسكًا.",
        },
    ]
    session = {
        "session_id": session_id,
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": session_id,
            "last_topic": exchanges[-1]["target"],
            "transcript_archive": exchanges,
            "exchange_archive": exchanges,
        },
    }

    summary = session_state.build_session_restore_summary(session, report_mode="summary")
    report = session_state.build_session_restore_summary(session, report_mode="full")
    transcript = session_state.build_session_restore_summary(session, report_mode="transcript")

    assert "الفن التشكيلي المجرد" in summary.splitlines()[0]
    assert "النحت البارز" in summary.splitlines()[0]
    assert "الصباغة المائية نعم صحيح" not in summary
    assert "حسنا دعنا نتحدث قليلا" not in summary
    assert "ماهو الفن التشكيلي المجرد" not in summary
    assert "شرح المستخدم طريقة إعداد اللوحة الجبسية" in report
    assert "الصباغة المائية الصديقة للبيئة" in report
    assert "تضمن الرد توضيحًا مرتبطًا بموضوع" not in report
    assert len(report) > len(summary)
    assert "حسنا دعنا نتحدث قليلا عن موضوع الفن التشكيلي المجرد" in transcript

