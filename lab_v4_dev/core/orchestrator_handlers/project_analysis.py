"""Project dependency and impact query handlers."""

import os



def handle_dependency_map(orchestrator, intent, *, target=None, raw=None):
    from lab_v4_dev.awareness.dependency_map import get_critical_files, get_orphans
    from lab_v4_dev.core.project_context import get_active_project

    proj = get_active_project()
    map_path = os.path.join(proj.index_dir(), "dependency_map.json")
    if not os.path.exists(map_path):
        from lab_v4_dev.awareness.dependency_map import save_map
        save_map()
    critical = get_critical_files()[:5]
    orphans  = get_orphans()[:3]
    lines = ["الملفات الحرجة (الأكثر استخداماً):"]
    for f in critical:
        lines.append(f"  🔴 {f['file']} — يستخدمه {f['used_by']} ملف")
    if orphans:
        lines.append("\nملفات غير مرتبطة:")
        for f in orphans:
            lines.append(f"  ⚪ {f}")
    return {"status":"success","intent":intent,
            "text":"\n".join(lines)}

# ─── Read External Project (v5.9) ───



def handle_entry_point_query(orchestrator, intent, *, target=None, raw=None):
    from lab_v4_dev.awareness.dependency_engine import get_entry_points, get_critical_files, index_missing
    from lab_v4_dev.core.project_context import get_active_project
    if index_missing():
        _p = get_active_project()
        return {"status":"success","intent":intent,
                "text": f"لا يوجد فهرس لمشروع '{_p.name}' النشط حالياً.\nنفّذ 'اعمل على مشروع' أو 'اقرأ مشروع' أولاً لبنائه."}
    entries = get_entry_points()
    critical = get_critical_files()[:5]
    lines = ["نقطة الدخول للمشروع:"]
    for e in entries:
        lines.append(f"  🚀 {e}")
    lines.append("\nأهم الملفات (الأكثر استخداماً):")
    for c in critical:
        lines.append(f"  🔴 {c}")
    return {"status":"success","intent":intent,
            "text":"\n".join(lines)}


# ─── Dependents Query (v5.2.1 Dependency Engine) ───



def handle_dependents_query(orchestrator, intent, *, target=None, raw=None):
    from lab_v4_dev.awareness.dependency_engine import who_depends_on
    import re
    m = re.search(r"[\w./]+\.py", raw)
    q = m.group(0) if m else target or raw
    deps = who_depends_on(q)
    if not deps:
        return {"status":"success","intent":intent,
                "text":f"لا يوجد ملف يعتمد على {q} (وفق Dependency Engine)"}
    lines = [f"الملفات المعتمدة على {q}:"]
    for d in deps:
        lines.append(f"  📄 {d}")
    return {"status":"success","intent":intent,
            "text":"\n".join(lines)}


# ─── Dependencies Query (v5.5.1) ───



def handle_dependencies(orchestrator, intent, *, target=None, raw=None):
    from lab_v4_dev.awareness.dependency_engine import what_imports
    import re
    m = re.search(r"[\w./]+\.py", str(raw or ""))
    q = m.group(0) if m else target
    if not q:
        return {
            "status": "needs_target",
            "intent": intent,
            "text": "حدد مسار ملف Python الذي تريد معرفة اعتمادياته.",
        }
    deps = what_imports(q)
    if not deps:
        return {"status":"success","intent":intent,
                "text":f"لا توجد اعتمادات لـ {q}"}
    lines = [f"اعتمادات {q}:"]
    for d in deps:
        lines.append(f"  📦 {d}")
    return {"status":"success","intent":intent,
            "text":"\n".join(lines)}

# ─── Impact Chain Query (v5.2.1 Impact Simulator) ───



def handle_impact_chain_query(orchestrator, intent, *, target=None, raw=None):
    from lab_v4_dev.awareness.dependency_engine import get_impact_chain
    import re
    m = re.search(r"[\w./]+\.py", str(raw or ""))
    q = m.group(0) if m else target
    if not q:
        return {
            "status": "needs_target",
            "intent": intent,
            "text": "حدد مسار ملف Python لتحليل سلسلة التأثير.",
        }
    chain = get_impact_chain(q)
    lines = [f"تحليل التأثير الشامل لـ {q}:"]
    lines.append(f"\nالتأثير المباشر ({len(chain['direct'])}):")
    for f in chain['direct']:
        lines.append(f"  🔴 {f}")
    if chain['indirect']:
        lines.append(f"\nالتأثير غير المباشر ({len(chain['indirect'])}):")
        for f in chain['indirect']:
            lines.append(f"  🟡 {f}")
    lines.append(f"\nإجمالي الملفات المتأثرة: {chain['total_affected']}")
    return {"status":"success","intent":intent,
            "text":"\n".join(lines)}




def handle_criticality_query(orchestrator, intent, *, target=None, raw=None):
    import re, sys
    sys.path.insert(0, "lab_v4_dev/awareness")
    from lab_v4_dev.awareness.query_engine import query_file, risk_level
    sys.path.insert(0, "lab_v4_dev/awareness")
    m = re.search(r"[\w./]+\.py", str(raw or ""))
    q = m.group(0) if m else target
    if not q:
        return {
            "status": "needs_target",
            "intent": intent,
            "text": "حدد مسار ملف Python لتقييم خطورته.",
        }
    result = query_file(q)
    score = result["risk_score"]
    level = result["risk_level"]
    emoji = {"critical":"🔴","high":"🟠","medium":"🟡","low":"🟢"}.get(level,"⚪")
    lines = [f"تقرير خطورة {q}:"]
    lines.append(f"  {emoji} المستوى: {level}")
    lines.append(f"  📊 الدرجة: {score}/100")
    lines.append(f"  🔗 تأثير مباشر: {len(result['direct_dependencies'])}")
    lines.append(f"  🔗 تأثير غير مباشر: {len(result['indirect_dependencies'])}")
    lines.append(f"  📁 إجمالي المتأثرة: {result['total_affected']}")
    if result["is_entry_point"]:
        lines.append("  ⚠️  نقطة دخول رئيسية")
    return {"status":"success","intent":intent,"text":"\n".join(lines)}




def handle_impact_analysis(orchestrator, intent, *, target=None, raw=None):
    from lab_v4_dev.planner.impact_analyzer import analyze_impact
    if not target:
        return {"status": "needs_target", "message": "أي ملف؟"}
    impact = analyze_impact(target)
    if impact:
        orchestrator.services.impact_analyzed.add(target)
    return {"status": "success", "intent": intent, "impact": impact}



def handle_file_impact(orchestrator, intent, *, target=None, raw=None):
    raw_text = str(raw or "")
    if any(w in raw_text for w in ["تعتمد على", "يعتمد على", "تستخدم", "يستخدم", "من يستورد", "تستورد"]):
        from lab_v4_dev.awareness.dependency_map import get_impact
        import re
        from lab_v4_dev.core.project_context import get_active_project_root, project_index_dir
        if not os.path.exists(os.path.join(
            project_index_dir(get_active_project_root()), "dependency_map.json"
        )):
            from lab_v4_dev.awareness.dependency_map import save_map
            save_map()
        # استخرج اسم الملف
        m = re.search(r"[\\w./]+\\.py", raw_text)
        q = m.group(0) if m else target or raw_text
        impact = get_impact(q)
        if not isinstance(impact, dict):
            impact = {}
        imported_by = impact.get("imported_by", [])
        if not imported_by:
            return {"status":"success","intent":intent,
                    "text":f"لا يوجد ملف يعتمد على {q} بشكل مباشر"}
        lines = [f"الملفات التي تعتمد على {q}:"]
        for f in imported_by:
            lines.append(f"  📄 {f}")
        return {"status":"success","intent":intent,
                "text":"\n".join(lines)}
    
    else:
        import re as _re2
        stop = ["ما","تاثير","تعديل","ماذا","يحدث","لو","عدلت","على","في"]
        words = [w for w in raw_text.split() if w not in stop and len(w) > 2]
        q = words[-1] if words else target or raw_text
        from lab_v4_dev.core.project_context import (
            get_active_project,
            project_index_dir,
            CYBERLAB_ROOT as PROJECT_CONTEXT_ROOT,
        )
        _active = get_active_project()
        _active_root = os.path.abspath(_active.root)
        _base_root = os.path.abspath(PROJECT_CONTEXT_ROOT)
        _is_external = os.path.commonpath([_active_root, _base_root]) != _base_root
        if _is_external:
            import json as _j
            try:
                _graph_path = os.path.join(project_index_dir(_active.root), "dependency_graph.json")
                with open(_graph_path, encoding="utf-8") as _graph_file:
                    _g = _j.load(_graph_file)
                _imp = _g.get("imports", {})
                _rev = _g.get("reverse_imports", {})
                _matches = [k for k in list(_imp.keys()) + list(_rev.keys()) if q in k]
                _key = _matches[0] if _matches else q
                _imported_by = _rev.get(_key, [])
                _imports = _imp.get(_key, [])
                _risk = "high" if len(_imported_by) >= 3 else "medium" if len(_imported_by) >= 1 else "low"
                impact = {"file": _key, "imports": _imports, "imported_by": _imported_by, "risk": _risk}
            except Exception as _e:
                impact = {"file": q, "imports": [], "imported_by": [], "risk": "unknown"}
        else:
            from lab_v4_dev.awareness.dependency_map import get_impact
            from lab_v4_dev.core.project_context import get_active_project_root, project_index_dir
            if not os.path.exists(os.path.join(
                project_index_dir(get_active_project_root()), "dependency_map.json"
            )):
                from lab_v4_dev.awareness.dependency_map import save_map
                save_map()
            impact = get_impact(q)
        if not isinstance(impact, dict):
            impact = {}
        risk = impact.get("risk", "unknown")
        risk_icon = "🔴" if risk == "high" else "🟡" if risk == "medium" else "🟢"
        imports     = impact.get("imports", [])
        imported_by = impact.get("imported_by", [])
        lines = [
            f"تأثير تعديل: {impact.get('file', q)}",
            f"الخطورة: {risk_icon} {impact.get('risk','unknown')}",
            f"يستورد من: {', '.join(imports[:3]) or 'لا شيء'}",
            f"يستخدمه  : {', '.join(imported_by[:3]) or 'لا أحد'}",
        ]
        if target:
            orchestrator.services.impact_analyzed.add(target)
        return {"status":"success","intent":intent,
                "text":"\n".join(lines)}
    


def handle_compare_files(orchestrator, intent, *, target=None, raw=None, authorized_ask=None):
    # Comparison is deterministic and local: it needs only the two source files.
    # Resolve comparison operands through the canonical project index.
    # This follows the same project-file resolution contract used by
    # READ_FILE and avoids stale/static inventory snapshots.
    import re as _re3
    from pathlib import Path as _Path
    from lab_v4_dev.awareness.project_index import search_index

    _files = _re3.findall(
        r"[A-Za-z0-9_./~-]+\.[A-Za-z0-9_]+",
        raw
    )

    if len(_files) < 2:
        return {
            "status": "needs_target",
            "intent": intent,
            "message": (
                "حدد ملفين للمقارنة. مثال: "
                "ما الفرق بين orchestrator.py و agent.py"
            ),
        }

    _f1, _f2 = _files[0], _files[1]

    def _resolve_compare_file(name):
        candidate = _Path(name).expanduser()

        # 1. Explicit absolute path.
        if candidate.is_absolute() and candidate.is_file():
            return candidate.resolve()

        # 2. Direct path relative to CyberLab-Agent.
        from lab_v4_dev.core.project_context import get_active_project_root
        _project_root = _Path(get_active_project_root()).resolve()
        direct = (_project_root / name).resolve()

        try:
            direct.relative_to(_project_root)
            if direct.is_file():
                return direct
        except ValueError:
            pass

        # 3. Canonical project index lookup.
        try:
            matches = search_index(name)
        except Exception:
            matches = []

        for match in matches:
            candidate_path = match.get("path", "")
            if candidate_path:
                resolved = _Path(candidate_path).expanduser().resolve()
                if resolved.is_file():
                    return resolved

        # 4. Dynamic fallback over the actual CyberLab-Agent tree.
        # This handles basename requests such as cleaner.py/state.py
        # when the active project index points elsewhere.
        try:
            matches = []

            for path in _project_root.rglob(candidate.name):
                if not path.is_file():
                    continue

                rel = path.resolve().relative_to(_project_root)
                rel_s = str(rel).replace("\\", "/")

                # Ignore generated/archive trees.
                if any(
                    part in rel.parts
                    for part in ("__pycache__", ".git", "releases", "stable")
                ):
                    continue

                wanted = str(candidate).replace("\\", "/").lstrip("./")

                if (
                    rel_s == wanted
                    or rel_s.endswith("/" + wanted)
                    or candidate.name == path.name
                ):
                    matches.append(path.resolve())

            if matches:
                return sorted(
                    matches,
                    key=lambda x: len(str(x.relative_to(_project_root)))
                )[0]

        except Exception:
            pass

        return None

    _full1 = _resolve_compare_file(_f1)
    _full2 = _resolve_compare_file(_f2)

    if not _full1 or not _full2:
        missing = _f1 if not _full1 else _f2
        return {
            "status": "failed",
            "intent": intent,
            "text": f"❌ لم أجد '{missing}' في ملفات المشروع",
        }

    try:
        _c1 = _full1.read_text(encoding="utf-8")
        _c2 = _full2.read_text(encoding="utf-8")
    except Exception as _e:
        return {
            "status": "failed",
            "intent": intent,
            "message": str(_e),
        }

    from lab_v4_dev.core.local_code_summary import compare_sources

    summary = compare_sources(
        str(_full1), _c1, str(_full2), _c2,
    )

    # Use a provider only when the route explicitly supplies an authorized
    # callback. If it is absent or fails, the local structural comparison
    # remains available and no gateway is contacted.
    if callable(authorized_ask):
        prompt = (
            "قارن بين الملفين بناءً على الكود الحقيقي فقط. "
            "لا تخترع معلومات أو علاقات.\n\n"
            f"=== {_full1} ===\n{_c1[:6000]}\n\n"
            f"=== {_full2} ===\n{_c2[:6000]}"
        )
        try:
            provider_result = authorized_ask(
                prompt,
                system="أنت مساعد هندسي. قارن فقط بناءً على الكود المعطى.",
                max_tokens=400,
            )
        except Exception:
            provider_result = {}
        if (
            isinstance(provider_result, dict)
            and provider_result.get("status") == "success"
            and str(provider_result.get("text") or "").strip()
        ):
            return {
                "status": "success",
                "intent": intent,
                "source": provider_result.get("provider_used") or "authorized_provider",
                "executed": False,
                "files": [str(_full1), str(_full2)],
                "text": provider_result["text"],
            }

    return {
        "status": "success",
        "intent": intent,
        "source": "local_static_analysis",
        "executed": False,
        "files": [str(_full1), str(_full2)],
        "text": summary,
    }



__all__ = ["handle_dependency_map", "handle_entry_point_query", "handle_dependents_query", "handle_dependencies", "handle_impact_chain_query", "handle_criticality_query", "handle_impact_analysis", "handle_file_impact", "handle_compare_files"]
