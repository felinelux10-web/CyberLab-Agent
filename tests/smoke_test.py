# CyberLab Agent v5.0
# tests/smoke_test.py

import sys
import os
import traceback
from pathlib import Path

# Resolve the checkout relative to this test file. A hard-coded Termux home
# path made pytest collection fail on every other machine, including CI.
REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
os.chdir(REPO_ROOT)

from lab_v4_dev.core.agent import Agent

TESTS = [
    # Series 1 — النواة الأساسية
    ("خريطة المشروع",                                    ["success"], ["text"]),
    ("تقرير السياق",                                     ["success"], ["version"]),
    ("شخص النظام",                                       ["success"], ["text"]),
    ("تاريخ التشغيل",                                    ["success"], ["text"]),
    ("شيء غير مفهوم xyz123",                             ["needs_clarification"], []),

    # Series 2 — الوعي بالمشروع
    ("ما نقطة الدخول",                                   ["success"], ["text"]),
    ("اعرض كل الملفات المتاثرة",                         ["success"], ["text"]),
    ("اقرأ مشروع ~/external_projects/dynamic-lab-app",   ["success"], ["text"]),
    ("اقرأ ملف ~/external_projects/dynamic-lab-app/client/src/data/labs.ts", ["success"], ["output"]),
    ("هل يوجد ملف cleaner.py",                           ["success"], ["text"]),

    # Series 3 — التعافي والاسترجاع
    ("تقرير المشروع",                                    ["success"], ["text"]),

    # Series 4 — التفكير واتخاذ القرار
    ("ما تاثير lab_v4_dev/core/orchestrator.py",        ["success"], ["text"]),
    ("اعتماديات lab_v4_dev/memory/db.py",               ["success"], ["text"]),
    ("تاثير شامل lab_v4_dev/memory/db.py",              ["success"], ["text"]),
    ("خطورة lab_v4_dev/memory/db.py",                   ["success"], ["text"]),

    # Series 5 — دورة التنفيذ
    ("اكتب سكريبت يطبع مرحبا",                          ["success"], ["code", "saved_to"]),
    ("اكتب سكريبت يفحص المنفذ 80 على 127.0.0.1",        ["success"], ["code", "saved_to"]),

    # Series 6-7 — المعرفة والذاكرة
    ("اشرح SQL Injection",                               ["success"], ["text"]),
    ("ما وظيفة lab_v4_dev/core/orchestrator.py",         ["success"], ["text"]),
    ("قارن ملف lab_v4_dev/core/cleaner.py و lab_v4_dev/core/state.py", ["success"], ["text"]),

    # Series 8-9 — Runtime
    ("حالة النظام",                                      ["success"], ["text"]),

    # Test 21 — Dialogue Continuity Recovery
    ("ما دوره في المشروع؟",                              ["success"], ["text"]),
    ("كيف يعمل؟",                                        ["success"], ["text"]),
]

def run_smoke_test():
    print("=== CyberLab Smoke Test v6.2 — Series 1-9 ===")
    print("NOTE: live database/session state is used; safe_apply may create snapshots.")
    agent = Agent()
    passed = 0
    failed = 0
    try:
        if not agent.boot():
            print("💥 Agent boot failed")
            return False

        for cmd, expected_statuses, expected_keys in TESTS:
            try:
                # Context reports require a preceding live exchange.
                if cmd == "تقرير السياق":
                    agent.reset_conversation_context()
                    seed = agent.run("ما نقطة الدخول")
                    if seed.get("status") != "success":
                        raise RuntimeError(
                            "context-report seed failed: "
                            + repr({k: seed.get(k) for k in (
                                "status", "intent", "source", "reason",
                                "failure_reason", "text",
                            )})
                        )
                # These two cases form one continuity sequence.
                elif cmd == "ما دوره في المشروع؟":
                    agent.reset_conversation_context()
                    seed = agent.run("ما وظيفة lab_v4_dev/core/orchestrator.py")
                    if seed.get("status") != "success":
                        raise RuntimeError(
                            "continuity seed failed: "
                            + repr({k: seed.get(k) for k in (
                                "status", "intent", "source", "reason",
                                "failure_reason", "text",
                            )})
                        )
                elif cmd != "كيف يعمل؟":
                    # Independent cases start from an isolated dialogue.
                    agent.reset_conversation_context()

                # Production path: Agent.run -> ConversationManager -> Orchestrator.
                r = agent.run(cmd)
                status = r.get("status", "?")
                ok_status = status in expected_statuses
                ok_keys = all(k in r and r[k] for k in expected_keys)
                ok = ok_status and ok_keys
                icon = "✅" if ok else "❌"
                passed += 1 if ok else 0
                failed += 0 if ok else 1

                if "saved_to" in r and r.get("saved_to"):
                    script = r.get("code", "")
                    if "os.system" in script or "setcap" in script:
                        failed += 1
                        passed -= 1
                        print(f"❌ {cmd[:35]:<35} → generated code contains disallowed commands")
                        continue

                print(f"{icon} {cmd[:35]:<35} → {status}")
                if cmd == "اقرأ مشروع ~/external_projects/dynamic-lab-app":
                    # Reading an external project changes the active project.
                    # Restore the base project before CyberLab-specific checks.
                    restored = agent.run("ارجع للمشروع الأساسي")
                    if restored.get("status") != "success":
                        if ok:
                            passed -= 1
                            failed += 1
                        print(
                            "   project restore failed:",
                            repr({k: restored.get(k) for k in (
                                "status", "reason", "failure_reason", "text",
                            )}),
                        )
                if not ok:
                    details = {
                        key: r.get(key)
                        for key in (
                            "intent", "source", "reason", "failure_reason",
                            "question", "route", "text",
                        )
                        if r.get(key) is not None
                    }
                    print("   details:", repr(details))
            except Exception as exc:
                failed += 1
                print(f"💥 {cmd[:35]:<35} → {exc}")
                traceback.print_exc()

        print()
        print(f"النتيجة: {passed}/{len(TESTS)} | Coverage: {round(passed/len(TESTS)*100)}%")
        print("✅ PASSED" if failed == 0 else "❌ FAILED")
        return failed == 0
    finally:
        agent.shutdown()

if __name__ == "__main__":
    run_smoke_test()
