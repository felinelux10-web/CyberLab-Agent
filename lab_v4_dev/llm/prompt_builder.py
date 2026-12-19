# CyberLab Agent v4.7
# llm/prompt_builder.py — Grounded Prompt Builder with Knowledge Integration

import json
import os
from lab_v4_dev.core.project_context import CYBERLAB_ROOT, get_active_project
from lab_v4_dev.llm.context_builder import build_system_prompt
from lab_v4_dev.awareness.knowledge_retriever import (
    ProjectScope,
    resolve_project_scope,
)

ROADMAP_FILE = "project_data/roadmap.json"

def _index_file() -> str:
    from lab_v4_dev.awareness.project_index import _index_file as _idx
    return _idx()

def _load_index() -> dict:
    try:
        with open(_index_file(), "r", encoding="utf-8") as f:
            return json.load(f)
    except:
        return {}

def _load_roadmap() -> dict:
    try:
        from lab_v4_dev.awareness.project_knowledge import get_roadmap
        return get_roadmap()
    except:
        return {}


def _format_retrieved_knowledge(knowledge: dict) -> str:
    """Format retrieved knowledge for prompt injection."""
    if not knowledge:
        return ""
    
    lines = []
    ktype = knowledge.get("type", "")
    if knowledge.get("retrieval_error"):
        lines.append("=== تعذر استرجاع أدلة المشروع ===")
        lines.append("لا توجد أدلة كافية للإجابة؛ لا تخترع تفاصيل.")
    
    if ktype == "architecture":
        lines.append("=== بنية المشروع ===")
        layers = knowledge.get("layers", [])
        if layers:
            lines.append(f"الطبقات: {', '.join(layers)}")
        entry_points = knowledge.get("entry_points", [])
        if entry_points:
            lines.append(f"نقاط الدخول: {', '.join(entry_points)}")
        rec = knowledge.get("recommendation", "")
        if rec:
            lines.append(f"تنويه: {rec}")
    
    elif ktype == "relationship":
        lines.append("=== العلاقات بين المكونات ===")
        rels = knowledge.get("relationships_found", [])
        for rel in rels[:5]:
            entity = rel.get("entity", "?")
            related = rel.get("related_to", [])
            if related:
                lines.append(f"- {entity} يرتبط بـ: {', '.join(related[:3])}")
        rec = knowledge.get("recommendation", "")
        if rec:
            lines.append(f"تنويه: {rec}")
    
    elif ktype == "file":
        lines.append("=== معلومات الملفات ===")
        files = knowledge.get("matching_files", [])
        for f in files[:3]:
            path = f.get("path", "?")
            funcs = f.get("functions", [])
            lines.append(f"- {path}")
            if funcs:
                lines.append(f"  الدوال: {', '.join(funcs[:3])}")

    elif ktype == "component":
        lines.append("=== أدلة المكونات من الشفرة ===")
        components = knowledge.get("components", [])
        if not components:
            lines.append("لا يوجد مكوّن مطابق في نموذج Project Knowledge.")
        for component in components[:8]:
            lines.append(
                f"- {component.get('name', '?')}: {component.get('path', '?')}"
            )
            for label, key in (("الفئات", "classes"), ("الدوال", "functions"),
                               ("الاستيرادات", "imports"), ("العلاقات", "related_to")):
                values = component.get(key, [])
                if values:
                    lines.append(f"  {label}: {', '.join(values[:8])}")
            relationships = component.get("relationships", [])
            for relationship in relationships[:8]:
                lines.append(
                    "  علاقة موثقة ({type}؛ {evidence}): {path}".format(
                        type=relationship.get("type", "unknown"),
                        evidence=relationship.get("evidence", "project model"),
                        path=relationship.get("path", "?"),
                    )
                )
        rec = knowledge.get("recommendation", "")
        if rec:
            lines.append(f"تنويه: {rec}")
    
    elif ktype == "capability":
        lines.append("=== القدرات ===")
        intent = knowledge.get("intent_handling", {})
        if intent.get("files"):
            lines.append(f"معالجة الطلبات: {', '.join(intent['files'][:2])}")
        exec_cap = knowledge.get("execution_capability", {})
        if exec_cap.get("files"):
            lines.append(f"التنفيذ: {', '.join(exec_cap['files'][:2])}")
    
    elif ktype == "execution":
        lines.append("=== مسار التنفيذ ===")
        components = knowledge.get("execution_components", [])
        for comp in components[:4]:
            path = comp.get("path", "?")
            lines.append(f"- {path}")
    
    return "\n".join(lines) if lines else ""


def build_project_context(
    *,
    project_scope: str | None = None,
    question: str | None = None,
    intent: str | None = None,
) -> str:
    """يبني سياق المشروع من البيانات الحقيقية فقط"""
    scope = project_scope or resolve_project_scope(question or "", intent=intent)
    if scope != ProjectScope.CURRENT_PROJECT:
        return ""
    index   = _load_index()
    roadmap = _load_roadmap()
    proj    = get_active_project()

    if isinstance(index.get("files"), list) and index["files"]:
        real_files = index["files"]
        listed = chr(10).join(f"- {p}" for p in real_files[:60])
        more = f"\n... و{len(real_files)-60} ملف إضافي" if len(real_files) > 60 else ""
        return f"""أنت مساعد هندسي لمشروع {proj.name}.

=== قواعد الاستناد ===
1. قائمة الملفات التالية مأخوذة من فهرس المشروع المحفوظ؛ لا تعتبرها جردًا لحظيًا.
2. لا تخترع ملفات أو وظائف، ولا تستنتج غياب ملف من فهرس قديم.
3. عند السؤال عن التقدم، استخدم سجل roadmap/session_state أدناه، وميّز بين حالة محفوظة وحالة تشغيل لحظية.

=== الملفات المسجلة في الفهرس ({len(real_files)} ملف) ===
{listed}{more}

=== حالة التطوير المحفوظة ===
الإصدار: {roadmap.get('version', '?')}
التركيز الحالي: {roadmap.get('current_focus', '?')}
الأعمال النشطة: {', '.join(roadmap.get('active', [])) or 'لا توجد عناصر نشطة مسجلة'}
الخطط المتبقية: {', '.join(roadmap.get('planned', [])) or 'لا توجد عناصر مخططة مسجلة'}
المكتمل المسجل: {', '.join(roadmap.get('completed', [])[:8]) or 'لا توجد عناصر مكتملة مسجلة'}

=== قيد الدقة ===
هذه بيانات محفوظة وليست trace لتشغيل حي. إذا كانت الحقول فارغة أو قديمة، صرّح بذلك ولا تستنتج أن المشروع لا يحتوي على ملفات.
"""
    if isinstance(index.get("files"), list) and not index["files"]:
        # An empty cached index is not evidence that the repository has no source files.
        index = {}
    if not index:
        return f"""أنت مساعد هندسي لمشروع {proj.name}.

=== حدود الأدلة المحلية ===
فهرس الملفات المحفوظ لا يحتوي على قائمة قابلة للاعتماد. هذا لا يعني أن المشروع لا يحتوي على ملفات مصدر.
لا تدّعِ أن عدد ملفات Python صفر اعتمادًا على هذا الفهرس الفارغ.

=== حالة التطوير المحفوظة ===
الإصدار: {roadmap.get('version', '?')}
التركيز الحالي: {roadmap.get('current_focus', '?')}
الأعمال النشطة: {', '.join(roadmap.get('active', [])) or 'لا توجد عناصر نشطة مسجلة'}
الخطط المتبقية: {', '.join(roadmap.get('planned', [])) or 'لا توجد عناصر مخططة مسجلة'}
المكتمل المسجل: {', '.join(roadmap.get('completed', [])[:8]) or 'لا توجد عناصر مكتملة مسجلة'}

هذه بيانات محفوظة وليست trace لتشغيل حي؛ إذا كانت الحقول فارغة أو قديمة، صرّح بذلك.
"""

    real_files = list(index.keys())
    layers = {}
    for path, info in index.items():
        if not isinstance(info, dict):
            continue
        layer = info.get("layer", "?")
        layers.setdefault(layer, []).append(path)

    known = {}

    for path, info in index.items():
        if isinstance(info, dict):
            known[path] = {
                "layer": info.get("layer", ""),
                "role": info.get("role", ""),
                "functions": info.get("functions", []),
            }

    important = []
    for path, info in list(known.items()):
        if path.startswith("lab_v4_dev/") and any(
            x in path for x in ("gateway.py", "orchestrator.py")
        ):
            important.append(
                f"- {path}: functions={info.get('functions', [])}"
            )

    return f"""أنت مساعد هندسي لمشروع {proj.name}.

=== قواعد صارمة ===
1. استخدم فقط المعلومات أدناه
2. لا تخترع وظائف غير موجودة
3. إذا لم تجد المعلومة قل: غير موجود في البيانات المتاحة

=== ملفات مهمة ===
{chr(10).join(important)}

=== إجمالي الملفات ===
{len(real_files)}

=== الطبقات ===
{chr(10).join(f"- {layer}: {len(files)} ملف" for layer, files in layers.items())}

=== حالة التطوير ===
الإصدار: {roadmap.get('version','?')}
التركيز: {roadmap.get('current_focus','?')}
مكتمل: {', '.join(roadmap.get('completed',[]))}
"""

def build_search_prompt(query: str, results: list) -> str:
    """prompt للبحث في الكود — مقيد بالنتائج الحقيقية فقط"""
    if not results:
        return f"البحث عن '{query}' لم يعطِ نتائج في ملفات المشروع الحقيقية."

    results_text = "\n".join(
        f"- {r['path']}: {r.get('role','')}" for r in results
    )
    return f"""البحث عن '{query}' في المشروع أعطى هذه النتائج الحقيقية فقط:

{results_text}

تعليمات صارمة:
- لا تكتب أي كود أو محتوى لهذه الملفات — أنت لا تعرف محتواها الفعلي.
- لا تخترع أسماء متغيرات أو دوال أو إعدادات (مثل قواعد البيانات، SMTP، إلخ).
- اشرح فقط دور الملف بناءً على اسمه ومساره ودوره المذكور أعلاه، بجملة أو جملتين.
- إذا لم تكن متأكداً من التفاصيل، قل ذلك صريحاً."""

def build_release_prompt(version: str, content: str, question: str) -> str:
    """prompt لتحليل إصدار — مقيد بمحتوى التقرير الحقيقي"""
    return f"""أنت مساعد هندسي. حلل تقرير الإصدار {version} أدناه فقط.

قواعد:
- أجب فقط من محتوى التقرير
- لا تخمن معلومات غير موجودة
- إذا لم تجد المعلومة قل "غير مذكور في التقرير"

=== تقرير {version} ===
{content[:1000]}

السؤال: {question}"""


def build_cybersec_prompt(
    topic: str,
    level: str = "مبتدئ",
    *,
    history: list | None = None,
    continuation: bool = False,
) -> tuple:
    """prompt متخصص للأمن السيبراني"""
    system = """أنت خبير أمن سيبراني ومعلم متخصص.
أسلوبك: شرح واضح خطوة بخطوة بالعربية.
قواعد:
1. ابدأ بتعريف المفهوم بجملة واحدة
2. اشرح آلية الهجوم على مستوى مفاهيمي داخل مختبر آمن، دون خطوات ضد أهداف حقيقية
3. اشرح كيف تتم الحماية منه
4. أعطِ أمثلة تعليمية آمنة، ولا تقدم payloads أو تعليمات اسغلال قابلة للاستخدام
5. لا تتجاوز 600 كلمة"""

    prompt = f"""اشرح لي "{topic}" بأسلوب مناسب لمستوى {level}.
اتبع هذا الترتيب:
1. ما هو؟
2. كيف تعمل الثغرة؟ (شرح مفاهيمي داخل مختبر آمن)
3. كيف تحمي نفسك؟
4. مثال توضيحي آمن (ثغرة مفاهيمية vs حماية)، دون payload هجومي"""

    if history:
        turns = []
        for item in history[-8:]:
            if not isinstance(item, dict) or not item.get("content"):
                continue
            role = "المستخدم" if item.get("role") == "user" else "الوكيل"
            turns.append(f"{role}: {item['content']}")
        if turns:
            prompt += "\n\n=== سياق الفرع الحواري المستعاد ===\n" + "\n".join(turns)
    if continuation:
        prompt += (
            "\n\n=== تعليمات الاستئناف ===\n"
            "هذا طلب متابعة أو عودة إلى فرع سابق. لا تبدأ الشرح من الصفر، "
            "ولا تكرر ما شرحه الوكيل في السجل. تابع من آخر نقطة ظاهرة في الرد "
            "السابق، واذكر الخطوة التالية فقط ما لم يطلب المستخدم إعادة الشرح."
        )

    return system, prompt


def build_code_prompt(description: str, lang: str = "python") -> tuple:
    """prompt متخصص لكتابة الكود"""
    system = f"""أنت مبرمج {lang} محترف ومتخصص في الأمن السيبراني.
قواعد صارمة:
1. اكتب الكود داخل ```{lang} ... ``` فقط
2. متغيرات بالإنجليزية، تعليقات بالعربية
3. لا تستخدم input() أبداً
4. لا تضف أدوات خارج الطلب
5. الكود يعمل مباشرة بدون تدخل"""

    prompt = f"اكتب كود {lang} لـ: {description}"
    return system, prompt


def build_analysis_prompt(code: str, question: str = "") -> tuple:
    """prompt لتحليل الكود"""
    system = """أنت محلل كود أمني متخصص.
أجب بالعربية على هذه النقاط بالترتيب:
1. ماذا يفعل الكود؟
2. هل فيه ثغرات أمنية؟
3. هل فيه أخطاء منطقية؟
4. كيف تحسنه؟"""

    prompt = f"حلل هذا الكود:\n```\n{code[:1500]}\n```"
    if question:
        prompt += f"\n\nسؤال إضافي: {question}"
    return system, prompt




PROJECT_HINTS = (
    "المشروع","الوكيل","cyberlab","gateway","orchestrator",
    "project","lab_v4_dev","ملف","كود","module","class",
    "function","release","version"
)

CYBER_HINTS = (
    "sql","injection","xss","csrf","rce","ssti","idor",
    "linux","python","network","tcp","udp","http","https",
    "امن","أمن","سيبراني","اختراق","ثغره","ثغرة","استغلال",
    "malware","exploit","buffer","overflow","hash","crypto"
)

def _chat_domain(user_input: str, project_scope: str | None = None):
    """Choose a prompt domain from authorized scope, not incidental nouns."""
    import re

    scope = project_scope or resolve_project_scope(user_input)
    if scope == ProjectScope.CURRENT_PROJECT:
        return "project"

    text = str(user_input or "").casefold()
    for hint in CYBER_HINTS:
        phrase = str(hint).casefold().strip()
        if not phrase:
            continue
        pattern = r"(?<!\w)" + r"\s+".join(
            re.escape(part) for part in phrase.split()
        ) + r"(?!\w)"
        if re.search(pattern, text, flags=re.UNICODE):
            return "cyber"

    return "general"


_RESPONSE_ATTRIBUTE_INSTRUCTIONS = {
    ("interaction_style", "simplified"): "استخدم لغة مبسطة واشرح المصطلحات غير المألوفة.",
    ("verbosity", "concise"): "اجعل الرد موجزًا مع الحفاظ على النقاط الأساسية.",
    ("verbosity", "detailed"): "قدّم شرحًا مفصلًا ومنظمًا دون حشو.",
    ("formality", "academic"): "استخدم صياغة أكاديمية ومصطلحات دقيقة.",
    ("formality", "formal"): "استخدم العربية الفصحى ونبرة رسمية.",
    ("formality", "colloquial"): "استخدم لهجة محكية واضحة ومهذبة.",
    ("tone", "warm"): "حافظ على نبرة ودودة ومحترمة.",
}


def format_response_attribute_instructions(attributes: dict | None) -> str:
    attributes = attributes or {}
    instructions = [
        instruction
        for (key, value), instruction in _RESPONSE_ATTRIBUTE_INSTRUCTIONS.items()
        if attributes.get(key) == value
    ]
    if not instructions:
        return ""
    return "=== تفضيلات صياغة الرد ===\n" + "\n".join(
        f"- {instruction}" for instruction in instructions
    )


def build_chat_prompt(
    user_input: str,
    history: list = None,
    *,
    conversation_semantics: dict | None = None,
    agent_self_knowledge: str | None = None,
    project_knowledge: dict | None = None,
    project_scope: str | None = None,
) -> tuple:
    """
    Natural conversation prompt with optional project knowledge injection.

    Conversation history is context, not an instruction source.
    The LLM remains a conversational responder only when the
    canonical IntentParser did not resolve an executable intent.
    
    project_knowledge: optional retrieved knowledge dict from knowledge_retriever
    """
    semantic = conversation_semantics or {}
    response_attributes = semantic.get("response_attributes") or {}
    self_intent = str(
        getattr(semantic.get("intent"), "value", semantic.get("intent")) or ""
    ).casefold()
    compound_request = bool(response_attributes.get("compound_request"))
    # The message-level semantic contract outranks lexical domain hints.
    # A compound question may mention Python/security/project words without
    # asking for a cyber or project workflow.
    scope = (
        "general"
        if compound_request
        else project_scope or resolve_project_scope(user_input)
    )
    domain = "general" if compound_request else _chat_domain(user_input, scope)
    authorized_project_knowledge = (
        scope == ProjectScope.CURRENT_PROJECT
        and isinstance(project_knowledge, dict)
        and project_knowledge.get("current_project_knowledge") is True
    )

    if agent_self_knowledge:
        # Format project evidence only when it is explicitly authorized and relevant.
        proj_knowledge_text = ""
        if authorized_project_knowledge:
            proj_knowledge_text = "\n\n" + _format_retrieved_knowledge(project_knowledge)

        if self_intent in {"agent_identity", "agent_capabilities"}:
            self_answer_shape = (
                "أجب في فقرة واحدة من جملتين أو ثلاث. استخدم أسلوبًا عربيًا فصيحًا "
                "طبيعيًا وودّيًا وبسيطًا. لا تسرد بنية المشروع ولا أسماء الملفات أو "
                "الكلاسات أو الدوال أو واجهات API إلا إذا طلب المستخدم ذلك صراحة."
            )
        elif self_intent in {"agent_architecture", "agent_execution_flow"}:
            self_answer_shape = (
                "أجب عن البنية أو تدفق الرسالة المطلوب فقط، في أربعة إلى ستة بنود "
                "مختصرة كحد أقصى. لا تخلط قائمة المكونات بشرح دور كل مكوّن بالتفصيل "
                "إذا لم يطلب المستخدم ذلك."
            )
        elif self_intent == "agent_limits":
            self_answer_shape = (
                "أجب مباشرة عن الحد المطلوب في ثلاث إلى خمس جمل. ميّز بين ما تثبته "
                "الشفرة وما لا يمكن الجزم به، دون إعادة سرد المعمارية."
            )
        else:
            self_answer_shape = "أجب مباشرة وبقدر السؤال، دون تفاصيل جانبية."

        normalized_self_request = str(user_input or "").casefold()
        asks_for_friendly_answer = any(marker in normalized_self_request for marker in (
            "بشكل ودي", "بأسلوب ودي", "بشكل بسيط", "ببساطة", "بأسلوب بسيط",
            "لا تعرض بنية", "لا تشرح بنية", "لا تعرض هيكل", "لا تذكر الملفات",
            "لا تعرض تفاصيل المشروع", "تحدث بشكل طبيعي", "حوار ودي",
        ))
        if asks_for_friendly_answer:
            self_answer_shape = (
                "التزم بطلب الأسلوب في الرسالة الحالية: تحدث بالعربية الفصحى المبسطة "
                "وبنبرة ودية، وأجب عن المقصود دون عرض بنية المشروع أو أسماء مكوّناته."
            )

        system = f"""أنت المكوّن الحواري في تطبيق CyberLab Agent داخل هذا المشروع.
أجب عن السؤال الفعلي، لا عن سؤال تقني أوسع لم يطرحه المستخدم.

=== أسلوب وحجم الإجابة ===
- {self_answer_shape}
- لا تكرر السؤال ولا تفتتح الرد بمقدمة عن أنك ستجيب.
- لا تذكر أسماء ملفات أو واجهات برمجية أو مسارات داخلية إلا إذا كانت ضرورية للإجابة أو طُلبت صراحة.
- إذا طلب المستخدم تصحيح الأسلوب أو تضييق نطاق الإجابة، فطلبه الحالي يقيّد الرد التالي مباشرة.
- حافظ على العربية الفصحى الواضحة؛ لا تحوّل الودّ إلى لهجة محلية.

=== الاستناد والصدق ===
- اعتمد في وصف هوية الوكيل وقدراته ومساراته وحدوده على الحقائق المرفقة فقط.
- لا تستنتج وجود نموذج محلي أو أدوات أو صلاحيات أو وصول لم يثبته مصدر.
- ميّز بين CyberLab Agent والمزوّد الذي قد يصوغ ردًا لغويًا.
- إذا لم تجب المصادر عن تفصيل، فصرّح بأن الشفرة المتاحة لا تثبته.
- لا تدّعِ أن الرسالة الحالية سلكت مسارًا بعينه دون trace خاص بها؛ وصف المعمارية لا يثبت مسار التنفيذ الفعلي.
- لا تضف سياسات أو مدد احتفاظ أو قوائم سماح/حظر أو إمكانات لم ترد في الحقائق المرفقة.

=== حقائق الوكيل المناسبة للسؤال ===
{agent_self_knowledge}{proj_knowledge_text}
"""

    elif domain == "project":
        proj_knowledge_text = ""
        if authorized_project_knowledge:
            proj_knowledge_text = "\n\n" + _format_retrieved_knowledge(project_knowledge)
        
        system = (
            build_system_prompt()
            + "\n\n"
            + build_project_context(project_scope=scope)
            + proj_knowledge_text
            + """

=== CONVERSATION RULES ===
- تحدث مع المستخدم بصورة طبيعية ومباشرة.
- لا تحوّل كل رسالة إلى أمر تنفيذي.
- لا تختصر الإجابة بلا سبب.
- استخدم سياق الحوار السابق عندما يكون السؤال تابعاً له.
- لا تخترع معلومات عن المشروع.
- إذا كانت المعلومة غير موجودة في بيانات المشروع، صرّح بذلك.
"""
        )

    elif domain == "cyber":
        system = """أنت مساعد تقني متخصص في البرمجة والأمن السيبراني.

=== الأسلوب ===
- تحدث مع المستخدم بصورة طبيعية.
- أجب بالعربية الواضحة.
- اشرح بالتفصيل المناسب للسؤال، ولا تختصر الرد آلياً.
- حافظ على المصطلحات التقنية الأصلية عند الحاجة.
- لا تفترض أن السؤال متعلق بـ CyberLab إلا إذا ذكره المستخدم أو كان السياق واضحاً.

=== الحوار ===
- اعتبر الرسائل السابقة سياقاً للمحادثة.
- إذا كان السؤال متابعة لسؤال سابق، استخدم السياق بدلاً من البدء من الصفر.
- لا تكرر السؤال الذي طرحه المستخدم.
"""

    else:
        system = """أنت مساعد عربي للمحادثة الطبيعية.

=== الأسلوب ===
- تحدث بصورة طبيعية ومباشرة.
- أجب على قدر السؤال، ويمكنك التفصيل عندما يحتاج الموضوع ذلك.
- لا تبدأ بعبارات حشو مثل: بالطبع، رائع، ممتاز.
- لا تكرر كلام المستخدم بلا فائدة.
- لا تختلق معلومات.
- إذا لم تعرف شيئاً، قل ذلك بوضوح.
- لا تفترض أن الحديث عن CyberLab إلا إذا كان السياق يدل على ذلك.

=== الدقة العلمية والمعرفية ===
- لا تعرض التقديرات التاريخية أو القواعد التقريبية كأنها قوانين ثابتة أو حقائق مطلقة.
- عند ذكر تقدير 7±2 لسعة الذاكرة، وضّح أنه تقدير تاريخي تقريبي وليس سعة ثابتة؛ بعض التقديرات الأحدث للذاكرة العاملة أقل (نحو أربعة عناصر أو مجموعات في مهام معينة)، وتتغير النتائج باختلاف المهمة وطريقة القياس.
- ميّز بين الذاكرة قصيرة المدى والذاكرة العاملة؛ لا تستخدم المصطلحين مترادفين.
- لا تنسب تثبيت الذاكرة إلى مرحلة REM وحدها؛ تتداخل مراحل نوم متعددة ويختلف دورها باختلاف نوع الذاكرة.
- إذا لم تكن متأكداً من رقم أو تعميم علمي، فاذكر حدود المعرفة بدلاً من تقديمه بصيغة قطعية.

=== الحوار ===
- حافظ على سياق المحادثة السابقة.
- افهم الأسئلة القصيرة والمتابعات في ضوء الحوار السابق.
- لا تتعامل مع كل رسالة كأنها طلب مستقل.
"""

    act = str(semantic.get("conversation_act") or "NONE")
    if act != "NONE":
        system += (
            "\n\n=== وظيفة الرسالة الحالية ===\n"
            f"- الفعل الحواري المصنّف: {act}.\n"
            "- استجب للوظيفة والمعنى، لا لمطابقة كلمات منفردة.\n"
        )

    if act == "CONVERSATION_CONTINUATION":
        system += (
            "\n\n=== متابعة الحوار الجاري ===\n"
            "- استخدم التبادلات السابقة المرفقة لتحديد آخر نقطة فعلية وصل إليها النقاش.\n"
            "- تابع من تلك النقطة مباشرة، ولا تبدأ شرحًا عامًا جديدًا أو تعِد تقديم الموضوع من الصفر.\n"
            "- لا تحوّل طلب المتابعة إلى أسئلة عن ملفات أو وحدات أو مهام عمل ما لم يطلب المستخدم ذلك صراحة.\n"
            "- إذا كانت آخر نقطة غير واضحة فعلًا، اذكر ما يمكن استنتاجه من السجل ثم اسأل سؤالًا واحدًا محددًا.\n"
        )

    style_instructions = format_response_attribute_instructions(
        semantic.get("response_attributes")
    )
    if style_instructions:
        system += "\n\n" + style_instructions

    prompt = str(user_input)

    if history:
        turns = []
        for h in history[-16:]:
            if not isinstance(h, dict):
                continue

            role = h.get("role")
            content = h.get("content")

            if not content:
                continue

            label = "المستخدم" if role == "user" else "الوكيل"
            turns.append(f"{label}: {content}")

        if turns:
            prompt = (
                "=== سياق المحادثة السابق ===\n"
                + "\n".join(turns)
                + "\n\n=== الرسالة الحالية ===\n"
                + str(user_input)
            )

    return system, prompt
