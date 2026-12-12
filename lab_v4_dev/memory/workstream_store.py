"""Provenance-backed project workstreams and explicit task lifecycle records."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone

from .topic_identity import normalize_topic_label


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _workstream_identity(project_key: str, title: str) -> tuple[str, str]:
    raw_project = str(project_key or "").strip()
    normalized = normalize_topic_label(title)
    if not raw_project or not normalized:
        raise ValueError("project_key and a non-empty workstream title are required")
    if normalized in {
        "مشروع", "عمل جاري", "حفظ الجلسه", "استكمال الجلسه", "جلسه جديده",
    }:
        raise ValueError("generic checkpoint labels cannot define workstream identity")
    project = os.path.realpath(os.path.expanduser(raw_project))
    if not project or not normalized:
        raise ValueError("project_key and a non-empty workstream title are required")
    digest = hashlib.sha256(
        (project + "\0" + normalized).encode("utf-8")
    ).hexdigest()[:24]
    return f"workstream_{digest}", project


class WorkstreamStore:
    """Persist exact workstream identity, session links and auditable task transitions.

    A workstream discovered from one execution is only a candidate. It becomes
    confirmed only through a user-authored continuity statement. Task suggestions
    remain suggestions until a user-authored approval transition is recorded.
    """

    TASK_STATUSES = {
        "discussed", "suggested", "approved", "started",
        "completed", "tested", "failed", "unresolved",
    }
    TRANSITIONS = {
        "discussed": {"suggested", "approved", "unresolved"},
        "suggested": {"approved", "unresolved"},
        "approved": {"started", "unresolved"},
        "started": {"completed", "failed", "unresolved"},
        "completed": {"tested", "unresolved"},
        "tested": {"unresolved"},
        "failed": {"started", "unresolved"},
        "unresolved": {"discussed", "suggested", "approved"},
    }
    APPROVAL_MARKERS = (
        "اوافق", "أوافق", "اعتمد", "أعتمد", "نفذ", "نفّذ",
        "ابدأ التنفيذ", "ابدأ", "approved", "approve",
    )
    CONTINUITY_MARKERS = (
        "نفس المشروع", "نفس العمل", "تابع نفس", "استمرار العمل",
        "هذا امتداد", "اربط هذه الجلسة", "نربط الجلسة",
        "same project", "same workstream", "continue this work",
        "تابع العمل السابق", "استكمل العمل السابق",
        "استمر في العمل السابق", "واصل العمل السابق",
        "تابع المشروع السابق", "استكمل المشروع السابق",
        "اكمل العمل السابق", "اكمل المشروع السابق",
    )

    def __init__(self, database):
        self.database = database
        self.conn = getattr(database, "conn", None)
        if self.conn is None:
            raise RuntimeError("WorkstreamStore requires a connected Database")
        self._initialize()

    def _initialize(self):
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS workstreams (
            workstream_id TEXT PRIMARY KEY,
            project_key TEXT NOT NULL,
            normalized_key TEXT NOT NULL,
            canonical_label TEXT NOT NULL,
            identity_status TEXT NOT NULL DEFAULT 'candidate'
                CHECK (identity_status IN ('candidate','confirmed','ambiguous','unresolved')),
            lifecycle_status TEXT NOT NULL DEFAULT 'proposed'
                CHECK (lifecycle_status IN ('proposed','active','paused','completed','failed','unresolved')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(project_key, normalized_key)
        );
        CREATE TABLE IF NOT EXISTS workstream_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workstream_id TEXT NOT NULL REFERENCES workstreams(workstream_id),
            session_id TEXT NOT NULL,
            exchange_id TEXT NOT NULL,
            evidence_message_id INTEGER REFERENCES conversation_messages(id),
            evidence_kind TEXT NOT NULL DEFAULT 'dialogue_user',
            evidence_text TEXT,
            work_checkpoint_session_id TEXT,
            link_status TEXT NOT NULL DEFAULT 'candidate'
                CHECK (link_status IN ('candidate','confirmed','unresolved')),
            confidence REAL NOT NULL DEFAULT 0.5,
            created_at TEXT NOT NULL,
            UNIQUE(workstream_id,session_id,exchange_id)
        );
        CREATE INDEX IF NOT EXISTS idx_workstream_sessions_owner
            ON workstream_sessions(workstream_id,created_at,id);
        CREATE INDEX IF NOT EXISTS idx_workstream_sessions_session
            ON workstream_sessions(session_id,exchange_id);
        CREATE TABLE IF NOT EXISTS workstream_tasks (
            task_id TEXT PRIMARY KEY,
            workstream_id TEXT NOT NULL REFERENCES workstreams(workstream_id),
            canonical_label TEXT NOT NULL,
            lifecycle_status TEXT NOT NULL
                CHECK (lifecycle_status IN ('discussed','suggested','approved','started','completed','tested','failed','unresolved')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_workstream_tasks_owner
            ON workstream_tasks(workstream_id,lifecycle_status,updated_at);
        CREATE TABLE IF NOT EXISTS workstream_task_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id TEXT NOT NULL REFERENCES workstream_tasks(task_id),
            from_status TEXT,
            to_status TEXT NOT NULL,
            actor TEXT NOT NULL CHECK (actor IN ('user','assistant','system')),
            session_id TEXT NOT NULL,
            exchange_id TEXT NOT NULL,
            evidence_message_id INTEGER REFERENCES conversation_messages(id),
            work_checkpoint_session_id TEXT,
            evidence_kind TEXT NOT NULL DEFAULT 'dialogue_message',
            verification_kind TEXT,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            UNIQUE(task_id,to_status,session_id,exchange_id)
        );
        CREATE INDEX IF NOT EXISTS idx_workstream_task_events_task
            ON workstream_task_events(task_id,id);
        """)
        session_info = {
            str(row[1]): bool(row[3])
            for row in self.conn.execute("PRAGMA table_info(workstream_sessions)").fetchall()
        }
        if session_info.get("evidence_message_id"):
            self.conn.execute("DROP INDEX IF EXISTS idx_workstream_sessions_owner")
            self.conn.execute("DROP INDEX IF EXISTS idx_workstream_sessions_session")
            self.conn.execute(
                "ALTER TABLE workstream_sessions RENAME TO workstream_sessions_legacy"
            )
            self.conn.execute("""
                CREATE TABLE workstream_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workstream_id TEXT NOT NULL REFERENCES workstreams(workstream_id),
                    session_id TEXT NOT NULL,
                    exchange_id TEXT NOT NULL,
                    evidence_message_id INTEGER REFERENCES conversation_messages(id),
                    evidence_kind TEXT NOT NULL DEFAULT 'dialogue_user',
                    evidence_text TEXT,
                    work_checkpoint_session_id TEXT,
                    link_status TEXT NOT NULL DEFAULT 'candidate'
                        CHECK (link_status IN ('candidate','confirmed','unresolved')),
                    confidence REAL NOT NULL DEFAULT 0.5,
                    created_at TEXT NOT NULL,
                    UNIQUE(workstream_id,session_id,exchange_id)
                )
            """)
            legacy_columns = {
                str(row[1])
                for row in self.conn.execute(
                    "PRAGMA table_info(workstream_sessions_legacy)"
                ).fetchall()
            }
            checkpoint_expr = (
                "work_checkpoint_session_id"
                if "work_checkpoint_session_id" in legacy_columns else "NULL"
            )
            kind_expr = (
                "evidence_kind" if "evidence_kind" in legacy_columns
                else "'dialogue_user'"
            )
            text_expr = (
                "evidence_text" if "evidence_text" in legacy_columns else "NULL"
            )
            self.conn.execute(
                f"""INSERT INTO workstream_sessions
                    (id,workstream_id,session_id,exchange_id,evidence_message_id,
                     evidence_kind,evidence_text,work_checkpoint_session_id,
                     link_status,confidence,created_at)
                    SELECT id,workstream_id,session_id,exchange_id,evidence_message_id,
                           {kind_expr},{text_expr},{checkpoint_expr},
                           link_status,confidence,created_at
                    FROM workstream_sessions_legacy"""
            )
            self.conn.execute("DROP TABLE workstream_sessions_legacy")
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_workstream_sessions_owner ON workstream_sessions(workstream_id,created_at,id)"
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_workstream_sessions_session ON workstream_sessions(session_id,exchange_id)"
            )
        columns = {
            str(row[1])
            for row in self.conn.execute("PRAGMA table_info(workstream_sessions)").fetchall()
        }
        if "work_checkpoint_session_id" not in columns:
            self.conn.execute(
                "ALTER TABLE workstream_sessions ADD COLUMN work_checkpoint_session_id TEXT"
            )
        if "evidence_kind" not in columns:
            self.conn.execute(
                "ALTER TABLE workstream_sessions ADD COLUMN evidence_kind TEXT NOT NULL DEFAULT 'dialogue_user'"
            )
        if "evidence_text" not in columns:
            self.conn.execute(
                "ALTER TABLE workstream_sessions ADD COLUMN evidence_text TEXT"
            )
        event_columns = {
            str(row[1]): {"notnull": bool(row[3]), "type": str(row[2])}
            for row in self.conn.execute(
                "PRAGMA table_info(workstream_task_events)"
            ).fetchall()
        }
        if event_columns.get("evidence_message_id", {}).get("notnull"):
            # Earlier experimental schema required a dialogue message. Rebuild
            # it additively so real work-checkpoint evidence can be referenced
            # without fabricating a conversation_messages row.
            self.conn.execute("DROP INDEX IF EXISTS idx_workstream_task_events_task")
            self.conn.execute(
                "ALTER TABLE workstream_task_events RENAME TO workstream_task_events_legacy"
            )
            self.conn.execute("""
                CREATE TABLE workstream_task_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL REFERENCES workstream_tasks(task_id),
                    from_status TEXT,
                    to_status TEXT NOT NULL,
                    actor TEXT NOT NULL CHECK (actor IN ('user','assistant','system')),
                    session_id TEXT NOT NULL,
                    exchange_id TEXT NOT NULL,
                    evidence_message_id INTEGER REFERENCES conversation_messages(id),
                    work_checkpoint_session_id TEXT,
                    evidence_kind TEXT NOT NULL DEFAULT 'dialogue_message',
                    verification_kind TEXT,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    UNIQUE(task_id,to_status,session_id,exchange_id)
                )
            """)
            self.conn.execute(
                """INSERT INTO workstream_task_events
                   (id,task_id,from_status,to_status,actor,session_id,exchange_id,
                    evidence_message_id,verification_kind,notes,created_at)
                   SELECT id,task_id,from_status,to_status,actor,session_id,exchange_id,
                          evidence_message_id,verification_kind,notes,created_at
                   FROM workstream_task_events_legacy"""
            )
            self.conn.execute("DROP TABLE workstream_task_events_legacy")
            event_columns = {
                str(row[1])
                for row in self.conn.execute(
                    "PRAGMA table_info(workstream_task_events)"
                ).fetchall()
            }
        else:
            event_columns = set(event_columns)
        if "work_checkpoint_session_id" not in event_columns:
            self.conn.execute(
                "ALTER TABLE workstream_task_events ADD COLUMN work_checkpoint_session_id TEXT"
            )
        if "evidence_kind" not in event_columns:
            self.conn.execute(
                "ALTER TABLE workstream_task_events ADD COLUMN evidence_kind TEXT NOT NULL DEFAULT 'dialogue_message'"
            )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_workstream_task_events_task ON workstream_task_events(task_id,id)"
        )
        self.conn.commit()

    def _source_message(
        self, *, session_id: str, exchange_id: str,
        evidence_message_id: int | None = None, speaker: str | None = "user",
    ):
        if evidence_message_id is not None:
            row = self.conn.execute(
                """SELECT id,session_id,exchange_id,speaker,content,metadata_json
                   FROM conversation_messages WHERE id=?""",
                (int(evidence_message_id),),
            ).fetchone()
        elif speaker:
            row = self.conn.execute(
                """SELECT id,session_id,exchange_id,speaker,content,metadata_json
                   FROM conversation_messages
                   WHERE session_id=? AND exchange_id=? AND speaker=?
                   ORDER BY id LIMIT 1""",
                (str(session_id), str(exchange_id), str(speaker)),
            ).fetchone()
        else:
            row = self.conn.execute(
                """SELECT id,session_id,exchange_id,speaker,content,metadata_json
                   FROM conversation_messages
                   WHERE session_id=? AND exchange_id=?
                   ORDER BY CASE speaker WHEN 'assistant' THEN 0 ELSE 1 END,id LIMIT 1""",
                (str(session_id), str(exchange_id)),
            ).fetchone()
        if (
            row is None
            or str(row["session_id"] or "") != str(session_id or "")
            or str(row["exchange_id"] or "") != str(exchange_id or "")
        ):
            raise ValueError("workstream operation requires exact source exchange provenance")
        return row

    @staticmethod
    def _contains_any(text: str, markers: tuple[str, ...]) -> bool:
        normalized = normalize_topic_label(text)
        return any(normalize_topic_label(marker) in normalized for marker in markers)

    @classmethod
    def is_explicit_continuity_request(cls, text: str) -> bool:
        return cls._contains_any(text, cls.CONTINUITY_MARKERS)

    def ensure_candidate_workstream(
        self,
        *,
        project_key: str,
        title: str,
        session_id: str,
        exchange_id: str,
        evidence_message_id: int | None = None,
        work_checkpoint_session_id: str | None = None,
        source_text: str | None = None,
        source_kind: str = "dialogue_user",
        confidence: float = 0.65,
    ) -> str:
        """Create/reuse a candidate identity and attach one evidence-backed session."""
        workstream_id, project = _workstream_identity(project_key, title)
        normalized = normalize_topic_label(title)
        if evidence_message_id is not None or source_text is None:
            source = self._source_message(
                session_id=session_id,
                exchange_id=exchange_id,
                evidence_message_id=evidence_message_id,
                speaker="user",
            )
            if str(source["speaker"] or "") != "user":
                raise ValueError("candidate workstreams must originate from a user exchange")
            evidence_id = int(source["id"])
            evidence_kind = "dialogue_user"
            evidence_text = str(source["content"] or "")
        else:
            evidence_kind = str(source_kind or "").casefold()
            evidence_text = str(source_text or "").strip()
            if evidence_kind != "work_checkpoint_request" or not evidence_text:
                raise ValueError("non-dialogue workstream evidence requires a raw user request")
            evidence_id = None
        score = max(0.0, min(1.0, float(confidence)))
        same_session_confirmed = self.conn.execute(
            """SELECT 1 FROM workstream_sessions
               WHERE workstream_id=? AND session_id=? AND link_status='confirmed'
               LIMIT 1""",
            (workstream_id, str(session_id)),
        ).fetchone() is not None
        link_status = "confirmed" if same_session_confirmed else "candidate"
        now = _now()
        self.conn.execute(
            """INSERT OR IGNORE INTO workstreams
               (workstream_id,project_key,normalized_key,canonical_label,
                identity_status,lifecycle_status,created_at,updated_at)
               VALUES (?,?,?,?, 'candidate','proposed',?,?)""",
            (workstream_id, project, normalized, str(title).strip(), now, now),
        )
        self.conn.execute(
            """INSERT INTO workstream_sessions
               (workstream_id,session_id,exchange_id,evidence_message_id,evidence_kind,
                evidence_text,work_checkpoint_session_id,link_status,confidence,created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(workstream_id,session_id,exchange_id) DO UPDATE SET
                 evidence_message_id=COALESCE(
                   excluded.evidence_message_id,workstream_sessions.evidence_message_id
                 ),
                 evidence_kind=excluded.evidence_kind,
                 evidence_text=COALESCE(excluded.evidence_text,workstream_sessions.evidence_text),
                 work_checkpoint_session_id=COALESCE(
                   excluded.work_checkpoint_session_id,
                   workstream_sessions.work_checkpoint_session_id
                 ),
                 link_status=CASE
                   WHEN workstream_sessions.link_status='confirmed'
                     OR excluded.link_status='confirmed' THEN 'confirmed'
                   ELSE 'candidate'
                 END,
                 confidence=MAX(workstream_sessions.confidence,excluded.confidence)""",
            (
                workstream_id, str(session_id), str(exchange_id),
                evidence_id, evidence_kind, evidence_text,
                str(work_checkpoint_session_id or "").strip() or None,
                link_status, score, now,
            ),
        )
        self.conn.commit()
        return workstream_id

    def confirm_workstream(
        self,
        *,
        workstream_id: str,
        session_id: str,
        exchange_id: str,
        evidence_message_id: int | None = None,
    ) -> bool:
        """Confirm cross-session identity only from an explicit user continuity statement."""
        source = self._source_message(
            session_id=session_id,
            exchange_id=exchange_id,
            evidence_message_id=evidence_message_id,
        )
        if str(source["speaker"] or "") != "user" or not self._contains_any(
            str(source["content"] or ""), self.CONTINUITY_MARKERS
        ):
            raise ValueError("workstream confirmation requires an explicit user continuity statement")
        link = self.conn.execute(
            """SELECT id FROM workstream_sessions
               WHERE workstream_id=? AND session_id=? AND exchange_id=?""",
            (str(workstream_id), str(session_id), str(exchange_id)),
        ).fetchone()
        if link is None:
            raise ValueError("workstream session link must exist before confirmation")
        self.conn.execute(
            """UPDATE workstreams
               SET identity_status='confirmed',lifecycle_status='active',updated_at=?
               WHERE workstream_id=?""",
            (_now(), str(workstream_id)),
        )
        self.conn.execute(
            """UPDATE workstream_sessions SET link_status='confirmed',confidence=1.0
               WHERE workstream_id=? AND session_id=? AND exchange_id=?""",
            (str(workstream_id), str(session_id), str(exchange_id)),
        )
        self.conn.commit()
        return True

    def create_task(
        self,
        *,
        workstream_id: str,
        title: str,
        initial_status: str,
        actor: str,
        session_id: str,
        exchange_id: str,
        evidence_message_id: int | None = None,
        notes: str = "",
    ) -> str:
        """Create only a discussed/suggested task; approval is a separate transition."""
        status = str(initial_status or "").casefold()
        actor = str(actor or "").casefold()
        if status not in {"discussed", "suggested"}:
            raise ValueError("new tasks must begin as discussed or suggested")
        if actor not in {"user", "assistant"}:
            raise ValueError("task source actor must be user or assistant")
        if (status, actor) not in {("discussed", "user"), ("suggested", "assistant")}:
            raise ValueError("discussed tasks must come from users and suggestions from the assistant")
        source = self._source_message(
            session_id=session_id,
            exchange_id=exchange_id,
            evidence_message_id=evidence_message_id,
            speaker=actor,
        )
        if str(source["speaker"] or "") != actor:
            raise ValueError("task actor must match the source message speaker")
        normalized_title = normalize_topic_label(title)
        normalized_evidence = normalize_topic_label(source["content"])
        if not normalized_title or normalized_title not in normalized_evidence:
            raise ValueError("task title must be present in its source message")
        if self.conn.execute(
            "SELECT 1 FROM workstreams WHERE workstream_id=?",
            (str(workstream_id),),
        ).fetchone() is None:
            raise ValueError("unknown workstream identity")
        digest = hashlib.sha256(
            (str(workstream_id) + "\0" + normalized_title).encode("utf-8")
        ).hexdigest()[:24]
        task_id = f"task_{digest}"
        now = _now()
        self.conn.execute(
            """INSERT OR IGNORE INTO workstream_tasks
               (task_id,workstream_id,canonical_label,lifecycle_status,created_at,updated_at)
               VALUES (?,?,?,?,?,?)""",
            (task_id, str(workstream_id), str(title).strip(), status, now, now),
        )
        self.conn.execute(
            """INSERT OR IGNORE INTO workstream_task_events
               (task_id,from_status,to_status,actor,session_id,exchange_id,
                evidence_message_id,work_checkpoint_session_id,evidence_kind,
                notes,created_at)
               VALUES (?,NULL,?,?,?,?,?,NULL,'dialogue_message',?,?)""",
            (
                task_id, status, actor, str(session_id), str(exchange_id),
                int(source["id"]), str(notes or ""), now,
            ),
        )
        self.conn.commit()
        return task_id

    def transition_task(
        self,
        *,
        task_id: str,
        to_status: str,
        actor: str,
        session_id: str,
        exchange_id: str,
        evidence_message_id: int | None = None,
        work_checkpoint_session_id: str | None = None,
        verification_kind: str | None = None,
        notes: str = "",
    ) -> bool:
        """Record an evidence-backed lifecycle transition with explicit approval gates."""
        target = str(to_status or "").casefold()
        actor = str(actor or "").casefold()
        if target not in self.TASK_STATUSES:
            raise ValueError("unsupported task lifecycle status")
        if actor not in {"user", "assistant", "system"}:
            raise ValueError("unsupported task transition actor")

        checkpoint_id = str(work_checkpoint_session_id or "").strip()
        if checkpoint_id:
            if actor != "system" or evidence_message_id is not None:
                raise ValueError("work-checkpoint evidence is reserved for system outcome transitions")
            from lab_v4_dev.memory.session_state import get_session_by_id
            checkpoint = get_session_by_id(checkpoint_id)
            if (
                not isinstance(checkpoint, dict)
                or str(checkpoint.get("session_type") or "").casefold() != "work"
            ):
                raise ValueError("workstream transition requires an existing work checkpoint")
            context = checkpoint.get("context_state") or {}
            if not isinstance(context, dict):
                context = {}
            outcome = context.get("last_result") or {}
            if not isinstance(outcome, dict):
                outcome = {}
            source = {
                "speaker": "system",
                "content": json.dumps(outcome, ensure_ascii=False),
                "metadata_json": json.dumps(outcome, ensure_ascii=False),
            }
            source_id = None
            evidence_kind = "work_checkpoint"
            event_session_id = checkpoint_id
            event_exchange_id = checkpoint_id
            metadata = outcome
        else:
            source = self._source_message(
                session_id=session_id,
                exchange_id=exchange_id,
                evidence_message_id=evidence_message_id,
                speaker=actor if actor in {"user", "assistant"} else None,
            )
            speaker = str(source["speaker"] or "")
            if actor in {"user", "assistant"} and speaker != actor:
                raise ValueError("task transition actor must match source message speaker")
            source_id = int(source["id"])
            evidence_kind = "dialogue_message"
            event_session_id = str(session_id)
            event_exchange_id = str(exchange_id)
            try:
                metadata = json.loads(source["metadata_json"] or "{}")
            except (TypeError, ValueError, json.JSONDecodeError):
                metadata = {}
            if not isinstance(metadata, dict):
                metadata = {}

        row = self.conn.execute(
            "SELECT lifecycle_status,canonical_label FROM workstream_tasks WHERE task_id=?",
            (str(task_id),),
        ).fetchone()
        if row is None:
            raise ValueError("unknown workstream task")
        current = str(row["lifecycle_status"])
        if target not in self.TRANSITIONS.get(current, set()):
            raise ValueError(f"invalid task transition: {current} -> {target}")

        content = str(source["content"] or "")
        task_label = normalize_topic_label(row["canonical_label"])
        normalized_content = normalize_topic_label(content)
        if target == "approved" and (
            actor != "user"
            or not self._contains_any(content, self.APPROVAL_MARKERS)
            or task_label not in normalized_content
        ):
            raise ValueError(
                "task approval requires explicit user approval naming the task"
            )
        if target == "started" and (
            actor != "user"
            or not self._contains_any(
                content, ("ابدأ", "نفذ", "نفّذ", "باشر", "start", "execute")
            )
            or task_label not in normalized_content
        ):
            raise ValueError(
                "task start requires an explicit user execution request naming the task"
            )
        response_status = str(
            metadata.get("response_status")
            or metadata.get("execution_status")
            or metadata.get("status")
            or ""
        ).casefold()
        if target == "completed" and not (
            bool(metadata.get("executed"))
            and response_status in {"success", "completed"}
        ):
            raise ValueError("task completion requires a successful executed result")
        if target == "tested" and not (
            str(verification_kind or "").casefold() == "test"
            and str(metadata.get("test_status") or "").casefold() in {"passed", "success"}
        ):
            raise ValueError("tested status requires explicit passing test evidence")
        if target == "failed" and not (
            bool(metadata.get("response_failed"))
            or response_status in {"failed", "error", "timeout"}
        ):
            raise ValueError("failed status requires failure evidence")

        now = _now()
        cursor = self.conn.execute(
            """INSERT OR IGNORE INTO workstream_task_events
               (task_id,from_status,to_status,actor,session_id,exchange_id,
                evidence_message_id,work_checkpoint_session_id,evidence_kind,
                verification_kind,notes,created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                str(task_id), current, target, actor, event_session_id,
                event_exchange_id, source_id, checkpoint_id or None,
                evidence_kind, verification_kind, str(notes or ""), now,
            ),
        )
        if cursor.rowcount <= 0:
            self.conn.commit()
            return False
        self.conn.execute(
            """UPDATE workstream_tasks SET lifecycle_status=?,updated_at=?
               WHERE task_id=?""",
            (target, now, str(task_id)),
        )
        self.conn.commit()
        return True

    def transition_task_from_checkpoint(
        self,
        *,
        task_id: str,
        to_status: str,
        work_checkpoint_session_id: str,
        verification_kind: str | None = None,
        notes: str = "",
    ) -> bool:
        """Apply a completed/tested/failed transition from a saved work result."""
        checkpoint_id = str(work_checkpoint_session_id or "").strip()
        if not checkpoint_id:
            raise ValueError("work checkpoint ID is required")
        return self.transition_task(
            task_id=task_id,
            to_status=to_status,
            actor="system",
            session_id=checkpoint_id,
            exchange_id=checkpoint_id,
            work_checkpoint_session_id=checkpoint_id,
            verification_kind=verification_kind,
            notes=notes,
        )

    def get_workstream(self, workstream_id: str) -> dict:
        wanted = str(workstream_id or "").strip()
        row = self.conn.execute(
            "SELECT * FROM workstreams WHERE workstream_id=?",
            (wanted,),
        ).fetchone()
        if row is None:
            return {}
        sessions = self.conn.execute(
            """SELECT * FROM workstream_sessions
               WHERE workstream_id=? ORDER BY created_at,id""",
            (wanted,),
        ).fetchall()
        tasks = self.conn.execute(
            """SELECT * FROM workstream_tasks
               WHERE workstream_id=? ORDER BY created_at,task_id""",
            (wanted,),
        ).fetchall()
        task_ids = [str(item["task_id"]) for item in tasks]
        task_events = []
        if task_ids:
            placeholders = ",".join("?" for _ in task_ids)
            task_events = self.conn.execute(
                f"""SELECT * FROM workstream_task_events
                    WHERE task_id IN ({placeholders}) ORDER BY id""",
                task_ids,
            ).fetchall()
        return {
            "workstream": dict(row),
            "sessions": [dict(item) for item in sessions],
            "tasks": [dict(item) for item in tasks],
            "task_events": [dict(item) for item in task_events],
        }

    def search_workstreams(self, *, project_key: str | None = None, limit: int = 50) -> list[dict]:
        sql = "SELECT * FROM workstreams WHERE 1=1"
        params = []
        if project_key:
            sql += " AND project_key=?"
            params.append(os.path.realpath(os.path.expanduser(str(project_key))))
        sql += " ORDER BY updated_at DESC LIMIT ?"
        params.append(max(1, min(200, int(limit))))
        return [dict(row) for row in self.conn.execute(sql, params).fetchall()]
