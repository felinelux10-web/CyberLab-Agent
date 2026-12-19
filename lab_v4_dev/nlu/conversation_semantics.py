"""Lightweight semantic signals for non-executable conversation turns.

This module classifies conversational function, not executable intent. It uses
normalized token-level cues and grammatical context instead of sentence-sized
phrase inventories. Canonical intent resolution and execution ownership remain
with IntentParser and ConversationManager.
"""
from __future__ import annotations

import re
import unicodedata


# Short concept vocabularies are deliberately kept at the semantic-marker level.
_GREETING_MARKERS = {"سلام", "مرحبا", "اهلا", "هلا", "صباح", "مساء", "تحيه"}
_ACK_MARKERS = {
    "شكر", "اشكر", "مشكور", "ممتن", "يعطيك", "عافيه", "تسلم", "سلمت",
    "قصرت", "ممتاز", "جميل",
}
_CLOSING_MARKERS = {
    "وداع", "لقاء", "تصبح", "اراك", "اشوف", "امان", "باي", "لاحقا",
}
_STATE_MARKERS = {
    "حال", "شعور", "تحس", "اخبار", "امور", "يوم", "اطمن", "طمن", "طمني", "بخير", "كيفك",
}
_CAPABILITY_MARKERS = {"تقدر", "تستطيع", "قادر", "قدره", "مساعد", "تساعد"}
_IDENTITY_MARKERS = {
    "اسم", "شخص", "هويه", "طبيعه", "ماهيه", "وظيفه", "تعريف", "نفس",
    "حضرتك", "yourself", "identity",
}
_AGENT_REFERENCE_MARKERS = {"وكيل", "مساعد", "agent", "assistant", "cyberlab"}
_AGENT_ARCHITECTURE_MARKERS = {
    "بنيه", "معماريه", "طبقه", "طبقات", "مكون", "مكونات", "وحده", "وحدات",
    "architecture", "layers", "modules", "components", "structure", "gateway",
    "orchestrator", "نظام", "system",
}
_AGENT_FLOW_MARKERS = {
    "رساله", "رسالت", "request", "input", "تعالج", "معالجه", "تستقبل", "تمر",
    "مسار", "flow", "يحدث", "يصير", "ادخال", "ظهور", "رد", "تتعامل", "تعامل",
    "تجاوب", "تجيب", "ترد", "تنتقل", "تبدأ", "تنتهي", "تسير", "تشتغل",
    "يدخل", "تدخل", "تنفيذ", "عمليه", "يعمل", "تعمل", "process", "handle",
    "respond", "answer", "works",
}
_AGENT_LIMIT_MARKERS = {
    "حد", "حدود", "قيود", "limitations", "limitation", "cannot", "impossible",
    "مستحيل", "يتعذر",
}
_AGENT_GROUNDING_MARKERS = {
    "مصدر", "مأخوذ", "مبني", "مستند", "موثق", "مثبت", "تستند", "تعتمد",
    "grounded", "source", "based",
}
_AGENT_CAPABILITY_MARKERS = {
    "تقدر", "تستطيع", "قادر", "قدره", "مساعد", "تساعد", "وظيفه",
    "وظائف", "امكانيات", "قدرات", "تفعل", "تسوي", "يسوي",
    "capability", "capabilities", "capable",
}
_AGENT_RELATION_MARKERS = {
    "علاقه", "ارتباط", "جزء", "واجهه", "فرق", "بينك", "نموذج",
    "relation", "relationship", "interface", "difference", "model",
}
_AGENT_SECOND_PERSON_VERBS = {
    "تستطيع", "تقدر", "تستخدم", "تستعمل", "تعالج", "تتعامل",
    "تقول", "تصف", "تعرف", "تشرح", "تجاوب", "تجيب", "ترد", "تسوي",
    "تملك", "تمتلك", "تستند", "تعتمد", "تحلل", "تفهم", "تنفذ",
    "بتقدر", "بتستخدم", "بتتعامل", "you", "your", "yourself",
}
_AGENT_PROJECT_SUBJECT_MARKERS = {
    "مشروع", "project", "ملف", "ملفات", "file", "files", "مجلد", "مجلدات",
    "folder", "folders", "كود", "code", "repository", "repo",
}
_AGENT_FILE_OPERATION_MARKERS = {
    "حلل", "تحليل", "افحص", "فحص", "راجع", "مراجعة", "اشرح", "وضح",
    "analyze", "inspect", "review", "explain", "read", "open", "modify",
    "edit", "run", "execute", "test", "اقرا", "افتح", "عدل", "شغل",
    "تشغل", "نفذ", "اختبر",
}
_AGENT_QUERY_ACTS = {
    "agent_identity": "ASSISTANT_IDENTITY_QUERY",
    "agent_capabilities": "ASSISTANT_CAPABILITY_QUERY",
    "agent_architecture": "AGENT_ARCHITECTURE_QUERY",
    "agent_execution_flow": "AGENT_EXECUTION_FLOW_QUERY",
    "agent_limits": "AGENT_LIMITS_QUERY",
}
_AGENT_QUERY_INTENTS = frozenset(_AGENT_QUERY_ACTS)
_INTERPERSONAL_MARKERS = {
    "احب", "اشتاق", "وجود", "صديق", "صحبه", "لطيف", "محادثه", "حديث",
}
_OPENING_MARKERS = {"ندردش", "نحكي", "نتحدث", "نتكلم", "نسولف", "سوالف", "مهلا", "تمهل"}
_OPINION_MARKERS = {"راي", "وجهه", "نظرك"}

_SIMPLIFY_MARKERS = {"بسط", "ابسط", "مبسط", "مبسطه", "بسيط", "اسهل", "اسهلها"}
_CONCISE_MARKERS = {"اختصر", "مختصر", "موجز", "اقصر", "اقل"}
_DETAILED_MARKERS = {"مفصل", "مفصلا", "تفصيلا", "تفصيل"}
_ACADEMIC_MARKERS = {"اكاديمي", "علمي", "اكاديميه"}
_FORMAL_MARKERS = {"فصحى", "رسمي", "رسميه", "فصيح"}
_COLLOQUIAL_MARKERS = {"عامي", "عاميه", "لهجه", "دارجه"}
_WARM_TONE_MARKERS = {"ودي", "ودود", "لطيف", "وديه"}
_RESPONSE_REFERENCES = {
    "شرح", "كلام", "رد", "جواب", "اجابه", "صياغه", "اسلوب", "نبره",
    "هذا", "هذه", "ذلك", "تلك",
    "خاطب", "تحدث", "تكلم", "معي",
}
_HISTORY_REFERENCE_MARKERS = {
    "سابق", "سابقه", "قبل", "ردود", "نقول", "قلنا", "نناقش", "ناقشنا",
    "نحكي", "نتحدث", "نتكلم", "حوار", "محادثه", "نقاش", "حديث", "جلسه",
    "موضوع",
}
_HISTORY_QUERY_MARKERS = {
    "ماذا", "ما", "اين", "أين", "كيف", "راجع", "تذكر", "نسيت", "كنا",
    "كان", "الذي", "التي", "نتحدث", "نقول", "نناقش", "تكلمنا",
}
_CORRECTION_MARKERS = {"اقصد", "اقصده", "المقصود", "تصحيح", "صحح"}
_CORRECTION_NEGATIONS = {"لا", "ليس", "مو", "مش", "غلط"}
_COMPOUND_REFERENCE_MARKERS = {
    "هذا", "هذه", "ذلك", "تلك", "جزء", "نقطه", "شرح", "موضوع", "السابق",
}
_RETURN_MARKERS = {"ارجع", "نرجع", "عوده", "رجوع", "الرئيسي", "الرئيسيه"}
_QUESTION_MARKERS = {"هل", "ما", "ماذا", "كيف", "من", "مين", "ايش", "شو", "بماذا"}
_WORKING_MARKERS = {"يعمل", "تعمل", "يشتغل", "تشتغل", "works", "working"}
_PROJECT_MARKERS = {
    # This is a descriptive domain signal, never proof of project ownership.
    # Agent identity is classified independently as agent_self.
    "مشروع", "ملف", "مجلد", "كود", "الكود", "برمجه", "وحده", "مكون",
    "داله", "سطر", "تصميم", "معماريه", "بنيه", "cyberlab",
    "orchestrator", "gateway", "python", "javascript",
}
_TECHNICAL_MARKERS = {
    "sql", "injection", "csrf", "xss", "ثغره", "امان", "امني", "سيبراني",
    "هجوم", "اختراق", "بروتوكول", "api", "database", "backend", "frontend",
}
_SYSTEM_MARKERS = {"نظام", "النظام", "تشغيل", "حاله النظام"}

# Intent classes that can be conversational/semantic rather than an explicit
# executable operation. Other canonical intents retain their original authority.
_NON_EXECUTABLE_INTENTS = {
    "", "unclear", "unknown", "unsupported", "help", "personal_chat",
    "status", "system_status", "cyber_explain", "context_report",
    "work_context", "question", "discussion", "chat",
    *_AGENT_QUERY_INTENTS,
}
_SOCIAL_ACTS = {
    "SOCIAL_GREETING", "SOCIAL_ACKNOWLEDGEMENT", "SOCIAL_CLOSING",
    "SOCIAL_OPENING", "ASSISTANT_STATE_QUERY", "ASSISTANT_CAPABILITY_QUERY",
    "ASSISTANT_IDENTITY_QUERY", "PERSONAL_INTERACTION", "CASUAL_DISCUSSION",
    "SOCIAL_FOLLOW_UP", "CASUAL_CONVERSATION",
}
_STYLE_ACTS = {
    "SIMPLIFICATION_REQUEST", "VERBOSITY_REQUEST", "FORMALITY_REQUEST",
    "TONE_REQUEST", "STYLE_REQUEST",
}


_ARABIC_CHARACTER_MAP = str.maketrans({
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ء": "",
    "ؤ": "و", "ئ": "ي", "ى": "ي", "ة": "ه",
    "ک": "ك", "ڪ": "ك", "ی": "ي", "ے": "ي",
})
_ARABIC_CLITIC_PREFIXES = ("وال", "فال", "بال", "كال", "لل", "ال", "و", "ف", "ب", "ل", "ك")
_ARABIC_PRONOUN_SUFFIXES = ("هما", "كما", "كم", "كن", "هن", "هم", "ها", "نا", "ني", "ه", "ك", "ي")


def normalize_text(text: str) -> str:
    """Normalize Unicode Arabic, optional marks, and punctuation as boundaries."""
    value = unicodedata.normalize("NFKC", str(text or "")).casefold()
    value = value.translate(_ARABIC_CHARACTER_MAP)
    chars = []
    for char in value:
        category = unicodedata.category(char)
        if char == "ـ" or category.startswith("M") or category == "Cf":
            continue
        chars.append(" " if category.startswith("P") else char)
    normalized = re.sub(r"\s+", " ", "".join(chars)).strip()
    # Common conversational typos observed in terminal/mobile input. Keep
    # these substitutions deliberately narrow; they repair intent words
    # without changing user content stored in the dialogue archive.
    for misspelling, correction in {
        "مرخبا": "مرحبا",
        "اختثر": "اختصر",
        "امثر": "اكثر",
        "ناذا": "ماذا",
        "ملهص": "ملخص",
        "ملخصا": "ملخصا",
        "الخوار": "الحوار",
        "السابة": "السابقة",
        "المحفوضة": "المحفوظة",
        "المحفوض": "المحفوظ",
        "النحث": "النحت",
        "استرجعل": "استرجع",
        "فبل": "قبل",
        "التخدث": "التحدث",
        "التكنلوجيا": "التكنولوجيا",
        "مخادثة": "محادثة",
        "نخن": "نحن",
        "نبية": "بنية",
        "وية": "ودية",
        "قنا": "قلنا",
        "لكنمل": "لكن نكمل",
    }.items():
        normalized = normalized.replace(misspelling, correction)
    return normalized


def _tokens(text: str) -> list[str]:
    normalized = normalize_text(text)
    return re.findall(
        r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]+|[a-z0-9_]+",
        normalized,
    )


def _agent_bases(tokens: list[str]) -> set[str]:
    """Expose common Arabic clitic/possessive forms without sentence matching."""
    bases = set(tokens)
    for token in tokens:
        prefix_forms = {token}
        candidate = token
        for _ in range(3):
            prefix = next(
                (
                    item for item in _ARABIC_CLITIC_PREFIXES
                    if candidate.startswith(item) and len(candidate) > len(item) + 1
                ),
                None,
            )
            if not prefix:
                break
            candidate = candidate[len(prefix):]
            prefix_forms.add(candidate)
        bases.update(prefix_forms)
        for form in prefix_forms:
            for suffix in _ARABIC_PRONOUN_SUFFIXES:
                if form.endswith(suffix) and len(form) > len(suffix) + 1:
                    bases.add(form[:-len(suffix)])
    return bases


def _one_edit_apart(left: str, right: str) -> bool:
    """Allow one insertion, deletion, substitution, or adjacent transposition."""
    if abs(len(left) - len(right)) > 1:
        return False
    if len(left) == len(right):
        mismatches = [i for i, (a, b) in enumerate(zip(left, right)) if a != b]
        if len(mismatches) <= 1:
            return True
        if len(mismatches) == 2:
            i, j = mismatches
            return j == i + 1 and left[i] == right[j] and left[j] == right[i]
        return False

    longer, shorter = (left, right) if len(left) > len(right) else (right, left)
    i = j = edits = 0
    while i < len(longer) and j < len(shorter):
        if longer[i] == shorter[j]:
            i += 1
            j += 1
        else:
            edits += 1
            i += 1
            if edits > 1:
                return False
    return True


def _has_agent_any(
    bases: set[str], markers: set[str], *, same_initial_for_fuzzy: bool = True
) -> bool:
    """Match semantic tokens exactly, morphologically, or with one safe typo."""
    normalized_markers = {normalize_text(marker) for marker in markers}
    for raw_token in bases:
        token = normalize_text(raw_token).replace(" ", "")
        if token in normalized_markers:
            return True
        if any(len(marker) >= 4 and token.startswith(marker) for marker in normalized_markers):
            return True
        for marker in normalized_markers:
            if len(marker) < 4 or not _one_edit_apart(token, marker):
                continue
            if same_initial_for_fuzzy and token[:1] != marker[:1]:
                continue
            return True
    return False


def _has_file_operation_target(text: str, bases: set[str]) -> bool:
    has_file_target = bool(
        re.search(r"(?<!\w)[\w./-]+\.[\w]{1,12}(?!\w)", text, flags=re.UNICODE)
    )
    return has_file_target and _has_agent_any(bases, _AGENT_FILE_OPERATION_MARKERS)


def _has_direct_agent_reference(tokens: list[str], bases: set[str]) -> bool:
    explicit = {
        "انت", "انتي", "انتو", "انتم", "حضرتك", "منك", "لك", "معك", "عليك",
        "اليك", "فيك", "عندك", "you", "your", "yourself",
    }
    if bases & explicit:
        return True
    if any(
        token.endswith(("كم", "كن", "ك")) and len(token) >= 3
        for token in tokens
        if token not in {"يمكن", "لكن", "ملك"}
    ):
        return True

    nominal_subjects = (
        _AGENT_ARCHITECTURE_MARKERS
        | _AGENT_REFERENCE_MARKERS
        | _AGENT_PROJECT_SUBJECT_MARKERS
        | _TECHNICAL_MARKERS
    )
    for index, token in enumerate(tokens):
        if not _has_agent_any(
            _agent_bases([token]),
            _AGENT_SECOND_PERSON_VERBS,
            same_initial_for_fuzzy=True,
        ):
            continue
        adjacent = tokens[max(0, index - 1):index] + tokens[index + 1:index + 2]
        if any(_has_agent_any(_agent_bases([word]), nominal_subjects) for word in adjacent):
            continue
        return True
    return False


def _has_negated_capability(tokens: list[str]) -> bool:
    """Detect negation attached to an ability predicate, not elsewhere in text."""
    modals = {"تستطيع", "تقدر", "قادر", "يمكنك", "capable", "can"}
    negators = {"لا", "ليس", "لن", "لم", "مش", "مو", "غير", "cannot", "not", "never"}
    for index, token in enumerate(tokens):
        token_forms = _agent_bases([token])
        if not _has_agent_any(token_forms, modals, same_initial_for_fuzzy=True):
            continue
        previous = tokens[max(0, index - 2):index]
        if any(
            _has_agent_any(_agent_bases([word]), negators)
            for word in previous
        ):
            return True
    return False


def _bases(tokens: list[str]) -> set[str]:
    bases = set(tokens)
    for token in tokens:
        candidate = token
        # Remove common conjunction/preposition/article clitics for matching
        # concept markers (e.g. السلام, وبالمساعدة, وأخبارك).
        for prefix in ("وال", "فال", "بال", "كال", "لل", "ال", "و", "ف", "ب", "ل", "ك"):
            if candidate.startswith(prefix) and len(candidate) > len(prefix) + 1:
                candidate = candidate[len(prefix):]
                break
        bases.add(candidate)
        # Arabic second-person suffixes are useful for assistant-directed
        # questions and do not require enumerating complete utterances.
        # Exclude modal "يمكن", which happens to end with the same letters.
        if (
            candidate != "يمكن"
            and candidate.endswith(("ك", "كم", "كن"))
            and len(candidate) > 3
        ):
            bases.add(candidate[:-1])
            if candidate.endswith(("كم", "كن")):
                bases.add(candidate[:-2])
    return bases


def _has_any(bases: set[str], markers: set[str]) -> bool:
    normalized_markers = {
        normalize_text(marker).replace(" ", "") for marker in markers
    }
    if bases & normalized_markers:
        return True
    return any(
        any(token.startswith(marker) for marker in normalized_markers if len(marker) >= 4)
        for token in bases
    )


def _has_second_person(tokens: list[str], bases: set[str]) -> bool:
    explicit = {"انت", "انتي", "انتو", "انتم", "حضرتك", "منك", "لك", "معك", "عليك", "اليك"}
    if bases & explicit:
        return True
    # "يمكن" is a modal verb, not a second-person suffix form.
    return any(
        token != "يمكن"
        and token.endswith(("ك", "كم", "كن"))
        and len(token) > 3
        for token in tokens
    )


def _has_explicit_second_person(tokens: list[str], bases: set[str]) -> bool:
    pronouns = {"انت", "انتي", "انتو", "انتم", "حضرتك", "منك", "لك", "معك", "عليك", "اليك"}
    return bool(bases & pronouns)


def is_general_ai_discussion(text: str) -> bool:
    """Return whether the utterance explicitly discusses AI agents generally."""
    normalized_raw = normalize_text(str(text or "").strip())
    # Normalize the markers with the same Arabic character map as the input.
    # In particular, normalize_text removes standalone hamza (ء), so matching
    # raw marker literals such as "وكلاء" against normalized input can silently
    # fail even when the phrase is visibly present.
    general_scope = any(
        normalize_text(marker) in normalized_raw
        for marker in (
            "بصفه عامه", "بشكل عام", "بصوره عامه", "عموما", "عموميا",
            "وكلاء الذكاء الصناعي", "وكلاء الذكاء الاصطناعي",
        )
    )
    explicit_project_self_question = any(
        normalize_text(marker) in normalized_raw
        for marker in (
            "ما هو وكيل cyberlab", "ماهو وكيل cyberlab",
            "كيف يعمل cyberlab", "بنيه cyberlab", "بنية cyberlab",
        )
    )
    return general_scope and not explicit_project_self_question


def classify_agent_self_query(text: str) -> dict | None:
    """Classify agent-self requests from meaning, not punctuation or syntax.

    A self reference, a first-person message-processing frame, or an
    unambiguous property of the named agent is required. Merely mentioning the
    project/agent beside an architecture word does not make a project question
    an agent-self query.
    """
    raw = str(text or "").strip()
    tokens = _tokens(raw)
    if not tokens:
        return None
    bases = _bases(tokens) | _agent_bases(tokens)
    normalized_raw = normalize_text(raw)
    # A question about whether current dialogue context is sufficient is an
    # agent-memory/limits question, not a command to restore a saved session.
    context_source_question = (
        (
            any(marker in normalized_raw for marker in (
                "هل تحتاج الى استرجاع", "هل تحتاج استرجاع",
                "هل يلزم استرجاع", "هل يجب استرجاع",
                "هل تحتاج الى استعادة", "هل يلزم استعادة",
            ))
            and any(marker in normalized_raw for marker in (
                "جلسه محفوظ", "جلسة محفوظ", "الجلسه المحفوظه",
                "الجلسة المحفوظة", "جلسه سابقه", "جلسة سابقة",
            ))
            and any(marker in normalized_raw for marker in (
                "سياق المحادثه الحالي", "سياق المحادثة الحالية",
                "المحادثه الحاليه يكفي", "المحادثة الحالية يكفي",
                "اسئلتي السابقه", "أسئلتي السابقة",
                "مصدر كل معلومه", "مصدر كل معلومة",
            ))
        )
        or (
            any(marker in normalized_raw for marker in (
                "عندما تجيبني", "عندما تجيب", "من يرد علي",
                "من يجيب عن رسالتي", "الرد على رسالتي",
            ))
            and any(marker in normalized_raw for marker in (
                "ذاكره محليه", "ذاكرة محلية", "ذاكرتك المحلية",
                "معرفه المشروع", "معرفة المشروع", "مزود خارجي",
                "مصدر الاجابه", "مصدر الإجابة", "مصدر الرد",
            ))
        )
    )
    if context_source_question:
        return {
            "conversation_domain": "agent_self",
            "conversation_act": _AGENT_QUERY_ACTS["agent_limits"],
            "confidence": 0.99,
            "response_attributes": {"agent_context_source_question": True},
            "conversational": True,
            "intent": "agent_limits",
        }
    if is_general_ai_discussion(raw):
        return None
    if _has_file_operation_target(raw, bases):
        return None
    project_subject = _has_agent_any(bases, _AGENT_PROJECT_SUBJECT_MARKERS)
    direct_address = _has_direct_agent_reference(tokens, bases)
    agent_reference = _has_agent_any(bases, _AGENT_REFERENCE_MARKERS)
    message_frame = (
        _has_agent_any(bases, {
            "رساله", "رسالت", "message", "request", "input", "سؤال", "question",
        })
        and _has_agent_any(bases, _AGENT_FLOW_MARKERS)
    )

    # Explicit project framing wins unless the wording actually relates the
    # user to the agent (e.g. "معالجة رسالتي" or "الطبقات التي تستخدمها أنت").
    if project_subject and not (direct_address or message_frame):
        return None

    identity = _has_agent_any(bases, _IDENTITY_MARKERS)
    capability = _has_agent_any(bases, _AGENT_CAPABILITY_MARKERS)
    relation = _has_agent_any(bases, _AGENT_RELATION_MARKERS)
    architecture = _has_agent_any(bases, _AGENT_ARCHITECTURE_MARKERS)
    flow = _has_agent_any(bases, _AGENT_FLOW_MARKERS)
    limits = _has_agent_any(bases, _AGENT_LIMIT_MARKERS)
    grounding = _has_agent_any(bases, _AGENT_GROUNDING_MARKERS)
    negated_capability = _has_negated_capability(tokens)

    # A named agent may be asked about its role/capabilities without a pronoun;
    # architecture alone is not enough, because that commonly means project
    # structure (e.g. "مكونات CyberLab Agent").
    named_agent_property = agent_reference and (
        identity
        or capability
        or relation
        or limits
        or (flow and _has_agent_any(bases, _WORKING_MARKERS))
    )
    # A second-person suffix in a phrase such as "ما هو ردك؟" is not enough to
    # make the turn an agent-architecture query. Flow questions need either a
    # message-processing frame or an explicit agent reference; capability and
    # identity questions may still use direct address alone.
    self_property = (
        identity
        or capability
        or relation
        or limits
        or architecture
        or bool(tokens and tokens[0] in {"من", "مين"})
    )
    if not (message_frame or named_agent_property or (direct_address and self_property)):
        return None

    if limits or (grounding and (direct_address or message_frame)) or negated_capability:
        intent = "agent_limits"
    elif capability and relation:
        # In a compound question such as "what functions exist in you, not in
        # a general model?", the comparison frames the capability request;
        # the generic "وظيفة" identity marker must not take precedence.
        intent = "agent_capabilities"
    elif identity or relation or (
        bool(tokens) and tokens[0] in {"من", "مين", "who"}
        and (direct_address or agent_reference)
    ):
        intent = "agent_identity"
    elif architecture and (direct_address or message_frame):
        intent = "agent_architecture"
    elif flow and message_frame:
        intent = "agent_execution_flow"
    elif agent_reference and _has_agent_any(bases, _WORKING_MARKERS):
        intent = "agent_execution_flow"
    elif capability:
        intent = "agent_capabilities"
    elif flow and (direct_address or named_agent_property):
        intent = "agent_execution_flow"
    else:
        return None

    return {
        "conversation_domain": "agent_self",
        "conversation_act": _AGENT_QUERY_ACTS[intent],
        "confidence": 0.92,
        "response_attributes": {},
        "conversational": True,
        "intent": intent,
    }


def _domain(text: str, bases: set[str], target: str = "", entity_type: str = "") -> str:
    if _has_any(bases, _SYSTEM_MARKERS):
        return "system"
    if entity_type.upper() in {"FILE", "COMPONENT"} or _has_any(bases, _PROJECT_MARKERS):
        return "project"
    # CONCEPT describes the entity shape, not its domain. Only explicit
    # technical vocabulary should classify an otherwise generic concept as
    # technical; e.g. "أهمية التعلم المستمر" is not a cyber task.
    if _has_any(bases, _TECHNICAL_MARKERS):
        return "technical"
    if target and (
        "." in target or "/" in target or target.startswith(("/", "~/"))
    ):
        return "project"
    return "social"


def classify_conversation_semantics(
    text: str,
    *,
    intent=None,
    target: str = "",
    entity_type: str = "",
) -> dict:
    """Return semantic act/domain/style signals without choosing a route."""
    raw = str(text or "").strip()
    tokens = _tokens(raw)
    bases = _bases(tokens)
    intent_value = getattr(intent, "value", intent)
    intent_value = str(intent_value or "").casefold()
    domain = _domain(raw, bases, str(target or ""), str(entity_type or ""))

    # Resolve short dialogue-continuation and stopping-point requests before
    # generic parser fallbacks. Bare confirmations remain acknowledgements;
    # they become continuation only when the utterance itself says so.
    normalized_phrase = " ".join(normalize_text(raw).split())
    work_context_markers = {
        "العمل", "ملف", "مهمه", "جلسه", "مشروع", "كود", "اختبار",
        "تنفيذ", "work", "file", "task", "project", "code", "test",
    }
    correction_scope = (
        _has_any(bases, _CORRECTION_MARKERS | {"اطلب", "طلبت", "اقصد", "المقصود"})
        and _has_any(bases, _CORRECTION_NEGATIONS | {"بل", "لم"})
    )
    if correction_scope and intent_value in _NON_EXECUTABLE_INTENTS:
        return {
            "conversation_domain": "general",
            "conversation_act": "CORRECTION",
            "confidence": 0.98,
            "response_attributes": {},
            "conversational": True,
        }

    # A project noun does not turn a retrospective user-dialogue question into
    # a project-state request. Require both a recollection verb and a temporal
    # reference so current project-status questions keep their existing owner.
    specific_user_fact = _has_any(
        bases, {"اسم", "هدف", "كتاب", "صفحه", "رقم", "قيمه"}
    )
    explicit_retro_reference = _has_any(
        bases, {"سابق", "سابقا", "قبل", "قليل", "رساله", "رسالت"}
    ) or (
        _has_any(bases, {"لك", "لي"})
        and specific_user_fact
    )
    project_dialogue_recall = (
        _has_any(bases, {"مشروع"})
        and _has_any(bases, {
            "تتذكر", "تذكر", "ناقشنا", "ناقشناه", "تحدثنا", "تكلمنا",
            "ذكرته", "ذكرت", "صرحت", "قلت", "اخبرتك",
        })
        and explicit_retro_reference
    )
    if project_dialogue_recall and intent_value in _NON_EXECUTABLE_INTENTS:
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_HISTORY_QUERY",
            "confidence": 0.97,
            "response_attributes": {
                "dialogue_response_mode": (
                    "answer" if specific_user_fact else "summary"
                )
            },
            "conversational": True,
        }

    # Explicit retrospective questions about prior responses must win before
    # topic-reference and agent-flow fallbacks. "قبل قليل" can otherwise
    # make the same request miss the later generic history-query rule.
    recent_response_history_query = (
        _has_any(bases, {"ماذا", "ما"})
        and _has_any(bases, {"كنا", "نقول", "قلنا"})
        and _has_any(bases, {"رد", "ردود", "رساله", "رسائل"})
        and _has_any(bases, {"سابق", "سابقه", "قبل", "قليل"})
        and not _has_any(bases, {"العمل", "مهام", "مهمه", "ملف", "مشروع"})
    )
    if recent_response_history_query:
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_HISTORY_QUERY",
            "confidence": 0.97,
            "response_attributes": {"dialogue_response_mode": "summary"},
            "conversational": True,
        }

    # Asking for the last question the user asked is a single-item dialogue
    # evidence lookup, not a generic conversation or an archive summary.
    last_user_question_query = bool(
        re.search(
            r"(?:^|\s)(?:ما|ماذا)\s+(?:هو\s+)?(?:اخر|اخير)\s+سوال",
            normalized_phrase,
        )
        and re.search(r"(?:سالتك|سالته|طرحته|انا)", normalized_phrase)
        and not _has_any(bases, work_context_markers)
    )
    if last_user_question_query:
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_HISTORY_QUERY",
            "confidence": 0.99,
            "response_attributes": {"dialogue_response_mode": "last_question"},
            "conversational": True,
        }

    # "What does this have to do with what we were saying?" asks the current
    # dialogue owner for a contextual reply; it is not a request to dump the
    # archive or produce a fixed summary.
    relation_to_dialogue = (
        _has_any(bases, {"علاقه", "علاقة", "صلة"})
        and _has_any(bases, {"هذا", "ذلك", "كنا", "نقول", "نتحدث", "نتكلم", "نناقش"})
        and not _has_any(bases, work_context_markers)
    )
    if relation_to_dialogue:
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_CONTINUATION",
            "confidence": 0.97,
            "response_attributes": {},
            "conversational": True,
        }

    # Explicit memory-search wording belongs to DialogueMemory. Without this
    # boundary, verbs such as "ابحث" can be classified as project SEARCH and
    # make a request about the saved dialogue inspect project files instead.
    # Saved-session queries remain separate and are handled by the session
    # selector when the user names a saved session explicitly.
    dialogue_memory_search = (
        _has_any(bases, {"ابحث", "بحث", "فتش", "دور", "تحقق"})
        and _has_any(bases, {"ذاكره", "ذاكرة", "الحوار", "المحادثه", "المحادثة", "النقاش"})
        and not _has_any(bases, {"ملف", "ملفات", "مشروع", "كود", "جلسه", "جلسة"})
    )
    if dialogue_memory_search:
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_HISTORY_QUERY",
            "confidence": 0.97,
            "response_attributes": {"dialogue_response_mode": "summary"},
            "conversational": True,
        }

    standalone_summary_request = (
        _has_any(bases, {"ملخص", "تلخيص", "لخص"})
        and not _has_any(bases, work_context_markers)
        and not _has_any(bases, {"مشروع", "ملف", "كود", "مهمه", "مهمة"})
        and (
            _has_any(bases, {"اكتب", "اعطني", "أعطني", "اكتبلي"})
            or normalized_phrase in {"ملخص", "لخص"}
        )
    )
    if standalone_summary_request:
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_HISTORY_QUERY",
            "confidence": 0.98,
            "response_attributes": {"dialogue_response_mode": "summary"},
            "conversational": True,
        }
    # An explicit request to recover a discussion interrupted by a topic
    # switch is a continuation/routing instruction, not a request to summarize
    # the latest dialogue branch. Give this more specific act precedence over
    # the generic "last stopping point" history-query detector.
    interrupted_discussion = (
        _has_any(bases, {"استرجع", "استرجاع", "استعادة", "استرد", "واصل", "تابع", "اكمل", "استكمل", "نكمل"})
        and _has_any(bases, {"نقاش", "حوار", "محادثه", "حديث", "موضوع", "جلسه"})
        and _has_any(bases, {"انقطع", "توقفنا", "توقف", "انتقلنا", "اخر", "آخر", "نقطه", "نقطة", "واصل", "تابع"})
    )
    if interrupted_discussion:
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_CONTINUATION",
            "confidence": 0.97,
            "response_attributes": {"dialogue_recovery": "interrupted_branch"},
            "conversational": True,
        }

    asks_stopping_point = (
        (
            _has_any(bases, {"اين", "وين", "where"})
            and _has_any(bases, {
                "توقفنا", "توقف", "وصلنا", "وقفنا", "نقطه", "النقطه",
            })
        )
        or (
            _has_any(bases, {"ما", "ماذا", "ماهي", "ماهو"})
            and _has_any(bases, {"اخر", "آخر", "اخير"})
            and _has_any(bases, {"نقطه", "توقف", "وقفنا"})
            and _has_any(bases, {"حوار", "الحوار", "حديث", "نقاش"})
        )
    ) and not _has_any(bases, work_context_markers)
    if asks_stopping_point:
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_HISTORY_QUERY",
            "confidence": 0.96,
            "response_attributes": {"dialogue_response_mode": "summary"},
            "conversational": True,
        }

    # Acknowledgement plus a continuation verb is a continuation of the
    # current dialogue when no work/session noun is present.  Do not require
    # the user to repeat the word "dialogue" after the preceding turn already
    # established a conversational branch.
    affirmed_continuation = (
        _has_any(bases, {"نعم", "اجل", "أجل", "اي", "بلى", "yes"})
        and _has_any(bases, {"نكمل", "اكمل", "استكمل", "تابع", "واصل"})
        and not _has_any(bases, work_context_markers)
    )
    current_dialogue_reference = (
        _has_any(bases, {"الحوار", "النقاش", "المحادثه", "المحادثة", "حديث"})
        and _has_any(bases, {"الحالي", "الحاليه", "الحالية"})
        and not _has_any(bases, work_context_markers)
    )
    if affirmed_continuation or current_dialogue_reference:
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_CONTINUATION",
            "confidence": 0.96,
            "response_attributes": {},
            "conversational": True,
        }

    # Interrupted-branch recovery is more specific than generic continuation.
    # Classify it first so the recovery marker survives into routing and branch
    # selection instead of being swallowed by the same-point continuation rule.
    interrupted_discussion = (
        _has_any(bases, {"استرجع", "استرجاع", "استعادة", "استرد", "واصل", "تابع", "اكمل", "استكمل", "نكمل"})
        and _has_any(bases, {"نقاش", "حوار", "محادثه", "حديث", "موضوع", "جلسه"})
        and _has_any(bases, {"انقطع", "توقفنا", "توقف", "انتقلنا", "اخر", "آخر", "نقطه", "نقطة", "واصل", "تابع"})
    )
    if interrupted_discussion:
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_CONTINUATION",
            "confidence": 0.97,
            "response_attributes": {"dialogue_recovery": "interrupted_branch"},
            "conversational": True,
        }

    explicit_same_point_continuation = (
        _has_any(bases, {"نكمل", "اكمل", "استكمل", "تابع", "واصل", "نواصل"})
        and (
            (
                _has_any(bases, {"نقطه", "النقطه", "سياق"})
                and _has_any(bases, {"نفس", "توقفنا", "توقف", "وصلنا"})
            )
            or _has_any(bases, {"شرح", "الشرح", "النقاش", "الحوار", "الموضوع"})
        )
        and not _has_any(bases, work_context_markers)
    )
    bare_dialogue_continuation = normalized_phrase in {
        "اكمل", "كمل", "تابع", "واصل", "استكمل", "نكمل", "نواصل",
        "اكمل الحوار", "اكمل النقاش", "تابع الحوار", "واصل الحديث",
        "اكمل الشرح", "كمل الشرح", "تابع الشرح", "واصل الشرح",
        "لنكمل حوارنا", "لنواصل حوارنا", "هيا نكمل حديثنا",
        "حسنا هيا نكمل حديثنا", "دعنا نكمل حوارنا",
        "دعنا نواصل حديثنا", "هيا نتابع حوارنا",
        "لنستكمل حديثنا", "لنستكمل حوارنا",
        "حسنا اكمل", "حسنا كمل", "حسنا تابع", "حسنا واصل",
        "تمام اكمل", "تمام تابع", "طيب نكمل",
    }
    if explicit_same_point_continuation or bare_dialogue_continuation:
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_CONTINUATION",
            "confidence": 0.94,
            "response_attributes": {},
            "conversational": True,
        }

    # Short explanatory follow-ups are continuation requests when a dialogue
    # owner later supplies the active subject. Without this signal, generic
    # parser fallbacks classify them as casual chat or an unresolved reference.
    compact_explanation_followup = normalized_phrase in {
        "كيف يعمل", "ما دوره", "اعطني مثالا", "اعطني مثال",
        "أعطني مثالا", "أعطني مثال", "اعطني مثالا عليه",
    }
    if compact_explanation_followup:
        return {
            "conversation_domain": "general",
            "conversation_act": "TOPIC_CONTINUATION_QUERY",
            "confidence": 0.91,
            "response_attributes": {},
            "conversational": True,
        }

    # A direct request such as "اختصر أكثر" is a response-style operation on
    # the active dialogue, not a bare continuation. Preserve its verbosity
    # metadata so the selected saved branch is summarized concisely.
    direct_concise_request = (
        _has_any(bases, _CONCISE_MARKERS)
        and not _has_any(bases, work_context_markers)
        and (
            _has_any(bases, {"اكثر", "أكثر", "كلامك", "ردك", "اجابتك", "إجابتك"})
            or normalized_phrase in {"اختصر", "مختصر", "موجز", "اقصر", "اقل"}
        )
    )
    if direct_concise_request:
        return {
            "conversation_domain": "general",
            "conversation_act": "VERBOSITY_REQUEST",
            "confidence": 0.96,
            "response_attributes": {"verbosity": "concise"},
            "conversational": True,
        }

    saved_session_request = (
        _has_any(bases, {"استرجع", "استرجاع", "استعادة", "استرد"})
        and _has_any(bases, {"جلسه", "جلسة"})
        and _has_any(bases, {"محفوظ", "محفوظه", "سياق", "رقم", "جلسات"})
    )
    if saved_session_request:
        return {
            "conversation_domain": "general",
            "conversation_act": "SAVED_SESSION_RESTORE_REQUEST",
            "confidence": 0.98,
            "response_attributes": {"saved_session_request": True},
            "conversational": True,
        }

    # Short references to the previous dialogue must not fall through to
    # executable work-session routing. In ordinary chat, these refer to the
    # dialogue history unless the user explicitly asks for a work/task report.
    if normalized_phrase in {
        "الجلسة السابقة", "الجلسه السابقه", "حوارنا السابق",
        "موضوعنا السابق", "عن موضوعنا السابق", "الموضوع السابق",
        "عن الموضوع السابق",
    }:
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_HISTORY_QUERY",
            "confidence": 0.94,
            "response_attributes": {"dialogue_response_mode": "summary"},
            "conversational": True,
        }

    # A question about remembering a named discussion topic is a dialogue
    # memory lookup even when the user does not repeat "we discussed it".
    if (
        _has_any(bases, {"تتذكر", "تذكر", "تذكرت", "نتذكر", "هلتتذكر"})
        and _has_any(bases, {"موضوع", "حوار", "محادثه", "نقاش", "حديث", "كلام"})
        and not _has_any(bases, {"العمل", "مهام", "مهمه", "ملف", "مشروع"})
    ):
        response_mode = (
            "answer"
            if _has_any(bases, {"تحدثنا", "تكلمنا", "ناقشنا", "قلنا", "تناقشنا"})
            else "summary"
        )
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_HISTORY_QUERY",
            "confidence": 0.95,
            "response_attributes": {"dialogue_response_mode": response_mode},
            "conversational": True,
        }

    # Resolve dialogue-history actions before broad intent fallbacks. A request
    # to summarize/refer to this conversation is not a project/session report.
    dialogue_markers = {
        "حوار", "محادثه", "حديث", "نقاش", "ردود", "رسائل", "سؤال", "جواب",
    }
    has_dialogue_reference = _has_any(bases, dialogue_markers)
    summary_request = (
        _has_any(bases, {"ملخص", "تلخيص", "لخص", "موجز"})
        or (
            _has_any(bases, {"كل", "كامل", "جميع"})
            and _has_any(bases, {"تعرف", "نعرف", "محتوى"})
            and has_dialogue_reference
        )
    )
    explicit_transcript = (
        _has_any(bases, {"انسخ", "نسخ", "حرفيا", "حرفي"})
        and has_dialogue_reference
    )
    if has_dialogue_reference and explicit_transcript:
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_HISTORY_QUERY",
            "confidence": 0.97,
            "response_attributes": {"dialogue_response_mode": "transcript"},
            "conversational": True,
        }

    if has_dialogue_reference and summary_request:
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_HISTORY_QUERY",
            "confidence": 0.97,
            "response_attributes": {"dialogue_response_mode": "summary"},
            "conversational": True,
        }

    # Asking whether a topic was discussed is a dialogue-memory lookup,
    # not an unsupported "remember" operation or a request to explain it anew.
    if (
        _has_any(bases, {"تتذكر", "تذكر", "تذكرت", "نتذكر"})
        and _has_any(bases, {"موضوع", "حوار", "محادثه", "نقاش", "حديث", "كلام"})
        and _has_any(bases, {"تحدثنا", "تكلمنا", "ناقشنا", "قلنا", "تناقشنا"})
    ):
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_HISTORY_QUERY",
            "confidence": 0.96,
            "response_attributes": {"dialogue_response_mode": "answer"},
            "conversational": True,
        }

    # A direct question about the latest user message must resolve to that
    # message, not to an unrelated project/technical intent.
    if (
        _has_any(bases, {"اخر", "سابق"})
        and _has_any(bases, {"سؤال", "رساله", "رد"})
        and _has_any(bases, {"سالت", "قلت", "طلبت", "وجهت", "طرحت"})
    ):
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_HISTORY_QUERY",
            "confidence": 0.97,
            "response_attributes": {"dialogue_response_mode": "last_question"},
            "conversational": True,
        }

    # Questions challenging an unsolicited explanation are about the current
    # dialogue exchange, not a request to explain the referenced subject.
    if (
        _has_any(bases, {"من"})
        and _has_any(bases, {"طلب", "طلبت"})
        and _has_any(bases, {"هذا", "هذه"})
        and _has_any(bases, {"شرح", "توضيح"})
    ):
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_HISTORY_QUERY",
            "confidence": 0.96,
            "response_attributes": {"dialogue_response_mode": "answer"},
            "conversational": True,
        }

    # Continue an ordinary conversational thread without confusing it with
    # resuming an executable work session. Explicit work nouns keep their
    # existing work/session authority.
    if (
        _has_any(bases, {
            "نكمل", "سنكمل", "استكمل", "استكمال", "نواصل", "سنواصل",
            "تابع", "نتابع", "سنتابع", "اكمل", "سنستكمل",
        })
        and _has_any(bases, {"حوار", "محادثه", "حديث", "كلام", "موضوع", "سياق"})
        and not _has_any(bases, {"العمل", "ملف", "مهمه", "جلسه", "مشروع", "كود", "اختبار", "تنفيذ"})
    ):
        return {
            "conversation_domain": "social",
            "conversation_act": "CONVERSATION_CONTINUATION",
            "confidence": 0.96,
            "response_attributes": {},
            "conversational": True,
        }

    # A question about a previous message is dialogue history, even though
    # words such as "رسالة" and "شرح" also occur in the agent-flow lexicon.
    if (
        _has_any(bases, {"موضوع", "رساله", "رسالتي"})
        and _has_any(bases, {"سابق", "سابقه", "قبل"})
        and _has_any(bases, {"ما", "ماذا", "كنا", "نشرح", "نشرحه"})
    ):
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_HISTORY_QUERY",
            "confidence": 0.95,
            "response_attributes": {"dialogue_response_mode": "answer"},
            "conversational": True,
        }

    # A request to summarize a just-performed compound test belongs to
    # dialogue recall even if it contains words that resemble an agent-capability
    # query. Require both test-specific reference and a recall/summarization cue.
    test_recall = (
        _has_any(bases, {"اختبار", "الاختبار", "اختبارنا"})
        and _has_any(bases, {"مركب", "مركب", "اجريناه", "اجرينا", "قمنا", "قبل", "سابق"})
        and _has_any(bases, {"لخص", "تلخيص", "ملخص", "استرجع", "تذكر", "ماذا", "كيف"})
    )
    if test_recall:
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_HISTORY_QUERY",
            "confidence": 0.96,
            "response_attributes": {"dialogue_response_mode": "summary"},
            "conversational": True,
        }

    if intent_value in _AGENT_QUERY_INTENTS:
        explicit_social_wellbeing_greeting = (
            _has_any(bases, _GREETING_MARKERS)
            and _has_any(bases, _STATE_MARKERS)
            and not _has_any(bases, _WORKING_MARKERS)
            and not _has_any(bases, _AGENT_ARCHITECTURE_MARKERS)
            and not _has_any(bases, _AGENT_FLOW_MARKERS)
        )
        if explicit_social_wellbeing_greeting:
            # An agent-addressed greeting is still a social act; the parser's
            # identity intent must not override the utterance's pragmatic act.
            return {
                "conversation_domain": "social",
                "conversation_act": "SOCIAL_GREETING",
                "confidence": 0.98,
                "response_attributes": {},
                "conversational": True,
            }
        style_attributes = {}
        if _has_any(bases, _COLLOQUIAL_MARKERS):
            style_attributes["formality"] = "colloquial"
        elif _has_any(bases, _FORMAL_MARKERS):
            style_attributes["formality"] = "formal"
        if _has_any(bases, _WARM_TONE_MARKERS | {"ودودا", "ودوداً"}):
            style_attributes["tone"] = "warm"
        return {
            "conversation_domain": "agent_self",
            "conversation_act": _AGENT_QUERY_ACTS[intent_value],
            "confidence": 0.94,
            "response_attributes": style_attributes,
            "conversational": True,
        }

    agent_signal = classify_agent_self_query(raw)
    if agent_signal and intent_value in _NON_EXECUTABLE_INTENTS:
        style_attributes = dict(agent_signal.get("response_attributes") or {})
        if _has_any(bases, _COLLOQUIAL_MARKERS):
            style_attributes["formality"] = "colloquial"
        elif _has_any(bases, _FORMAL_MARKERS):
            style_attributes["formality"] = "formal"
        if _has_any(bases, _WARM_TONE_MARKERS | {"ودودا", "ودوداً"}):
            style_attributes["tone"] = "warm"
        agent_signal = dict(agent_signal)
        agent_signal["response_attributes"] = style_attributes
        return agent_signal

    # Natural-language requests to recover an interrupted discussion must be
    # recognized before parser fallback. In particular, "استرجع النقاش الذي
    # انقطع..." is a dialogue-memory operation, not a request to resume work.
    interrupted_discussion = (
        _has_any(bases, {"استرجع", "استرجاع", "استعادة", "استرد", "واصل", "تابع", "اكمل", "استكمل", "نكمل"})
        and _has_any(bases, {"نقاش", "حوار", "محادثه", "حديث", "موضوع", "جلسه"})
        and _has_any(bases, {"انقطع", "توقفنا", "توقف", "انتقلنا", "اخر", "آخر", "نقطه", "نقطة", "واصل", "تابع"})
    )
    if interrupted_discussion:
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_CONTINUATION",
            "confidence": 0.97,
            "response_attributes": {"dialogue_recovery": "interrupted_branch"},
            "conversational": True,
        }

    # "استرجع/ارجع إلى النقاش السابق" is a topic-return request even when
    # the user cannot name the topic. Keep it distinct from work-session resume.
    unnamed_topic_return = (
        _has_any(bases, {"استرجع", "استرجاع", "استعادة", "ارجع", "نرجع", "عد", "عودة", "رجوع"})
        and _has_any(bases, {"نقاش", "حوار", "محادثه", "حديث", "موضوع"})
        and _has_any(bases, {"سابق", "سابقه", "انقطع", "توقف", "انتقلنا", "اخر", "آخر", "قبل"})
    )
    if unnamed_topic_return:
        return {
            "conversation_domain": "general",
            "conversation_act": "TOPIC_RETURN",
            "confidence": 0.96,
            "response_attributes": {"dialogue_recovery": "interrupted_branch"},
            "conversational": True,
        }

    # "Retrieve the previous session" refers to the prior dialogue by
    # default. Work-session recovery must be explicit (for example, "جلسة العمل").
    previous_dialogue_session_recall = (
        _has_any(bases, {"استرجع", "استرجاع", "استعادة", "تذكر", "لخص", "ملخص"})
        and _has_any(bases, {"جلسه"})
        and _has_any(bases, {"سابق", "سابقه", "قبل", "اخر", "آخر"})
        and not _has_any(bases, {"العمل", "مهام", "مهمه", "ملف", "مشروع"})
    )
    if previous_dialogue_session_recall:
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_HISTORY_QUERY",
            "confidence": 0.96,
            "response_attributes": {"dialogue_response_mode": "summary"},
            "conversational": True,
        }

    # Questions about the topic discussed in a previous message are
    # dialogue-memory queries even when phrased as "ما الموضوع الذي كنا
    # نشرحه في رسالتي السابقة؟" rather than using a conventional recall verb.
    previous_message_topic_question = (
        "موضوع" in normalized_phrase
        and "كنا" in normalized_phrase
        and any(marker in normalized_phrase for marker in ("نشرح", "نشرحه", "شرح"))
        and any(marker in normalized_phrase for marker in ("رساله", "رسالت", "رسائل"))
        and any(marker in normalized_phrase for marker in ("سابق", "سابقه", "قبل"))
        and not _has_any(bases, {"العمل", "مهام", "مهمه", "ملف", "مشروع"})
    )
    if previous_message_topic_question:
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_HISTORY_QUERY",
            "confidence": 0.96,
            "response_attributes": {"dialogue_response_mode": "summary"},
            "conversational": True,
        }

    # A dialogue-history query is a relationship to the conversation, not a
    # HISTORY/CONTEXT_REPORT execution request. Require two semantic signals:
    # a reference to earlier dialogue and a recollection/question cue.
    if (
        _has_any(bases, _HISTORY_REFERENCE_MARKERS)
        and _has_any(bases, _HISTORY_QUERY_MARKERS)
        and _has_any(bases, {"سابق", "سابقه", "قبل", "ردود", "كنا", "نقول", "قلنا", "ناقشنا", "جلسه"})
        and not _has_any(bases, {"العمل", "مهام", "مهمه", "ملف", "مشروع"})
    ):
        return {
            "conversation_domain": "general",
            "conversation_act": "CONVERSATION_HISTORY_QUERY",
            "confidence": 0.92,
            "response_attributes": {"dialogue_response_mode": "summary"},
            "conversational": True,
        }

    if (
        _has_any(bases, {"استكمال", "استكمل", "نكمل"})
        and _has_any(bases, {"حوار", "محادثه", "حديث"})
        and _has_any(bases, {"فقط", "ليس", "مش", "مو", "بدون"})
    ):
        return {
            "conversation_domain": "social",
            "conversation_act": "CONVERSATION_CONTINUATION",
            "confidence": 0.94,
            "response_attributes": {},
            "conversational": True,
        }

    if (
        _has_any(bases, {"تابع", "استكمال", "استكمل", "نكمل"})
        and _has_any(bases, {"مرحله", "شرح", "شرحته", "شرحنا"})
        and _has_any(bases, {"عدم", "بدون", "دون", "تكرار"})
    ):
        return {
            "conversation_domain": "technical",
            "conversation_act": "CONVERSATION_CONTINUATION",
            "confidence": 0.95,
            "response_attributes": {},
            "conversational": True,
        }

    # Returning to a previous dialogue topic is a conversational act even when
    # the parser tentatively produced resume/history. It must be resolved before
    # the generic executable-intent fallback below.
    if _has_any(bases, _RETURN_MARKERS) and _has_any(
        bases, {"موضوع", "الرئيسي", "السابق", "حوار", "نقاش", "محادثه"}
    ):
        return {
            "conversation_domain": "general",
            "conversation_act": "TOPIC_RETURN",
            "confidence": 0.90,
            "response_attributes": {},
            "conversational": True,
        }

    # An explicit canonical operation is not demoted by a friendly word or
    # response-style cue embedded in its wording.
    if intent_value and intent_value not in _NON_EXECUTABLE_INTENTS:
        return {
            "conversation_domain": "execution",
            "conversation_act": "EXECUTABLE_REQUEST",
            "confidence": 1.0,
            "response_attributes": {},
            "conversational": False,
        }

    has_response_reference = _has_any(bases, _RESPONSE_REFERENCES)
    attrs = {}
    has_correction = (
        _has_any(bases, _CORRECTION_MARKERS)
        and _has_any(bases, _CORRECTION_NEGATIONS | {"بل"})
    )
    has_compound_reference = (
        len(tokens) >= 2
        and _has_any(bases, {"نقطه", "جزء", "موضوع"})
        and _has_any(bases, _COMPOUND_REFERENCE_MARKERS)
    )
    if has_correction:
        return {
            "conversation_domain": "general",
            "conversation_act": "CORRECTION",
            "confidence": 0.92,
            "response_attributes": {},
            "conversational": True,
        }
    if has_response_reference:
        if _has_any(bases, _SIMPLIFY_MARKERS):
            attrs["interaction_style"] = "simplified"
        if _has_any(bases, _CONCISE_MARKERS):
            attrs["verbosity"] = "concise"
        elif _has_any(bases, _DETAILED_MARKERS):
            attrs["verbosity"] = "detailed"
        if _has_any(bases, _ACADEMIC_MARKERS):
            attrs["formality"] = "academic"
        elif _has_any(bases, _FORMAL_MARKERS):
            attrs["formality"] = "formal"
        elif _has_any(bases, _COLLOQUIAL_MARKERS):
            attrs["formality"] = "colloquial"
        if _has_any(bases, _WARM_TONE_MARKERS):
            attrs["tone"] = "warm"

    if attrs:
        if "interaction_style" in attrs:
            act = "SIMPLIFICATION_REQUEST"
        elif "verbosity" in attrs:
            act = "VERBOSITY_REQUEST"
        elif "formality" in attrs:
            act = "FORMALITY_REQUEST"
        else:
            act = "TONE_REQUEST"
        return {
            "conversation_domain": "style",
            "conversation_act": act,
            "confidence": 0.92,
            "response_attributes": attrs,
            "conversational": True,
        }

    if has_compound_reference:
        return {
            "conversation_domain": "general",
            "conversation_act": "COMPOUND_REFERENCE",
            "confidence": 0.86,
            "response_attributes": {},
            "conversational": True,
        }

    # Project/technical entities and operations take precedence over social
    # readings of broad question or opinion markers.
    domain_specific = domain in {"project", "technical", "system"}
    second_person = _has_second_person(tokens, bases)
    explicit_social_wellbeing_greeting = (
        _has_any(bases, _GREETING_MARKERS)
        and _has_any(bases, _STATE_MARKERS)
        and not _has_any(bases, _WORKING_MARKERS)
        and not _has_any(bases, _AGENT_ARCHITECTURE_MARKERS)
        and not _has_any(bases, _AGENT_FLOW_MARKERS)
    )
    if explicit_social_wellbeing_greeting:
        # "Hello, agent, how are you?" is social even when the parser's
        # lexical agent reference gave the turn a system/agent-self domain.
        act = "SOCIAL_GREETING"
    elif not domain_specific:
        if (
            _has_any(bases, _WORKING_MARKERS)
            and (
                tokens[0] in _QUESTION_MARKERS
                or "؟" in raw
                or "?" in raw
            )
        ):
            act = "TOPIC_CONTINUATION_QUERY"
        elif _has_any(bases, _GREETING_MARKERS):
            act = "SOCIAL_GREETING"
        elif _has_any(bases, _ACK_MARKERS):
            act = "SOCIAL_ACKNOWLEDGEMENT"
        elif _has_any(bases, _CLOSING_MARKERS):
            act = "SOCIAL_CLOSING"
        elif _has_any(bases, _OPENING_MARKERS):
            act = "SOCIAL_OPENING"
        elif _has_any(bases, _STATE_MARKERS) and (
            second_person
            or "كيفك" in bases
            # This short Arabic greeting omits the second-person suffix.
            or (
                len(tokens) == 2
                and tokens[0] == "كيف"
                and _has_any(bases, {"حال"})
            )
        ):
            act = "ASSISTANT_STATE_QUERY"
        elif _has_any(bases, _CAPABILITY_MARKERS) and (
            second_person or _has_any(bases, {"تقدر", "تستطيع", "يمكن", "قادر"})
        ):
            act = "ASSISTANT_CAPABILITY_QUERY"
        elif (
            _has_any(bases, {"يمكن"})
            and second_person
            and len(tokens) <= 4
            and tokens[0] in {"ما", "ماذا", "هل", "ايش", "شو"}
        ):
            act = "ASSISTANT_CAPABILITY_QUERY"
        elif (
            _has_any(bases, _IDENTITY_MARKERS)
            or (bool(tokens) and tokens[0] in {"من", "مين"} and second_person)
        ) and (second_person or "مين" in bases):
            act = "ASSISTANT_IDENTITY_QUERY"
        elif _has_any(bases, _INTERPERSONAL_MARKERS) and second_person:
            act = "PERSONAL_INTERACTION"
        elif (
            len(tokens) <= 4
            and _has_explicit_second_person(tokens, bases)
            and ("؟" in raw or "?" in raw or _has_any(bases, _QUESTION_MARKERS))
        ):
            act = "SOCIAL_FOLLOW_UP"
        elif _has_any(bases, _OPINION_MARKERS) and len(tokens) > 2:
            act = "CASUAL_DISCUSSION"
        else:
            act = None

        if act:
            style_attributes = {}
            if _has_any(bases, _COLLOQUIAL_MARKERS):
                style_attributes["formality"] = "colloquial"
            elif _has_any(bases, _FORMAL_MARKERS):
                style_attributes["formality"] = "formal"
            if _has_any(bases, _WARM_TONE_MARKERS | {"ودودا", "ودوداً"}):
                style_attributes["tone"] = "warm"
            return {
                "conversation_domain": "social",
                "conversation_act": act,
                "confidence": 0.88,
                "response_attributes": style_attributes,
                "conversational": True,
            }

    # The canonical parser already chose the non-executable conversational
    # route; use a general act rather than inventing a more specific one.
    if intent_value == "personal_chat":
        return {
            "conversation_domain": "social" if not domain_specific else domain,
            "conversation_act": "CASUAL_CONVERSATION",
            "confidence": 0.60,
            "response_attributes": {},
            "conversational": True,
        }

    return {
        "conversation_domain": domain if domain_specific else "general",
        "conversation_act": "NONE",
        "confidence": 0.0,
        "response_attributes": {},
        "conversational": False,
    }


def should_override_with_personal_chat(text: str, signal: dict, *, mode: str, target: str = "") -> bool:
    """Whether a strong conversational act should replace a weak semantic hit."""
    if mode in {"TASK", "SYSTEM"} or target:
        return False
    if not signal.get("conversational"):
        return False
    bases = _bases(_tokens(text))
    if _domain(str(text), bases, target) in {"project", "technical", "system"}:
        return False
    act = signal.get("conversation_act")
    return act in (_SOCIAL_ACTS | _STYLE_ACTS | {"TOPIC_CONTINUATION_QUERY"})


def is_style_act(act: str | None) -> bool:
    return str(act or "").upper() in _STYLE_ACTS


def is_social_act(act: str | None) -> bool:
    return str(act or "").upper() in _SOCIAL_ACTS
