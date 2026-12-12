# Phase 1 Progress — Memory, Retrieval, Topic and Work Continuity Audit

Date: 2026-12-11
Repository: felinelux10-web/CyberLab-Agent
Approved branch: work/FRIENDLY-DIALOGUE-REPAIR-01
Active implementation path: lab_v4_dev/
Legacy path: lab_v4/ (not treated as active implementation)

## Status

- Remote static source audit: COMPLETED for the files listed below.
- Local Termux state and runtime database inspection: NOT VERIFIED in this environment.
- Phase 1 acceptance gate: OPEN. No production Python, database, archive, or runtime data was modified.
- No tests were run by this audit. Historical test counts in WORK_LEDGER.md are not represented as tests run against the current branch head.

## Baseline and repository state

- Remote branch existence verified.
- Remote branch SHA at audit start: a16d05bf3e94b2cedafca394691a33f1b95a2225 (commit dated 2026-12-10; message: Recognize the original hamza spelling in context-source session guards).
- Local Termux SHA reported in the latest prior inspection: cff6f74 (short SHA); it was not independently readable from this environment.
- The prior Termux inspection reported the remote branch 55 commits ahead of local and a modified execution_audit.json. Local Git status and file hash were not re-read in this audit.
- docs/WORK_LEDGER.md exists remotely and was last updated 2026-12-08.
- docs/PHASE1_PROGRESS.md did not exist at the audited remote branch head.
- No fetch/merge, reset, stash, branch creation, force push, or local file operation was performed.

## Files and components inspected

- lab_v4_dev/core/agent.py
- lab_v4_dev/conversation/conversation_manager.py
- lab_v4_dev/conversation/dialogue_memory.py
- lab_v4_dev/conversation/dialogue_contract.py
- lab_v4_dev/context/context_store.py
- lab_v4_dev/core/contracts.py
- lab_v4_dev/core/project_context.py
- lab_v4_dev/memory/db.py
- lab_v4_dev/memory/schema.sql
- lab_v4_dev/memory/store.py
- lab_v4_dev/memory/session_state.py
- lab_v4_dev/memory/conversation_archive.py
- lab_v4_dev/memory/dialogue_knowledge.py
- lab_v4_dev/memory/evidence_retriever.py
- lab_v4_dev/awareness/knowledge_retriever.py
- lab_v4_dev/awareness/project_knowledge.py
- lab_v4_dev/project_knowledge/change_planner.py
- lab_v4_dev/project_knowledge/execution_audit_logger.py
- lab_v4_dev/project_knowledge/execution_audit_store.py
- lab_v4_dev/core/audit.py
- tests/test_project_memory_knowledge_routing.py
- docs/WORK_LEDGER.md

## Existing storage and execution path

1. Agent.boot creates Database, applies lab_v4_dev/memory/schema.sql, checks SQLite integrity, and creates MemoryStore.
2. MemoryStore owns Session, TaskHistory, Lessons, and ConversationArchive on the same SQLite connection.
3. Agent.boot migrates legacy JSON dialogue sessions and structured facts into the SQLite archive using migration markers; source JSON files are documented as retained.
4. Agent creates DialogueMemory, ContextStore, Orchestrator, and ConversationManager.
5. Agent.run calls ConversationManager.process with a request-scoped context. After the turn, the new canonical exchange is appended to ConversationArchive for the permitted dialogue routes; dialogue checkpoints are stored separately from work checkpoints.
6. ConversationManager resolves the selector and final route. Saved-session lookup uses session_state.py; local evidence retrieval uses dialogue_knowledge.py and EvidenceRetriever. Provider composition is separately gated by RouteDecision.

## Existing capabilities and status

| Capability | Finding | Status |
|---|---|---|
| Raw dialogue archive | SQLite conversation_sessions and conversation_messages with session/exchange identity, order, speaker, source, topic, metadata and timestamps | EXISTS; integrated in Agent boot/run path |
| Search index | Optional FTS5 plus SQL LIKE fallback; normalized FTS migration/rebuild path | EXISTS; runtime FTS availability not verified on Termux |
| Legacy session archive | session_state.json, session_archive.json and per-session detail files; searchable index is unbounded while recent UI view is bounded | EXISTS; local file contents not inspected |
| Dialogue working memory | DialogueState retains 8 turns; checkpoint retains up to 32 successful and failed exchanges separately | EXISTS; intentionally bounded |
| Durable transcript | ConversationArchive stores canonical exchanges in SQLite independently of the bounded dialogue snapshot | EXISTS; migration and append integration visible in source |
| Fact provenance | memory_facts stores speaker, source kind, source session/exchange, evidence message, confidence, status, temporal fields, verification and origin; validate_fact checks source identity | EXISTS; schema and validation code present |
| Saved dialogue retrieval | session search reads detail/archive/SQLite evidence; dialogue_knowledge ranks source exchanges locally using normalized Arabic tokens, synonyms, BM25 and character similarity | EXISTS and CALLED by session search; synthetic tests present |
| Speaker/type distinction | knowledge extraction distinguishes user corrections, preferences, constraints, decisions, requests, questions, assistant suggestions, explanations and non-answers | PARTIAL; heuristic classification, not a universal evidence state machine |
| Topic identity | topic_id is currently derived from free-text target; session analysis builds per-session topic lists and heuristic repeated-topic clusters | PARTIAL; no verified stable cross-session topic registry or taxonomy |
| Topic relations | dialogue analysis derives some exchange-level relationships; ProjectKnowledgeEntity/Relationship models repository entities and code structure | PARTIAL; no verified durable cross-session topic graph |
| Project continuity | session checkpoints store goals, progress, decisions, pending tasks, files and next step; recoverable_work_checkpoint validates a concrete goal/next step plus file or execution intent | PARTIAL; checkpoint is session/project-root oriented, not a durable multi-session workstream graph |
| Project model | project_knowledge models repository AST entities and relationships; project registry tracks active projects | EXISTS for code/project inventory; not equivalent to user workstreams |
| Session types | session_type and type-specific selectors exist | PARTIAL; one primary type does not fully represent multiple simultaneous session purposes |
| EvidenceRetriever integration | Explicitly scoped live retrieval is called by ConversationManager through retrieve_dialogue_evidence(scope="live"). Saved factual recall is called by orchestrator_handlers/sessions.py through retrieve_dialogue_evidence(scope="saved"). dialogue_knowledge delegates both explicit scopes to EvidenceRetriever. The separate session discovery search_sessions path ranks candidate sessions; EvidenceRetriever implements all_saved, but no production caller for all_saved was found in the inspected call graph. | EXISTS; live and saved integration CONFIRMED; all_saved production use NOT FOUND in inspected call graph |\n| Provider independence | dialogue_knowledge's saved-dialogue ranking is local; route decisions gate provider permission | LOCAL retrieval implementation exists; end-to-end offline behavior not run here |

## Confirmed gaps

1. Stable topic identity is not implemented as a durable first-class cross-session entity. topic_id can be a text target; a text value is not a stable topic identifier.
2. Topic appearances and topic taxonomy are not independently persisted as a durable graph with source message/exchange links. Existing per-session analysis and repeated-topic clustering are useful primitives, not the full requested model.
3. Cross-session project/workstream ownership is not proven. Existing work checkpoints capture progress fields, but no durable workstream identity was found linking multiple sessions, topics, and tasks under one project lifecycle.
4. The current work checkpoint can synthesize next_step as a generic continuation label after successful execution. That must not be confused with a user-approved next step.
5. Session search has a general search_sessions API without an exclude_session_id parameter. Some previous-dialogue selection paths explicitly exclude the live session, but default historical exclusion is not universal at the search API boundary.
6. DialogueMemory is intentionally non-persistent and bounded; durability depends on Agent's checkpoint and SQLite append path. Failures in either handoff need explicit integration coverage.
7. The distinction between a discussion, a suggestion, an accepted decision, an executed task, and a verified test result exists in fragments across knowledge classification and work checkpoint fields; it is not yet one consistent lifecycle contract.

## Data safety finding: execution_audit.json

- core.audit.emit_event reads and appends structured audit records, then writes through its atomic writer.
- ExecutionAuditLogger defaults to fresh=True, initializes an empty in-memory list, and ExecutionAuditStore.save replaces the configured file with write_text.
- The two writers use incompatible record schemas: timestamp/event/source/context/details versus event/data.
- change_planner imports and uses ExecutionAuditLogger for simulation events.
- This is a confirmed conflicting-writer design and a potential logical data-loss / mixed-schema / non-atomic-write risk. The exact production CWD, actual same-file collision, and causal link to the locally modified audit file remain unverified.
- Both paths contain CYBERLAB_TEST_RUNTIME_DIR handling, but no end-to-end test proving the two writers cannot overwrite one another was run in this audit.

## Proposed minimal repair design (subject to Phase 1 local gate)

1. Preserve ConversationArchive as the canonical raw-message store and keep legacy JSON checkpoints readable and non-destructively migratable.
2. Reuse existing provenance-aware memory_facts and dialogue_knowledge extraction; do not create a second raw archive or a second general-purpose memory engine.
3. If runtime/schema inspection confirms the gap, add the smallest additive topic identity/appearance/relation records to the existing SQLite archive. Topic identity, each appearance, and classification must be separate concepts; every appearance must retain source session, exchange and message provenance. Use deterministic, conservative matching and explicit unresolved/ambiguous states; do not merge by broad word similarity alone.
4. Extend the existing project/work checkpoint model with stable project/workstream/task identity and cross-session evidence links only after confirming that current project registry and checkpoint files cannot express these relations safely.
5. Represent task lifecycle explicitly: discussed, suggested, approved, started, completed, tested, failed, unresolved. A generated or inferred next step must remain a suggestion unless the user approved it.
6. Keep search, evidence presentation, user confirmation, and context activation separate. Historical search must not activate a saved session; saved-dialogue search should exclude the live session by default unless explicitly requested.
7. Keep evidence retrieval local-first. Provider use may improve wording only when the final route allows it and must not replace local source evidence.
8. Unify audit ownership before running mutation-heavy tests: one canonical writer/path/schema with atomic persistence and regression coverage for mixed callers. Preserve existing records during any migration.

## Expected files to change only if the local audit confirms necessity

- lab_v4_dev/memory/conversation_archive.py — additive topic/workstream provenance persistence only if no suitable existing representation exists.
- lab_v4_dev/memory/dialogue_knowledge.py — topic extraction/identity matching and appearance ranking using existing raw exchanges.
- lab_v4_dev/memory/evidence_retriever.py — historical scope and live-session exclusion contract if not already enforceable at caller boundary.
- lab_v4_dev/memory/session_state.py — integrate project/workstream checkpoints and selector behavior without replacing existing JSON records.
- lab_v4_dev/core/agent.py — lifecycle persistence handoff only if tests show a missing/incorrect integration.
- lab_v4_dev/conversation/conversation_manager.py — narrow routing/confirmation corrections only; no broad rewrite.
- lab_v4_dev/core/audit.py, lab_v4_dev/project_knowledge/execution_audit_store.py, lab_v4_dev/project_knowledge/execution_audit_logger.py, lab_v4_dev/project_knowledge/change_planner.py — unify the two audit writers if caller/path verification confirms same-file ownership.
- Focused tests under tests/ for topic identity, source provenance, workstream continuity, route activation boundaries, and audit writer interaction.

## Tests and evidence

- No tests were executed during this remote static audit.
- tests/test_project_memory_knowledge_routing.py exists and includes saved-dialogue multi-store search coverage, including partial archive reconciliation and exclusion of system-only history.
- WORK_LEDGER.md reports prior historical full-suite and focused test results, including a 1331-test run, but that result is not independently tied here to the current remote head a16d05bf3e94b2cedafca394691a33f1b95a2225.
- The exact local SQLite schema/data, real sessions 72–75, Android runtime, FTS5 availability, actual audit-file contents, and post-test hashes remain unverified in this environment.

## Phase 1 acceptance gate

Remote source inventory and static path tracing are substantially complete. The gate remains OPEN because the local working tree and sensitive-file baseline cannot be re-read here, the actual Termux database/archive contents are unavailable, and no isolated test run was performed against the current branch state.

Before Phase 2 production changes: reconcile the local cff6f74 / remote a16d05 divergence using the approved fast-forward-only procedure after preserving and accounting for the local execution_audit.json modification; verify the current local/remote SHA and Git status; capture hashes of sensitive files; inspect actual SQLite tables/indexes and session/archive counts; then run only isolated targeted tests and confirm audit/archive hashes remain unchanged.

## Last verified point

- Remote branch head at audit start: a16d05bf3e94b2cedafca394691a33f1b95a2225.
- Last action: remote read-only source inspection and documentation preparation.
- Production code/database/archive changes: none.
- Next step: complete local baseline/data/test-isolation verification, then pass the Phase 1 gate before implementing Phase 2.


## Local Termux verification received — 2026-12-11

The user ran the approved fast-forward-only synchronization and read-only SQLite inspection and supplied the complete terminal output.

- Local branch before sync: `cff6f74df3be4e6d117a0c425c108fdf22e2d1fc`.
- Local branch after sync: `63abfb1a821a7a46fc4c10a194e7f06f3517f5d7`, matching the remote checkpoint.
- The local `execution_audit.json` modification was preserved across the fast-forward. Git still reports `M execution_audit.json`.
- SHA256 of the modified local `execution_audit.json` at this checkpoint: `690befd7316575e5d33459143b0a03dcd0ad0accff1a0a063c41ef7fc2cdfece`.
- SHA256 of local `lab_v4_dev/memory/agent.db`: `926de76e1b7a24441aec710cc5538f9b995241a4233234e5041bbe98b4e701b7`.
- Read-only SQLite `PRAGMA integrity_check`: `ok`.
- Observed table counts: conversation_sessions=87, conversation_messages=1234, memory_facts=243, memory_events=169, sessions=1172, tasks=46, lessons=2.
- No test was run in the supplied command. These hashes are pre-test baselines, not post-test verification.

## Additional source-path correction

Correction to the earlier correction: targeted call-site tracing at branch head c77022d found a real live-path invocation. ConversationManager calls retrieve_dialogue_evidence(..., scope="live") in its live dialogue-history/evidence path (conversation_manager.py around line 5872); dialogue_knowledge.retrieve_dialogue_evidence delegates every explicit scope to EvidenceRetriever.retrieve. EvidenceRetriever._retrieve_live then combines the exact-session live snapshot with exact-session SQLite search/read_context evidence, ranks it through _retrieve_dialogue_evidence_core, and attaches evidence_scope/source_session_id provenance. Therefore live EvidenceRetriever integration is CONFIRMED. The saved-session discovery path first uses search_sessions to identify candidate sessions; the factual recall handler then calls retrieve_dialogue_evidence(scope="saved") for the selected exact session. This confirms the saved scope is active in saved factual recall. No production call to scope="all_saved" was found in the inspected repository call graph; its implementation exists, but active use is not established. The earlier claim that no live call site was found was incorrect and must not be used as a basis for Phase 2 design.

## Phase 1 gate update

- Repository identity, approved branch, remote/local SHA equality, preserved dirty-file state, SQLite integrity, and actual table counts are now verified from user-supplied Termux output.
- The gate remains OPEN for one remaining safety item: isolated targeted tests must be run locally with before/after hashes for `execution_audit.json` and the live database. No test result is inferred from the pre-test baseline.
- The cross-session topic identity and workstream linkage gaps remain design findings; implementation is deferred until the test-isolation gate is closed.


## Isolated test and sensitive-data gate — 2026-12-11

User-supplied Termux output confirms the following on the approved branch:

- Fast-forward sync completed to local HEAD `c77022d69d7c87c010dd4d3c7a6552c0e0b7dff2`.
- Targeted tests: `tests/test_execution_audit_store_runtime_isolation.py`, `tests/test_p10_knowledge_router_contract.py`, and `tests/test_project_memory_knowledge_routing.py`: **26 passed in 5.95s**.
- `execution_audit.json` SHA256 remained `690befd7316575e5d33459143b0a03dcd0ad0accff1a0a063c41ef7fc2cdfece` before and after.
- `lab_v4_dev/memory/agent.db` SHA256 remained `926de76e1b7a24441aec710cc5538f9b995241a4233234e5041bbe98b4e701b7` before and after.
- Final Git status remained only `M execution_audit.json`; the pre-existing local modification was preserved.
- The isolated test/data-protection gate is **PASSED**. This is not a full-suite result and does not by itself close all Phase 1 design/audit questions.

## Updated Phase 1 status

The Termux baseline, SQLite integrity check, targeted test isolation, and sensitive-file hash checks are now verified. The remaining Phase 1 work is the caller-graph and schema-level verification needed to distinguish (a) session discovery, (b) exchange-level evidence retrieval, (c) evidence validation, and (d) context activation. In particular, confirm the exact all_saved scope status and how the current-session boundary is enforced, and whether topic/workstream identity is durably represented before proposing schema changes. No production code change is authorized by these findings alone.


## Saved-scope caller verification — 2026-12-11

A repository-tree and caller-graph pass after the previous update established the saved factual-recall path:

- `lab_v4_dev/core/orchestrator_handlers/sessions.py` imports `retrieve_dialogue_evidence` for `report_mode == "recall"` and calls it with `scope="saved"` plus the selected session ID (around lines 473–481).
- The helper delegates explicit scopes to `EvidenceRetriever.retrieve`; the retriever validates that the record and embedded session ID match the requested saved session and that its type is `dialogue`.
- Therefore both `live` and `saved` scopes are integrated. `all_saved` is implemented but no production call site was found in the inspected repository tree; do not treat it as an active cross-session evidence path.
- Saved-session discovery (`search_sessions`) and selected-session factual evidence retrieval are distinct stages. Discovery ranks candidate sessions; the recall handler retrieves source exchanges only after a selected session is resolved.


## Session-selection boundary finding — 2026-12-11

- `ConversationManager.finalize_route` resolves a unique `search` selector with `search_sessions(query, limit=2)`; the sessions handler also searches candidates with `search_sessions(query, limit=5)`.
- `search_sessions` iterates the complete saved-session index and has no `exclude_session_id` parameter. The ordinary named-topic saved-session search therefore does not, at this API boundary, guarantee exclusion of the current live dialogue.
- The dedicated `previous_dialogue` selector does pass the current dialogue ID to `get_previous_saved_dialogue(exclude_session_id=...)`. The live EvidenceRetriever also validates an exact live session ID and filters candidate exchanges to that ID. These narrower safeguards do not establish a global saved-search exclusion rule.
- This is a confirmed contract gap, not yet a reproduced user-visible misselection. Before changing it, test whether the current live dialogue is indexed as a saved dialogue at the moment the selector runs, and define whether explicit user requests may include the current session.
- In the saved search handler, multiple equally top-scoring sessions trigger clarification; a single top candidate is selected. No cross-session raw-exchange retrieval is used for this selector: the chosen saved session is then queried through `scope="saved"`.

## Topic/workstream representation — schema confirmation

- `dialogue_knowledge.py` assigns extracted `topic_id` from the free-text exchange target (`target or None)); the topic list and repeated-topic clusters are computed inside one session analysis.
- The active SQLite schema contains canonical `conversation_sessions`, `conversation_messages`, `memory_facts`, and skill/task tables, but no dedicated topic identity, topic appearance, topic relation, or workstream tables were found in `conversation_archive.py` initialization or `schema.sql`.
- `memory_facts.topic_id` is a provenance attribute for facts, not proof of a durable topic entity/appearance graph. `project_context.py` and the project registry represent active project roots, not a cross-session user workstream graph.
- The requested project → workstream → topic/task → session → exchange/message structure is therefore not currently represented as a durable first-class relational model. This confirms the design gap; it does not yet justify adding tables until the Phase 2 design specifies minimum entities, identity rules, migration behavior, and provenance constraints.


## Implementation follow-through — 2026-12-12

**Current branch:** `work/FRIENDLY-DIALOGUE-REPAIR-01`  
**Verified source SHA:** `3d6abd24b7416b14708cead0c76fefffac6c2e55`  
**CI at this SHA:** full suite **1383 passed**; dialogue regressions **664 passed**. Both jobs completed successfully.

### Changes now implemented

1. **Saved-session discovery boundary**
   - `search_sessions` accepts an optional exact `exclude_session_id`.
   - The live dialogue owner is excluded in both route finalization and the saved-session restore handler.
   - Exclusion occurs before candidate content loading and ranking.
   - General session listing and searches that do not request this exclusion retain their existing behavior.

2. **Execution audit ownership**
   - `ExecutionAuditStore` resolves its default path through the canonical `core.audit` path resolver, rather than the process working directory.
   - Logger writes append through the canonical event writer; a fresh per-plan logger no longer truncates the durable journal.
   - Legacy `event/data` records are normalized on read without dropping their payload. The original missing timestamp is explicitly represented as unknown.
   - Compatibility `save` merges records through the atomic writer instead of replacing the journal.
   - Runtime-isolation tests verify that test writes do not touch the repository audit file.

3. **Durable topic identity and evidence**
   - Added `dialogue_topics`, `dialogue_topic_appearances`, and `dialogue_topic_relations`.
   - Topic IDs are deterministic from conservative orthographic normalization; no fuzzy matching or synonym merging is used.
   - Each appearance points to its source user message and records explicit versus contextual classification and confidence.
   - A one-time SQLite backfill imports existing user-message topic labels.
   - Topic relations require both topic labels and an explicit relation marker in the cited user message.
   - Legacy `topic_id` labels remain intact; stable IDs are exposed separately as `topic_identity_id`.

4. **Project workstream continuity**
   - Added `workstreams`, `workstream_sessions`, `workstream_tasks`, and `workstream_task_events`.
   - Executed work checkpoints can create candidate workstream links carrying the raw request and the saved work-checkpoint ID, without inserting work-only turns into the dialogue transcript.
   - Candidate identity is project-scoped and exact-label based. It is not confirmed merely because two sessions have similar wording.
   - Explicit requests such as “تابع نفس العمل” resolve a single candidate/confirmed workstream, restore only its recoverable checkpoint, and never execute the saved next step.
   - Ambiguous candidates produce clarification rather than an automatic choice.
   - Confirmation is recorded only after the explicit user continuation exchange is archived.
   - Task states distinguish discussed, suggested, approved, started, completed, tested, failed, and unresolved. Approval/start require user evidence naming the task; completion requires an executed successful checkpoint; testing requires passing test evidence; failure requires failure evidence.
   - Workstream schema migrations preserve earlier experimental rows while allowing checkpoint-only evidence without synthetic dialogue messages.

### Local runtime gate still open

CI verifies the code contracts and isolated SQLite behavior; it does **not** verify the user's current Termux database or filesystem. After this branch is synchronized, the remaining acceptance work is to replay the actual saved session 72 and session 75 against the local database, verify SQLite-only orphan recovery, exercise the project-memory and art-topic recall prompts without provider dependence, and measure the phone-cleaner effects against the accessible Termux filesystem. Provider HTTP 401 remains a separate credential/runtime issue and is not claimed fixed by these local-first changes.

No broad `ConversationManager.process` refactor was included. No local Termux database or user audit file was accessed by these remote CI changes.
