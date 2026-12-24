from types import SimpleNamespace

from lab_v4_dev.context.context_store import ContextStore
from lab_v4_dev.conversation.conversation_manager import ConversationManager
from lab_v4_dev.conversation.dialogue_memory import DialogueMemory
from lab_v4_dev.memory.session_state import (
    _dialogue_exchange_insights,
    build_session_brief_summary,
    build_session_restore_summary,
    summarize_dialogue_exchanges,
)


def _exchange(session_id, user, assistant, target=""):
    return {
        "session_id": session_id,
        "user": user,
        "assistant": assistant,
        "target": target,
        "context_kind": "dialogue",
        "conversation_domain": "general",
    }


def _saved_dialogue(exchanges, *, topic=""):
    return {
        "session_id": "saved-dialogue-record",
        "session_type": "dialogue",
        "status": "completed",
        "dialogue_state": {
            "session_id": "dialogue-state-1",
            "last_topic": topic,
            "exchange_archive": exchanges,
        },
    }


def test_how_are_you_exchange_is_not_misclassified_as_how_to_content():
    exchange = _exchange(
        "dialogue-state-1",
        "كيف الحال؟",
        "أنا بخير، شكرًا لسؤالك. هل هناك موضوع تود مناقشته؟",
        "كيف الحال",
    )

    assert _dialogue_exchange_insights(exchange) == []

    summary = build_session_restore_summary(
        _saved_dialogue([exchange], topic="كيف الحال")
    )
    assert "كيفية تنفيذ أمر أو فهمه" not in summary
    assert "لم يتجاوز السجل تبادل التحية" in summary


def test_saved_dialogue_summary_describes_meaning_without_printing_messages():
    user_message = "ما الفرق بين الفن التجريدي والنقش البارز؟"
    assistant_message = (
        "الفن التجريدي يعتمد على الأشكال والألوان للتعبير دون محاكاة مباشرة "
        "للعالم المرئي. أما النقش البارز فيعتمد على تشكيل سطح ذي بروز محسوس."
    )
    exchange = _exchange(
        "dialogue-state-1",
        user_message,
        assistant_message,
        "الفن التجريدي والنقش البارز",
    )
    saved = _saved_dialogue([exchange], topic="الفن التجريدي والنقش البارز")

    summary = build_session_restore_summary(saved)
    brief = build_session_brief_summary(saved)

    assert "قارن الحوار بين" in summary
    assert "الفن التجريدي والنقش البارز" in summary
    assert "المستخدم:" not in summary
    assert "الوكيل:" not in summary
    assert user_message not in summary
    assert assistant_message not in summary
    assert "الخلاصة الدلالية للحوار" in brief["summary"]
    assert "الفن التجريدي والنقش البارز" in brief["summary"]
    assert user_message not in brief["summary"]
    assert assistant_message not in brief["summary"]


def test_shared_dialogue_summarizer_reports_topic_and_stop_point():
    exchanges = [
        _exchange(
            "dialogue-state-1",
            "ما الفرق بين الرسم والنحت؟",
            "الرسم يعالج الصورة على سطح مستو، بينما النحت يبني شكلًا مجسمًا.",
            "الرسم والنحت",
        ),
        _exchange(
            "dialogue-state-1",
            "وماذا عن النقش البارز؟",
            "يعتمد النقش البارز على بروز الأشكال من خلفية مستوية.",
            "النقش البارز",
        ),
    ]

    report = summarize_dialogue_exchanges(exchanges, topic="الفنون", limit=4)

    assert report["topic"] == "الفنون"
    assert report["meaningful_exchange_count"] == 2
    assert report["has_substantive_content"] is True
    assert "النقش البارز" in report["stop_point"]
    assert report["insights"]
    assert all("المستخدم:" not in item and "الوكيل:" not in item for item in report["insights"])


def test_summary_stop_point_uses_last_user_evidence_not_target_metadata():
    exchanges = [
        _exchange(
            "dialogue-state-1",
            "سأصب الجبس داخل الإطار بسماكة خمسة سنتيمترات.",
            "سجلت هذه الخطة ويمكن تشكيل السطح بعد الجفاف.",
            "موضوع عام عن الفن",
        ),
    ]
    report = summarize_dialogue_exchanges(exchanges, limit=4)
    assert "آخر معلومة موثقة صرّح بها المستخدم" in report["stop_point"]
    assert "خمسة سنتيمترات" in report["stop_point"]
    assert "موضوع عام عن الفن" not in report["stop_point"]
    assert report["next_step"]


def test_summary_does_not_use_legacy_exchange_insight_heuristics(monkeypatch):
    import lab_v4_dev.memory.session_state as session_state_module
    monkeypatch.setattr(
        session_state_module,
        "_dialogue_exchange_insights",
        lambda _exchange: ["مضمون قديم غير مثبت من مسار التلخيص السابق"],
    )
    report = summarize_dialogue_exchanges(
        [_exchange(
            "dialogue-state-1",
            "ما الفرق بين الرسم والنحت؟",
            "الرسم يعالج الصورة على سطح مستو، بينما النحت يبني شكلًا مجسمًا.",
            "الرسم والنحت",
        )],
        limit=4,
    )
    assert any("قارن الحوار بين" in item for item in report["insights"])
    assert all("مضمون قديم غير مثبت" not in item for item in report["insights"])


def test_live_dialogue_summary_is_narrative_not_a_message_dump():
    context = ContextStore()
    memory = DialogueMemory(context)
    session_id = memory.state.session_id
    exchanges = [
        _exchange(
            session_id,
            "ما الفرق بين الرسم والنحت؟",
            "الرسم يعتمد على سطح مستو، والنحت ينتج هيئة مجسمة.",
            "الرسم والنحت",
        ),
        _exchange(
            session_id,
            "وماذا عن النقش البارز؟",
            "تظهر عناصره فوق خلفية منخفضة، فينشأ اختلاف محسوس في الارتفاع.",
            "النقش البارز",
        ),
        _exchange(
            session_id,
            "وما علاقة الفضاء بالفنون؟",
            "يمكن للفنانين استلهام اتساع الفضاء وأجرامه في التكوينات البصرية.",
            "الفضاء والفنون",
        ),
    ]
    manager = ConversationManager(SimpleNamespace(context=context), memory)

    result = manager._answer_dialogue_history(
        "اكتب ملخص الحوار",
        "summary",
        exchanges,
    )

    assert result["status"] == "success"
    assert result["source"] == "dialogue_memory"
    assert result["text"].startswith("ملخص الحوار الحالي:")
    assert "ما الفرق بين الرسم والنحت؟" not in result["text"]
    assert "وماذا عن النقش البارز؟" not in result["text"]
    assert "المستخدم:" not in result["text"]
    assert "الوكيل:" not in result["text"]
    assert "نقطة التوقف:" in result["text"]
    assert "النقش البارز" in result["text"]
    assert "الفضاء والفنون" in result["text"]



def test_natural_dialogue_continuations_are_classified_without_template_wording():
    from lab_v4_dev.nlu.conversation_semantics import classify_conversation_semantics

    for phrase in (
        "لنكمل حوارنا",
        "هيا نكمل حديثنا",
        "حسنا هيا نكمل حديثنا",
        "حسنا اكمل",
        "دعنا نواصل حديثنا",
    ):
        result = classify_conversation_semantics(phrase)
        assert result["conversation_act"] == "CONVERSATION_CONTINUATION", (phrase, result)


def test_last_dialogue_stopping_point_question_routes_to_local_summary():
    from lab_v4_dev.nlu.conversation_semantics import classify_conversation_semantics

    result = classify_conversation_semantics("ماهي اخر نقطة توقف فيها الحوار")

    assert result["conversation_act"] == "CONVERSATION_HISTORY_QUERY"
    assert result["response_attributes"]["dialogue_response_mode"] == "summary"



def test_all_saved_dialogue_summaries_are_not_downgraded_to_live_dialogue():
    from lab_v4_dev.memory.session_state import session_selector

    for phrase in (
        "اكتب ملخص الجلسات كلها",
        "ملخص الجلسات المحفوظة كلها",
        "اعرض ملخص الجلسات كلها",
    ):
        selected = session_selector(phrase)
        assert selected == {"kind": "list", "report_mode": "summaries"}, (phrase, selected)



def test_fused_arabic_status_questions_reach_operational_status_handlers():
    from lab_v4_dev.intent.intent_parser import parse
    from lab_v4_dev.intent.intents import Intent

    for phrase in ("ماهي حالة الوكيل", "ما هي حالة الوكيل"):
        assert parse(phrase)["intent"] == Intent.STATUS

    for phrase in ("ماهي حالة النظام", "ما هي حالة النظام"):
        assert parse(phrase)["intent"] == Intent.SYSTEM_STATUS



def test_broad_memory_inventory_request_is_distinct_from_topic_recall():
    assert ConversationManager._is_memory_inventory_request(
        "ماذا تتذكر من خلال كل شيء تعرفه ومحفوظ عندك"
    )
    assert ConversationManager._is_memory_inventory_request("اعرض كل ما تتذكره")
    assert not ConversationManager._is_memory_inventory_request("هل تتذكر موضوع الفضاء؟")


def test_memory_inventory_is_local_and_reads_separate_memory_owners(monkeypatch):
    from lab_v4_dev.memory import session_state
    from lab_v4_dev.awareness import project_knowledge

    sessions = [
        {"session_id": "dialogue-1", "session_type": "dialogue"},
        {"session_id": "work-1", "session_type": "work"},
    ]
    monkeypatch.setattr(session_state, "get_session_index", lambda: sessions)
    monkeypatch.setattr(session_state, "get_recent_sessions", lambda: sessions)
    monkeypatch.setattr(
        session_state,
        "get_session_by_id",
        lambda session_id: {"session_id": session_id, "session_type": "dialogue" if session_id == "dialogue-1" else "work"},
    )
    monkeypatch.setattr(
        session_state,
        "build_session_brief_summary",
        lambda data: {
            "topic": "الفن" if data["session_type"] == "dialogue" else "إصلاح المشروع",
            "summary": "مناقشة فنية محفوظة" if data["session_type"] == "dialogue" else "تقدم عمل محفوظ",
            "session_type": data["session_type"],
        },
    )
    monkeypatch.setattr(
        project_knowledge,
        "get_project_state",
        lambda: {
            "version": "test-v1",
            "current_focus": "توحيد الذاكرة",
            "completed_count": 3,
            "last_goal": "إصلاح الاسترجاع",
            "last_step": "اختبار التلخيص",
            "active": ["تحسين الحوار"],
            "planned": ["تطوير Context API"],
        },
    )

    context = ContextStore()
    memory_store = SimpleNamespace(
        task_status_counts=lambda: {"done": 2},
        all_lessons=lambda: [{"lesson": "lesson-1"}],
    )
    orchestrator = SimpleNamespace(
        context=context,
        agent=SimpleNamespace(memory=memory_store),
    )
    manager = ConversationManager(orchestrator, DialogueMemory(context))

    result = manager._local_memory_inventory_answer()

    assert result["status"] == "success"
    assert result["source"] == "local_memory_inventory"
    assert "الجلسات المحفوظة: 2" in result["text"]
    assert "حوارات: 1" in result["text"]
    assert "عمل: 1" in result["text"]
    assert "الفن: مناقشة فنية محفوظة" in result["text"]
    assert "توحيد الذاكرة" in result["text"]
    assert "عدد الدروس المحفوظة: 1" in result["text"]


def test_memory_inventory_request_is_answered_before_provider_dispatch(monkeypatch):
    context = ContextStore()
    manager = ConversationManager(SimpleNamespace(context=context), DialogueMemory(context))
    calls = []
    monkeypatch.setattr(
        manager,
        "_local_memory_inventory_answer",
        lambda: calls.append("local") or {
            "status": "success",
            "intent": "memory_dump",
            "source": "local_memory_inventory",
            "text": "LOCAL MEMORY INVENTORY",
        },
    )

    result = manager.process("ماذا تتذكر من خلال كل شيء تعرفه ومحفوظ عندك")

    assert result["status"] == "success"
    assert result["source"] == "local_memory_inventory"
    assert calls == ["local"]



def test_provider_cannot_replace_cyberlab_identity_with_host_product_identity():
    fallback = "أنا CyberLab Agent داخل هذا المشروع."
    reply = (
        "أنا ChatGPT من OpenAI، وأخضع لسياسات OpenAI."
    )

    bounded = ConversationManager._bound_agent_self_reply(
        reply,
        "agent_identity",
        "من أنت؟",
        fallback=fallback,
    )

    assert bounded == fallback

    capability_reply = ConversationManager._bound_agent_self_reply(
        "As ChatGPT, I can help with many tasks.",
        "agent_capabilities",
        "ما قدراتك؟",
        fallback=fallback,
    )
    assert capability_reply == fallback



def test_positive_acknowledgement_does_not_become_a_fake_dialogue_topic():
    from lab_v4_dev.conversation.unified_local_response import answer_local_response

    history = [
        {"role": "user", "content": "مرحبا", "conversation_domain": "social", "context_kind": "social"},
        {"role": "assistant", "content": "أنا جاهز لمناقشة طلبك.", "conversation_domain": "social", "context_kind": "dialogue"},
        {"role": "user", "content": "كيف الحال", "conversation_domain": "social", "context_kind": "social"},
        {"role": "assistant", "content": "أنا بخير، شكرًا لسؤالك. كيف حالك أنت؟", "conversation_domain": "social", "context_kind": "dialogue"},
        {"role": "user", "content": "جيد", "conversation_domain": "social", "context_kind": "social"},
        {"role": "assistant", "content": "أنا بخير، شكرًا لسؤالك. كيف حالك أنت؟", "conversation_domain": "social", "context_kind": "dialogue"},
    ]

    result = answer_local_response(
        "لنكمل حوارنا",
        {"intent": "personal_chat", "conversation_act": "CONVERSATION_CONTINUATION"},
        {"conversation_act": "CONVERSATION_CONTINUATION", "conversation_domain": "general"},
        history=history,
    )

    assert result is not None
    assert result["status"] == "success"
    assert result["local_strategy"] == "friendly_dialogue_reopen"
    assert "لم نحدد موضوعًا" in result["text"]
    assert "جيد" not in result["text"]



def test_standalone_dialogue_controls_do_not_pollute_saved_session_summary():
    from lab_v4_dev.memory.session_state import _is_dialogue_control_text

    for phrase in (
        "حسنا اكمل",
        "لنكمل حوارنا",
        "هيا نكمل حديثنا",
        "دعنا نتحدث قليلا",
        "تابع الشرح",
    ):
        assert _is_dialogue_control_text(phrase), phrase

    # A continuation that names its subject carries real dialogue content.
    assert not _is_dialogue_control_text("اكمل الحديث عن موضوع الفضاء")


def test_saved_dialogue_progress_report_uses_semantic_stop_point():
    from lab_v4_dev.memory.session_state import build_session_restore_summary

    exchanges = [
        _exchange(
            "dialogue-state-1",
            "مرحبا",
            "أهلا بك.",
            "",
        ),
        _exchange(
            "dialogue-state-1",
            "ما الفرق بين الفن التجريدي والنقش البارز؟",
            "الفن التجريدي يوظف الأشكال والألوان للتعبير، بينما يعتمد النقش البارز على تشكيل عناصر مرتفعة عن الخلفية.",
            "الفن التجريدي والنقش البارز",
        ),
        _exchange(
            "dialogue-state-1",
            "حسنا اكمل",
            "يمكننا متابعة الحديث من النقطة السابقة.",
            "الفن التجريدي والنقش البارز",
        ),
    ]
    report = build_session_restore_summary(
        _saved_dialogue(
            exchanges,
            topic="الفن التجريدي والنقش البارز",
        ),
        report_mode="progress",
    )

    assert "الفن التجريدي والنقش البارز" in report
    assert "قارن الحوار بين" in report
    assert "المستخدم:" not in report
    assert "الوكيل:" not in report
    assert "حسنا اكمل" not in report



def test_explicit_resume_topic_is_extracted_instead_of_inheriting_old_topic():
    assert ConversationManager._explicit_resume_topic(
        "اكمل الحديث عن موضوع الفضاء"
    ) == "الفضاء"
    assert ConversationManager._explicit_resume_topic(
        "حسنا تابع النقاش حول الفن التجريدي"
    ) == "الفن التجريدي"
    assert ConversationManager._explicit_resume_topic(
        "لنكمل حوارنا"
    ) is None


def test_saved_dialogue_summary_uses_speaker_attributed_knowledge_across_exchanges():
    sid = "knowledge-summary-session"
    exchanges = [
        {
            "session_id": sid,
            "exchange_id": "summary-user-1",
            "user": "أنشأت إطارا خشبيا للوحة القديمة.",
            "assistant": "الإطار يحدد حدود العمل.",
            "target": "النقش البارز بالجبس",
        },
        {
            "session_id": sid,
            "exchange_id": "summary-user-2",
            "user": "سأصب الجبس داخله بسماكة ثلاثة سنتيمترات ثم أتركه حتى يجف.",
            "assistant": "يجب التأكد من تماسك الجبس قبل التشكيل.",
            "target": "النقش البارز بالجبس",
        },
        {
            "session_id": sid,
            "exchange_id": "summary-user-3",
            "user": "سأشكل السطح بسكين ومفك براغ ومعلقة.",
            "assistant": "يمكن تنفيذ التشكيل بأدوات يدوية.",
            "target": "النقش البارز بالجبس",
        },
    ]
    saved = _saved_dialogue(exchanges, topic="النقش البارز بالجبس")
    saved["session_id"] = sid
    saved["dialogue_state"]["session_id"] = sid

    brief = build_session_brief_summary(saved)
    report = build_session_restore_summary(saved, report_mode="progress")

    assert "بحسب المستخدم، أنشأت إطارا خشبيا" in brief["summary"]
    assert "بحسب المستخدم، سأصب الجبس" in brief["summary"]
    assert "بحسب المستخدم، سأشكل السطح" in report
    detailed_report = build_session_restore_summary(saved, report_mode="full")
    assert "مساهمات الوكيل واقتراحاته:" not in detailed_report
    assert "[التبادل" not in detailed_report
    assert "المستخدم:" not in detailed_report
    assert "الوكيل:" not in detailed_report
    assert "الإطار يحدد حدود العمل." in detailed_report
    assert "summary-user-2" not in brief["summary"]


def test_summary_marks_later_user_correction_as_superseding_prior_fact():
    sid = "summary-correction-session"
    exchanges = [
        {
            "session_id": sid,
            "exchange_id": "summary-old-fact",
            "user": "كانت سماكة الجبس ثلاثة سنتيمترات.",
            "assistant": "تم تسجيل السماكة.",
            "target": "صب الجبس",
        },
        {
            "session_id": sid,
            "exchange_id": "summary-correction",
            "user": "تصحيح: السماكة الصحيحة خمسة سنتيمترات.",
            "assistant": "تم اعتماد التصحيح.",
            "target": "صب الجبس",
        },
    ]
    saved = _saved_dialogue(exchanges, topic="صب الجبس")
    saved["session_id"] = sid
    saved["dialogue_state"]["session_id"] = sid

    brief = build_session_brief_summary(saved)

    assert "صحح المستخدم معلومة سابقة: تصحيح: السماكة الصحيحة خمسة سنتيمترات." in brief["summary"]
    assert "كانت سماكة الجبس ثلاثة سنتيمترات" not in brief["summary"]


def test_legacy_dialogue_without_exchange_ids_still_contributes_to_summary():
    sid = "legacy-summary-session"
    exchanges = [
        {
            "session_id": sid,
            "user": "أنشأت إطارا خشبيا للوحة.",
            "assistant": "الإطار يحدد مساحة العمل.",
            "target": "الفن البارز",
        },
        {
            "session_id": sid,
            "user": "سأصب الجبس داخل الإطار.",
            "assistant": "يجب تركه حتى يجف.",
            "target": "الفن البارز",
        },
    ]
    report = summarize_dialogue_exchanges(
        exchanges,
        topic="الفن البارز",
        limit=5,
    )

    assert any("بحسب المستخدم، أنشأت إطارا خشبيا" in item for item in report["insights"])
    assert any("بحسب المستخدم، سأصب الجبس" in item for item in report["insights"])


def test_session_72_progress_summary_reconstructs_user_facts_and_excludes_failed_answers():
    sid = "7ccd0498d634430080dcf5d4c27ceb96"
    user_facts = [
        "سأضع إطارا خشبيا للوحة القديمة.",
        "سأصب الجبس داخل الإطار بسماكة نحو 3 سم وأتركه حتى يجف.",
        "سأشكل السطح بسكين ومفك براغ وملعقة.",
        "سأطلي العمل كله بالأسود الغامق ثم أضيف الذهبي والأبيض والأزرق بدرجات متناسقة.",
        "أستعمل صباغة مائية صديقة للبيئة ذات مظهر عتيق.",
        "سأضع طبقة حماية أسميها كولا تشبه الورنيش الخشبي الشفاف.",
    ]
    exchanges = [
        {
            "session_id": sid,
            "exchange_id": f"session72-{index}",
            "target": "الفن التجريدي والنقش البارز بالجبس",
            "user": fact,
            "assistant": "تم تسجيل هذه الخطوة ضمن وصف العمل.",
        }
        for index, fact in enumerate(user_facts, 1)
    ]
    exchanges.append({
        "session_id": sid,
        "exchange_id": "session72-failed-recall",
        "target": "الفن التجريدي والنقش البارز بالجبس",
        "user": "ما الأدوات التي ذكرتها؟",
        "assistant": "لا أملك سجلًا كافيًا لتحديد ذلك.",
    })
    saved = {
        "session_id": sid,
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": sid,
            "last_topic": "الفن التجريدي والنقش البارز بالجبس",
            "transcript_archive": exchanges,
        },
    }

    report = build_session_restore_summary(saved, report_mode="progress")

    for marker in ("إطارا خشبيا", "3 سم", "سكين", "مفك براغ", "الأسود الغامق",
                   "الذهبي", "الأبيض", "الأزرق", "صباغة مائية", "كولا",
                   "الورنيش الخشبي الشفاف"):
        assert marker in report, marker
    assert "بحسب المستخدم،" in report
    assert "لا أملك سجلًا كافيًا لتحديد ذلك" not in report


def test_knowledge_summary_does_not_relabel_foreign_nested_exchange():
    from lab_v4_dev.memory.session_state import _dialogue_knowledge_summary_insights

    exchanges = [{
        "session_id": "foreign-nested-session",
        "exchange_id": "foreign-exchange",
        "user": "ذكرت معلومة خاصة بجلسة أخرى.",
        "assistant": "هذا رد من الجلسة الأخرى.",
        "target": "موضوع أجنبي",
    }]

    assert _dialogue_knowledge_summary_insights(
        exchanges,
        session_id="selected-outer-session",
    ) == []


def test_summary_falls_back_when_full_transcript_contains_only_clarifications():
    sid = "summary-clarification-fallback"
    saved = {
        "session_id": sid,
        "session_type": "dialogue",
        "dialogue_state": {
            "session_id": sid,
            "last_topic": "صب الجبس",
            "transcript_archive": [{
                "session_id": sid,
                "exchange_id": "clarification-only",
                "user": "ما المقصود بالسماكة؟",
                "assistant": "هل تقصد سماكة طبقة الجبس؟",
                "recall_only": True,
            }],
            "exchange_archive": [{
                "session_id": sid,
                "exchange_id": "legacy-completed",
                "user": "صببت الجبس بسماكة ثلاثة سنتيمترات.",
                "assistant": "يجب ترك الجبس حتى يجف.",
                "target": "صب الجبس",
            }],
        },
    }

    brief = build_session_brief_summary(saved)
    progress = build_session_restore_summary(saved, report_mode="progress")

    assert "بحسب المستخدم، صببت الجبس" in brief["summary"]
    assert "ثلاثة سنتيمترات" in progress
    assert "ما المقصود بالسماكة" not in brief["summary"]


def test_transcript_restore_uses_dialogue_state_identity_not_saved_record_identity():
    saved = _saved_dialogue([
        _exchange(
            "dialogue-state-1",
            "ما الفرق بين الرسم والنحت؟",
            "الرسم يعالج الصورة على سطح مستو، بينما النحت يبني شكلًا مجسمًا.",
            "الرسم والنحت",
        )
    ], topic="الفنون")
    transcript = build_session_restore_summary(saved, report_mode="transcript")
    assert "ما الفرق بين الرسم والنحت؟" in transcript
    assert "الرسم يعالج الصورة على سطح مستو" in transcript
    assert "لا يحتوي سجل الجلسة على تبادلات أصلية" not in transcript


def test_dialogue_stop_point_does_not_treat_a_request_as_a_user_fact():
    summary = summarize_dialogue_exchanges(
        [_exchange("dialogue-state-1", "أعطني اقتراحات", "اقتراح أول محدد")],
        session_id="dialogue-state-1",
    )
    assert "آخر معلومة موثقة صرّح بها المستخدم" not in summary["stop_point"]
    assert "اقتراح أول محدد" in summary["stop_point"]



def test_dialogue_archive_classifier_distinguishes_archive_requests_from_mentions_and_text():
    classify = ConversationManager._dialogue_archive_request_kind

    assert classify("اكتب ملخص الحوار في الجلسة رقم 72") == "archive_summary"
    assert classify("ماذا كنا نقول في الجلسة رقم 73؟") == "evidence"
    assert classify("لا تكتب ملخص الحوار") == "mention"
    assert classify("لماذا تعرض ملخص الحوار كلما ذكرت هذه العبارة؟") == "mention"
    assert classify("لخص هذا النص الذي كتبته أنت") == "text_summary"
    assert classify("اكتب بشكل مختصر ماذا مكتوب في الرد الاخير الذي كتبته أنت") == "text_summary"
    assert classify("ما الأدوات التي ذكرتها في الجلسة رقم 72؟") == "evidence"


def test_session_retrieval_questions_are_excluded_from_saved_dialogue_summary_tail():
    from lab_v4_dev.memory.session_state import _is_dialogue_control_text

    controls = (
        "ما الأدوات التي ذكرتها في الجلسة رقم 72؟",
        "أين توقف الحوار في الجلسة 72؟",
        "أكمل الحديث من آخر نقطة توقفنا فيها في الجلسة رقم 72",
        "ماذا كنا نقول في الجلسة رقم 73؟",
    )
    for request in controls:
        assert _is_dialogue_control_text(request), request

    assert not _is_dialogue_control_text(
        "أستعمل صباغة مائية صديقة للبيئة وأضع طبقة حماية شفافة."
    )


def test_category_question_retrieves_original_exchange_with_named_hand_tools():
    from lab_v4_dev.memory.dialogue_knowledge import retrieve_dialogue_evidence

    sid = "dialogue-state-1"
    saved = _saved_dialogue([
        _exchange(
            sid,
            "سأشكل سطح الجبس بسكين ومفك براغ وملعقة.",
            "يمكن تنفيذ التشكيل بهذه الأدوات اليدوية.",
            "النقش البارز بالجبس",
        ),
        _exchange(
            sid,
            "ما الأدوات التي ذكرتها؟",
            "لا أملك سجلًا كافيًا لتحديد ذلك.",
            "النقش البارز بالجبس",
        ),
    ], topic="النقش البارز بالجبس")

    # The saved checkpoint ID and nested DialogueMemory ID are separate scopes.
    evidence = retrieve_dialogue_evidence(saved, "ما الأدوات التي ذكرتها؟")

    assert evidence
    assert any("سكين" in item["user"] and "مفك" in item["user"] for item in evidence)
    assert all("ما الأدوات التي ذكرتها" not in item["user"] for item in evidence)
    assert all("لا أملك سجلًا كافيًا" not in item["assistant"] for item in evidence)


def test_saved_dialogue_stop_point_ignores_later_archive_retrieval_questions():
    sid = "dialogue-state-stop-point"
    report = summarize_dialogue_exchanges([
        _exchange(
            sid,
            "أستعمل صباغة مائية وأضع طبقة حماية شفافة تشبه الورنيش الخشبي.",
            "هذه الطبقة تحمي السطح وتحافظ على مظهره.",
            "الفن التجريدي والنقش البارز",
        ),
        _exchange(
            sid,
            "أين توقف الحوار في الجلسة رقم 72؟",
            "توقفنا عند سؤال الاسترجاع.",
            "الفن التجريدي والنقش البارز",
        ),
    ], session_id=sid)

    assert "طبقة حماية شفافة" in report["stop_point"]
    assert "سؤال الاسترجاع" not in report["stop_point"]


def test_saved_dialogue_topic_summary_lists_topics_without_transcript():
    sid = "dialogue-state-topic-list"
    saved = _saved_dialogue([
        _exchange(
            sid,
            "ناقشنا الفن التجريدي وعلاقته بالأشكال الهندسية.",
            "تطرقنا إلى التكوين والتوازن البصري.",
            "الفن التجريدي",
        ),
        _exchange(
            sid,
            "ثم انتقلنا إلى النقش البارز وتشكيل الجبس.",
            "ناقشنا البروز والعمق والملمس.",
            "النقش البارز بالجبس",
        ),
    ], topic="الفن التجريدي والنقش البارز")
    rendered = build_session_restore_summary(saved, report_mode="topic_summary")

    assert "محاور الحوار المحفوظ" in rendered
    assert "المحاور التي نوقشت فعليًا" in rendered
    assert "الفن التجريدي" in rendered
    assert "النقش البارز" in rendered
    assert "المستخدم:" not in rendered
    assert "الوكيل:" not in rendered
