# CyberLab Agent v4.6
# intent/intent_parser.py

import re
from lab_v4_dev.intent.matcher import match as dict_match
from lab_v4_dev.intent.normalizer import normalize
from lab_v4_dev.intent.fuzzy_normalizer import deep_normalize
from lab_v4_dev.intent.keyword_families import match_family
from lab_v4_dev.intent.intents import Intent
from lab_v4_dev.intent.intent_contract import IntentResult
from lab_v4_dev.conversation.mode_detector import detect_mode
from lab_v4_dev.nlu.conversation_semantics import (
    classify_agent_self_query,
    classify_conversation_semantics,
    is_general_ai_discussion,
    should_override_with_personal_chat,
)

TEMPORAL_KEYWORDS = ["اخر","آخر","اخير","السابق","اليوم","امس"]
FILE_INDICATORS   = ["ملف","file","مجلد"]


def detect_context(text: str) -> str:
    """Infer a context label from whole normalized tokens, never substrings.

    This label is descriptive metadata only; it must not turn a topic mention
    into an operational request. Specific storage/file cues take precedence
    over broad project/work vocabulary.
    """
    normalized = normalize(str(text or "")).casefold()
    tokens = set(re.findall(r"[\w]+", normalized, flags=re.UNICODE))

    def has(*words: str) -> bool:
        return bool(tokens.intersection(words))

    if has("كاملة", "الكاملة", "الكل", "شامل", "شاملة", "full", "complete"):
        return "full"
    if has("متبقي", "المتبقي", "متاح", "المتاح", "فارغ", "الفارغ", "free", "available"):
        return "free"
    if has("مستهلك", "المستهلك", "مستخدم", "المستخدم", "used"):
        return "used"
    if has("ملف", "الملف", "ملفات", "مجلد", "المجلد", "file", "folder"):
        return "file_operation"
    if has("مساحة", "مساحه", "تخزين", "storage", "ram", "رام", "ذاكرة", "الذاكرة", "ذاكره", "الذاكره", "memory"):
        return "device_resource"
    if has("مشروع", "المشروع", "مشاريع", "project", "repository", "نظام", "النظام"):
        return "project_level"
    if has("اخر", "آخر", "اخير", "السابق", "تعديل", "تغيير", "today", "yesterday"):
        return "temporal"
    return "general"


def _extract_target(text: str) -> str:
    def _clean(value: str) -> str:
        return value.strip().strip(".,،؛:!?؟()[]{}\"'")
    # أولاً: مسار كامل يبدأ بـ ~/ أو /
    m = re.search(r"(?:^|\s)([~/][\w./_~-]+\.\w+)", text)
    if m:
        return _clean(m.group(1))
    # ثانياً: مسار مجلد صريح (مثل ~/external_projects/project-name).
    # لا نعامل المسارات بلا امتداد كأهداف إلا في سياق مشروع/مجلد.
    m = re.search(r"(?:^|\s)([~/][\w./_~-]+)(?=$|[\s,،؛])", text)
    if m and any(
        marker in normalize(text).casefold()
        for marker in ("مشروع", "مجلد", "project", "folder")
    ):
        return _clean(m.group(1))
    # ثالثاً: مسار نسبي أو اسم ملف
    m = re.search(r"(?<![؀-ۿ])([\w][\w./:-]*\.\w+)", text)
    if m:
        return _clean(m.group(0))
    # ثالثاً: بعد كلمة ملف/file
    m = re.search(r"(?:ملف|file)\s+(\S+)", text)
    if m:
        value = _clean(m.group(1))
        return value if "." in value or "/" in value or "\\" in value else ""
    return ""


def _is_temporal(word: str) -> bool:
    return any(t in normalize(word) for t in TEMPORAL_KEYWORDS)


# مفتاح تعطيل NLU — اجعله False لتعطيل الطبقة بالكامل
NLU_ENABLED = True


def _token_has_word(text_norm: str, w: str) -> bool:
    try:
        pattern = r"(?<!\w)" + re.escape(w) + r"(?!\w)"
        return bool(re.search(pattern, text_norm, flags=re.UNICODE))
    except re.error:
        return w in text_norm


# Cleanup is executable only when an action verb is present. Target nouns
# classify that action; they never create a cleanup intent on their own.
_CLEAN_ACTION_SUFFIXES = {
    "نظف": ("", "ه", "ها", "ي", "وا"),
    "تنظيف": ("",),
    "مسح": ("", "ه", "ها", "ي", "وا"),
    "امسح": ("", "ه", "ها", "ي", "وا"),
    "تفريغ": ("",),
    "ازاله": ("",),
    "clean": ("",),
    "clear": ("",),
}
_DELETE_ACTION_SUFFIXES = {
    "احذف": ("", "ه", "ها", "هم", "ي", "وا"),
    "حذف": ("", "ه", "ها"),
    "امسح": ("", "ه", "ها", "ي", "وا"),
    "ازاله": ("",),
}
_READ_ACTION_SUFFIXES = {
    "اقرا": ("", "ه", "ها", "ني"),
    "قرا": ("", "ه", "ها"),
    "افتح": ("", "ه", "ها", "ي", "وا"),
    "اعرض": ("", "ه", "ها", "ي", "وا"),
    "read": ("",),
    "open": ("",),
    "show": ("",),
}
_CODE_ANALYSIS_ACTION_SUFFIXES = {
    "حلل": ("", "ه", "ها", "ي", "وا"),
    "افحص": ("", "ه", "ها", "ي", "وا"),
    "راجع": ("", "ه", "ها", "ي", "وا"),
    "analyze": ("",),
    "inspect": ("",),
    "review": ("",),
}
_RUN_TEST_ACTION_SUFFIXES = {
    "شغل": ("", "ها", "هم", "ي", "وا"),
    "تشغل": ("", "ها", "هم", "ي", "وا"),
    "نفذ": ("", "ها", "هم", "وا"),
    "run": ("",),
    "execute": ("",),
}
_ACTION_QUERY_OPENERS = {
    "هل", "ما", "ماذا", "كيف", "لماذا", "ليش", "من", "مين", "ايش", "شو",
    "what", "why", "how", "who", "where", "when", "can", "could", "would",
}
_INFORMATION_QUERY_OPENERS = _ACTION_QUERY_OPENERS - {"هل", "can", "could", "would"}
_CAPABILITY_REQUEST_MARKERS = {"يمكنك", "تستطيع", "تقدر", "ممكن"}
_ANALYSIS_NOMINAL_ACTIONS = {"تحليل", "فحص", "مراجعة"}
_TEST_NOMINAL_ACTIONS = {"تشغيل", "تنفيذ"}
_TEST_TARGET_STEMS = ("اختبار", "اختبارات", "test", "tests")
_DEVICE_TARGET_STEMS = (
    "هاتف", "جهاز", "جوال", "موبايل", "phone", "device", "mobile",
)
_CODE_TARGET_STEMS = (
    "كود", "مشروع", "ملف", "مجلد", "code", "project", "file", "folder",
)
_CLEAN_NEGATORS = ("لا", "لن", "لم", "ليس", "مش", "مو")
_ARABIC_TOKEN_PREFIXES = (
    "وال", "فال", "بال", "كال", "لل", "ال", "و", "ف", "ب", "ل", "ك",
)
_ARABIC_TOKEN_SUFFIXES = (
    "هما", "كما", "كم", "كن", "هن", "هم", "ها", "ه", "نا", "ني", "ي", "وا",
)


def _token_prefix_forms(token: str) -> set[str]:
    """Strip only recognized Arabic clitics; never infer a stem by prefix."""
    forms = {token}
    candidate = token
    for _ in range(3):
        prefix = next(
            (
                item
                for item in _ARABIC_TOKEN_PREFIXES
                if candidate.startswith(item)
                and len(candidate) > len(item) + 1
            ),
            None,
        )
        if not prefix:
            break
        candidate = candidate[len(prefix):]
        forms.add(candidate)
    return forms


def _has_stem_token(text: str, stems: tuple[str, ...]) -> bool:
    """Match a whole lexical token with limited Arabic suffix/clitic forms."""
    normalized = normalize(text).casefold()
    tokens = re.findall(r"[\w]+", normalized, flags=re.UNICODE)
    stem_set = {stem.casefold() for stem in stems}
    for token in tokens:
        for candidate in _token_prefix_forms(token):
            if candidate in stem_set:
                return True
            if candidate.endswith("s") and candidate[:-1] in stem_set:
                return True
            if any(
                candidate.endswith(suffix)
                and candidate[:-len(suffix)] in stem_set
                for suffix in _ARABIC_TOKEN_SUFFIXES
            ):
                return True
    return False


def _has_lexical_action(
    text: str,
    action_suffixes: dict[str, tuple[str, ...]],
) -> bool:
    tokens = re.findall(r"[\w]+", normalize(text).casefold(), flags=re.UNICODE)
    action_forms = {
        stem + suffix
        for stem, suffixes in action_suffixes.items()
        for suffix in suffixes
    }
    for index, token in enumerate(tokens):
        if not any(form in action_forms for form in _token_prefix_forms(token)):
            continue
        preceding = tokens[max(0, index - 2):index]
        if any(_has_stem_token(word, _CLEAN_NEGATORS) for word in preceding):
            continue
        return True
    return False


def _has_cleanup_action(text: str) -> bool:
    return _has_lexical_action(text, _CLEAN_ACTION_SUFFIXES)


def _has_delete_action(text: str) -> bool:
    return _has_lexical_action(text, _DELETE_ACTION_SUFFIXES)


def _has_read_action(text: str) -> bool:
    return _has_lexical_action(text, _READ_ACTION_SUFFIXES)


def _is_action_target_request(
    text: str,
    action_suffixes: dict[str, tuple[str, ...]],
    target_stems: tuple[str, ...],
    nominal_actions: set[str],
) -> bool:
    """Resolve an action with its target without executing interrogative mentions."""
    if target_stems and not _has_stem_token(text, target_stems):
        return False

    has_verb_action = _has_lexical_action(text, action_suffixes)
    has_nominal_action = _has_stem_token(text, nominal_actions)
    tokens = re.findall(r"[\w]+", normalize(text).casefold(), flags=re.UNICODE)
    if not tokens:
        return False

    opener = tokens[0]
    if opener in _INFORMATION_QUERY_OPENERS:
        return False
    if opener == "هل":
        return (
            _has_stem_token(text, _CAPABILITY_REQUEST_MARKERS)
            and (has_verb_action or has_nominal_action)
        )
    if opener in {"can", "could", "would"}:
        directed_to_user = len(tokens) > 1 and tokens[1] in {"you", "we"}
        return directed_to_user and (has_verb_action or has_nominal_action)
    return has_verb_action


def _is_explicit_action_request(
    text: str,
    action_suffixes: dict[str, tuple[str, ...]],
) -> bool:
    """Only an imperative/request frame may authorize a cleanup or delete action."""
    normalized = normalize(str(text or "")).casefold()
    tokens = re.findall(r"[\w]+", normalized, flags=re.UNICODE)
    if not tokens:
        return False

    negators = {"لا", "لن", "ليس", "ليست", "مش", "مو", "ما"}
    if tokens[0] in negators:
        return False

    # Questions and explanatory framing can discuss a destructive action
    # without authorizing it.
    if tokens[0] in {
        "هل", "ما", "ماذا", "لماذا", "كيف", "متى", "كم", "why", "what",
        "how", "can", "could", "would",
    }:
        return False

    action_forms = {
        stem + suffix
        for stem, suffixes in action_suffixes.items()
        for suffix in suffixes
    }

    def is_action(token: str) -> bool:
        return any(form in action_forms for form in _token_prefix_forms(token))

    if is_action(tokens[0]):
        return True

    # Polite request forms such as "أريد حذف الملف" remain valid.
    request_openers = {
        "اريد", "ارغب", "احتاج", "يرجى", "رجاء", "فضلا", "قم",
        "please", "i", "want", "need",
    }
    # Users commonly prepend a temporal/context word: "الآن أريد تنظيف...".
    # Accept the request opener within the first three tokens, but never after
    # a negator; the action must follow the opener in the same short clause.
    for opener_index, token in enumerate(tokens[:3]):
        if token not in request_openers:
            continue
        if any(previous in negators for previous in tokens[:opener_index]):
            continue
        if any(
            is_action(action_token)
            for action_token in tokens[opener_index + 1:opener_index + 5]
        ):
            return True

    return False


def _resolve_cleanup_intent(text: str, candidate: str) -> str:
    """Resolve cleanup as action + target, never by target mention alone."""
    has_action = (
        _has_cleanup_action(text)
        and _is_explicit_action_request(text, _CLEAN_ACTION_SUFFIXES)
    )
    has_device_target = _has_stem_token(text, _DEVICE_TARGET_STEMS)
    has_code_target = _has_stem_token(text, _CODE_TARGET_STEMS) or bool(
        _extract_target(text)
    )

    if not has_action:
        # A fuzzy/prefix-only action guess is ambiguous, not executable.
        if candidate in {Intent.CLEAN, Intent.CLEAN_DEVICE, Intent.CLEANUP_CODE}:
            return Intent.UNCLEAR
        if candidate == Intent.DELETE_FILE and not (
            _has_delete_action(text)
            and _is_explicit_action_request(text, _DELETE_ACTION_SUFFIXES)
        ):
            return Intent.UNCLEAR
        if candidate == Intent.READ_FILE and not _has_read_action(text):
            return Intent.UNCLEAR
        return candidate

    # Explicit project/code/file targets outrank a device mention when both
    # appear in one request (e.g. "clean the project on my phone").
    if has_code_target:
        return Intent.CLEANUP_CODE
    if has_device_target:
        return Intent.CLEAN_DEVICE
    return Intent.CLEAN


def _device_memory_request_kind(text: str) -> str | None:
    """Separate live device-memory checks from requests to explain memory."""
    normalized = normalize(text).casefold()
    deep = deep_normalize(text).casefold()
    tokens = re.findall(r"[\w]+", f"{normalized} {deep}", flags=re.UNICODE)
    token_set = set(tokens)
    memory_terms = {
        "ram", "رام", "الرام", "ذاكرة", "الذاكرة", "ذاكره", "الذاكره",
        "ذاكرات", "الذاكرات", "ذواكر", "الذواكر", "memory", "memories",
    }
    if not token_set.intersection(memory_terms):
        return None

    project_memory_reference = any(
        marker in normalized
        for marker in (
            "المشروع", "مشروعنا", "مشروعك", "مشروع cyberlab",
            "cyberlab", "الوكيل", "النظام الداخلي",
        )
    )
    if project_memory_reference:
        return "knowledge"

    # Explicit educational framing stays on the general explanation path.
    explanation_terms = {
        "اشرح", "شرح", "وضح", "توضيح", "فسر", "تفسير", "معنى", "معني",
        "فرق", "الفرق", "explain", "explanation", "difference", "definition",
    }
    if token_set.intersection(explanation_terms):
        return "knowledge"
    if len(tokens) >= 2 and tokens[0] in {"ما", "ماذا", "what"} and tokens[1] in {
        "هي", "هو", "الفرق", "فرق", "معنى", "معني", "meaning",
    }:
        return "knowledge"

    device_terms = {
        "هاتف", "الهاتف", "هاتفي", "جهاز", "الجهاز", "جهازي", "جوال",
        "الجوال", "phone", "mobile", "device", "android", "ios",
    }
    measurement_terms = {
        "كم", "حجم", "مقدار", "عندي", "لدي", "استهلاك", "استخدام",
        "مستخدم", "متاح", "usage", "used", "total", "available", "free",
    }
    explicit_ram = {"ram", "رام", "الرام"}
    if token_set.intersection(device_terms | measurement_terms):
        return "unsupported"

    # A bare mention of RAM/memory is not a live device query. Keep it on
    # the explanatory path rather than letting a broad SPACE family hijack it.
    return "knowledge"


_SOFT_CONVERSATION_INTENTS = {
    Intent.UNCLEAR,
    Intent.PERSONAL_CHAT,
    Intent.UNSUPPORTED,
    Intent.HELP,
    Intent.STATUS,
    Intent.SYSTEM_STATUS,
    Intent.CYBER_EXPLAIN,
    Intent.CONTEXT_REPORT,
    Intent.WORK_CONTEXT,
}


def _early_conversation_result(user_input: str) -> dict | None:
    """Accept a strong social/style signal before broad NLU families run."""
    signal = classify_conversation_semantics(user_input)
    mode = detect_mode(user_input)
    target = _extract_target(user_input)
    if not should_override_with_personal_chat(
        user_input,
        signal,
        mode=mode,
        target=target,
    ):
        return None

    normalized = normalize(user_input).casefold()
    tokens = set(re.findall(r"[\w]+", normalized, flags=re.UNICODE))
    if tokens & {
        "اكتب", "انشئ", "انشاء", "اصنع", "عدل", "تعديل", "اضف", "اضافة",
        "نفذ", "شغل", "اعرض", "اقرا", "اقرأ", "حلل", "افحص", "راجع",
        "ابحث", "احذف", "امسح", "اختبر", "قارن", "write", "create",
        "edit", "modify", "add", "run", "show", "read", "analyze", "test",
    } and tokens & {
        "لعبة", "لعبه", "سكريبت", "سكربت", "كود", "ملف", "دالة", "مشروع",
        "game", "script", "code", "file", "function", "project",
    }:
        return None

    # Exact/word dictionary operations and explicit targets retain authority.
    # Weak semantic/fuzzy matches such as "STATUS" for a personal question do
    # not override a clear conversational act.
    deterministic = dict_match(user_input)
    if (
        deterministic.get("method") in {"exact", "word"}
        and deterministic.get("intent") not in _SOFT_CONVERSATION_INTENTS
        and not (
            deterministic.get("intent") == Intent.STOP
            and normalized.strip() in {"مهلا", "تمهل"}
        )
    ):
        return None

    act = signal.get("conversation_act", "")
    entity_type = "ELABORATION" if act in {
        "SIMPLIFICATION_REQUEST",
        "VERBOSITY_REQUEST",
        "FORMALITY_REQUEST",
        "TONE_REQUEST",
        "STYLE_REQUEST",
        "TOPIC_CONTINUATION_QUERY",
    } else "UNKNOWN"
    return {
        "intent": Intent.PERSONAL_CHAT,
        "target": "",
        "context": detect_context(user_input),
        "confidence": float(signal.get("confidence", 0.6)),
        "raw": user_input,
        "source": "conversation_semantics",
        "entity_type": entity_type,
        "semantic_pattern": "",
        "conversation_domain": signal.get("conversation_domain", "social"),
        "conversation_act": act,
        "conversation_confidence": float(signal.get("confidence", 0.6)),
        "response_attributes": dict(signal.get("response_attributes") or {}),
    }


_AGENT_ACT_INTENTS = {
    "ASSISTANT_IDENTITY_QUERY": Intent.AGENT_IDENTITY,
    "ASSISTANT_CAPABILITY_QUERY": Intent.AGENT_CAPABILITIES,
    "AGENT_ARCHITECTURE_QUERY": Intent.AGENT_ARCHITECTURE,
    "AGENT_EXECUTION_FLOW_QUERY": Intent.AGENT_EXECUTION_FLOW,
    "AGENT_LIMITS_QUERY": Intent.AGENT_LIMITS,
}


def _agent_self_result(
    user_input: str,
    signal: dict | None = None,
) -> dict | None:
    signal = signal or classify_agent_self_query(user_input)
    if not signal:
        return None
    intent = _AGENT_ACT_INTENTS.get(signal.get("conversation_act"))
    if not intent:
        return None
    style_signal = classify_conversation_semantics(user_input)
    response_attributes = dict(style_signal.get("response_attributes") or {})
    response_attributes.update(signal.get("response_attributes") or {})
    return {
        "intent": intent,
        "target": "",
        "context": "general",
        "confidence": float(signal.get("confidence", 0.94)),
        "raw": user_input,
        "source": "agent_self_semantics",
        "entity_type": "AGENT_SELF",
        "semantic_pattern": str(signal.get("conversation_act", "")),
        "conversation_domain": "agent_self",
        "conversation_act": signal.get("conversation_act", "NONE"),
        "conversation_confidence": float(signal.get("confidence", 0.94)),
        "response_attributes": response_attributes,
    }


def _project_architecture_intent(user_input: str):
    """Resolve project/component structure questions by subject and concept."""
    text = normalize(user_input).casefold()
    tokens = set(re.findall(r"[\w]+", text, flags=re.UNICODE))
    bases = set(tokens)
    for token in tokens:
        for prefix in ("وال", "فال", "بال", "كال", "لل", "ال", "و", "ف", "ب", "ل"):
            if token.startswith(prefix) and len(token) > len(prefix) + 1:
                bases.add(token[len(prefix):])
                break

    # An opinion/discussion about a project component is not a request to
    # scan the project, even when the same sentence contains "بنية/طبقات".
    if bases & {
        "راي", "رايك", "رايي", "وجهه", "وجهة", "افضل", "بدائل",
        "مقارنه", "مقارنة", "نقاش",
    }:
        return None

    question = bool(
        bases & {"ما", "ماذا", "كيف", "هل", "اشرح", "وضح", "حدثني", "اعرض", "حلل", "افحص"}
    )
    if not question:
        return None

    architecture_markers = {
        "بنيه", "هيكل", "معماريه", "طبقه", "طبقات", "مكون", "مكونات",
        "وحده", "وحدات", "architecture", "layers", "modules", "components",
    }
    work_markers = {
        "يعمل", "تعمل", "يشتغل", "تشتغل", "معالجه", "تعالج", "process", "flow",
    }
    project_markers = {"مشروع", "project", "المشروع", "repository"}
    component_markers = {
        "gateway", "orchestrator", "module", "component", "طبقه", "مكون",
        "وحده", "نظام", "system",
    }

    has_architecture = bool(bases & architecture_markers)
    has_work = bool(bases & work_markers)
    asks_how = "كيف" in bases
    if has_architecture and bool(bases & project_markers):
        return Intent.PROJECT_SCAN
    if has_architecture and bool(bases & component_markers):
        return Intent.ARCHITECTURE
    if has_work and asks_how and bool(bases & component_markers):
        return Intent.ARCHITECTURE
    return None


def _has_project_request_evidence(user_input: str) -> bool:
    """Require a project operation/question, not the noun's mere presence."""
    text = normalize(user_input).casefold()
    tokens = set(re.findall(r"[\w]+", text, flags=re.UNICODE))
    project_words = {"مشروع", "المشروع", "project", "repository", "cyberlab"}
    if not tokens & project_words:
        return True
    if _starts_with_normalized_phrase(user_input, (
        "ما هو المشروع", "ماهو المشروع", "ما هو هذا المشروع",
        "ما هدف المشروع", "ما الغرض من المشروع", "ما اسم المشروع",
        "ماهو اسم المشروع", "ما المشروع الحالي", "ماهو المشروع الحالي",
        "ما المشروع النشط", "ما المشروع السابق",
    )):
        return True
    evidence = {
        "افحص", "فحص", "حلل", "تحليل", "اعرض", "اقرا", "اقرأ", "اشرح",
        "خريطة", "هيكل", "بنية", "بنيه", "مكونات", "طبقات", "ملفات", "الملفات",
        "مهم", "مهمة", "مهمه", "المهم", "المهمة", "المهمه", "عدد",
        "تقدم", "وصلنا", "وصل", "انجزنا", "نظرة", "حالة", "حاله", "حالي",
        "نشط", "اخر", "آخر", "سابق", "اسم",
        "where", "what", "how", "show", "read", "analyze", "scan",
    }
    return bool(tokens & evidence)


def _project_mention_without_request(user_input: str) -> bool:
    text = normalize(user_input).casefold()
    tokens = set(re.findall(r"[\w]+", text, flags=re.UNICODE))
    return bool(tokens & {"مشروع", "المشروع", "project", "repository", "cyberlab"}) and not _has_project_request_evidence(user_input)


def _project_history_intent(user_input: str):
    """Resolve project-history questions only from explicit grammatical phrases."""
    text = normalize(user_input).casefold()

    def has_phrase(phrases: tuple[str, ...]) -> bool:
        return _starts_with_normalized_phrase(user_input, phrases)

    if has_phrase((
        "ما هي المشاريع", "ما المشاريع", "ما عدد المشاريع",
        "كم عدد المشاريع", "قائمة المشاريع", "اعرض المشاريع",
        "ما هي المشاريع التي اشتغلت عليها", "list projects",
    )):
        return Intent.PROJECT_INDEX

    if has_phrase((
        "ما آخر مشروع", "ما اخر مشروع", "ماهو آخر مشروع كنا نشتغل عليه",
        "ماهو اخر مشروع كنا نشتغل عليه", "آخر مشروع كنا نشتغل عليه",
        "اخر مشروع كنا نشتغل عليه", "ما المشروع السابق", "المشروع السابق",
    )):
        return Intent.LAST_PROJECT

    if has_phrase((
        "ماذا كنا نشتغل على هذا المشروع",
        "ماذا كنا نعمل على هذا المشروع",
        "ماذا كنا نشتغل عليه",
        "ماذا كنا نعمل عليه",
        "ما الذي نعمل عليه",
        "ما الذي نشتغل عليه",
        "ما نعمل عليه",
        "أين وصلنا في عملنا",
        "اين وصلنا في عملنا",
        "ما الذي نعمل عليه في المشروع",
    )):
        return Intent.WORK_CONTEXT

    return None



# ============================================================
# P04 / Canonical Intent Contract Boundary
# ============================================================

def _is_lexical_mention(text: str) -> bool:
    """Keep discussion about words/phrases out of operational intent routing."""
    normalized = normalize(str(text or "")).casefold()
    tokens = set(re.findall(r"[\w]+", normalized, flags=re.UNICODE))
    bases = set(tokens)
    for token in tokens:
        if token.startswith("ال") and len(token) > 3:
            bases.add(token[2:])
    mention_markers = {
        "كلمه", "الكلمه", "كلمات", "مصطلح", "المصطلح", "مصطلحات",
        "عباره", "العباره", "عبارات", "لفظ", "اللفظ", "معنى", "المعنى",
    }
    if bases & mention_markers:
        return True
    trigger_terms = {
        "مشروع", "مشاريع", "عمل", "اعمل", "اشتغل", "اشتغال", "شغل",
        "مساحه", "مساحة", "تخزين", "هاتف", "هاتف", "جهاز", "ذاكره",
        "رام", "ram", "memory", "تنظيف", "نظف", "حذف", "احذف",
        "تعديل", "تحرير", "edit", "delete", "clean", "space", "project",
    }
    has_mentioned_trigger = bool(bases & trigger_terms)
    mentions_a_displayed_context = any(marker in normalized for marker in (
        "في الرد", "في رد", "في النص", "في نص", "في هذا النص", "في هذا نص",
        "في المثال", "في مثال", "في هذا المثال", "في هذا مثال",
        "في هذه الجمله", "في هذه المحادثه",
    ))
    return has_mentioned_trigger and mentions_a_displayed_context and any(
        marker in normalized for marker in (
            "لماذا تظهر", "لماذا يظهر", "لماذا تعرض", "لماذا يعرض",
            "لماذا ترد", "لماذا يرد",
        )
    )


def _lexical_mention_result(user_input: str) -> dict:
    return {
        "intent": Intent.PERSONAL_CHAT,
        "target": "",
        "context": "general",
        "confidence": 0.96,
        "raw": user_input,
        "source": "lexical_mention_guard",
        "entity_type": "CONVERSATION",
        "semantic_pattern": "INTENT_WORD_MENTION",
        "conversation_domain": "general",
        "conversation_act": "CASUAL_CONVERSATION",
        "conversation_confidence": 0.96,
        "response_attributes": {},
    }


def _starts_with_normalized_phrase(text: str, phrases: tuple[str, ...]) -> bool:
    normalized_text = normalize(str(text or "")).casefold().strip()
    request_prefixes = (
        "لو سمحت", "من فضلك", "رجاء", "يرجى", "اريد ان اعرف",
        "اريد معرفه", "please",
    )
    candidates = [normalized_text]
    for prefix in request_prefixes:
        normalized_prefix = normalize(prefix).casefold()
        if normalized_text.startswith(normalized_prefix + " "):
            candidates.append(normalized_text[len(normalized_prefix):].strip())

    def starts_at_boundary(candidate: str, phrase: str) -> bool:
        if candidate == phrase:
            return True
        if not candidate.startswith(phrase):
            return False
        return len(candidate) > len(phrase) and (
            candidate[len(phrase)].isspace()
            or candidate[len(phrase)] in "؟?!.،,;:"
        )

    for candidate in candidates:
        for phrase in phrases:
            normalized_phrase = normalize(phrase).casefold().strip()
            if normalized_phrase and starts_at_boundary(candidate, normalized_phrase):
                return True
    return False


def _nlu_route_has_explicit_shape(text: str, intent: str) -> bool:
    """Guard broad NLU phrase hits that occur only inside an unrelated sentence."""
    routes = {
        Intent.WORK_CONTEXT: (
            "أين وصلنا", "اين وصلنا", "أين أصبحنا الآن", "اين اصبحنا الان",
            "أين وصل المشروع", "اين وصل المشروع", "أين وصل تطوير الوكيل",
            "أين نحن من الخطة", "ما الذي انتهينا منه", "ما الذي بقي",
            "ما المرحلة الحالية", "في أي مرحلة نحن", "ما الذي نعمل عليه",
            "ما الذي نشتغل عليه", "ما الخطة", "ما الخطوة التالية",
            "ما الأولويات", "ما أولويتنا الآن", "هل يوجد شيء مؤجل",
            "ما أكبر مشكلة حاليا", "ما أكثر شيء ينقص الوكيل",
            "ذكرني بما كنا نعمل عليه", "ذكرني بالخطة", "ذكرني بما اتفقنا عليه",
            "راجع آخر جلسة", "راجع آخر تعديل", "لنراجع كل شيء",
            "لنراجع قبل أن نكمل", "أين توقفنا في آخر عمل",
            "ماهو آخر ملف كنا نعدل عليه", "ما آخر ملف كنا نعدل عليه",
            "ماذا عدلنا على هذا الملف", "ما الذي أنجزناه حتى الآن",
            "ما الذي أنجزناه", "كيف نقسم العمل", "ما ترتيب التنفيذ",
            "هل نحن مستعدون للمرحلة القادمة", "دعنا نبدأ العمل خطوة خطوة",
            "ماذا كنا نشتغل على هذا المشروع", "ماذا كنا نعمل على هذا المشروع",
            "ما كنا نعمل عليه", "أين وصلنا في عملنا",
        ),
        Intent.WORK_STATUS: (
            "أين وصلنا", "ما الذي نعمل عليه", "ما الخطة",
            "ما الخطوة التالية", "ما الأولويات", "ماذا أنجزنا",
        ),
        Intent.PROJECT_SCAN: (
            "حلل المشروع", "حلل هذا المشروع", "افحص المشروع",
            "افحص هذا المشروع", "اعرض المشروع", "اعرض ملفات المشروع",
            "ما هي بنية المشروع", "ما بنية المشروع", "ما هي طبقات المشروع",
            "خريطة المشروع", "هيكل المشروع", "analyze project", "scan project",
        ),
        Intent.PROJECT_PURPOSE: (
            "ما هو المشروع", "ماهو المشروع", "ما هو هذا المشروع",
            "ما هدف المشروع", "ما الغرض من المشروع", "what is this project",
        ),
        Intent.PROJECT_REPORT: (
            "تقرير المشروع", "اعرض تقرير المشروع", "أعطني تقرير المشروع",
            "ملخص المشروع", "تقرير كامل عن المشروع",
        ),
        Intent.PROGRESS_REPORT: (
            "تقرير التقدم", "تقدم العمل", "اعرض التقدم", "ملخص التقدم",
        ),
        Intent.REMAINING_WORK: (
            "ما تبقى من العمل", "العمل المتبقي", "ما بقي من العمل",
        ),
        Intent.SESSION_REPORT: (
            "تقرير الجلسة", "ملخص الجلسة", "راجع آخر جلسة",
        ),
        Intent.CURRENT_VERSION: (
            "ما آخر إصدار", "ما اخر اصدار", "راجع آخر إصدار",
            "ماهو آخر إصدار", "ماهو اخر اصدار",
        ),
        Intent.PROJECT_TIMELINE: (
            "تاريخ المشروع", "الجدول الزمني للمشروع", "تطور المشروع عبر الزمن",
        ),
        Intent.RELEASE_INDEX: (
            "قائمة الإصدارات", "ما هي الإصدارات", "كم عدد الإصدارات",
        ),
        Intent.PROJECT_INDEX: (
            "ما هي المشاريع", "ما المشاريع", "كم عدد المشاريع",
            "ما عدد المشاريع", "عدد المشاريع", "كم مشروع",
            "قائمة المشاريع", "اعرض المشاريع", "خريطة المشروع",
            "هيكل المشروع", "بنية المشروع",
        ),
        Intent.LAST_PROJECT: (
            "ما آخر مشروع", "ما اخر مشروع", "آخر مشروع كنا نشتغل عليه",
            "اخر مشروع كنا نشتغل عليه", "ما المشروع السابق",
        ),
        Intent.SWITCH_PROJECT: (
            "ما المشروع الحالي", "ما هو المشروع الحالي", "ماهو المشروع الحالي",
            "ما اسم المشروع", "ماهو اسم المشروع", "ما المشروع النشط",
            "المشروع الحالي", "بدل المشروع", "غير المشروع",
        ),
        Intent.SPACE: (
            "مساحة الهاتف", "مساحة الجهاز", "مساحة التخزين",
            "كم المساحة", "كم مساحة", "ما المساحة", "ما مساحة",
            "كم التخزين", "اعرض المساحة", "اعرض مساحة", "show storage",
        ),
        Intent.STATUS: (
            "حالة النظام", "ما حالة النظام", "ما وضع النظام",
            "حالة الوكيل", "وضع الوكيل", "system status",
        ),
        Intent.SYSTEM_STATUS: (
            "حالة النظام", "ما حالة النظام", "كيف حال النظام",
            "وضع النظام", "ما وضع النظام", "system status",
        ),
        Intent.SHOW_CHANGES: (
            "اعرض التغييرات", "ما الذي تغير", "ماذا تغير",
            "آخر تعديل", "اخر تعديل", "راجع آخر تعديل", "show changes",
        ),
        Intent.HISTORY: (
            "سجل التعديلات", "تاريخ التعديلات", "سجل العمل",
            "اعرض السجل", "ابحث في السجل", "show history",
        ),
        Intent.REPORT: (
            "أعطني تقرير", "اعطني تقرير", "تقرير كامل",
            "ملخص الجلسة", "لخص ما فعلناه", "show report",
        ),
        Intent.CONTEXT_REPORT: (
            "سياق العمل", "تقرير السياق", "ملخص العمل",
            "استرجع الجلسة", "تقرير كامل", "وين وصلنا",
        ),
        Intent.SESSION_RESTORE: (
            "أكمل من حيث توقفنا", "اكمل من حيث توقفنا",
            "استكمل الجلسة", "لخص ما فعلناه", "أعطني ملخص",
            "أعطني ملخصا", "اعطني ملخصا", "أعطني ملخصا سريعا",
            "اعطني ملخصا سريعا", "لنبدأ من جديد",
        ),
        Intent.READ_FILE: (
            "اقرأ الملف", "اقرا الملف", "اعرض الملف", "افتح الملف",
            "ما محتوى الملف", "ما داخل الملف", "read file", "show file",
        ),
        Intent.MODIFY_FILE: (
            "عدل الملف", "حرر الملف", "غير الملف",
            "أريد تعديل الملف", "اريد تعديل الملف",
            "أريد تحرير الملف", "اريد تحرير الملف",
            "edit file", "modify file",
        ),
        Intent.MODIFY_CODE: (
            "عدل الكود", "حرر الكود", "غير الكود", "عدل السكريبت",
            "أريد تعديل الكود", "اريد تعديل الكود",
            "أريد تحرير الكود", "اريد تحرير الكود",
            "edit code", "modify code",
        ),
        Intent.MODIFY_FUNCTION: (
            "عدل الدالة", "حرر الدالة", "أريد تعديل الدالة",
            "اريد تعديل الدالة", "modify function",
        ),
        Intent.MODIFY_CLASS: (
            "عدل الصنف", "حرر الصنف", "أريد تعديل الصنف",
            "اريد تعديل الصنف", "modify class",
        ),
        Intent.ANALYZE_CODE: (
            "حلل الملف", "حلل الكود", "حلل هذه البنية",
            "قيم هذه المعمارية", "افحص الملف", "افحص الكود",
            "analyze code", "inspect file",
        ),
        Intent.GENERATE_CODE: (
            "اكتب سكريبت", "اكتب سكربت", "اكتب برنامج",
            "انشئ سكريبت", "انشئ لعبة", "اصنع لعبة",
            "write code", "write script", "create script",
        ),
        Intent.RUN_SCRIPT: (
            "شغل الكود", "شغل كود", "شغل السكريبت", "شغل سكريبت",
            "شغل السكربت", "تشغيل الكود", "تشغيل السكريبت",
            "run code", "run script",
        ),
        Intent.RUN_PROJECT: (
            "شغل المشروع", "تشغيل المشروع", "run project",
        ),
        Intent.RUN_FILE: (
            "شغل الملف", "تشغيل الملف", "run file",
        ),
        Intent.RUN_TESTS: (
            "شغل الاختبارات", "شغل الاختبار", "نفذ الاختبارات",
            "شغل tests", "run tests",
        ),
        Intent.TEST_PROJECT: (
            "اختبر المشروع", "اختبار المشروع", "test project",
        ),
        Intent.TEST_FILE: (
            "اختبر الملف", "اختبار الملف", "test file",
        ),
        Intent.RESUME: (
            "استكمل العمل", "استكمل الجلسة", "تابع العمل",
            "استأنف العمل", "resume work",
        ),
    }
    phrases = routes.get(intent)
    return True if phrases is None else _starts_with_normalized_phrase(text, phrases)


def _interpret(user_input: str, *, context_entity: dict | None = None) -> dict:
    # High-confidence operational questions must not be relabeled as casual
    # chat by the broad conversational override.
    normalized_request = normalize(user_input).casefold().strip().rstrip("؟?!.")
    explicit_operational = {
        "مساحة الهاتف": Intent.SPACE,
        "مساحه الهاتف": Intent.SPACE,
        "مساحة الجهاز": Intent.SPACE,
        "مساحه الجهاز": Intent.SPACE,
        "مساحة التخزين": Intent.SPACE,
        "هل النظام يعمل": Intent.HEALTH,
        "ما حالة الوكيل": Intent.STATUS,
        "ما حاله الوكيل": Intent.STATUS,
        "ماهي حالة الوكيل": Intent.STATUS,
        "ما هي حالة الوكيل": Intent.STATUS,
        "ماهي حاله الوكيل": Intent.STATUS,
        "ما هي حاله الوكيل": Intent.STATUS,
        "ماهي حالة النظام": Intent.SYSTEM_STATUS,
        "ما هي حالة النظام": Intent.SYSTEM_STATUS,
        "ماهي حاله النظام": Intent.SYSTEM_STATUS,
        "ما هي حاله النظام": Intent.SYSTEM_STATUS,
        "كيف حال النظام": Intent.SYSTEM_STATUS,
        "الرام": Intent.UNSUPPORTED,
    }
    if normalized_request in explicit_operational:
        return {
            "intent": explicit_operational[normalized_request],
            "target": "",
            "context": detect_context(user_input),
            "confidence": 0.98,
            "raw": user_input,
            "source": "explicit_operational_question",
            "entity_type": "UNKNOWN",
            "semantic_pattern": (
                "DEVICE_MEMORY_UNSUPPORTED"
                if explicit_operational[normalized_request] == Intent.UNSUPPORTED
                else ""
            ),
        }
    if normalized_request.startswith((
        "اقرا مشروع ", "اقرأ مشروع ", "افهم مشروع ",
        "حلل مشروع خارجي ",
    )):
        return {
            "intent": Intent.READ_EXTERNAL_PROJECT,
            "target": _extract_target(user_input),
            "context": detect_context(user_input),
            "confidence": 0.98,
            "raw": user_input,
            "source": "explicit_external_project_operation",
            "entity_type": "PROJECT",
            "semantic_pattern": "EXPLICIT_EXTERNAL_PROJECT_READ",
        }

    # Explicit file-analysis noun phrases outrank the generic social fallback.
    # A file path is the concrete evidence that turns these into project work.
    _file_query_routes = (
        (("ما هي اعتماديات ", "ما اعتماديات ", "اعتماديات ملف ", "اعتماديات "), Intent.DEPENDENCIES),
        (("تحليل تاثير شامل ", "تاثير شامل "), Intent.IMPACT_CHAIN_QUERY),
        (("درجه خطوره ", "مستوى خطوره ", "كم خطوره ", "خطوره "), Intent.CRITICALITY_QUERY),
    )
    for _prefixes, _file_intent in _file_query_routes:
        if normalized_request.startswith(_prefixes):
            return {
                "intent": _file_intent,
                "target": _extract_target(user_input),
                "context": detect_context(user_input),
                "confidence": 0.98,
                "raw": user_input,
                "source": "explicit_project_file_query",
                "entity_type": "FILE",
                "semantic_pattern": "EXPLICIT_PROJECT_FILE_QUERY",
            }

    if normalized_request == "افحص ملفات المشروع" or (
        normalized_request.startswith("اقرا ")
        or normalized_request.startswith("اقرأ ")
    ):
        return {
            "intent": Intent.ANALYZE_CODE if normalized_request.startswith("افحص") else Intent.READ_FILE,
            "target": _extract_target(user_input),
            "context": detect_context(user_input),
            "confidence": 0.96,
            "raw": user_input,
            "source": "explicit_file_operation",
            "entity_type": "FILE",
        }

    # Semantic guards must run before broad NLU/family/cache fallbacks.
    cleanup_tokens = re.findall(
        r"[\w]+", normalize(str(user_input or "")).casefold(), flags=re.UNICODE
    )
    if (
        cleanup_tokens
        and cleanup_tokens[0] not in _ACTION_QUERY_OPENERS
        and _has_cleanup_action(user_input)
        and _has_stem_token(user_input, _DEVICE_TARGET_STEMS)
    ):
        # A concrete cleanup action with a device target takes precedence over
        # the read-only RAM-status classifier, even when both mention memory.
        cleanup_has_code_target = (
            _has_stem_token(user_input, _CODE_TARGET_STEMS)
            or bool(_extract_target(user_input))
        )
        cleanup_intent = Intent.CLEANUP_CODE if cleanup_has_code_target else Intent.CLEAN_DEVICE
        return {
            "intent": cleanup_intent,
            "target": _extract_target(user_input) if cleanup_has_code_target else "",
            "context": "device_resource" if not cleanup_has_code_target else "file_operation",
            "confidence": 0.97,
            "raw": user_input,
            "entity_type": "DEVICE" if not cleanup_has_code_target else "PROJECT",
            "source": "explicit_device_cleanup",
            "semantic_pattern": "EXPLICIT_DEVICE_CLEANUP",
        }

    if _is_lexical_mention(user_input):
        return _lexical_mention_result(user_input)

    # A neutral opinion about the active project is a project-knowledge
    # request, not a generic AI discussion and not a provider-only chat turn.
    normalized_project_opinion = normalize(user_input).casefold()
    project_opinion_markers = (
        "كيف ترى هذا المشروع", "كيف ترى المشروع", "كيف تنظر الى هذا المشروع",
        "ما رايك في هذا المشروع", "ما رأيك في هذا المشروع",
        "رايك الخاص بكل حياديه", "رأيك الخاص بكل حيادية",
        "تقييمك لهذا المشروع", "كيف تقيم هذا المشروع",
    )
    if any(marker in normalized_project_opinion for marker in project_opinion_markers):
        return {
            "intent": Intent.PERSONAL_CHAT,
            "target": "المشروع الحالي",
            "context": "project_level",
            "confidence": 0.95,
            "raw": user_input,
            "entity_type": "PROJECT",
            "source": "project_opinion_semantics",
            "semantic_pattern": "PROJECT_OPINION_QUERY",
            "conversation_domain": "project",
            "conversation_act": "CASUAL_DISCUSSION",
            "conversation_confidence": 0.95,
        }

    # Explicit discussion of AI agents in general must not be hijacked by
    # agent-self capability keywords in the dictionary/NLU fallback layers.
    # This guard belongs before _agent_self_result and all broad matchers.
    if is_general_ai_discussion(user_input):
        return {
            "intent": Intent.PERSONAL_CHAT,
            "target": "",
            "context": "general",
            "confidence": 0.92,
            "raw": user_input,
            "source": "general_ai_discussion",
            "entity_type": "CONVERSATION",
            "semantic_pattern": "GENERAL_AI_DISCUSSION",
            "conversation_domain": "general",
            "conversation_act": "CASUAL_DISCUSSION",
            "conversation_confidence": 0.92,
        }

    memory_request = _device_memory_request_kind(user_input)
    if memory_request == "knowledge":
        normalized_memory_question = normalize(user_input).casefold()
        external_project_memory = any(marker in normalized_memory_question for marker in (
            "مشروع اخر", "مشروع آخر", "مشروع خارجي", "مشروع وهمي",
            "مشروع عام", "مشاريع اخرى", "مشاريع أخرى",
        ))
        project_memory_subject_markers = (
            "ذاكرة", "ذاكره", "ذاكرات", "ذواكر", "memory", "memories",
        )
        project_reference_markers = (
            "المشروع", "مشروعنا", "مشروعك", "هذا المشروع", "المشروع الحالي",
            "cyberlab", "الوكيل", "النظام الداخلي",
        )
        project_memory_question = (
            not external_project_memory
            and any(marker in normalized_memory_question for marker in project_memory_subject_markers)
            and any(marker in normalized_memory_question for marker in project_reference_markers)
        )
        return {
            "intent": Intent.PERSONAL_CHAT, "target": "", 
            "context": "project_level" if project_memory_question else "general",
            "confidence": 0.94 if project_memory_question else 0.90,
            "raw": user_input, "entity_type": "COMPONENT" if project_memory_question else "CONCEPT",
            "semantic_pattern": (
                "PROJECT_MEMORY_KNOWLEDGE" if project_memory_question
                else "DEVICE_MEMORY_KNOWLEDGE"
            ),
            "conversation_domain": "project" if project_memory_question else "general",
            "conversation_act": "CASUAL_CONVERSATION",
            "conversation_confidence": 0.94 if project_memory_question else 0.90,
        }
    if memory_request == "unsupported":
        # An explicit cleanup verb plus a device target is an action request,
        # not a request to inspect RAM usage. Resolve it before the read-only
        # device-memory capability guard can reject it.
        cleanup_intent = _resolve_cleanup_intent(user_input, Intent.CLEAN_DEVICE)
        if cleanup_intent == Intent.CLEAN_DEVICE:
            return {
                "intent": Intent.CLEAN_DEVICE, "target": "",
                "context": "device_resource", "confidence": 0.97,
                "raw": user_input, "entity_type": "DEVICE",
                "source": "explicit_device_cleanup",
                "semantic_pattern": "EXPLICIT_DEVICE_CLEANUP",
            }
        return {
            "intent": Intent.UNSUPPORTED, "target": "",
            "context": detect_context(user_input), "confidence": 0.95,
            "raw": user_input, "entity_type": "UNKNOWN",
            "semantic_pattern": "DEVICE_MEMORY_UNSUPPORTED",
        }

    # --- Early deterministic detectors (high precedence) ---
    try:
        raw = user_input.strip()
        # Comparison patterns: قارن X و Y, قارن بين X و Y, مقارنة X و Y, ما الفرق بين X و Y
        if re.search(r"\b(قارن|قارن بين|مقارنة|ما الفرق بين|الفرق بين|قارن الملف|قارن ملف)\b", raw):
            files = re.findall(r"[\w./]+\.\w+", raw)
            if len(files) >= 2:
                # Route to COMPARE_FILES and keep raw for orchestrator to extract operands
                return {
                    "intent": Intent.COMPARE_FILES,
                    "target": "",
                    "context": detect_context(raw),
                    "confidence": 0.95,
                    "raw": user_input,
                }
        # Existence patterns: هل يوجد ملف X, هل X موجود, هل الملف X موجود
        if re.search(r"\bهل\s+يوجد\b|\bهل\b.*\bموجود\b|\bهل\s+هناك\b", raw):
            files = re.findall(r"[\w./]+\.\w+", raw)
            if files:
                # Treat as a project search/existence check — SEARCH_CODE returns text
                return {
                    "intent": Intent.SEARCH_CODE,
                    "target": files[0],
                    "context": detect_context(raw),
                    "confidence": 0.90,
                    "raw": user_input,
                }
    except Exception:
        pass

    if re.search(r"^(احذف|حذف|امسح) الملف$", raw): return {"intent": Intent.DELETE_FILE, "target": "", "context": detect_context(raw), "confidence": 0.99, "raw": user_input}

    agent_self_result = _agent_self_result(user_input)
    if agent_self_result is not None:
        return agent_self_result

    # Dialogue-history references are not operational HISTORY requests.
    # Keep them conversational so ConversationManager can resolve them from
    # DialogueMemory rather than from task/project history.
    normalized_raw = normalize(user_input).casefold()
    # These are explicit requests to improve/simplify an existing artifact.
    # Keep them in the analysis lane instead of letting broad social-question
    # cues relabel them as personal chat.
    if re.match(
        r"^هل\s+يمكن\s+(?:تحسينه|تحسينها|تبسيطه|تبسيطها|تحسين\s+ذلك|تبسيط\s+ذلك)(?:\s|[؟?!.،]|$)",
        normalized_raw,
    ):
        return {
            "intent": Intent.ANALYZE_CODE,
            "target": "",
            "context": detect_context(user_input),
            "confidence": 0.88,
            "raw": user_input,
            "source": "explicit_improve_simplify_request",
            "entity_type": "UNKNOWN",
            "semantic_pattern": "IMPROVE_SIMPLIFY_REQUEST",
        }
    if any(marker in normalized_raw for marker in (
        "الحوار السابق", "النقاش السابق", "الحديث السابق", "محادثتنا السابقة",
    )):
        return {
            "intent": Intent.PERSONAL_CHAT,
            "target": "",
            "context": "general",
            "confidence": 0.92,
            "raw": user_input,
            "source": "dialogue_reference",
            "entity_type": "REFERENCE",
            "conversation_act": "TOPIC_RETURN",
            "conversation_domain": "general",
            "conversation_confidence": 0.92,
        }

    if re.search(r"الفرق بين سؤال عام.*تحليل ملف|سؤال عام.*ملف محدد", raw):
        return {
            "intent": Intent.PERSONAL_CHAT,
            "target": "",
            "context": "general",
            "confidence": 0.93,
            "raw": user_input,
            "source": "meta_question",
            "entity_type": "CONVERSATION",
        }

    project_history_intent = _project_history_intent(user_input)
    if project_history_intent is not None:
        return {
            "intent": project_history_intent,
            "target": "",
            "context": "project_level",
            "confidence": 0.93,
            "raw": user_input,
            "source": "project_history_semantics",
            "entity_type": "PROJECT",
            "semantic_pattern": "PROJECT_HISTORY_QUERY",
        }

    _project_name_tokens = set(
        re.findall(r"[\w]+", normalize(user_input).casefold(), flags=re.UNICODE)
    )
    if (
        _project_name_tokens & {"مشاريع", "المشاريع", "project", "projects"}
        and _starts_with_normalized_phrase(user_input, (
            "ما هي المشاريع", "ما المشاريع", "ما اسماء المشاريع",
            "ما أسماء المشاريع", "قائمة المشاريع", "اعرض المشاريع",
            "ما المشاريع الموجودة", "المشاريع المسجلة",
            "اريد ان اعرف المشاريع المسجلة", "list projects",
        ))
    ):
        return {
            "intent": Intent.PROJECT_INDEX,
            "target": "",
            "context": "project_level",
            "confidence": 0.96,
            "raw": user_input,
            "source": "project_registry_semantics",
            "entity_type": "PROJECT",
            "semantic_pattern": "PROJECT_NAMES_QUERY",
        }

    if (
        _has_cleanup_action(user_input)
        and _is_explicit_action_request(user_input, _CLEAN_ACTION_SUFFIXES)
    ):
        _cleanup_tokens = set(
            re.findall(r"[\w]+", normalize(user_input).casefold(), flags=re.UNICODE)
        )
        if _cleanup_tokens & {
            "كود", "الكود", "مشروع", "المشروع", "ملف", "الملف", "code", "project", "file"
        }:
            return {
                "intent": Intent.CLEANUP_CODE,
                "target": _extract_target(user_input),
                "context": "file_operation",
                "confidence": 0.96,
                "raw": user_input,
                "source": "explicit_cleanup_request",
                "entity_type": "FILE",
                "semantic_pattern": "CODE_CLEANUP_REQUEST",
            }

    _work_tokens = set(
        re.findall(r"[\w]+", normalize(user_input).casefold(), flags=re.UNICODE)
    )
    _code_target_mentioned = bool(
        _work_tokens & {
            "لعبة", "اللعبة", "لعبه", "اللعبه", "سكريبت", "السكريبت",
            "سكربت", "السكربت", "game", "script",
        }
    )
    if _code_target_mentioned and _starts_with_normalized_phrase(user_input, (
        "اكتب سكريبت", "اكتب سكربت", "اكتب لعبة", "انشئ سكريبت",
        "انشئ لعبة", "اصنع لعبة", "اريد كتابة سكريبت",
        "أريد أن أكتب سكريبت", "write script", "create game",
    )):
        return {
            "intent": Intent.GENERATE_CODE,
            "target": "",
            "context": "file_operation",
            "confidence": 0.97,
            "raw": user_input,
            "source": "explicit_code_generation",
            "entity_type": "FILE",
            "semantic_pattern": "CODE_GENERATION_REQUEST",
        }

    if _code_target_mentioned and _starts_with_normalized_phrase(user_input, (
        "عدل السكريبت", "عدل السكربت", "عدل اللعبة", "عدل الكود",
        "غير اللعبة", "غير السكريبت", "اضف ميزة للعبة",
        "أريد تعديل السكريبت", "اريد تعديل السكريبت",
        "أريد تعديل اللعبة", "اريد تعديل اللعبة",
        "edit script", "modify script", "edit game",
    )):
        return {
            "intent": Intent.MODIFY_CODE,
            "target": "",
            "context": "file_operation",
            "confidence": 0.97,
            "raw": user_input,
            "source": "explicit_code_modification",
            "entity_type": "FILE",
            "semantic_pattern": "CODE_MODIFICATION_REQUEST",
        }

    # A project noun inside a social/meta sentence is not a project command.
    # Require explicit project evidence before allowing PROJECT_SCAN below.
    if _project_mention_without_request(user_input):
        return {
            "intent": Intent.PERSONAL_CHAT,
            "target": "",
            "context": "general",
            "confidence": 0.86,
            "raw": user_input,
            "source": "ambiguous_project_mention",
            "entity_type": "CONVERSATION",
        }

    # Project component questions are conversational knowledge requests, not
    # file-operation targets. Keep the target empty so later NLU fallback
    # cannot turn the remainder of the sentence into a pseudo-file target.
    _component_names = (
        "conversationmanager", "conversation_manager", "orchestrator",
        "intentparser", "intent_parser", "eventloop", "event_loop",
    )
    _component_text = normalize(user_input).casefold().replace(" ", "")
    _component_question = any(name in _component_text for name in _component_names)
    _component_project_words = ("مشروع", "cyberlab", "بنية", "مكون", "دور", "فرق", "علاقة")
    if _component_question and any(word in normalize(user_input) for word in _component_project_words):
        if re.search(r"ما الفرق|الفرق بين|قارن|مقارنة", raw):
            return {
                "intent": Intent.ARCHITECTURE,
                "target": "",
                "context": "project_level",
                "confidence": 0.94,
                "raw": user_input,
                "source": "project_component_comparison",
                "entity_type": "COMPONENT",
            }
        return {
            "intent": Intent.CYBER_EXPLAIN,
            "target": "",
            "context": "project_level",
            "confidence": 0.94,
            "raw": user_input,
            "source": "project_component_question",
            "entity_type": "COMPONENT",
        }

    if _is_action_target_request(
        user_input,
        _RUN_TEST_ACTION_SUFFIXES,
        _TEST_TARGET_STEMS,
        _TEST_NOMINAL_ACTIONS,
    ):
        return {
            "intent": Intent.RUN_TESTS,
            "target": "",
            "context": detect_context(user_input),
            "confidence": 0.94,
            "raw": user_input,
            "source": "executable_action_target",
            "entity_type": "PROJECT",
            "semantic_pattern": "TEST_RUN_ACTION",
        }

    analysis_target = _extract_target(user_input)
    if analysis_target and _is_action_target_request(
        user_input,
        _CODE_ANALYSIS_ACTION_SUFFIXES,
        (),
        _ANALYSIS_NOMINAL_ACTIONS,
    ):
        return {
            "intent": Intent.ANALYZE_CODE,
            "target": analysis_target,
            "context": detect_context(user_input),
            "confidence": 0.94,
            "raw": user_input,
            "source": "executable_action_target",
            "entity_type": "FILE",
            "semantic_pattern": "CODE_ANALYSIS_ACTION",
        }

    project_architecture_intent = _project_architecture_intent(user_input)
    if project_architecture_intent is not None:
        return {
            "intent": project_architecture_intent,
            "target": "",
            "context": "project_level",
            "confidence": 0.91,
            "raw": user_input,
            "source": "project_architecture_semantics",
            "entity_type": "COMPONENT",
            "semantic_pattern": "PROJECT_ARCHITECTURE_QUERY",
        }

    from lab_v4_dev.nlu.semantic_normalizer import extract_explicit_about_subject
    explicit_about_subject = extract_explicit_about_subject(user_input)
    if explicit_about_subject is not None:
        # Keep the NLU short-term entity cache aligned with the explicit
        # current-turn subject so the next incomplete follow-up cannot revive
        # an older, unrelated entity.
        try:
            from lab_v4_dev.nlu.context_resolver import save_state
            save_state(
                explicit_about_subject["intent"],
                explicit_about_subject["target"],
                "CONCEPT",
            )
        except Exception:
            pass
        return explicit_about_subject

    conversational_result = _early_conversation_result(user_input)
    if conversational_result is not None:
        return conversational_result

    semantic_pattern = None
    entity_type = ""

    # 0. NLU Layer — فهم الأنماط اللغوية الطبيعية
    if NLU_ENABLED:
        try:
            from lab_v4_dev.nlu.semantic_normalizer import analyze as nlu_analyze
            from lab_v4_dev.nlu.context_resolver import resolve as ctx_resolve, save_state
            nlu_result = nlu_analyze(user_input)
            semantic_pattern = nlu_result.get("pattern")
            entity = nlu_result.get("entity", {})
            if isinstance(entity, dict):
                entity_type = entity.get("type", "")
            # PERSONAL_CHAT is a deliberate conversational classification.
            # Do not discard it merely because its confidence is below the
            # technical-intent threshold; otherwise later resolver/family
            # layers can hijack ordinary conversation.
            _nlu_intent = nlu_result.get("intent")
            _nlu_confidence = nlu_result.get("confidence", 0)

            _normalized_tokens = set(
                re.findall(r"[\w]+", normalize(user_input).casefold(), flags=re.UNICODE)
            )
            _explicit_work = bool(
                _normalized_tokens & {
                    "اكتب", "انشئ", "انشاء", "اصنع", "عدل", "تعديل", "اضف", "اضافه",
                    "اضافة", "نفذ", "شغل", "اعرض", "اقرا", "اقرأ", "حلل", "افحص",
                    "راجع", "ابحث", "احذف", "امسح", "اختبر", "قارن",
                }
                and _normalized_tokens & {"لعبة", "لعبه", "سكريبت", "سكربت", "كود", "ملف", "game", "script"}
            )
            if (
                not _explicit_work
                and (
                    _nlu_intent == Intent.PERSONAL_CHAT
                    or (_nlu_intent and _nlu_confidence >= 0.85)
                )
            ):
                # Context Resolver — استكمال العناصر الناقصة
                nlu_result = ctx_resolve(
                    nlu_result,
                    previous_entity=context_entity,
                )
                if nlu_result.get("context_inherited") and context_entity:
                    entity_type = context_entity.get("entity_type", entity_type)

                # Save resolved entity state as before
                entity = nlu_result.get("entity", {})
                entity_val = entity.get("value", "") if isinstance(entity, dict) else ""
                if entity_val:
                    save_state(nlu_result["intent"], entity_val,
                               entity.get("type", "") if isinstance(entity, dict) else "")

                # Before accepting NLU, prefer deterministic / explicit signals
                # 1) If dictionary (exact/word) finds a mapping, prefer it
                dict_result = dict_match(user_input)
                if dict_result.get("method") != "none":
                    chosen_intent = dict_result["intent"]
                    chosen_conf   = dict_result["confidence"]
                else:
                    # Keep explicit delete resolution separate from cleanup
                    # action/target classification below.
                    _txt_norm = normalize(user_input)

                    def _has_word(w):
                        try:
                            pattern = r"(?<!\w)" + re.escape(w) + r"(?!\w)"
                            return bool(re.search(pattern, _txt_norm, flags=re.UNICODE))
                        except re.error:
                            return w in _txt_norm

                    chosen_intent = nlu_result["intent"]
                    chosen_conf   = nlu_result.get("confidence", 0.0)

                    if not nlu_result.get("explicit_subject") and not _nlu_route_has_explicit_shape(user_input, chosen_intent):
                        chosen_intent = Intent.PERSONAL_CHAT
                        nlu_result = dict(nlu_result)
                        nlu_result["target"] = ""
                        nlu_result["semantic_pattern"] = "INCIDENTAL_CONTEXT_MENTION"

                    # if NLU says a delete action but there's an explicit file target -> DELETE_FILE
                    if (
                        _is_explicit_action_request(user_input, _DELETE_ACTION_SUFFIXES)
                        and (any(_has_word(w) for w in FILE_INDICATORS) or _extract_target(user_input))
                    ):
                        chosen_intent = Intent.DELETE_FILE

                chosen_intent = _resolve_cleanup_intent(user_input, chosen_intent)

                if chosen_intent == Intent.UNCLEAR and (
                    (
                        _has_cleanup_action(user_input)
                        and not _is_explicit_action_request(user_input, _CLEAN_ACTION_SUFFIXES)
                    )
                    or (
                        _has_delete_action(user_input)
                        and not _is_explicit_action_request(user_input, _DELETE_ACTION_SUFFIXES)
                    )
                ):
                    chosen_intent = Intent.PERSONAL_CHAT
                    nlu_result = dict(nlu_result)
                    nlu_result["target"] = ""
                    semantic_pattern = "INCIDENTAL_ACTION_MENTION"

                # Dictionary matches must pass the same utterance-level gate
                # as NLU; otherwise an embedded phrase can override the guard.
                if not _nlu_route_has_explicit_shape(user_input, chosen_intent):
                    chosen_intent = Intent.PERSONAL_CHAT
                    nlu_result = dict(nlu_result)
                    nlu_result["target"] = ""
                    semantic_pattern = "INCIDENTAL_CONTEXT_MENTION"

                return {
                    "intent"           : chosen_intent,
                    "target"           : nlu_result.get("target", ""),
                    "context"          : detect_context(user_input),
                    "confidence"       : chosen_conf,
                    "raw"              : user_input,
                    "source"           : "nlu",
                    "context_inherited": nlu_result.get("context_inherited", False),
                    "entity_type"      : entity_type,
                    "semantic_pattern" : semantic_pattern,
                }
        except Exception:
            pass

    # 1. تطبيع عميق (يحل الأخطاء الإملائية)
    normalized_input = deep_normalize(user_input)

    # 2. جرب dictionary match
    match_result = dict_match(normalized_input)
    intent       = match_result["intent"]
    confidence   = match_result.get("confidence", 0.0)

    # 3. إذا unclear → جرب النص الأصلي (تطابق دقيق له أولوية)
    if intent == Intent.UNCLEAR:
        match_result2 = dict_match(user_input)
        if match_result2["intent"] != Intent.UNCLEAR:
            intent     = match_result2["intent"]
            confidence = match_result2.get("confidence", 0.0)

    # 4. إذا لا يزال unclear → جرب keyword families
    if intent == Intent.UNCLEAR:
        family_intent = match_family(normalized_input)
        if family_intent:
            intent     = family_intent
            confidence = 0.7

    # 5. سياق زمني
    context = detect_context(normalized_input)

    # 6. Intent Cache (جمل فهمها Groq سابقاً)
    if intent == Intent.UNCLEAR:
        from lab_v4_dev.intent.intent_cache import get as cache_get
        cached = cache_get(user_input)
        if cached:
            intent     = cached
            confidence = 0.9

    # 7. Groq Intent Resolver (آخر محاولة)
    # منع تحويل المتابعات الحوارية إلى أوامر نظام
    dialogue_followups = (
        "ولماذا",
        "لماذا",
        "وما علاقته",
        "ما علاقته",
        "وماذا عن",
        "ماذا عن",
        "هل تنصحني",
        "وأيهما",
        "ثم لخص",
        "لخصهما",
    )

    if intent == Intent.UNCLEAR and not any(user_input.startswith(x) for x in dialogue_followups):
        from lab_v4_dev.intent.llm_intent_resolver import resolve
        intent     = resolve(user_input)
        confidence = 0.8

    # 7.4 — Utterance-level gate for broad legacy/family matches.
    # Dictionary word matches and keyword families are lexical candidates,
    # not proof of user intent. Apply the same explicit-request shape check
    # before any candidate can escape into a project/device/work operation.
    _context_sensitive_intents = {
        Intent.PROJECT_SCAN, Intent.SPACE, Intent.CLEAN, Intent.CLEAN_DEVICE,
        Intent.CLEANUP_CODE, Intent.READ_FILE, Intent.DELETE_FILE,
        Intent.SHOW_CHANGES, Intent.WORK_STATUS, Intent.WORK_CONTEXT,
        Intent.CONTEXT_REPORT, Intent.HISTORY, Intent.REPORT, Intent.STATUS,
        Intent.SYSTEM_STATUS, Intent.HEALTH, Intent.REMAINING_TASKS,
        Intent.NEXT_TASK, Intent.RUN_PROJECT, Intent.RUN_FILE, Intent.RUN_SCRIPT,
        Intent.RUN_TESTS, Intent.TEST_PROJECT, Intent.TEST_FILE,
    }
    if intent in _context_sensitive_intents and not _nlu_route_has_explicit_shape(
        user_input, intent
    ):
        intent = Intent.PERSONAL_CHAT
        confidence = max(float(confidence or 0.0), 0.60)

    # 7.5 — Natural dialogue fallback.
    # Preserve the established open-ended dialogue behavior, but do not
    # reinterpret an explicitly unintelligible opaque token as casual chat.
    if intent == Intent.UNCLEAR:
        _chat_norm = normalize(user_input).strip().casefold()
        _opaque_token = bool(re.search(
            r"(?<!\w)[a-z]{2,}\d{2,}(?!\w)",
            _chat_norm,
            flags=re.UNICODE,
        ))
        _unintelligible_marker = any(marker in _chat_norm for marker in (
            "غير مفهوم", "غير مفهومة", "لا معنى له",
            "كلام عشوائي", "نص عشوائي",
        ))
        _explicitly_unintelligible = _opaque_token and _unintelligible_marker
        if _explicitly_unintelligible:
            semantic_pattern = "OPAQUE_UNINTELLIGIBLE_INPUT"
        _operational_signals = (
            "ملف", "مجلد", "مشروع", "نظام", "كود", "الكود",
            "تنفيذ", "نفذ", "شغل", "تشغيل", "اعرض", "اظهر",
            "ابحث", "حلل", "قارن", "عدّل", "تعديل", "احذف",
            "امسح", "نظف", "تنظيف", "اختبر", "اختبار",
            "تقرير", "حالة", "مهمة", "مهام", "جلسة",
            "استكمل", "استكمال", "استرجع", "استعادة",
            "project", "file", "code", "run", "test"
        )
        if not _explicitly_unintelligible and _chat_norm and not any(
            _token_has_word(_chat_norm, signal)
            for signal in _operational_signals
        ):
            intent = Intent.PERSONAL_CHAT
            confidence = 0.60

    # HELP remains unsupported here when no dedicated help route won.
    if intent == Intent.HELP:
        intent = Intent.UNSUPPORTED

    # 8. استخراج الهدف
    # PHASE-2 COMPATIBILITY:
    # Historical routing contract requires the direct question
    # "ما حالة النظام" to resolve to STATUS.
    #
    # Do not globally collapse SYSTEM_STATUS into STATUS because
    # SYSTEM_STATUS is a distinct orchestrator capability.
    _status_question = normalize(user_input) in {
        "ما حالة النظام",
        "ما حاله النظام",
    }
    if _status_question and intent == Intent.SYSTEM_STATUS:
        intent = Intent.STATUS

    target = _extract_target(user_input)
    _txt_norm = normalize(user_input)
    intent = _resolve_cleanup_intent(user_input, intent)

    # DNI-10: resolve command pronouns only from context explicitly granted
    # by the conversation layer; never pull an unrelated global NLU entity.
    if not target and user_input.strip() in ("احذفه", "احذفها", "احذفها"):
        try:
            last = context_entity if isinstance(context_entity, dict) else {}
            if last.get("entity"):
                target = last["entity"]
                intent = Intent.DELETE_FILE
        except Exception:
            pass

    if target and _is_temporal(target):
        target = None
        if intent == Intent.READ_FILE:
            intent = Intent.SHOW_CHANGES

    # حفظ آخر ملف/هدف للسياق القادم
    # PHASE-2 DELETE AUTHORITY:
    # An explicit delete-file request with a concrete file target
    # must never be downgraded/reinterpreted by later context
    # routing.
    _explicit_delete = (
        _has_delete_action(user_input)
        and _is_explicit_action_request(user_input, _DELETE_ACTION_SUFFIXES)
    )

    if _explicit_delete and target:
        intent = Intent.DELETE_FILE

    if target and intent in (Intent.READ_FILE, Intent.DELETE_FILE, Intent.ANALYZE_CODE):
        try:
            from lab_v4_dev.nlu.context_resolver import save_state
            save_state(intent, target, "file")
        except:
            pass

    return {
        "intent"    : intent,
        "target"    : target,
        "context"   : context,
        "confidence": confidence,
        "raw"       : user_input,
        "entity_type": entity_type,
        "semantic_pattern": semantic_pattern,
    }


def _is_general_cultural_request(text: str) -> bool:
    """Recognize a non-project cultural topic before legacy explain fallbacks.

    This is a domain boundary, not a synonym expansion: only a clearly
    cultural subject combined with the absence of project/technical evidence
    can downgrade a legacy explanatory label.
    """
    normalized = normalize(str(text or "")).casefold()
    cultural_markers = (
        "فيلم", "افلام", "أفلام", "مسلسل", "سلسله", "سلسلة",
        "سينما", "فن", "رسم", "نحت", "نقش", "كتاب", "موسيقى",
        "رياضة", "رياضه", "سفر", "طبخ",
        "تاريخ", "حضاره", "حضارات", "بلاد الرافدين", "مصر القديمه",
        "الاهرام", "الاهرامات", "سومر", "بابل", "اشور",
    )
    technical_markers = (
        "ملف", "مجلد", "مشروع", "كود", "دالة", "كلاس", "اختبار",
        "تنفيذ", "شغل", "تشغيل", "برمج", "cyber", "sql", "csrf",
        "python", "javascript", "orchestrator", "intentparser",
    )
    return (
        any(marker in normalized for marker in cultural_markers)
        and not any(marker in normalized for marker in technical_markers)
    )


def parse(user_input, *, context_entity: dict | None = None):
    """
    Canonical public intent entrypoint.

    The historical semantic implementation is preserved privately in
    _interpret(). This adapter exposes the unified IntentResult contract
    without changing the underlying semantic precedence.
    """
    if isinstance(user_input, IntentResult):
        result = user_input
        result.validate()
        return result

    if not isinstance(user_input, str):
        raise TypeError("intent parser input must be a string")

    # Explicit questions about the live dialogue context and answer sources
    # must be classified before broad history/social rules can downgrade them.
    raw_question = user_input.casefold()
    explicit_context_source_question = (
        (
            any(marker in raw_question for marker in (
                "هل تحتاج إلى استرجاع جلسة محفوظة",
                "هل تحتاج الى استرجاع جلسة محفوظة",
                "هل تحتاج إلى استرجاع جلسه محفوظة",
                "هل تحتاج الى استرجاع جلسه محفوظة",
            ))
            and any(marker in raw_question for marker in (
                "سياق المحادثة الحالية", "سياق المحادثه الحالي",
                "أسئلتي السابقة", "اسئلتي السابقه",
                "مصدر كل معلومة", "مصدر كل معلومه",
            ))
        )
        or (
            any(marker in raw_question for marker in (
                "عندما تجيبني", "عندما تجيب", "من يرد علي",
            ))
            and any(marker in raw_question for marker in (
                "ذاكرتك المحلية", "ذاكرتك المحليه",
                "معرفة المشروع", "معرفه المشروع",
            ))
            and "مزود خارجي" in raw_question
        )
    )
    context_source_signal = classify_agent_self_query(user_input)
    if explicit_context_source_question:
        context_source_signal = dict(context_source_signal or {})
        context_source_signal["conversation_act"] = "AGENT_LIMITS_QUERY"
        context_source_signal["confidence"] = 0.99
        context_source_signal["response_attributes"] = {
            **dict(context_source_signal.get("response_attributes") or {}),
            "agent_context_source_question": True,
        }
        legacy = _agent_self_result(user_input, context_source_signal)
    elif (
        context_source_signal
        and bool(
            (context_source_signal.get("response_attributes") or {}).get(
                "agent_context_source_question"
            )
        )
    ):
        legacy = _agent_self_result(user_input, context_source_signal)
    else:
        legacy = _interpret(user_input, context_entity=context_entity)

    if isinstance(legacy, IntentResult):
        legacy.validate()
        return legacy

    if not isinstance(legacy, dict):
        raise TypeError(
            f"intent parser returned unsupported type: {type(legacy).__name__}"
        )

    legacy = dict(legacy)
    # General AI-agent discussion must outrank legacy/self-capability labels.
    # The semantic adapter can otherwise preserve an agent-self intent chosen
    # by an earlier parser path even when the utterance is about the field.
    if (
        is_general_ai_discussion(user_input)
        and not bool(
            (legacy.get("response_attributes") or {}).get("agent_context_source_question")
        )
        and legacy.get("intent") in {
            Intent.AGENT_IDENTITY,
            Intent.AGENT_CAPABILITIES,
            Intent.AGENT_ARCHITECTURE,
            Intent.AGENT_EXECUTION_FLOW,
            Intent.AGENT_LIMITS,
        }
    ):
        legacy["intent"] = Intent.PERSONAL_CHAT
        legacy["target"] = ""
        legacy["semantic_pattern"] = "GENERAL_AI_DISCUSSION"
    # Legacy explain/component rules are intentionally broad and can mistake
    # a cultural question such as "ما أحدث أفلام هذه السلسلة؟" for project
    # knowledge.  Close that domain boundary before ConversationManager sees
    # the result; technical/project evidence remains authoritative.
    if (
        _is_general_cultural_request(user_input)
        and legacy.get("intent") in {
            Intent.CYBER_EXPLAIN,
            Intent.ARCHITECTURE,
            Intent.SEARCH,
            Intent.SEARCH_CODE,
        }
    ):
        legacy["intent"] = Intent.PERSONAL_CHAT
        legacy["target"] = ""
        legacy["entity_type"] = "CONVERSATION"
        legacy["conversation_domain"] = "general"
        legacy["semantic_pattern"] = "GENERAL_CULTURAL_DIALOGUE"
    elif (
        _is_general_cultural_request(user_input)
        and legacy.get("intent") == Intent.PERSONAL_CHAT
    ):
        # Preserve an already extracted historical subject. The cultural
        # boundary changes the domain, not the target used for follow-ups.
        legacy["conversation_domain"] = "general"
    signal = classify_conversation_semantics(
        user_input,
        intent=legacy.get("intent"),
        target=legacy.get("target", ""),
        entity_type=legacy.get("entity_type", ""),
    )
    # Conversation semantics is authoritative for dialogue-history and
    # continuation turns; legacy parser fallbacks may label them as work or
    # agent-flow intents before this adapter sees the signal.
    signal_act = signal.get("conversation_act", "NONE")
    if (
        signal_act in {"CONVERSATION_HISTORY_QUERY", "CONVERSATION_CONTINUATION", "TOPIC_RETURN"}
        and legacy.get("semantic_pattern") != "EXPLICIT_ABOUT_SUBJECT"
        and not bool(
            (legacy.get("response_attributes") or {}).get("agent_context_source_question")
        )
    ):
        legacy["intent"] = Intent.PERSONAL_CHAT
        legacy["conversation_domain"] = signal.get("conversation_domain", "general")
        legacy["conversation_act"] = signal_act
        legacy["conversation_confidence"] = float(signal.get("confidence", 0.0))
        # The semantic classifier owns response attributes for dialogue acts.
        # Preserve recovery/summary modes even when the legacy parser supplied
        # an empty dictionary; setdefault below must not erase this contract.
        legacy["response_attributes"] = dict(signal.get("response_attributes") or {})
        legacy["semantic_pattern"] = "DIALOGUE_SEMANTIC_OVERRIDE"
    legacy.setdefault(
        "conversation_domain",
        signal.get("conversation_domain", "general"),
    )
    legacy.setdefault("conversation_act", signal.get("conversation_act", "NONE"))
    legacy.setdefault(
        "conversation_confidence",
        float(signal.get("confidence", 0.0)),
    )
    legacy.setdefault(
        "response_attributes",
        dict(signal.get("response_attributes") or {}),
    )

    result = IntentResult(
        intent=legacy.get("intent"),
        confidence=float(legacy.get("confidence", 0.0)),
        target=legacy.get("target"),
        action=legacy.get("action"),
        context=legacy.get("context"),
        raw=legacy.get("raw", user_input),
        entity_type=legacy.get("entity_type", ""),
        semantic_pattern=legacy.get("semantic_pattern", ""),
        context_inherited=legacy.get("context_inherited", False),
        conversation_domain=legacy.get("conversation_domain", "general"),
        conversation_act=legacy.get("conversation_act", "NONE"),
        conversation_confidence=legacy.get("conversation_confidence", 0.0),
        response_attributes=legacy.get("response_attributes", {}),
    )

    result.validate()
    return result
