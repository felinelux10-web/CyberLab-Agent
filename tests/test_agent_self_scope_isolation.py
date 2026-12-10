import lab_v4_dev.conversation.conversation_manager as manager_module
from lab_v4_dev.conversation.conversation_manager import ConversationManager
from lab_v4_dev.conversation.dialogue_memory import DialogueMemory
from lab_v4_dev.context.context_store import ContextStore
from lab_v4_dev.core.contracts import RouteDecision
from lab_v4_dev.intent.intents import Intent


class _NoopOrchestrator:
    def __init__(self):
        self.context = ContextStore()


def test_agent_self_request_never_invokes_project_retrieval(monkeypatch):
    def forbidden_retrieval(*_args, **_kwargs):
        raise AssertionError("agent-self questions must not invoke project retrieval")

    monkeypatch.setattr(manager_module, "retrieve_for_question", forbidden_retrieval)
    monkeypatch.setattr(
        manager_module,
        "gateway_ask",
        lambda *_args, **_kwargs: {
            "status": "success",
            "text": "أنا وكيل CyberLab Agent وأجيب عن الأسئلة ضمن حدود السياق والأدلة.",
            "provider_used": "offline-test",
        },
    )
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
            provider_allowed=True,
        ),
    }

    result = manager._handle_chat(
        question, "CHAT", parsed=parsed, user_question=question, history=[]
    )

    assert result["status"] == "success"
    assert result["source"] == "llm"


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
