# CyberLab Agent v5.9.8.B
# awareness/knowledge_retriever.py
# Question-Driven Retrieval for Project Knowledge

from __future__ import annotations

import ast
import os
import re
from typing import Any, Dict, List, Optional

from lab_v4_dev.awareness.project_knowledge import (
    build_project_knowledge,
    ProjectKnowledgeModel,
    ConfidenceLevel,
)


class ProjectScope:
    """Deterministic scope labels used before current-project retrieval."""

    CURRENT_PROJECT = "CURRENT_PROJECT"
    EXTERNAL_PROJECT = "EXTERNAL_PROJECT"
    GENERIC_PROJECT = "GENERIC_PROJECT"
    HISTORICAL_PROJECT = "HISTORICAL_PROJECT"
    UNKNOWN = "UNKNOWN"


_QUESTION_PARTICLES = {
    "هل", "هو", "هي", "ما", "ماذا", "كيف", "اين", "أين", "لماذا",
    "الملف", "ملف", "موجود", "فعلا", "فعلًا", "من", "في", "عن",
}
_FILE_PATH_RE = re.compile(
    r"(?<![\w.-])(?:[A-Za-z0-9_~.-]+/)+[A-Za-z0-9_~.-]+(?:\.[A-Za-z0-9_-]+)?"
    r"|(?<![\w.-])[A-Za-z0-9_~.-]+\.(?:py|js|ts|tsx|jsx|json|yaml|yml|md|txt|sh|html|css|sql)"
    r"(?![\w.-])",
)


def normalize_project_question(question: str) -> str:
    """Normalize question punctuation without destroying file path syntax."""
    text = str(question or "")
    text = text.replace("؟", " ").replace("?", " ")
    text = re.sub(r"[،؛:!]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def extract_file_paths(question: str) -> List[str]:
    """Extract canonical file paths and strip only trailing punctuation."""
    paths = []
    for match in _FILE_PATH_RE.finditer(normalize_project_question(question)):
        value = match.group(0).strip(".,،؛:!?؟()[]{}\"'")
        if value and value not in paths:
            paths.append(value)
    return paths


def resolve_project_scope(question: str, intent: str | None = None) -> str:
    """Resolve whether a question authorizes current-project knowledge.

    This is deliberately local and conservative.  The word ``project`` by
    itself is not evidence that the user means CyberLab Agent.
    """
    q = normalize_project_question(question).lower()
    if not q:
        return ProjectScope.UNKNOWN

    historical_markers = (
        "سابق", "سابقا", "سابقًا", "قديم", "النسخة القديمة", "نسخة قديمة",
        "ما الذي تغير", "تاريخ", "historical", "legacy", "archive", "archived",
    )
    external_markers = (
        "غير مشروعنا", "مشروع اخر", "مشروع آخر", "مشروع خارجي",
        "مشروع خارج", "مشاريع خارجية", "المشاريع الخارجية",
        "مشروعات خارجية", "مشروع مستقل", "مشروعي المستقل",
        "مشروع جديد", "مشروعي الجديد", "مشروع إدارة المهام",
        "مشروع ادارة المهام", "إدارة المهام اليومية", "ادارة المهام اليومية",
        "خارج cyberlab", "المشروع الموجود عندي", "مشروع في الفضاء",
        "مشروع خارج الكرة", "مشروع وهمي", "مشروع عالمي",
        "external project", "another project", "outside cyberlab",
    )
    generic_markers = (
        "ما هو المشروع الجيد", "ما هو المشروع", "ما هي مراحل تطوير المشروع",
        "مراحل تطوير مشروع", "إدارة مشروع", "ادارة مشروع",
        "العمل على مشروع بشكل صحيح", "العمل على مشروع",
        "كيف تعمل على مشروع بشكل صحيح", "كيف أعمل على مشروع",
        "كيف اعمل على مشروع", "كيف يمكنك العمل على مشروع بشكل صحيح",
        "كيف تعمل على مشروع بشكل صحيح",
    )
    current_markers = (
        "cyberlab", "cyberlab-agent", "cyberlab agent", "مشروعنا الحالي",
        "المشروع الحالي", "conversationmanager", "conversation_manager",
        "intentparser", "intent_parser", "orchestrator", "eventloop",
        "event_loop", "run.py", "كيف تعالج رسالتي",
        "كيف تنتقل الطلبات داخل",
    )

    project_intents = {
        "project_scan", "project_map", "project_purpose", "project_report",
        "progress_report", "remaining_work", "architecture", "modules",
        "execution_flow", "dependency_map", "file_impact", "compare_files",
    }

    if any(marker in q for marker in historical_markers):
        return ProjectScope.HISTORICAL_PROJECT
    if any(marker in q for marker in external_markers):
        return ProjectScope.EXTERNAL_PROJECT
    if any(marker in q for marker in generic_markers):
        return ProjectScope.GENERIC_PROJECT
    if any(marker in q for marker in current_markers) or any(marker in q for marker in (
        "هذا المشروع", "المشروع الحالي", "هذا النظام", "النظام الحالي",
    )):
        return ProjectScope.CURRENT_PROJECT
    if extract_file_paths(q):
        return ProjectScope.CURRENT_PROJECT
    # An operational project intent describes the requested action, not
    # ownership of the project. Only explicit current-project evidence above
    # may authorize the current repository snapshot.
    return ProjectScope.UNKNOWN


class QuestionClassifier:
    """Classify questions to determine retrieval strategy."""
    
    ARCHITECTURE_MARKERS = {
        "بنية", "معمارية", "هيكل", "طبقة", "طبقات", "مكون", "مكونات",
        "architecture", "layers", "structure", "components",
    }
    
    RELATIONSHIP_MARKERS = {
        "علاقة", "ارتباط", "يستدعي", "يستورد", "استيراد", "يرتبط",
        "related", "relationship", "call", "import", "depends",
    }
    
    EXECUTION_MARKERS = {
        "مسار", "تسلسل", "كيف", "تنتقل", "تنتقل", "رسالة", "تدفق",
        "flow", "path", "how", "sequence", "process", "execution",
    }
    
    FILE_MARKERS = {
        "ملف", "مجلد", "موقع", "path", "file", "directory", "location",
    }
    
    CAPABILITY_MARKERS = {
        "قدرات", "قادر", "يستطيع", "ممكن", "capabilities", "can", "able",
    }
    COMPARISON_MARKERS = {
        "ما الفرق", "الفرق بين", "قارن", "مقارنة", "compare", "difference",
    }
    COMPONENT_MARKERS = {
        "دور", "وظيفة", "مسؤولية", "مكون", "مكوّن", "component", "role",
    }
    MEMORY_MARKERS = {
        "ذاكرة", "الذاكرة", "ذاكره", "الذاكره", "ذاكرات", "الذاكرات",
        "ذواكر", "الذواكر", "memory", "memories",
    }
    OPINION_MARKERS = {
        "ما رأيك", "ما رايك", "كيف ترى", "كيف تنظر", "تقييمك",
        "تقييم", "بكل حيادية", "بكل حياديه", "رأيك الخاص", "رايك الخاص",
    }
    
    @classmethod
    def classify(cls, question: str) -> str:
        """Classify a question to determine retrieval approach."""
        q = normalize_project_question(question).lower()
        if any(m in q for m in cls.MEMORY_MARKERS):
            return "memory"
        if any(m in q for m in cls.COMPARISON_MARKERS):
            return "component"
        if any(m in q for m in cls.COMPONENT_MARKERS):
            return "component"
        if any(m in q for m in cls.ARCHITECTURE_MARKERS):
            return "architecture"
        if any(m in q for m in cls.RELATIONSHIP_MARKERS):
            return "relationship"
        if any(m in q for m in cls.OPINION_MARKERS):
            return "opinion"
        if any(m in q for m in cls.EXECUTION_MARKERS):
            return "execution"
        if any(m in q for m in cls.FILE_MARKERS):
            return "file"
        if any(m in q for m in cls.CAPABILITY_MARKERS):
            return "capability"
        
        return "general"


class KnowledgeRetriever:
    """Retrieve relevant project knowledge based on question."""
    
    def __init__(self, model: Optional[ProjectKnowledgeModel] = None):
        self.model = model or build_project_knowledge()
    
    def retrieve(
        self,
        question: str,
        *,
        authorized_current_project: bool = False,
        evidence_scope: str = "none",
    ) -> Dict[str, Any]:
        """Retrieve project facts only inside an explicitly resolved scope.

        A previously established project-dialogue branch may authorize an
        otherwise ambiguous follow-up, but it must never override evidence
        that the current question is generic, external, or historical.
        """
        scope = resolve_project_scope(question)
        if scope == ProjectScope.UNKNOWN and authorized_current_project:
            scope = ProjectScope.CURRENT_PROJECT
        question_type = QuestionClassifier.classify(question)
        if scope != ProjectScope.CURRENT_PROJECT:
            # Capability/history questions may read the shared operation ledger,
            # but never inherit the current project's source snapshot.
            if question_type == "capability" and evidence_scope in {"project_state", "work_state"}:
                result = self._retrieve_capability(question)
                result["project_scope"] = scope
                result["current_project_knowledge"] = False
                result["provenance"]["scope"] = "capability_history_only"
                return result
            return self._scope_safe_result(scope)

        
        if question_type == "memory":
            result = self._retrieve_memory(question)
        elif question_type == "opinion":
            result = self._retrieve_opinion(question)
        elif question_type == "architecture":
            result = self._retrieve_architecture(question)
        elif question_type == "component":
            result = self._retrieve_component(question)
        elif question_type == "relationship":
            result = self._retrieve_relationship(question)
        elif question_type == "execution":
            result = self._retrieve_execution(question)
        elif question_type == "file":
            result = self._retrieve_file(question)
        elif question_type == "capability":
            result = self._retrieve_capability(question)
        else:
            result = self._retrieve_general(question)
        result["project_scope"] = scope
        result["current_project_knowledge"] = True
        return result

    @staticmethod
    def _scope_safe_result(scope: str) -> Dict[str, Any]:
        """Return scope evidence without exposing current-project metadata."""
        recommendation = {
            ProjectScope.EXTERNAL_PROJECT: (
                "تم تحديد مشروع خارجي؛ لا توجد بيانات مشروع خارجي محدد في هذا السياق."
            ),
            ProjectScope.GENERIC_PROJECT: (
                "السؤال عام عن المشاريع؛ أجب معرفة عامة دون استبداله بمشروع CyberLab."
            ),
            ProjectScope.HISTORICAL_PROJECT: (
                "السؤال تاريخي؛ لا تُعرض المعرفة الحالية ما لم يوجد استرجاع تاريخي صريح."
            ),
            ProjectScope.UNKNOWN: (
                "نطاق المشروع غير مؤكد؛ لا تفترض أن المقصود هو CyberLab."
            ),
        }[scope]
        return {
            "type": "scope_only",
            "project_scope": scope,
            "current_project_knowledge": False,
            "provenance": {
                "source": "local project-scope resolution",
                "confidence": ConfidenceLevel.STATIC_VERIFIED,
                "evidence": "deterministic lexical scope gate",
            },
            "recommendation": recommendation,
        }
    
    def _extract_identifiers(self, text: str) -> List[str]:
        """Extract potential component/file names from text."""
        identifiers = list(extract_file_paths(text))
        
        # CamelCase or snake_case names
        words = re.findall(r'(?<![A-Za-z0-9_])[A-Za-z_][A-Za-z0-9_]*', normalize_project_question(text))
        generic = {
            "agent", "cyberlab", "current", "project", "component", "components",
            "what", "which", "how", "role", "difference", "compare",
        }
        for word in words:
            if (
                len(word) > 3
                and word.casefold() not in _QUESTION_PARTICLES
                and word.casefold() not in generic
            ):
                identifiers.append(word.lower())
        return list(dict.fromkeys(identifiers))
    
    def _retrieve_opinion(self, question: str) -> Dict[str, Any]:
        """Collect a compact, source-backed snapshot for neutral project evaluation."""
        preferred_paths = (
            "run.py",
            "lab_v4_dev/core/agent.py",
            "lab_v4_dev/conversation/conversation_manager.py",
            "lab_v4_dev/core/orchestrator.py",
            "lab_v4_dev/core/contracts.py",
            "lab_v4_dev/conversation/dialogue_memory.py",
            "lab_v4_dev/memory/session_state.py",
            "lab_v4_dev/memory/conversation_archive.py",
            "lab_v4_dev/memory/evidence_retriever.py",
            "lab_v4_dev/llm/gateway.py",
        )
        components = []
        for path in preferred_paths:
            entity = self.model.get_entity_by_path(path)
            if entity is None:
                continue
            components.append({
                "name": entity.name,
                "path": entity.path,
                "layer": entity.layer,
                "classes": entity.metadata.get("classes", []),
                "functions": entity.metadata.get("functions", []),
            })
        return {
            "type": "opinion",
            "project_name": self.model.project_name,
            "total_entities": len(self.model.entities),
            "layers": list(self.model.layers.keys()),
            "entry_points": list(self.model.entry_points),
            "components": components,
            "evidence_count": len(components),
            "provenance": {
                "source": "project knowledge model",
                "confidence": ConfidenceLevel.STATIC_VERIFIED,
                "evidence": "static source inventory and AST symbols",
            },
            "recommendation": (
                "قدّم تقييماً متوازناً يميز بين الحقائق البنيوية والاستنتاجات. "
                "لا تدّعِ نجاحاً تشغيلياً أو جودة سلوكية لا تثبتها بيانات المصدر."
            ),
        }

    def _retrieve_memory(self, question: str) -> Dict[str, Any]:
        """Retrieve source-backed memory components instead of generic project facts."""
        memory_path_markers = (
            "lab_v4_dev/memory/",
            "lab_v4_dev/conversation/dialogue_memory.py",
            "lab_v4_dev/conversation/conversation_manager.py",
            "lab_v4_dev/awareness/knowledge_retriever.py",
            "lab_v4_dev/awareness/project_knowledge.py",
            "lab_v4_dev/awareness/project_memory.py",
            "lab_v4_dev/context/context_store.py",
        )
        retrieval_markers = (
            "استرجاع", "استرجع", "استعادة", "بحث", "ابحث", "قراءة",
            "retrieval", "retrieve", "search",
        )
        persistence_markers = (
            "حفظ", "احفظ", "تخزين", "تسجيل", "كتابة", "تحديث",
            "persistence", "persist", "save", "write",
        )
        normalized = normalize_project_question(question).casefold()
        if any(marker in normalized for marker in retrieval_markers):
            memory_focus = "retrieval"
        elif any(marker in normalized for marker in persistence_markers):
            memory_focus = "persistence"
        else:
            memory_focus = "architecture"

        components = []
        for entity_id, entity in self.model.entities.items():
            path = str(entity.path or "").replace("\\", "/").casefold()
            if not any(marker in path for marker in memory_path_markers):
                continue
            if memory_focus == "retrieval" and not any(token in path for token in (
                "evidence_retriever", "dialogue_knowledge", "session_state",
                "conversation_archive", "knowledge_retriever",
            )):
                continue
            if memory_focus == "persistence" and not any(token in path for token in (
                "conversation_archive", "session_state", "store.py", "db.py",
                "dialogue_memory", "personal_memory",
            )):
                continue
            relationships = [
                {
                    "type": relationship.type,
                    "path": (
                        self.model.entities[relationship.to_entity].path
                        if relationship.to_entity in self.model.entities
                        else relationship.to_entity
                    ),
                    "evidence": (
                        relationship.provenance.evidence
                        if relationship.provenance
                        else "relationship in project model"
                    ),
                }
                for relationship in self.model.relationships
                if relationship.from_entity == entity_id
                or relationship.to_entity == entity_id
            ]
            components.append({
                "name": entity.name,
                "path": entity.path,
                "layer": entity.layer,
                "classes": entity.metadata.get("classes", []),
                "functions": entity.metadata.get("functions", []),
                "imports": entity.metadata.get("imports", []),
                "relationships": relationships,
            })
        components.sort(key=lambda item: item["path"])
        return {
            "type": "memory",
            "memory_focus": memory_focus,
            "components": components[:16],
            "evidence_count": len(components),
            "provenance": {
                "source": "project knowledge model",
                "confidence": ConfidenceLevel.STATIC_VERIFIED,
                "evidence": "static source paths, AST functions/classes, and relationship graph",
            },
            "recommendation": (
                "اشرح أنظمة الذاكرة بالاستناد إلى الملفات والدوال المعروضة فقط. "
                "ميّز بين الحوار الحي والجلسات المحفوظة والتخزين الدائم وفهرسة المعرفة. "
                "إذا كانت قائمة الأدلة فارغة فصرّح بذلك ولا تستبدلها بشرح RAM أو حاوية عامة."
            ),
        }

    def _retrieve_architecture(self, question: str) -> Dict[str, Any]:
        """Retrieve architecture-related knowledge."""
        return {
            "type": "architecture",
            "layers": list(self.model.layers.keys()),
            "layer_descriptions": self.model.layers,
            "entry_points": self.model.entry_points,
            "total_entities": len(self.model.entities),
            "provenance": {
                "source": "project knowledge model",
                "confidence": ConfidenceLevel.STATIC_VERIFIED,
                "evidence": "static source analysis",
            },
            "recommendation": (
                "استخدم معلومات الطبقات والمكونات للإجابة عن سؤال البنية المعمارية. "
                "لا تخترع طبقات غير موجودة."
            ),
        }

    def _retrieve_component(self, question: str) -> Dict[str, Any]:
        """Return source-backed facts for named components and their edges."""
        identifiers = self._extract_identifiers(question)
        matched = []
        seen = set()
        normalize_id = lambda value: str(value).lower().replace("_", "").replace("-", "")
        normalized_identifiers = {normalize_id(item) for item in identifiers}
        for entity_id, entity in self.model.entities.items():
            file_name = os.path.splitext(os.path.basename(entity.path))[0]
            file_aliases = {normalize_id(file_name), normalize_id(entity.name)}
            class_aliases = {
                normalize_id(item) for item in entity.metadata.get("classes", [])
            }
            function_aliases = {
                normalize_id(item) for item in entity.metadata.get("functions", [])
            }
            exact_file = bool(normalized_identifiers & file_aliases)
            exact_class = bool(normalized_identifiers & class_aliases)
            exact_function = bool(normalized_identifiers & function_aliases)
            if not (exact_file or exact_class or exact_function):
                continue
            if entity_id in seen:
                continue
            seen.add(entity_id)
            relationships = [
                {
                    "type": relationship.type,
                    "path": (
                        self.model.entities[relationship.to_entity].path
                        if relationship.to_entity in self.model.entities
                        else relationship.to_entity
                    ),
                    "evidence": (
                        relationship.provenance.evidence
                        if relationship.provenance
                        else "relationship in project model"
                    ),
                }
                for relationship in self.model.relationships
                if relationship.from_entity == entity_id
                or relationship.to_entity == entity_id
            ]
            matched.append({
                "name": entity.name,
                "path": entity.path,
                "layer": entity.layer,
                "functions": entity.metadata.get("functions", []),
                "classes": entity.metadata.get("classes", []),
                "imports": entity.metadata.get("imports", []),
                "calls": entity.metadata.get("calls", []),
                "relationships": relationships,
                "related_to": [item["path"] for item in relationships],
                "match_kind": (
                    "file" if exact_file else "class" if exact_class else "function"
                ),
                "relevance": 3 if exact_file else 2 if exact_class else 1,
            })
        matched.sort(key=lambda item: (-item["relevance"], item["path"]))
        return {
            "type": "component",
            "components": matched[:8],
            "evidence_count": len(matched),
            "provenance": {
                "source": "project knowledge model",
                "confidence": ConfidenceLevel.STATIC_VERIFIED,
                "evidence": "static AST metadata and relationship graph",
            },
            "recommendation": (
                "أجب فقط بما تثبته الملفات والدوال والاستيرادات والعلاقات. "
                "إذا لم يوجد مكوّن مطابق، صرّح بأن الدليل غير كافٍ."
            ),
        }
    
    def _retrieve_relationship(self, question: str) -> Dict[str, Any]:
        """Retrieve relationship-related knowledge."""
        identifiers = self._extract_identifiers(question)
        relationships = []
        
        for entity_id, entity in self.model.entities.items():
            for identifier in identifiers:
                if identifier in entity.path.lower() or identifier in entity.name.lower():
                    related = self.model.get_related_entities(entity_id)
                    relationships.append({
                        "entity": entity.path,
                        "related_to": [e.path for e in related],
                        "relationship_count": len(entity.relationships),
                    })
        
        return {
            "type": "relationship",
            "relationships_found": relationships,
            "total_relationships": len(self.model.relationships),
            "provenance": {
                "source": "project knowledge model",
                "confidence": ConfidenceLevel.STATIC_VERIFIED,
                "evidence": "import/call analysis",
            },
            "recommendation": (
                "استخدم العلاقات المستخرجة مباشرة من الكود. "
                "ميّز بين import و call و routing relationships."
            ),
        }
    
    def _retrieve_execution(self, question: str) -> Dict[str, Any]:
        """Retrieve execution flow knowledge."""
        execution_entities = []
        
        # Identify execution-related components
        key_patterns = [
            "conversation_manager",
            "intent_parser",
            "orchestrator",
            "event_loop",
            "executor",
        ]
        
        for entity in self.model.entities.values():
            if any(pattern in entity.path.lower() for pattern in key_patterns):
                execution_entities.append({
                    "path": entity.path,
                    "functions": entity.metadata.get("functions", [])[:5],
                    "imports": entity.metadata.get("imports", [])[:5],
                })
        
        return {
            "type": "execution",
            "execution_components": execution_entities,
            "entry_points": self.model.entry_points,
            "provenance": {
                "source": "project knowledge model",
                "confidence": ConfidenceLevel.STATIC_VERIFIED,
                "evidence": "component classification and relationship analysis",
            },
            "recommendation": (
                "استخدم مسارات المكونات وعلاقاتها لشرح سير تنفيذ الرسالة. "
                "لا تدّعِ runtime trace دون دليل."
            ),
        }
    
    def _retrieve_file(self, question: str) -> Dict[str, Any]:
        """Retrieve file/module-specific knowledge."""
        identifiers = self._extract_identifiers(question)
        explicit_paths = [path.lower() for path in extract_file_paths(question)]
        matching_files = []
        
        for entity in self.model.entities.values():
            entity_path = str(entity.path).replace("\\", "/").lower()
            if explicit_paths and not any(
                entity_path.endswith(path) or entity_path == path
                for path in explicit_paths
            ):
                continue
            for identifier in identifiers:
                if identifier.replace("\\", "/").lower() in entity_path:
                    matching_files.append({
                        "path": entity.path,
                        "layer": entity.layer,
                        "functions": entity.metadata.get("functions", []),
                        "classes": entity.metadata.get("classes", []),
                        "imports": entity.metadata.get("imports", [])[:3],
                        "size": entity.metadata.get("size", 0),
                    })
                    break
        
        return {
            "type": "file",
            "matching_files": matching_files,
            "provenance": {
                "source": "project knowledge model",
                "confidence": ConfidenceLevel.STATIC_VERIFIED,
                "evidence": "static file analysis",
            },
            "recommendation": (
                "استخدم معلومات الملف المستخرجة من التحليل الثابت. "
                "لا تخترع دوال أو فئات غير موجودة فعلاً."
            ),
        }
    
    def _retrieve_capability(self, question: str) -> Dict[str, Any]:
        """Combine source-backed handlers with observed runtime operations."""
        intent_files = [entity for entity in self.model.entities.values() if "intent" in entity.path.lower()]
        orchestrator_files = [entity for entity in self.model.entities.values() if "orchestrator" in entity.path.lower()]

        implemented_intents = []
        try:
            source_path = os.path.realpath(os.path.join(
                os.path.dirname(__file__), "..", "core", "orchestrator.py"
            ))
            with open(source_path, "r", encoding="utf-8") as source_file:
                tree = ast.parse(source_file.read(), filename=source_path)
            implemented_intents = sorted({
                node.attr for node in ast.walk(tree)
                if isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "Intent"
            })
        except (OSError, SyntaxError):
            implemented_intents = []

        registered_intents = set()
        try:
            from lab_v4_dev.core.orchestrator_handlers.dispatch import registered_intents as get_registered_intents
            registered_intents = {
                str(getattr(value, "name", value)).upper()
                for value in get_registered_intents()
            }
        except Exception:
            registered_intents = set()
        implemented_intents = sorted(set(implemented_intents) | registered_intents)

        operation_names = (
            "READ_FILE", "PROJECT_SCAN", "READ_EXTERNAL_PROJECT",
            "SWITCH_PROJECT", "RETURN_BASE_PROJECT", "MODIFY_CODE",
            "RUN_TESTS", "TEST_PROJECT",
        )
        supported_operations = [
            {
                "intent": name,
                "handler_source": ("lab_v4_dev/core/orchestrator_handlers/dispatch.py" if name in registered_intents else "lab_v4_dev/core/orchestrator.py"),
                "evidence_type": "source_handler_reference",
                "confidence": ConfidenceLevel.STATIC_VERIFIED,
            }
            for name in operation_names if name in implemented_intents
        ]

        observed_operations = []
        try:
            from lab_v4_dev.core.audit import get_events
            for event in get_events(limit=100):
                event_name = str(event.get("event") or "")
                if not event_name.startswith(("project.", "project_knowledge.", "safe_pipeline.")):
                    continue
                context = event.get("context") if isinstance(event.get("context"), dict) else {}
                details = event.get("details") if isinstance(event.get("details"), dict) else {}
                observed_operations.append({
                    "event": event_name,
                    "timestamp": event.get("timestamp"),
                    "source": event.get("source"),
                    "project_root": context.get("project_root") or context.get("root"),
                    "file_path": context.get("file_path") or context.get("file"),
                    "details": details,
                    "confidence": ConfidenceLevel.RUNTIME_VERIFIED,
                })
        except Exception:
            observed_operations = []

        return {
            "type": "capability",
            "intent_handling": {
                "files": [entity.path for entity in intent_files],
                "functions": sum([entity.metadata.get("functions", []) for entity in intent_files], [])[:10],
                "implemented_intents": implemented_intents,
            },
            "execution_capability": {
                "files": [entity.path for entity in orchestrator_files],
                "functions": sum([entity.metadata.get("functions", []) for entity in orchestrator_files], [])[:10],
            },
            "supported_project_operations": supported_operations,
            "observed_operations": observed_operations[:20],
            "observed_operation_count": len(observed_operations),
            "provenance": {
                "source": "Orchestrator AST, Dispatcher registry, and shared persistent audit journal",
                "confidence": ConfidenceLevel.STATIC_VERIFIED,
                "evidence": "Legacy Intent references and registered Dispatcher handlers; observed operations are separately marked runtime_verified.",
            },
            "recommendation": (
                "ميّز بين العملية المدعومة في الشفرة والعملية التي يثبت سجل التشغيل "
                "أنها نُفذت. لا تعتبر وجود Intent أو ملف وحده دليلًا على نجاح التنفيذ."
            ),
        }
    
    def _retrieve_general(self, question: str) -> Dict[str, Any]:
        """General retrieval for unclassified questions."""
        return {
            "type": "general",
            "total_files": len(self.model.entities),
            "layers": list(self.model.layers.keys()),
            "entry_points": self.model.entry_points,
            "provenance": {
                "source": "project knowledge model",
                "confidence": ConfidenceLevel.STATIC_VERIFIED,
                "evidence": "general project scan",
            },
            "recommendation": (
                "استخدم معلومات المشروع العامة للإجابة. "
                "أضف قيودًا عند عدم التأكد من تفاصيل محددة."
            ),
        }


def retrieve_for_question(
    question: str,
    *,
    authorized_current_project: bool = False,
    evidence_scope: str = "none",
) -> Dict[str, Any]:
    """Convenience entry point with an optional, caller-authorized project scope."""
    retriever = KnowledgeRetriever()
    if authorized_current_project:
        return retriever.retrieve(
            question,
            authorized_current_project=True,
            evidence_scope=evidence_scope,
        )
    return retriever.retrieve(question, evidence_scope=evidence_scope)
