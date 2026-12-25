"""Deterministic, local-only source summaries based on Python AST and text diffs."""

import ast
import difflib
from pathlib import Path


def inspect_source(source: str, path: str = "") -> dict:
    text = str(source or "")
    lines = text.splitlines()
    result = {
        "path": str(path or ""),
        "line_count": len(lines),
        "imports": [],
        "functions": [],
        "classes": [],
        "constants": [],
        "module_doc": "",
        "has_main_guard": False,
        "syntax_error": None,
    }
    if not str(path or "").lower().endswith(".py"):
        return result
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        result["syntax_error"] = f"{exc.msg} (line {exc.lineno})"
        return result

    result["module_doc"] = ast.get_docstring(tree) or ""
    imports = set()
    functions = []
    classes = []
    constants = []

    for node in tree.body:
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            imports.add("." * int(node.level or 0) + module)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = [
                item.arg
                for item in (
                    list(node.args.posonlyargs)
                    + list(node.args.args)
                    + list(node.args.kwonlyargs)
                )
            ]
            if node.args.vararg:
                args.append("*" + node.args.vararg.arg)
            if node.args.kwarg:
                args.append("**" + node.args.kwarg.arg)
            functions.append({
                "name": node.name,
                "args": args,
                "doc": ast.get_docstring(node) or "",
            })
        elif isinstance(node, ast.ClassDef):
            methods = [
                child.name for child in node.body
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
            ]
            classes.append({
                "name": node.name,
                "methods": methods,
                "doc": ast.get_docstring(node) or "",
            })
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    constants.append(target.id)
        elif isinstance(node, ast.If):
            try:
                is_main = (
                    isinstance(node.test, ast.Compare)
                    and isinstance(node.test.left, ast.Name)
                    and node.test.left.id == "__name__"
                    and any(
                        isinstance(part, ast.Constant) and part.value == "__main__"
                        for part in node.test.comparators
                    )
                )
                result["has_main_guard"] = result["has_main_guard"] or is_main
            except Exception:
                pass

    result["imports"] = sorted(imports)
    result["functions"] = functions
    result["classes"] = classes
    result["constants"] = sorted(set(constants))
    return result


def summarize_source(source: str, path: str = "") -> str:
    facts = inspect_source(source, path)
    lines = [
        "ملخص محلي ثابت مستخرج من بنية الملف؛ لم يُنفّذ الملف ولم يُستخدم مزوّد خارجي.",
        f"المسار: {facts['path'] or 'غير محدد'}",
        f"عدد الأسطر: {facts['line_count']}",
    ]
    if facts["syntax_error"]:
        lines.append(f"تعذر تحليل البنية بسبب خطأ صياغة: {facts['syntax_error']}")
        return "\n".join(lines)
    if facts["module_doc"]:
        lines.append("وصف الوحدة: " + facts["module_doc"].strip().splitlines()[0][:240])
    if facts["imports"]:
        lines.append("الاستيرادات: " + ", ".join(facts["imports"][:18]))
    if facts["classes"]:
        lines.append("الأصناف:")
        for item in facts["classes"][:15]:
            methods = ", ".join(item["methods"][:10]) or "لا توجد دوال داخلية ظاهرة"
            lines.append(f"- {item['name']}: {methods}")
    if facts["functions"]:
        lines.append("الدوال العليا:")
        for item in facts["functions"][:20]:
            lines.append(f"- {item['name']}({', '.join(item['args'][:10])})")
    if facts["constants"]:
        lines.append("الأسماء الثابتة/المعرّفة على المستوى الأعلى: " + ", ".join(facts["constants"][:20]))
    lines.append("نقطة تشغيل __main__: " + ("موجودة" if facts["has_main_guard"] else "غير ظاهرة"))
    if not any((facts["imports"], facts["classes"], facts["functions"], facts["constants"])):
        lines.append("لم تُستخرج رموز Python عليا من الملف؛ المتاح حالياً هو عدد الأسطر فقط.")
    return "\n".join(lines)


def compare_sources(path_a: str, source_a: str, path_b: str, source_b: str) -> str:
    left = inspect_source(source_a, path_a)
    right = inspect_source(source_b, path_b)
    lines_a = str(source_a or "").splitlines()
    lines_b = str(source_b or "").splitlines()
    diff = list(difflib.unified_diff(
        lines_a, lines_b, fromfile=str(path_a), tofile=str(path_b), n=0,
    ))
    added = sum(1 for line in diff if line.startswith("+") and not line.startswith("+++"))
    removed = sum(1 for line in diff if line.startswith("-") and not line.startswith("---"))

    def names(facts, key):
        values = facts.get(key) or []
        if key == "classes":
            return {item["name"] for item in values}
        if key == "functions":
            return {item["name"] for item in values}
        return set(values)

    functions_a, functions_b = names(left, "functions"), names(right, "functions")
    classes_a, classes_b = names(left, "classes"), names(right, "classes")
    imports_a, imports_b = names(left, "imports"), names(right, "imports")

    lines = [
        "مقارنة محلية ثابتة باستخدام AST وفروق النص؛ لم يُنفّذ الملفان ولم يُستخدم مزوّد خارجي.",
        f"الملف الأول: {path_a} ({len(lines_a)} سطر)",
        f"الملف الثاني: {path_b} ({len(lines_b)} سطر)",
        f"فروق الأسطر التقريبية: +{added} إضافة، -{removed} حذف.",
        "الدوال المشتركة: " + (", ".join(sorted(functions_a & functions_b)[:20]) or "لا توجد أسماء مشتركة"),
        "دوال الملف الأول فقط: " + (", ".join(sorted(functions_a - functions_b)[:20]) or "لا شيء"),
        "دوال الملف الثاني فقط: " + (", ".join(sorted(functions_b - functions_a)[:20]) or "لا شيء"),
        "الأصناف المشتركة: " + (", ".join(sorted(classes_a & classes_b)[:15]) or "لا توجد أسماء مشتركة"),
        "أصناف الملف الأول: " + (", ".join(sorted(classes_a)[:15]) or "لا شيء"),
        "أصناف الملف الثاني: " + (", ".join(sorted(classes_b)[:15]) or "لا شيء"),
        "استيرادات مشتركة: " + (", ".join(sorted(imports_a & imports_b)[:15]) or "لا شيء"),
        "استيرادات خاصة بالأول: " + (", ".join(sorted(imports_a - imports_b)[:15]) or "لا شيء"),
        "استيرادات خاصة بالثاني: " + (", ".join(sorted(imports_b - imports_a)[:15]) or "لا شيء"),
    ]
    if left["syntax_error"]:
        lines.append(f"صياغة الملف الأول: {left['syntax_error']}")
    if right["syntax_error"]:
        lines.append(f"صياغة الملف الثاني: {right['syntax_error']}")
    return "\n".join(lines)
