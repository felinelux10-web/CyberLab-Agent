# CyberLab Agent v4.0
# core/agent.py

from lab_v4_dev.core.project_metadata import ProjectMetadata
from lab_v4_dev.core.config import HARD_LIMITS
from lab_v4_dev.core.state import AgentState
from lab_v4_dev.core.logger import log
from lab_v4_dev.core.boot_ui import BootUI
from lab_v4_dev.memory.db import Database
from lab_v4_dev.memory.session import Session
from lab_v4_dev.memory.store import MemoryStore
from lab_v4_dev.monitor.health_check import check_health
from lab_v4_dev.loop.event_loop import EventLoop
from lab_v4_dev.core.orchestrator import Orchestrator
from lab_v4_dev.core.contracts import Request, RequestContext, Response, TurnLifecycle
from lab_v4_dev.core.turn_control import TurnControl, activate_turn_control
from lab_v4_dev.context.context_store import ContextStore
from lab_v4_dev.dni.dni_core import DNICore


_RECOVERABLE_EXECUTION_INTENTS = {
    "modify_code", "modify_file", "modify_function", "modify_class",
    "replace_body", "add_function", "add_class", "remove_function",
    "remove_class", "create_file", "delete_file", "move_file", "rename_file",
    "refactor_file", "refactor_project", "cleanup_code", "optimize_code",
    "upgrade_code", "run", "run_project", "run_file", "run_tests",
    "test_project", "test_file", "test_function", "generate_test",
    "generate_code", "analyze_code", "repair_approve", "repair_reject",
    "session_save",
}



def _should_archive_dialogue_exchange(route: str, result: dict) -> bool:
    """Persist live dialogue and explicit saved-dialogue continuation turns."""
    route_value = str(route or "").strip().upper()
    if route_value in {"L-SOCIAL", "L-LIVE", "L-FACT", "P-TOOL"}:
        return True
    if route_value == "L-SESSION":
        return (
            bool(result.get("confirm_workstream_id"))
            or str(result.get("context_action") or "").casefold()
            == "reopen_and_continue"
        )
    return False


class Agent:

    def __init__(self):
        self.state   = None
        self.db      = None
        self.session = None
        self.loop    = None
        self.context = None
        self.runtime = None
        self._pending_session = None
        self._active_turn_control = None

    def boot(self) -> bool:
        self._boot_ui = BootUI()
        self._boot_ui.start()
        self._boot_ui.row("BOOT", "Initializing startup checks", "INFO")

        # 1. قراءة MASTER_REF
        try:
            self._meta = ProjectMetadata()
            self.ref   = self._meta.as_dict()
            self._boot_ui.row("CONFIG", f"MASTER_REF v{self._meta.get_version()}")
        except Exception as e:
            self._boot_ui.row("CONFIG", f"MASTER_REF failed: {e}", "FAIL")
            log.critical(f"MASTER_REF failed: {e}")
            return False

        # 2. تهيئة State
        self.state = AgentState()
        self.state.load()
        self._boot_ui.row("STATE", f"Mode: {self.state.mode}")

        # 3. تهيئة DB
        self.db = Database()
        self.db.connect()
        if not self.db.integrity_check():
            self._boot_ui.row("DATABASE", "Integrity check failed", "FAIL")
            log.critical("DB integrity check failed")
            self.state.enter_frozen_mode("db_corruption")
            return False
        self._boot_ui.row("DATABASE", "Connection and integrity OK")

        # P07 — canonical Memory ownership
        self.memory = MemoryStore(self.db)

        # Import existing dialogue transcripts once. Legacy JSON remains the
        # source file and is never deleted or rewritten by this migration.
        try:
            archive = self.memory.conversations
            if not archive.migration_complete("legacy_dialogue_transcripts_v2_provenance_repair"):
                from lab_v4_dev.memory.session_state import get_session_index, get_session_by_id
                legacy_dialogues = []
                for item in get_session_index():
                    session_id = str(item.get("session_id") or "").strip()
                    if not session_id:
                        continue
                    saved = get_session_by_id(session_id)
                    indexed_type = str(item.get("session_type") or "").casefold()
                    saved_type = str((saved or {}).get("session_type") or "").casefold()
                    if isinstance(saved, dict) and (
                        indexed_type == "dialogue"
                        or saved_type == "dialogue"
                        or isinstance(saved.get("dialogue_state"), dict)
                    ):
                        saved = dict(saved)
                        saved.setdefault("session_id", session_id)
                        saved["session_type"] = "dialogue"
                        legacy_dialogues.append(saved)
                migration = archive.migrate_legacy_dialogue_sessions(legacy_dialogues)
                if migration.get("imported_exchanges"):
                    self._boot_ui.row(
                        "MEMORY",
                        f"Imported {migration['imported_exchanges']} legacy dialogue exchanges",
                        "INFO",
                    )
            structured_migration = (
                archive.migrate_structured_dialogue_facts()
                if callable(getattr(archive, "migrate_structured_dialogue_facts", None))
                else {}
            )
            if structured_migration.get("imported_facts"):
                self._boot_ui.row(
                    "MEMORY",
                    f"Indexed {structured_migration['imported_facts']} structured dialogue facts",
                    "INFO",
                )
            topic_migration = archive.migrate_dialogue_topic_appearances()
            if topic_migration.get("imported_appearances"):
                self._boot_ui.row(
                    "MEMORY",
                    f"Indexed {topic_migration['imported_appearances']} topic appearances",
                    "INFO",
                )
        except Exception as migration_error:
            log.warning(f"Legacy dialogue archive migration skipped: {migration_error}")

        # 4. health check
        health = check_health(self.state)
        if not health["healthy"]:
            self._boot_ui.row("HEALTH", "Review warnings in startup log", "WARN")
            log.warning(f"Health issues: {health}")
        else:
            self._boot_ui.row("HEALTH", "System checks passed")

        # 5. تهيئة Session
        # P07 — MemoryStore owns the semantic Session component.
        self.session = self.memory.session
        self.memory.start_session()

        # 6. تهيئة Loop و Context
        self.executor = None
        self.loop    = EventLoop(self.state, self.db, self.session, self.memory)
        self.context = ContextStore()
        self.orchestrator = Orchestrator(self, context=self.context)

        self.dni = DNICore()

        # Conversation Layer (H.8.5)
        from lab_v4_dev.conversation.dialogue_memory import DialogueMemory
        from lab_v4_dev.conversation.conversation_manager import ConversationManager
        self.dialogue_memory = DialogueMemory(self.context)
        self.dni.attach_dialogue_memory(self.dialogue_memory)
        self.conv_manager    = ConversationManager(self.orchestrator, self.dialogue_memory, self.dni)
        self._boot_ui.row("CORE", "Memory, session, context and dialogue ready")

        # 6.1 تهيئة Runtime Session (Series 9)
        try:
            from lab_v4_dev.runtime.runtime_integration import get_runtime
            self.runtime = get_runtime()
            self.runtime.start(
                operation="boot",
                project="cyberlab_agent",
                goal="agent_boot",
                phase="initialization"
            )
            self.runtime.monitor_check()
            self._boot_ui.row("RUNTIME", "Monitoring initialized")
        except Exception as _re:
            self._boot_ui.row("RUNTIME", "Optional monitoring unavailable", "WARN")
            log.warning(f"Runtime init skipped: {_re}")
            self.runtime = None


        # 7. Auto Context Restore (v4.8)
        self._pending_work_sessions = []
        try:
            from lab_v4_dev.memory.session_state import (
                load_session, recoverable_work_checkpoint, get_session_index,
                get_recent_sessions, get_session_by_id, analyze_session,
            )
            from lab_v4_dev.data.project_timeline import init_timeline
            init_timeline()
            s = load_session()
            self._pending_session = s if isinstance(s, dict) else None

            # A new process starts a new live dialogue. A saved dialogue is
            # never injected implicitly; it must be selected explicitly so
            # "this session" and "a saved session" cannot be mixed.
            # Keep startup readable: show only the five most recently saved
            # sessions. Full details remain available through `session N`.
            all_sessions = get_session_index()
            # Session numbers follow the stable index order; recency is a
            # separate display concern. Do not derive a session number from
            # the position in a transient "recent sessions" list.
            number_by_id = {
                str(item.get("session_id") or ""): number
                for number, item in enumerate(all_sessions, 1)
                if str(item.get("session_id") or "").strip()
            }
            index = get_recent_sessions()
            if not index and isinstance(s, dict) and s.get("session_id", s.get("active_goal")):
                index = [s]
            total_sessions = max(len(all_sessions), len(index))
            if index:
                self._boot_ui.section("SAVED SESSIONS")
                self._boot_ui.row(
                    "SESSIONS",
                    f"{total_sessions} total; showing {len(index)} recent",
                    "INFO",
                )
                self._pending_work_sessions = []
                for item in index:
                    number = number_by_id.get(
                        str(item.get("session_id") or ""),
                        len(all_sessions) + 1,
                    )
                    selected = get_session_by_id(item.get("session_id")) or item
                    report = analyze_session(selected)
                    recoverable = recoverable_work_checkpoint(selected)
                    description = str(report.get("topic") or report.get("active_goal") or "جلسة بلا عنوان").strip()
                    description = description.splitlines()[0].strip()
                    if len(description) > 54:
                        description = description[:51].rstrip() + "…"
                    self._pending_work_sessions.append({
                        "number": number,
                        "report": report,
                        "recoverable": bool(recoverable),
                        "session_id": selected.get("session_id") or item.get("session_id"),
                        "session_type": str(selected.get("session_type") or item.get("session_type") or "work").casefold(),
                    })
                    session_type = self._pending_work_sessions[-1]["session_type"]
                    state_label = (
                        "DIALOGUE SAVED" if session_type == "dialogue"
                        else "RESUMABLE" if recoverable
                        else "REVIEW ONLY"
                    )
                    marker_state = "OK" if session_type == "dialogue" or recoverable else "WARN"
                    # The summary text itself remains Arabic/localized, while
                    # the surrounding startup labels stay in the default UI
                    # language and every session gets its own visual card.
                    self._boot_ui.session_card(
                        number, f"{description}  — {state_label}", marker_state
                    )
                visible_numbers = ", ".join(
                    f"session {item['number']}" for item in self._pending_work_sessions
                )
                self._boot_ui.row("DETAILS", f"Type {visible_numbers} for details", "INFO")
                self._boot_ui.close_section()
        except Exception as exc:
            log.warning(f"Session discovery skipped: {exc}")

        self._boot_ui.ready()
        return True

    def show_pending_session(self, command: str) -> bool:
        """Display full details only when the user selects a saved session."""
        import re

        match = re.fullmatch(r"\s*session\s+(\d+)\s*", command, re.IGNORECASE)
        if not match:
            return False
        number = int(match.group(1))
        sessions = getattr(self, "_pending_work_sessions", [])
        selected = next((item for item in sessions if item["number"] == number), None)
        if selected is None:
            print("لا توجد جلسة محفوظة بهذا الرقم.")
            return True

        report = selected["report"]
        detail_ui = BootUI()
        detail_ui.detail_card(
            f"تفاصيل الجلسة {number}: {report.get('topic') or report.get('active_goal') or 'جلسة بلا عنوان'}",
            [
                ("المعرّف", report.get("session_id", "غير متاح")),
                ("الهدف", report.get("active_goal", "غير محدد")),
                ("الحالة", f"{report.get('status', 'غير محددة')} — {report.get('last_updated', 'غير متاح')}"),
                ("آخر خطوة مكتملة", report.get("last_completed_step", "غير محدد")),
                ("نقطة التوقف", report.get("current_state", "غير محددة")),
                ("الخطوة التالية", report.get("next_step", "غير محدد")),
            ],
        )
        if selected["recoverable"]:
            print("الاستئناف يتطلب أمرًا صريحًا؛ لن يبدأ التنفيذ تلقائيًا.")
        else:
            print("هذه الجلسة للمراجعة فقط وليست قابلة للاستئناف التنفيذي.")
        return True

    def cancel_current_turn(self) -> bool:
        """Request cooperative cancellation of the active turn, if any."""
        control = getattr(self, "_active_turn_control", None)
        if control is None:
            return False
        return control.cancel()

    def run(self, user_input: str) -> dict:
        request = Request.from_input(user_input)

        if not self.loop:
            return {"status": "error", "reason": "agent not booted"}

        if self.state.mode == "frozen":
            return {"status": "frozen", "reason": "manual intervention required"}

        # Keep one bounded lifecycle around the canonical dialogue handoff.
        # This records phase ownership only; it does not re-route or re-parse.
        turn = TurnLifecycle(
            request_id=request.request_id or f"turn-{id(request):x}",
            max_iterations=int(HARD_LIMITS.get("max_turn_iterations", 8)),
        ).transition("running")
        control = TurnControl(
            turn.request_id,
            lifecycle=turn,
            timeout_sec=HARD_LIMITS.get("turn_timeout_sec", 120),
        )
        self._active_turn_control = control
        self._last_turn_lifecycle = turn

        # Reconcile old DialogueMemory snapshots with the durable SQLite
        # high-water mark before creating a new exchange. Older snapshots may
        # not contain exchange_sequence/exchange_index yet.
        try:
            dialogue_memory = getattr(self, "dialogue_memory", None)
            archive = getattr(getattr(self, "memory", None), "conversations", None)
            dialogue_state = getattr(dialogue_memory, "state", None)
            session_id = str(getattr(dialogue_state, "session_id", "") or "").strip()
            max_index = getattr(archive, "max_exchange_index", None)
            if session_id and callable(max_index):
                current_index = int(
                    getattr(dialogue_state, "exchange_sequence", 0) or 0
                )
                dialogue_state.exchange_sequence = max(
                    current_index, int(max_index(session_id) or 0)
                )
        except (TypeError, ValueError, OverflowError) as sequence_error:
            log.warning(f"Dialogue exchange sequence reconciliation skipped: {sequence_error}")
        except Exception as sequence_error:
            log.warning(f"Dialogue exchange sequence reconciliation failed: {sequence_error}")

        # Conversation Layer هو المسار الرئيسي (H.8.5)
        dialogue_before = (
            self.dialogue_memory.snapshot()
            if getattr(self, "dialogue_memory", None)
            else None
        )
        try:
            with activate_turn_control(control):
                request_context = RequestContext(
                    request_id=turn.request_id,
                    source=request.source,
                    session_id=str(
                        getattr(getattr(self.dialogue_memory, "state", None), "session_id", "")
                        or ""
                    ).strip() or None,
                )
                try:
                    import inspect
                    accepts_scope = "_request_context" in inspect.signature(
                        self.conv_manager.process
                    ).parameters
                except (TypeError, ValueError):
                    accepts_scope = False
                process_kwargs = (
                    {"_request_context": request_context} if accepts_scope else {}
                )
                result = self.conv_manager.process(request.raw_text, **process_kwargs)
        except KeyboardInterrupt:
            # A user interrupt is a terminal cancellation, not a successful turn.
            control.cancel()
            self._last_turn_lifecycle = control.finish("aborted")
            raise
        except Exception:
            self._last_turn_lifecycle = control.finish("error")
            raise
        else:
            result_status = (
                str(result.get("status") or "").casefold()
                if isinstance(result, dict) else ""
            )
            remaining_ms = control.remaining_ms()
            if control.budget_exhausted or remaining_ms < 1 or result_status == "budget_exhausted":
                terminal_phase = "budget_exhausted"
                result = dict(result) if isinstance(result, dict) else {}
                result["status"] = "budget_exhausted"
                result.setdefault("source", "turn_budget")
                result.setdefault("executed", False)
                result.setdefault("text", "انتهت ميزانية زمن أو تكرار الطلب قبل اكتماله.")
            elif control.cancelled or result_status in {"aborted", "cancelled"}:
                terminal_phase = "aborted"
                result = dict(result) if isinstance(result, dict) else {}
                result["status"] = "aborted"
                result.setdefault("source", "turn_cancelled")
                result.setdefault("executed", False)
                result.setdefault("text", "تم إلغاء الطلب.")
            elif result_status in {"error", "failed", "timeout"}:
                terminal_phase = "error"
            else:
                terminal_phase = "completed"
            self._last_turn_lifecycle = control.finish(terminal_phase)
        finally:
            self._active_turn_control = None
        dialogue_after = (
            self.dialogue_memory.snapshot()
            if getattr(self, "dialogue_memory", None)
            else None
        )
        route_decision = result.get("route_decision") if isinstance(result, dict) else None
        self._last_request_context = RequestContext(
            request_id=turn.request_id,
            source=request.source,
            session_id=str((dialogue_after or {}).get("session_id") or "").strip() or None,
            route=getattr(route_decision, "route", None),
            evidence_scope=getattr(route_decision, "evidence_scope", "none") or "none",
        )

        if dialogue_after is not None and dialogue_after != dialogue_before:
            self._save_dialogue_checkpoint()

        # Persist the exact exchange created by DialogueMemory. Reuse its
        # canonical ID, sequence and timestamp; read-only history retrieval
        # does not create a new archive entry.
        try:
            archive = getattr(getattr(self, "memory", None), "conversations", None)
            snapshot = (
                self.dialogue_memory.snapshot()
                if getattr(self, "dialogue_memory", None) else {}
            )
            session_id = str(snapshot.get("session_id") or "").strip()
            result_data = result if isinstance(result, dict) else {}
            route_decision = result_data.get("route_decision")
            dialogue_route = (
                route_decision.get("route")
                if isinstance(route_decision, dict)
                else getattr(route_decision, "route", None)
            ) or result_data.get("route")
            before_ids = {
                str(item.get("exchange_id") or "")
                for source in (
                    (dialogue_before or {}).get("exchange_archive", []),
                    (dialogue_before or {}).get("failed_exchange_archive", []),
                )
                for item in (source or [])
                if isinstance(item, dict)
            }
            new_exchanges = []
            for source_name in ("exchange_archive", "failed_exchange_archive"):
                for item in (snapshot.get(source_name) or []):
                    if not isinstance(item, dict):
                        continue
                    exchange_id = str(item.get("exchange_id") or "").strip()
                    if (
                        exchange_id
                        and exchange_id not in before_ids
                        and str(item.get("session_id") or session_id) == session_id
                        and str(item.get("user") or "") == request.raw_text
                        and not item.get("state_boundary_only")
                    ):
                        new_exchanges.append(item)
            canonical_exchange = new_exchanges[-1] if new_exchanges else None
            workstreams = getattr(
                getattr(self, "memory", None), "workstreams", None
            )
            if (
                archive is not None
                and session_id
                and canonical_exchange is not None
                and _should_archive_dialogue_exchange(
                    dialogue_route, result_data,
                )
            ):
                result_intent = result_data.get("intent")
                result_intent = getattr(result_intent, "value", result_intent)
                exchange_metadata = {
                    "route": dialogue_route,
                    "evidence_scope": getattr(route_decision, "evidence_scope", None),
                    "context_kind": canonical_exchange.get("context_kind"),
                    "conversation_domain": canonical_exchange.get("conversation_domain"),
                    "conversation_act": canonical_exchange.get("conversation_act"),
                    "context_transition": canonical_exchange.get("context_transition"),
                    "knowledge_version": canonical_exchange.get("knowledge_version"),
                    "recall_only": bool(canonical_exchange.get("recall_only")),
                    "state_boundary_only": bool(canonical_exchange.get("state_boundary_only")),
                    "response_failed": bool(canonical_exchange.get("response_failed")),
                    "response_status": canonical_exchange.get("response_status") or result_data.get("status"),
                    "failure_message": canonical_exchange.get("failure_message"),
                    "confidence": canonical_exchange.get("confidence"),
                    "executed": bool(result_data.get("executed")),
                    "execution_status": result_data.get("status"),
                    "test_status": result_data.get("test_status"),
                    "checkpoint_session_id": str(
                        snapshot.get("active_restored_checkpoint_id") or ""
                    ).strip() or None,
                }
                exchange_metadata = {
                    key: value for key, value in exchange_metadata.items()
                    if value is not None
                }
                archive.append_exchange(
                    session_id=session_id,
                    exchange_id=canonical_exchange["exchange_id"],
                    exchange_index=canonical_exchange.get("exchange_index"),
                    created_at=canonical_exchange.get("timestamp"),
                    user_text=canonical_exchange.get("user") or "",
                    assistant_text=canonical_exchange.get("assistant") or "",
                    source=str(result_data.get("source") or "conversation"),
                    intent=str(result_intent) if result_intent is not None else None,
                    topic=canonical_exchange.get("target") or result_data.get("target"),
                    status=canonical_exchange.get("response_status") or result_data.get("status"),
                    metadata=exchange_metadata,
                )

                pending_workstream_id = str(
                    result_data.get("confirm_workstream_id") or ""
                ).strip()
                workstreams = getattr(
                    getattr(self, "memory", None), "workstreams", None
                )
                if pending_workstream_id and workstreams is not None:
                    from lab_v4_dev.memory.workstream_store import WorkstreamStore
                    if WorkstreamStore.is_explicit_continuity_request(
                        canonical_exchange.get("user") or ""
                    ):
                        workstream_data = workstreams.get_workstream(
                            pending_workstream_id
                        )
                        workstream_record = workstream_data.get("workstream") or {}
                        user_evidence = archive.conn.execute(
                            """SELECT id FROM conversation_messages
                               WHERE session_id=? AND exchange_id=? AND speaker='user'
                               ORDER BY id LIMIT 1""",
                            (session_id, canonical_exchange["exchange_id"]),
                        ).fetchone()
                        if workstream_record and user_evidence is not None:
                            workstreams.ensure_candidate_workstream(
                                project_key=workstream_record["project_key"],
                                title=workstream_record["canonical_label"],
                                session_id=session_id,
                                exchange_id=canonical_exchange["exchange_id"],
                                evidence_message_id=user_evidence["id"],
                                work_checkpoint_session_id=(
                                    result_data.get("work_checkpoint_session_id")
                                ),
                            )
                            workstreams.confirm_workstream(
                                workstream_id=pending_workstream_id,
                                session_id=session_id,
                                exchange_id=canonical_exchange["exchange_id"],
                                evidence_message_id=user_evidence["id"],
                            )

            # L-SESSION control turns are not always added to DialogueMemory.
            # Preserve an explicit workstream-continuation statement as its own
            # provenance-backed archive exchange when no canonical turn exists.
            if (
                archive is not None
                and session_id
                and canonical_exchange is None
                and dialogue_route == "L-SESSION"
                and result_data.get("confirm_workstream_id")
            ):
                pending_id = str(result_data["confirm_workstream_id"])
                workstream_data = workstreams.get_workstream(pending_id) if workstreams else {}
                workstream_record = (workstream_data or {}).get("workstream") or {}
                if workstream_record:
                    fallback_exchange_id = str(turn.request_id)
                    archive.append_exchange(
                        session_id=session_id,
                        exchange_id=fallback_exchange_id,
                        user_text=request.raw_text,
                        assistant_text=str(result_data.get("text") or ""),
                        source="workstream_continuity",
                        intent=str(getattr(result_data.get("intent"), "value", result_data.get("intent")) or ""),
                        topic=None,
                        status=str(result_data.get("status") or ""),
                        metadata={
                            "route": "L-SESSION",
                            "evidence_scope": "saved_sessions",
                            "workstream_id": pending_id,
                            "recall_only": True,
                            "workstream_continuation": True,
                        },
                    )
                    user_evidence = archive.conn.execute(
                        """SELECT id FROM conversation_messages
                           WHERE session_id=? AND exchange_id=? AND speaker='user'
                           ORDER BY id LIMIT 1""",
                        (session_id, fallback_exchange_id),
                    ).fetchone()
                    if user_evidence is not None:
                        workstreams.ensure_candidate_workstream(
                            project_key=workstream_record["project_key"],
                            title=workstream_record["canonical_label"],
                            session_id=session_id,
                            exchange_id=fallback_exchange_id,
                            evidence_message_id=user_evidence["id"],
                            work_checkpoint_session_id=(
                                result_data.get("work_checkpoint_session_id")
                            ),
                        )
                        workstreams.confirm_workstream(
                            workstream_id=pending_id,
                            session_id=session_id,
                            exchange_id=fallback_exchange_id,
                            evidence_message_id=user_evidence["id"],
                        )
        except Exception as exc:
            log.warning(f"Durable conversation archive skipped: {exc}")

        if result.get("status") == "unsupported":
            return result

        if result.get("status") == "success" and result.get("executed") is True:
            self.session.record_task()

        if (
            result.get("status") in {"success", "failed", "error", "timeout"}
            and result.get("executed") is True
            and str(getattr(result.get("intent"), "value", result.get("intent")))
            in _RECOVERABLE_EXECUTION_INTENTS
        ):
            self._save_recoverable_checkpoint(
                request_text=request.raw_text,
                request_id=turn.request_id,
                result_data=result_data,
            )

        return result

    def _save_dialogue_checkpoint(self) -> None:
        """Persist conversational history separately from executable work state."""
        try:
            from lab_v4_dev.memory.session_state import save_dialogue_checkpoint
            from lab_v4_dev.core.project_context import get_active_project_root
            dialogue = self.dialogue_memory.snapshot() if self.dialogue_memory else None
            version = self._meta.get_version() if getattr(self, "_meta", None) else "unknown"
            saved = save_dialogue_checkpoint(
                dialogue_state=dialogue,
                version=version,
                project_root=get_active_project_root(),
            )
            persisted_dialogue = (
                saved.get("dialogue_state") if isinstance(saved, dict) else None
            )
            if (
                isinstance(persisted_dialogue, dict)
                and str(persisted_dialogue.get("session_id") or "").strip()
                != str(dialogue.get("session_id") or "").strip()
            ):
                # save_dialogue_checkpoint may split a legacy mixed work/dialogue
                # identity. Rebind the live owner to the new dialogue ID so the
                # next turn does not collide with or overwrite the work record.
                self.dialogue_memory.restore_snapshot(
                    persisted_dialogue,
                    explicit_saved_session=False,
                )
        except Exception as exc:
            log.debug(f"Dialogue checkpoint skipped: {exc}")

    def _save_recoverable_checkpoint(
        self, *, request_text: str = "", request_id: str | None = None,
        result_data: dict | None = None,
    ) -> None:
        """Persist a bounded work checkpoint after an executed success or failure."""
        try:
            from lab_v4_dev.memory.session_state import save_recoverable_checkpoint
            from lab_v4_dev.core.project_context import get_active_project_root
            context = self.context.get_last() if self.context else None
            topic = (context or {}).get("subject") or (context or {}).get("current_subject")
            version = self._meta.get_version() if getattr(self, "_meta", None) else "unknown"
            current_file = (context or {}).get("file") or (context or {}).get("current_file")
            project_root = get_active_project_root()
            checkpoint_context = dict(context) if isinstance(context, dict) else {}
            execution_result = result_data if isinstance(result_data, dict) else {}
            checkpoint_context["last_result"] = {
                "executed": bool(execution_result.get("executed")),
                "status": execution_result.get("status"),
                "execution_status": execution_result.get("status"),
                "test_status": execution_result.get("test_status"),
                "response_failed": bool(execution_result.get("response_failed")),
            }
            saved_checkpoint = save_recoverable_checkpoint(
                active_goal=topic or "عمل جاري",
                next_step=(f"استكمال: {topic}" if topic else "استكمال الجلسة"),
                last_files=[current_file] if current_file else [],
                version=version,
                context_state=checkpoint_context,
                project_root=project_root,
            )

            # An executed result may establish a candidate workstream link,
            # but it never confirms cross-session identity or approves a task.
            workstreams = getattr(getattr(self, "memory", None), "workstreams", None)
            snapshot = (
                self.dialogue_memory.snapshot()
                if getattr(self, "dialogue_memory", None) else {}
            )
            exchanges = snapshot.get("exchange_archive") or []
            latest = exchanges[-1] if exchanges and isinstance(exchanges[-1], dict) else {}
            session_id = str(
                snapshot.get("session_id")
                or (saved_checkpoint.get("session_id") if isinstance(saved_checkpoint, dict) else "")
                or ""
            ).strip()
            exchange_id = str(request_id or latest.get("exchange_id") or "").strip()
            title = str(topic or "").strip()
            if (
                workstreams is not None
                and project_root
                and title
                and session_id
                and exchange_id
            ):
                workstreams.ensure_candidate_workstream(
                    project_key=project_root,
                    title=title,
                    session_id=session_id,
                    exchange_id=exchange_id,
                    work_checkpoint_session_id=(
                        saved_checkpoint.get("session_id")
                        if isinstance(saved_checkpoint, dict) else None
                    ),
                    source_text=request_text,
                    source_kind="work_checkpoint_request",
                    confidence=0.65,
                )
        except Exception as exc:
            log.debug(f"Recoverable checkpoint skipped: {exc}")

    def restore_session_context(self) -> bool:
        """Restore only the explicit bounded checkpoint, never implicit history."""
        try:
            from lab_v4_dev.memory.session_state import load_session
            return self.restore_session_snapshot(
                load_session(),
                explicit_saved_session=False,
            )
        except Exception as exc:
            log.warning(f"Session context restore skipped: {exc}")
            return False

    def restore_session_snapshot(
        self,
        saved: dict | None,
        *,
        explicit_saved_session: bool = True,
    ) -> bool:
        """Restore the selected session; boot-time checkpoint loads are not saved-session selections."""
        try:
            saved = saved if isinstance(saved, dict) else {}
            restored = False
            session_type = str(saved.get("session_type") or "").casefold()
            dialogue_state = saved.get("dialogue_state")
            context_state = saved.get("context_state") or {}

            # Legacy mixed records are treated as work when execution state is
            # present. Never restore dialogue and execution context from one record.
            if not session_type:
                session_type = (
                    "dialogue"
                    if isinstance(dialogue_state, dict) and not context_state
                    else "work"
                )

            if session_type == "dialogue" and self.dialogue_memory:
                restored = self.dialogue_memory.restore_snapshot(
                    dialogue_state,
                    explicit_saved_session=explicit_saved_session,
                    checkpoint_session_id=(
                        str(saved.get("session_id") or "").strip() or None
                    ),
                )
            context_restored = False
            if session_type in {"work", "mixed"} and self.context and isinstance(context_state, dict):
                clear_restored = getattr(self.dialogue_memory, "clear_restored_session", None)
                if callable(clear_restored):
                    clear_restored()
                for name in (
                    "last_intent", "last_target", "last_result", "current_subject",
                    "current_version", "current_file", "current_analysis",
                ):
                    if name in context_state:
                        setattr(self.context, name, context_state[name])
                context_restored = bool(context_state)
            self._pending_session = saved
            return restored or context_restored
        except Exception as exc:
            log.warning(f"Session context restore skipped: {exc}")
            return False


    def reset_conversation_context(self):
        """
        P06 — Canonical conversational lifecycle boundary.

        ContextStore remains the canonical execution-context owner.
        DialogueMemory owns only DialogueState/history/reference state.
        NLU context remains an independent TTL-based NLU cache.
        """
        context = getattr(self, "context", None)

        if context is not None:
            # Reset only conversational execution state.
            for name in (
                "last_intent",
                "last_target",
                "last_result",
                "current_subject",
                "current_version",
                "current_file",
                "current_analysis",
            ):
                if hasattr(context, name):
                    setattr(context, name, None)

            history = getattr(context, "history", None)
            if hasattr(history, "clear"):
                history.clear()

        memory = getattr(self, "dialogue_memory", None)
        if memory is not None:
            reset = getattr(memory, "reset", None)
            if callable(reset):
                reset()

    def shutdown(self):
        if self.runtime:
            self.runtime.lifecycle.stop()
        log.info("=== SHUTTING DOWN ===")
        if self.session:
            summary = self.session.end()
            log.info(f"Session summary: {summary}")
        if self.state:
            self.state.save()
        if self.db:
            self.db.close()
        log.info("=== SHUTDOWN COMPLETE ===")
