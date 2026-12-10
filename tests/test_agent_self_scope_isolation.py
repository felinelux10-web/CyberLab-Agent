import lab_v4_dev.conversation.conversation_manager as manager_module
from lab_v4_dev.conversation.conversation_manager import ConversationManager
from lab_v4_dev.conversation.dialogue_memory import DialogueMemory
from lab_v4_dev.context.context_store import ContextStore
from lab_v4_dev.core.contracts import RouteDecision
from lab_v4_dev.conversation.semantic_contract import ContextTransition
from lab_v4_dev.intent.intent_parser import parse
from lab_v4_dev.intent.intents import Intent
from lab_v4_dev.memory.session_state import session_selector


class _NoopOrchestrator:
    def __init__(self):
        self.context = ContextStore()


def test_agent_self_request_never_invokes_project_retrieval(monkeypatch):
    def forbidden_retrieval(*_args, **_kwargs):
        raise AssertionError("agent-self questions must not invoke project retrieval")

    monkeypatch.setattr(manager_module, "retrieve_for_question", forbidden_retrieval)
    def forbidden_gateway(*_args, **_kwargs):
        raise AssertionError("agent-self questions must not invoke the external gateway")

    monkeypatch.setattr(manager_module, "gateway_ask", forbidden_gateway)
    manager = ConversationManager(_NoopOrchestrator(), DialogueMemory(ContextStore()))
    question = (
        "أريد أن أعرف من أنت وما وظيفتك في هذا المشروع، "
        "وما الفرق بينك وبين نموذج لغوي عام"
    )
    parsed = {
        "intent": Intent.AGENT_CAPABILITIES,
        "target": "",
        "conversation_domain": "agent_self",
        "conversation_act": "ASSISTANT_CAPABILITY_QUERY",
        "response_attributes": {},
        "route_decision": RouteDecision(
            route="L-FACT",
            intent=Intent.AGENT_CAPABILITIES,
            evidence_scope="project_state",
            provider_allowed=False,
        ),
    }

    result = manager._handle_chat(
        question, "CHAT", parsed=parsed, user_question=question, history=[]
    )

    assert result["status"] == "success"
    assert result["source"] == "local_agent_self_knowledge"
    assert result["provider_used"] is False
    assert "CyberLab Agent" in result["text"]


def test_live_local_only_project_flow_never_calls_gateway(monkeypatch):
    monkeypatch.setattr(manager_module, "detect_mode", lambda _text: "CHAT")

    def forbidden_gateway(*_args, **_kwargs):
        raise AssertionError("local-only dialogue must not call the provider")

    monkeypatch.setattr(manager_module, "gateway_ask", forbidden_gateway)
    memory = DialogueMemory(ContextStore())
    manager = ConversationManager(_NoopOrchestrator(), memory)

    local_mode = manager.process("لنتحدث محلي اذن")
    project_opening = manager.process(
        "أريد أن أعمل على مشروع مستقل جديد لإدارة المهام اليومية، "
        "وليس جزءاً من CyberLab Agent."
    )
    active = memory.active_context_entity()
    roadmap = manager.process(
        "اقترح لي خارطة عمل عملية لهذا المشروع، من تحليل المتطلبات إلى التصميم والتنفيذ والاختبار."
    )

    assert manager._local_only_dialogue is True
    assert local_mode["source"] == "local_social"
    assert project_opening["source"] == "local_social"
    assert active["entity"] == "مشروع ادارة المهام اليومية"
    assert active["entity_type"] == "PROJECT"
    assert roadmap["source"] == "local_only_template"
    assert roadmap["provider_used"] is False


def test_local_only_preference_is_session_scoped_and_can_be_explicitly_disabled():
    assert ConversationManager._local_only_preference_action("لنتحدث محلي اذن") == "enable"
    assert ConversationManager._local_only_preference_action(
        "لا مانع من استخدام المزود الخارجي"
    ) == "disable"
    assert ConversationManager._local_only_preference_action(
        "هل يمكنك استخدام المزود الخارجي؟"
    ) is None
    assert ConversationManager._local_only_preference_action(
        "ما الذي يأتي من مزود خارجي؟"
    ) is None


def test_local_only_route_denies_provider_for_project_proposals():
    manager = ConversationManager(_NoopOrchestrator(), DialogueMemory(ContextStore()))
    manager._local_only_dialogue = True
    decision = manager.finalize_route(
        parsed={
            "intent": Intent.PROPOSE_SOLUTION,
            "target": "مشروع إدارة المهام اليومية",
            "conversation_domain": "project",
            "conversation_act": "NONE",
            "response_attributes": {"dialogue_proposal": True},
        },
        selected_session={"kind": "none"},
        saved_session_request=False,
        selected_saved_session_id=None,
        transition=ContextTransition.NEW_INDEPENDENT,
    )

    assert decision.route == "L-LIVE"
    assert decision.provider_allowed is False


def test_local_only_chat_blocks_gateway_even_without_route_decision(monkeypatch):
    def forbidden_gateway(*_args, **_kwargs):
        raise AssertionError("local-only dialogue must never invoke the gateway")

    monkeypatch.setattr(manager_module, "gateway_ask", forbidden_gateway)
    manager = ConversationManager(_NoopOrchestrator(), DialogueMemory(ContextStore()))
    manager._local_only_dialogue = True
    question = "اقترح لي خارطة عمل عملية لمشروع إدارة المهام اليومية"

    result = manager._handle_chat(
        question,
        "CHAT",
        parsed={
            "intent": Intent.PROPOSE_SOLUTION,
            "target": "مشروع إدارة المهام اليومية",
            "conversation_domain": "project",
            "conversation_act": "NONE",
            "response_attributes": {},
        },
        user_question=question,
        history=[],
    )

    assert result["status"] == "success"
    assert result["source"] == "local_only_template"
    assert result["provider_used"] is False


def test_local_only_roadmap_uses_bounded_template_without_provider():
    result = ConversationManager._local_only_response(
        Intent.PROPOSE_SOLUTION,
        "اقترح لي خارطة عمل عملية لمشروع إدارة المهام اليومية",
        target="مشروع إدارة المهام اليومية",
    )

    assert result["status"] == "success"
    assert result["source"] == "local_only_template"
    assert result["provider_used"] is False
    assert "المتطلبات" in result["text"]
    assert "ليس تحليلًا مخصصًا" in result["text"]


def test_provider_registry_does_not_claim_a_local_llm():
    from lab_v4_dev.awareness.agent_self_knowledge import build_agent_self_knowledge
    from lab_v4_dev.llm.provider_registry import is_provider_available

    assert is_provider_available("local") is False
    limits = build_agent_self_knowledge(Intent.AGENT_LIMITS)
    assert "LOCAL مسجل بقيمة None" in limits


def test_local_programming_capability_does_not_claim_a_local_language_model():
    result = ConversationManager._local_agent_self_answer(
        Intent.AGENT_CAPABILITIES,
        "هل تستطيع العمل محلي على البرمجة والمناقشة الودية فقط؟",
        facts="حقائق محلية محدودة.",
    )

    assert result["source"] == "local_agent_self_knowledge"
    assert result["provider_used"] is False
    assert "لا يحتوي على نموذج محلي مطبق" in result["text"]
    assert "مناقشة برمجية مفتوحة" in result["text"]


def test_local_only_topic_suggestion_lists_only_locally_supported_topics():
    manager = ConversationManager(_NoopOrchestrator(), DialogueMemory(ContextStore()))
    result = manager._local_social_answer(
        "لكن يجب أن نتحدث في مواضيع تستطيع الرد عليها محلي فقط، ماذا تقترح أنت؟",
        {"conversation_act": "SOCIAL_FOLLOW_UP"},
        history=[],
    )

    assert result["status"] == "success"
    assert result["source"] == "local_social"
    assert result["local_strategy"] == "local_only_topic_suggestions"
    assert "ذاكرة الحوار والجلسات" in result["text"]
    assert "لا يوجد نموذج لغوي محلي مطبق" in result["text"]


def test_local_only_preference_is_acknowledged_without_gateway():
    manager = ConversationManager(_NoopOrchestrator(), DialogueMemory(ContextStore()))
    result = manager._local_social_answer(
        "لنتحدث محلي اذن",
        {"conversation_act": "SOCIAL_OPENING"},
        history=[],
    )

    assert result["status"] == "success"
    assert result["source"] == "local_social"
    assert result["local_strategy"] == "local_only_preference"


def test_finalize_route_denies_provider_for_agent_self_intents():
    manager = ConversationManager(_NoopOrchestrator(), DialogueMemory(ContextStore()))
    decision = manager.finalize_route(
        parsed={
            "intent": Intent.AGENT_IDENTITY,
            "target": "",
            "conversation_domain": "agent_self",
            "conversation_act": "ASSISTANT_IDENTITY_QUERY",
            "response_attributes": {},
        },
        selected_session={"kind": "none"},
        saved_session_request=False,
        selected_saved_session_id=None,
        transition=ContextTransition.NEW_INDEPENDENT,
    )

    assert decision.route == "L-FACT"
    assert decision.provider_allowed is False


def test_context_source_question_is_not_a_saved_session_restore():
    question = (
        "هل تحتاج إلى استرجاع جلسة محفوظة حتى تجيب عن أسئلتي السابقة، "
        "أم أن سياق المحادثة الحالية يكفي؟ وضح مصدر كل معلومة."
    )
    parsed = parse(question)

    assert parsed["intent"] == Intent.AGENT_LIMITS
    assert parsed["conversation_domain"] == "agent_self"
    assert session_selector(question)["kind"] == "none"


def test_context_source_answer_uses_live_dialogue_rules_without_gateway(monkeypatch):
    def forbidden_gateway(*_args, **_kwargs):
        raise AssertionError("context-source questions must be answered locally")

    monkeypatch.setattr(manager_module, "gateway_ask", forbidden_gateway)
    manager = ConversationManager(_NoopOrchestrator(), DialogueMemory(ContextStore()))
    question = (
        "هل تحتاج إلى استرجاع جلسة محفوظة حتى تجيب عن أسئلتي السابقة، "
        "أم أن سياق المحادثة الحالية يكفي؟ وضح مصدر كل معلومة."
    )
    parsed = parse(question)
    decision = manager.finalize_route(
        parsed=parsed,
        selected_session={"kind": "none"},
        saved_session_request=False,
        selected_saved_session_id=None,
        transition=ContextTransition.NEW_INDEPENDENT,
    )
    parsed = {**parsed, "route_decision": decision}

    result = manager._handle_chat(
        question, "CHAT", parsed=parsed, user_question=question, history=[]
    )

    assert result["status"] == "success"
    assert result["source"] == "local_agent_self_knowledge"
    assert result["provider_used"] is False
    assert "لا أحتاج إلى استرجاع جلسة محفوظة" in result["text"]


def test_memory_versus_provider_question_is_a_local_agent_limits_query():
    question = (
        "عندما تجيبني، ما الذي يأتي من ذاكرتك المحلية ومعرفة المشروع، "
        "وما الذي قد يأتي من مزود خارجي؟"
    )
    parsed = parse(question)

    assert parsed["intent"] == Intent.AGENT_LIMITS
    assert parsed["conversation_domain"] == "agent_self"


def test_prior_cyberlab_investigation_selects_saved_dialogue_search():
    selected = session_selector(
        "الآن نعود إلى CyberLab Agent. أريد استكمال التحقيق السابق "
        "في أخطاء المحادثة والذاكرة والتوجيه."
    )

    assert selected["kind"] == "search"
    assert "CyberLab Agent" in selected["query"]


def test_independent_project_declaration_extracts_a_distinct_owner():
    topic = ConversationManager._explicit_independent_project_topic(
        "أريد أن أعمل على مشروع مستقل جديد لإدارة المهام اليومية، "
        "وليس جزءاً من CyberLab Agent."
    )

    assert topic is not None
    assert "ادارة المهام اليومية" in topic
    assert "CyberLab" not in topic


def test_independent_project_opening_is_answered_locally():
    manager = ConversationManager(_NoopOrchestrator(), DialogueMemory(ContextStore()))
    result = manager._local_social_answer(
        "أريد أن أعمل على مشروع مستقل جديد لإدارة المهام اليومية.",
        {
            "source": "explicit_independent_project",
            "target": "مشروع إدارة المهام اليومية",
        },
        history=[],
    )

    assert result["status"] == "success"
    assert result["source"] == "local_social"
    assert result["local_strategy"] == "independent_project_opening"
    assert "CyberLab Agent" in result["text"]


def test_independent_project_owner_replaces_active_topic_and_preserves_previous_branch():
    memory = DialogueMemory(ContextStore())
    memory.state.last_topic = "CyberLab Agent"
    memory.state.last_entity_type = "PROJECT"
    memory.state.last_intent = Intent.CYBER_EXPLAIN
    manager = ConversationManager(_NoopOrchestrator(), memory)
    question = "أريد أن أعمل على مشروع مستقل جديد لإدارة المهام اليومية."
    parsed = {
        "intent": Intent.PERSONAL_CHAT,
        "target": "مشروع إدارة المهام اليومية",
        "entity_type": "PROJECT",
        "conversation_domain": "project",
        "conversation_act": "SOCIAL_OPENING",
        "source": "explicit_independent_project",
    }
    result = manager._local_social_answer(question, parsed, history=[])

    memory.update(
        question,
        result,
        mode="CHAT",
        parsed=parsed,
        context_transition=ContextTransition.NEW_INDEPENDENT,
    )

    active = memory.active_context_entity()
    previous = memory.context_for_topic("CyberLab Agent")
    assert active["entity"] == "مشروع إدارة المهام اليومية"
    assert active["entity_type"] == "PROJECT"
    assert previous is not None


def test_topic_suggestion_uses_local_social_composer():
    manager = ConversationManager(_NoopOrchestrator(), DialogueMemory(ContextStore()))
    result = manager._local_social_answer(
        "حسنا اذن ماذا تقترح",
        {"conversation_act": "SOCIAL_FOLLOW_UP"},
        history=[],
    )

    assert result["status"] == "success"
    assert result["source"] == "local_social"
    assert "1." in result["text"]


def test_generic_topic_suggestion_route_is_local_and_provider_free():
    manager = ConversationManager(_NoopOrchestrator(), DialogueMemory(ContextStore()))
    decision = manager.finalize_route(
        parsed={
            "intent": Intent.PROPOSE_SOLUTION,
            "target": "",
            "conversation_domain": "social",
            "conversation_act": "SOCIAL_FOLLOW_UP",
            "response_attributes": {"local_social_suggestion": True},
        },
        selected_session={"kind": "none"},
        saved_session_request=False,
        selected_saved_session_id=None,
        transition=ContextTransition.NEW_INDEPENDENT,
    )

    assert decision.route == "L-SOCIAL"
    assert decision.provider_allowed is False


def test_start_after_local_topic_suggestions_stays_in_local_dialogue():
    manager = ConversationManager(_NoopOrchestrator(), DialogueMemory(ContextStore()))
    history = [{
        "role": "assistant",
        "content": (
            "الموضوعات التي أستطيع دعمها محليًا هي: الذاكرة والجلسات. "
            "اختر موضوعًا من هذه الموضوعات لنناقشه."
        ),
    }]

    result = manager._local_social_answer(
        "هيا نبدا اذن",
        {"conversation_act": "CONVERSATION_CONTINUATION"},
        history=history,
    )

    assert result["status"] == "success"
    assert result["source"] == "local_social"
    assert result["local_strategy"] == "await_topic_selection"
    assert "اختر الموضوع" in result["text"]


def test_proposal_for_named_project_is_dialogue_not_tool_execution():
    manager = ConversationManager(_NoopOrchestrator(), DialogueMemory(ContextStore()))
    decision = manager.finalize_route(
        parsed={
            "intent": Intent.PROPOSE_SOLUTION,
            "target": "مشروع إدارة المهام اليومية",
            "conversation_domain": "project",
            "conversation_act": "NONE",
            "response_attributes": {"dialogue_proposal": True},
        },
        selected_session={"kind": "none"},
        saved_session_request=False,
        selected_saved_session_id=None,
        transition=ContextTransition.NEW_INDEPENDENT,
    )

    assert decision.route == "L-LIVE"


def test_ambiguous_project_domain_does_not_override_independent_project_owner(monkeypatch):
    captured = {}
    monkeypatch.setattr(
        manager_module,
        "build_chat_prompt",
        lambda *_args, **kwargs: (
            captured.update(kwargs) or "system",
            "prompt",
        ),
    )
    monkeypatch.setattr(
        manager_module,
        "gateway_ask",
        lambda *_args, **_kwargs: {
            "status": "success", "text": "خطة لإدارة المهام اليومية."
        },
    )
    memory = DialogueMemory(ContextStore())
    memory.state.last_topic = "إدارة المهام اليومية"
    memory.state.last_entity_type = "PROJECT"
    manager = ConversationManager(_NoopOrchestrator(), memory)
    question = "اكتب خارطة عمل أولية للمشروع، دون تعديل أو تنفيذ."
    parsed = {
        "intent": Intent.UNCLEAR,
        "target": "",
        "entity_type": "PROJECT",
        "conversation_domain": "project",
        "conversation_act": "NONE",
        "response_attributes": {},
        "route_decision": RouteDecision(
            route="L-FACT",
            intent=Intent.UNCLEAR,
            evidence_scope="project_state",
            provider_allowed=True,
        ),
    }

    result = manager._handle_chat(
        question, "CHAT", parsed=parsed, user_question=question, history=[]
    )

    assert result["status"] == "success"
    assert captured["project_scope"] == "UNKNOWN"


def test_ambiguous_project_followup_inherits_only_named_cyberlab_owner(monkeypatch):
    captured = {}
    monkeypatch.setattr(
        manager_module,
        "build_chat_prompt",
        lambda *_args, **kwargs: (
            captured.update(kwargs) or "system",
            "prompt",
        ),
    )
    monkeypatch.setattr(
        manager_module,
        "gateway_ask",
        lambda *_args, **_kwargs: {
            "status": "success", "text": "طبقات المشروع."
        },
    )
    memory = DialogueMemory(ContextStore())
    memory.state.last_topic = "CyberLab Agent"
    memory.state.last_entity_type = "PROJECT"
    manager = ConversationManager(_NoopOrchestrator(), memory)
    monkeypatch.setattr(
        manager_module,
        "retrieve_for_question",
        lambda *_args, **_kwargs: {
            "type": "architecture", "components": [], "current_project_knowledge": True
        },
    )
    question = "ما هي الطبقات التي نعمل على تطويرها؟"
    parsed = {
        "intent": Intent.UNCLEAR,
        "target": "",
        "entity_type": "PROJECT",
        "conversation_domain": "project",
        "conversation_act": "NONE",
        "response_attributes": {},
        "route_decision": RouteDecision(
            route="L-FACT",
            intent=Intent.UNCLEAR,
            evidence_scope="project_state",
            provider_allowed=True,
        ),
    }

    result = manager._handle_chat(
        question, "CHAT", parsed=parsed, user_question=question, history=[]
    )

    assert result["status"] == "success"
    assert captured["project_scope"] == manager_module.ProjectScope.CURRENT_PROJECT
