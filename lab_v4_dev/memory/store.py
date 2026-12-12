"""
P07 — Memory Ownership Facade.

MemoryStore is the canonical owner-facing boundary for session memory,
task history, lessons, durable conversation evidence, facts and reusable skills.
"""
from .db import Database
from .session import Session
from .task_history import TaskHistory
from .lessons import Lessons
from .conversation_archive import ConversationArchive
from .workstream_store import WorkstreamStore


class MemoryStore:
    """Canonical semantic owner of the Memory subsystem."""

    def __init__(self, db: Database):
        if db is None:
            raise ValueError("MemoryStore requires a Database instance")
        if getattr(db, "conn", None) is None:
            db.connect()
        self.db = db
        self.session = Session(db)
        self.tasks = TaskHistory(db)
        self.lessons = Lessons(db)
        # One durable append-only archive shares the existing SQLite database.
        # It does not replace or mutate legacy JSON session checkpoints.
        self.conversations = ConversationArchive(db)
        self.workstreams = WorkstreamStore(db)

    def _record_event(self, event_type: str, payload: dict | None = None) -> bool:
        try:
            self.db.record_event("session_task_lesson", event_type, payload or {})
            return True
        except Exception:
            return False

    def start_session(self):
        session_id = self.session.start()
        self._record_event("session_started", {"session_id": session_id})
        return session_id

    def record_task(self):
        result = self.session.record_task()
        self._record_event("task_count_incremented")
        return result

    def record_file_modified(self):
        result = self.session.record_file_modified()
        self._record_event("file_change_count_incremented")
        return result

    def record_error(self):
        result = self.session.record_error()
        self._record_event("error_count_incremented")
        return result

    def end_session(self):
        summary = self.session.end()
        self._record_event("session_ended", {"session_id": self.session.session_id})
        return summary

    def session_summary(self):
        return self.session.summary()

    def add_task(self, intent: str, plan: str = None):
        task_id = self.tasks.add(intent, plan)
        self._record_event("task_created", {"task_id": task_id})
        return task_id

    def update_task_status(self, task_id: int, status: str):
        result = self.tasks.update_status(task_id, status)
        self._record_event("task_status_changed", {
            "task_id": int(task_id), "status": str(status),
        })
        return result

    def get_task(self, task_id: int):
        return self.tasks.get(task_id)

    def recent_tasks(self, limit: int = 10):
        return self.tasks.recent(limit)

    def search_tasks(self, query: str, limit: int = 10):
        return self.tasks.search(query, limit)

    def recent_memory_events(self, limit: int = 20):
        try:
            return self.db.recent_events(limit, owner="session_task_lesson")
        except Exception:
            return []

    def task_status_counts(self):
        return self.tasks.count_by_status()

    def record_lesson(self, error_pattern: str, solution: str, success: bool):
        result = self.lessons.record(error_pattern, solution, success)
        self._record_event("lesson_updated", {"success": bool(success)})
        return result

    def find_lesson(self, error_pattern: str):
        return self.lessons.find(error_pattern)

    def lesson_success_rate(self, error_pattern: str):
        return self.lessons.success_rate(error_pattern)

    def all_lessons(self):
        return self.lessons.all_lessons()

    # Conversation evidence and long-term knowledge facade.
    def search_conversations(self, query: str, *, session_id: str | None = None,
                             limit: int = 20):
        return self.conversations.search_messages(
            query, session_id=session_id, limit=limit
        )

    def read_conversation_context(self, message_id: int, *, before: int = 2,
                                  after: int = 2):
        return self.conversations.read_context(
            message_id, before=before, after=after
        )

    def load_conversation_exchanges(self, session_id: str):
        return self.conversations.load_exchanges(session_id)

    def search_topics(self, query: str = "", *, limit: int = 20):
        return self.conversations.search_topics(query, limit=limit)

    def get_topic_history(self, topic_id: str, *, limit: int = 100):
        return self.conversations.get_topic_history(topic_id, limit=limit)

    def record_topic_relation(self, **relation):
        return self.conversations.record_topic_relation(**relation)

    def get_topic_relations(self, topic_id: str, **filters):
        return self.conversations.get_topic_relations(topic_id, **filters)

    def ensure_candidate_workstream(self, **workstream):
        return self.workstreams.ensure_candidate_workstream(**workstream)

    def confirm_workstream(self, **workstream):
        return self.workstreams.confirm_workstream(**workstream)

    def create_workstream_task(self, **task):
        return self.workstreams.create_task(**task)

    def transition_workstream_task(self, **transition):
        return self.workstreams.transition_task(**transition)

    def transition_workstream_task_from_checkpoint(self, **transition):
        return self.workstreams.transition_task_from_checkpoint(**transition)

    def get_workstream(self, workstream_id: str):
        return self.workstreams.get_workstream(workstream_id)

    def search_workstreams(self, **filters):
        return self.workstreams.search_workstreams(**filters)

    def save_fact(self, **fact):
        return self.conversations.save_fact(**fact)

    def save_user_fact(self, **fact):
        return self.conversations.save_user_fact(**fact)

    def save_agent_knowledge(self, **fact):
        return self.conversations.save_agent_knowledge(**fact)

    def save_assistant_suggestion(self, **fact):
        return self.conversations.save_assistant_suggestion(**fact)

    def search_facts(self, query: str = "", **filters):
        return self.conversations.search_facts(query, **filters)

    def search_relevant_facts(self, query: str, **filters):
        return self.conversations.search_relevant_facts(query, **filters)

    def save_skill(self, **skill):
        return self.conversations.save_skill(**skill)

    def record_skill_run(self, skill_id: int, **result):
        return self.conversations.record_skill_run(skill_id, **result)

    def search_skills(self, query: str = "", **filters):
        return self.conversations.search_skills(query, **filters)

    def search_relevant_skills(self, query: str = "", **filters):
        return self.conversations.search_relevant_skills(query, **filters)
