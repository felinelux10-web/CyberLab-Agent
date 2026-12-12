# Work Ledger — Dialogue and Memory Repair

Last updated: 2026-12-08

## Repository and execution boundary

- Repository: `felinelux10-web/CyberLab-Agent`
- Target branch: `work/FRIENDLY-DIALOGUE-REPAIR-01`
- Previous accepted behavioral baseline before Phase B: `4bbfc4d28f714db4d61e970eb3eb5d89c734d4ae`
- Phase B completion checkpoint (historical): `1ed39b69d95cc0c8157b019d233dd24aada47656`
- Current live-repair code checkpoint: `08dc330342b3dd1d62479c49c4e1d019b95c7754`
- Work was applied to the existing remote repair branch only.
- No `main`/ `master` branch was modified.
- No changes were applied to the user's local Termux working copy in this phase.

## Accepted repairs

### 1. Late session-detail recovery

Commit: `12db6bb4c7348e15d720245e2c784285b3a7f078`

- Recovery no longer treats the first scan of an existing-but-empty details directory as final.
- A details-directory signature is cached.
- A changed directory signature triggers another recovery attempt.
- Regression coverage: a legacy 100-entry index is scanned while the details directory is empty; an older detail file appears later and is recovered on the next lookup.

### 2. Saved detail versus stale singleton cache

Commit: `c145a178127fe29c2b0435fc15a4cb664c93877a`

- `get_session_by_id` now prefers the exact per-session detail record.
- The singleton `project_knowledge` cache is only a fallback when the detail file is absent or invalid.
- Regression coverage verifies that a stale current checkpoint cannot shadow newer saved-session details.

### 3. Required full-suite CI gate

Commit: `dc009f08cf72e59f1147db43797f27da8bcc2407`

- Removed `continue-on-error` from the full-suite job.
- The full project test suite is now a required CI gate.

### 4. Exchange identity and duplicate preservation

Commits: `d0d9060bd41dc1a81313bf5c6ff613599ef0b8b7`, `6e0df3653c0bcc4ced9ded2ea22b17442ac58c37`

- Distinct exchanges with identical text are preserved when their sequence numbers differ.
- Legacy JSON and SQLite copies with regenerated writer IDs can still be reconciled when they share the same per-session exchange index.
- The exchange ID remains an identity key; the sequence number is the stable cross-store reconciliation key when available.
- Regression coverage includes both repeated identical user turns and regenerated legacy writer IDs.

### 5. Named topic switching and Arabic entity extraction

Commits: `17f2507bd1efdbeb77bdcb7b80ea3b9a39a1db5c`, `6d1633cf3c2d274cde3c11371fb3081b8da4c840`, `ec27e70ede36325aed183337e63dfd849cf96fbd`

- Compact Arabic forms such as `ماهي` and `ماهو` are recognized without rewriting the user's original target text.
- A named target in a `TOPIC_CONTINUATION_QUERY` or `SIMPLIFICATION_REQUEST` is compared with the active topic before implicit continuation is granted.
- A different named target becomes an explicit branch switch; an already-known topic can be restored.
- Contextual references such as `مثل هذه السلسلة` remain references and can inherit the active topic instead of becoming a fabricated new subject.
- Regression coverage reconstructs the session-75 class of failure: a prior `SQL Injection` topic must not leak into a named question about `بلاد الرافدين`.

### 6. Partial archive reconciliation

Commit: `3545d50ace9a69e34fd5dc57e36c9ad04c24003b`

- The raw dialogue reader now reconciles `transcript_archive`, `exchange_archive`, `failed_transcript_archive`, and `failed_exchange_archive`.
- A non-empty transcript is no longer assumed complete.
- Reconciliation uses session ID plus exchange ID and/or exchange sequence.
- Empty fields can be repaired from another surviving copy.
- Failed attempts are reconciled without duplicating copies already present in another archive.
- Regression coverage models a partial full transcript containing 9 exchanges while the bounded archive retains all 13.

### 7. Orphaned detail recovery below the legacy cap

Commit: `8a545df571074ed75168f2b6f6b0a06c36e4c784`

- Detail-file reconciliation now runs for indexes of any size, not only indexes at or above 100 records.
- The cached details-directory signature still prevents repeated scans while the directory is unchanged.
- Regression coverage creates an index with two sessions, performs an initial scan while the details directory is empty, then creates a third orphan detail file and verifies it appears on the next lookup.

### 8. Explicit provider fallback policy

Commit: `a949e3e3d911cfe3f5b576a474eb5f54176db52a`

- The gateway now tries only the task-selected provider and the explicitly configured fallback.
- It no longer silently appends every other online provider to the retry chain.
- If the selected provider and explicit fallback are unavailable or fail, the gateway returns the actual failure instead of rotating to an unconfigured online provider.
- The dummy provider remains usable only when explicitly selected/configured as the fallback.
- Task-based primary-provider selection in `model_router.py` remains intentionally intact per the previously accepted DNI-8 decision; this repair restricts fallback rotation, not task classification.
- Regression coverage verifies that a failed Groq request does not silently call OpenRouter when OpenRouter was not configured as the fallback.

### 9. Recovery scan cost

Commit: `1c1ac3072040a7b7c6628b7279c5c0099d9366ef`

- A changed details-directory signature still triggers reconciliation.
- The recovery pass now parses only JSON filenames not represented in the compact index.
- Atomic replacement of a known session detail file no longer causes every known detail JSON file to be re-read.


### 10. Phase B — bounded turn lifecycle

**Status: COMPLETED on the remote repair branch.**

Final implementation checkpoint: `1ed39b69d95cc0c8157b019d233dd24aada47656`.

- Added configurable `HARD_LIMITS` values: `max_turn_iterations=8` and `turn_timeout_sec=120`.
- `TurnControl` now owns a request-scoped monotonic deadline, cancellation event, synchronized lifecycle snapshot, and iteration accounting.
- The next model/tool wait is rejected before it starts when the iteration budget is exhausted; the budget is not discovered only after an extra call.
- `Agent.run` maps completion, cancellation, errors, and budget exhaustion to explicit terminal lifecycle phases. It also checks the deadline after local-only processing, so a turn that never calls a model or tool cannot silently exceed its budget.
- The LLM gateway marks model waits, caps provider timeout by the remaining overall turn deadline, and checks cancellation before/after provider calls. Cancellation prevents the configured fallback from being attempted afterward.
- `EventLoop` marks tool waits, checks cancellation and budget around execution, and returns budget exhaustion separately from user cancellation.
- `Executor` passes the remaining turn deadline to the shell runner. The existing cancellation event is propagated to the running process.
- `ConversationManager` preserves the explicit `budget_exhausted` result instead of converting it into a generic provider error.
- Regression coverage includes pre-emptive iteration limits, local-only turn deadlines, provider and shell timeout caps, cancellation during a provider wait with fallback suppression, direct shell-process termination, and cancellation propagated through `EventLoop → Executor → shell_runner`.

**Cancellation boundary:** provider adapters use synchronous HTTP requests. A cancellation request cannot forcibly kill an in-flight `requests` call; it is observed when that call returns or reaches its bounded provider timeout. The gateway does not start another provider after cancellation. Shell-process cancellation is polled and terminates the process.

### 11. Phase C — explicit request scope

**Status: COMPLETED on the remote repair branch.**

Checkpoint: `84766c45875e02debced4239f6b6945ed89bf77f`.

- Added the immutable `RequestContext` contract with request identity, session/project scope, permission profile, route, and evidence scope.
- `Agent.run` records the active request scope without changing the existing response shape.
- Regression coverage verifies valid and invalid request scopes and direct lifecycle integration.

### 12. Phase D — declarative tool boundary

**Status: COMPLETED on the remote repair branch.**

Checkpoint: `510d8ce5283b40c73922b60f4409a42aa8f2ca92`.

- Added immutable `ToolContract` metadata for tool name, input schema, risk level, and explicitly allowed evidence scopes.
- Invalid tool security metadata fails closed; no existing handler or tool execution path was moved in this stage.
- Focused contract and acceptance coverage passed: 25 focused tests and 40 acceptance tests.

The remote changes have not been synced into the user's local Termux copy.

### 13. Phase E — request scope propagation

**Status: COMPLETED on the remote repair branch.**

Checkpoint: `436a29a3542440c75d97bb19ef8e24fe2a845b00`.

- `Agent` now creates one request scope before dialogue processing and passes it through `ConversationManager`, `Orchestrator`, `route_request`, and `HandlerContext`.
- The final route and evidence scope are applied at the dispatch boundary before a handler receives the context.
- Legacy `process(text)` test doubles remain supported; no routing decision or response format was changed.
- Regression coverage passed: 41 context/ownership tests and 42 focused acceptance tests.

### 14. P-TOOL boundary audit

**Status: COMPLETED — no code change required.**

- `P-TOOL` is currently a provider-synthesis route owned by `provider_fallback.handle_provider_intent`, not a local tool-call execution bus.
- No independent local `tool_call`, tool adapter, or tool registry exists in the current runtime; adding a synthetic registry would duplicate `HANDLER_REGISTRY` and change ownership without a real consumer.
- Existing route, provider-fallback, and legacy-parity coverage passed: 89 tests.

### 15. Caller-graph compatibility checkpoint

**Status: COMPLETED on the remote repair branch.**

Checkpoint: `f42cab618ce26f3c931705cbf2787ba8d32d014c`.

- Kept the request-scope handoff compatible with legacy `ConversationManager.process(text)` doubles while preserving the repository's static caller graph.
- The focused caller-graph test passed after the correction.
- Full project suite passed: **1297 tests** with `PYTHONPATH="$PWD" python3 -m pytest -q --ignore=tests/smoke_test.py`.

### 16. Orphaned transcript ownership repair

**Status: COMPLETED on the remote repair branch.**

Commit: `07c3a69f62c1772021d69095e7e88e1df6102810`.

- A legacy dialogue exchange without `session_id` is no longer assigned to the
  session currently being hydrated.
- Such records remain available under
  `dialogue_state.orphaned_transcript_records` with an explicit diagnostic
  reason instead of being deleted.
- Regression coverage verifies that an owned SQLite exchange enters the
  transcript while an anonymous legacy exchange remains outside it.
- Focused dialogue/archive/report acceptance passed: **90 passed** after the
  remote branch was synchronized.

### 17. Compound agent-identity classification repair

**Status: COMPLETED on the remote repair branch.**

Commit: `16de1e9b4e154bfaedadf51272f43975cc26d77b`.

- Compound questions about the agent's relationship, membership, interface,
  or difference from a general model are recognized as agent-self questions.
- A capability comparison keeps capability intent precedence over the generic
  identity marker for `وظائف`/`قدرات` wording.
- Project-architecture negatives such as `ما مكونات CyberLab Agent؟` remain
  outside the agent-self classifier.
- Focused agent-self and semantic acceptance passed: **199 passed**.

### 18. Current acceptance checkpoint after the repairs

- P10, runtime audit isolation, project-memory routing, and safe cleanup
  acceptance: **44 passed**.
- Full project suite: **1331 passed** with
  `PYTHONPATH="$PWD" python3 -m pytest -q --ignore=tests/smoke_test.py`.
- `execution_audit.json` remained unchanged during the focused and full test
  runs; SHA256: `690befd7316575e5d33459143b0a03dcd0ad0accff1a0a063c41ef7fc2cdfece`.
- The actual Android/Termux live session database for sessions 73–75 remains
  unavailable in this environment; those reports still require verification
  after the user syncs the branch locally.


## Live conversation regression repair — 2026-12-08

Code checkpoint: `08dc330342b3dd1d62479c49c4e1d019b95c7754`

This batch follows the observed live failures rather than a structural refactor.

### 1. Project-memory questions

- The early device-memory classifier now distinguishes project-memory references from device RAM/status questions across common Arabic word orders and singular/plural forms.
- Project-memory questions receive a project knowledge scope and a dedicated `memory` retrieval class.
- Retrieval returns actual indexed source paths, classes, functions, and relationships for dialogue memory, session state, archives, evidence retrieval, and project knowledge.
- The local response is composed directly from retrieved source evidence. It does not call the provider; an empty evidence set is reported as an evidence gap rather than replaced with a generic RAM explanation.

### 2. Neutral opinion about the current project

- A project-opinion semantic pattern prevents the request from being reclassified as a generic AI-self question.
- The knowledge layer builds a compact source-backed snapshot from the current project inventory.
- The response is produced locally and distinguishes structural facts from operational claims. This avoids the observed provider HTTP 401 for this specific project-opinion request.
- Provider credentials and the general provider error path have **not** been repaired by this change.

### 3. Explicit device cleanup

- A cleanup verb plus a device target is resolved before the read-only device-memory/RAM capability guard.
- Temporal preambles such as `الآن أريد تنظيف...` are accepted.
- Negated cleanup requests remain non-executable.
- The handler now states the actual boundary: it cleans accessible Termux cache/temp/Python/log locations; it does not free Android RAM or clear other Android apps' private caches.

### 4. Saved-dialogue topic retrieval and route ownership

- Requests such as `استرجع موضوع X` and `نسترجع سياق الحوار ... موضوع X` are recognized as saved-dialogue searches.
- Unnamed interrupted-dialogue recovery is not converted into a search for a placeholder such as `موضوع آخر`.
- A saved-session selector owns the `L-SESSION` route; a live-context recovery override cannot silently replace it. An explicit clarification override remains allowed.
- An unresolved topic search carries `saved_sessions` evidence scope, and dispatch accepts that scope for the search selector instead of rejecting it as an invalid route contract.
- The saved-session topic inventory wording now selects a dialogue-summary list. Count, last-three, and explicit numbered-session selectors have regression coverage.

### 5. Search the actual saved dialogue evidence

- Topic search now examines the full per-session detail record, not only compact index metadata.
- Searchable evidence includes `transcript_archive`, `exchange_archive`, failed exchange archives, legacy `history`/`turns`, and SQLite dialogue exchanges.
- Role/content history records are recognized; system, developer, and tool records are excluded.
- Session identity checks are preserved, and detail/SQLite data is read once per search candidate to avoid duplicate database work.

### Regression coverage

New focused coverage is in `tests/test_project_memory_knowledge_routing.py`. It includes project-memory routing and local evidence, project-opinion fallback without a provider, cleanup precedence and negation, named-topic session routing, topic inventory/count/latest/number selectors, and multi-store dialogue search with system-record exclusion.

## Verified CI evidence

The current full-suite workflow is required, not advisory.

At commit `3545d50`:

- Dialogue/memory/knowledge regression job: **637 passed**.
- Full project suite: **1252 passed**.
- Full-suite runtime: 73.74 seconds.
- Workflow conclusion: success.

At commit `8a545df`:

- Dialogue/memory/knowledge regression job: **638 passed**.
- Full project suite: **1253 passed**.
- Full-suite runtime: 54.18 seconds.
- Workflow conclusion: success.

At commit `a949e3e`:

- Dialogue/memory/knowledge regression job: **639 passed**.
- Full project suite: **1254 passed**.
- Full-suite runtime: 74.14 seconds.
- Workflow conclusion: success.

At commit `a3cc94e`:

- Dialogue/memory/knowledge regression job: **639 passed**.
- Full project suite: **1254 passed**.
- Full-suite runtime: 47.76 seconds.
- Workflow conclusion: success.

At commit `4bbfc4d`:

- Dialogue/memory/knowledge regression job: **639 passed**.
- Full project suite: **1254 passed**.
- Full-suite runtime: 71.57 seconds.
- Workflow conclusion: success.

At Phase B completion commit `1ed39b6` (workflow run 1140):

- Dialogue/memory/knowledge regression job: **639 passed**.
- Full project suite: **1289 passed**.
- Full-suite runtime: 43.71 seconds.
- Both workflow jobs: success.

At live-repair checkpoint `08dc330`:

- Dialogue/memory/knowledge regression job: **639 passed**.
- Full project suite: **1316 passed**.
- Full-suite runtime: 44.92 seconds.
- Android diagnostics compilation: success.
- Both workflow jobs: success.

Earlier accepted checkpoints also passed their full suite:
- `12db6bb`: 630 regression / 1245 full.
- `c145a17`: 631 regression / 1246 full.
- `dc009f0`: 631 regression / 1246 full.
- `d0d9060`: 633 regression / 1248 full.
- `6e0df36`: 634 regression / 1249 full.
- `ec27e70`: 635 regression / 1250 full.
- `3545d50`: 637 regression / 1252 full.

Intermediate failed attempts were retained in branch history and corrected by later commits; they are not accepted endpoints.

## Remaining verification work

1. Run the real saved-session 72 restore/report on the user's local database after syncing this branch. The synthetic 9-versus-13 regression proves the archive merge rule, but cannot prove the contents of the user's local database.
2. Run the real session-75 conversation sequence locally and verify the final route, selected target, and prompt history—not only parser output.
3. Audit SQLite-only orphan recovery when a dialogue checkpoint fails before its JSON detail file is written; JSON detail/index reconciliation is now covered, but the independent SQLite-only case remains open.
4. Audit the remaining local-first route contracts: social and saved-session routes must remain provider-free; factual routes must retrieve local evidence before optional provider composition.
5. Re-run the Android/Termux startup and the full local test suite after the remote branch is synced.
6. Keep architectural refactoring of the large `ConversationManager.process` out of scope until these behavioral contracts are verified; do not split modules merely to reduce file length.

### Additional live-runtime checks still required

7. After syncing, replay the exact Termux request `الآن أريد تنظيف الذاكرة، نظف ذاكرة الهاتف` and verify the cleaner's reported file counts/bytes against the actual filesystem. The parser/handler contract is CI-tested; the user's local storage effects are not.
8. Replay the art-topic recall against the user's actual saved-session database, then inspect session 7 and the latest three sessions. The new search regression uses synthetic multi-store fixtures; it does not prove the user's local records are present or correctly migrated.
9. Replay `اشرح ذاكرة المشروع`, `كيف تعمل الذاكرة في مشروعنا؟`, and the neutral project-opinion request in Termux. Confirm the response source is local evidence and that no provider call occurs.
10. Investigate the remaining provider HTTP 401 for requests that still legitimately require a provider. The project-opinion route now has a local evidence path; this is not a global provider fallback or credential repair.
11. Validate any remaining claims about named project APIs against the current branch's AST/source inventory. Do not treat names such as classes or dotted methods as real unless they are present in the indexed source evidence.

## Local sync procedure

After the remote work is accepted, sync only the existing repair branch from Termux:

```bash
cd ~/cyberlab_agent || return
BRANCH="work/FRIENDLY-DIALOGUE-REPAIR-01"
git fetch origin "$BRANCH" || return
git merge --ff-only "origin/$BRANCH" || return
git status --short
```

Do not reset, stash, delete user files, or switch branches as part of this sync.

## Phase 1 audit checkpoint — 2026-12-11

- Remote static audit report: `docs/PHASE1_PROGRESS.md`.
- Remote branch SHA at audit start: `a16d05bf3e94b2cedafca394691a33f1b95a2225`.
- Remote static inventory and path tracing completed; Phase 1 acceptance gate remains OPEN pending local Termux Git/data/test-isolation verification.
- No production code, SQLite database, session archive, or runtime audit file was modified by this audit.
- Confirmed existing raw archive, local evidence retrieval, per-session analysis, fact provenance, and checkpoint primitives; identified missing durable cross-session topic identity and workstream linkage.
- Confirmed conflicting `execution_audit.json` writers (`core.audit` and `ExecutionAuditStore`); production collision remains to be reproduced locally.
- No tests were run in this audit. Historical test results in this ledger are not re-attributed to the current head.
- Next: verify the local branch/status and sensitive-file hashes, reconcile the local `execution_audit.json` modification, inspect actual SQLite/archive contents, and pass the Phase 1 gate before Phase 2 code changes.

 
### Phase 1 local verification — 2026-12-11 (user-supplied Termux output)

- Fast-forward-only sync completed on the approved branch; local HEAD now equals remote `63abfb1a821a7a46fc4c10a194e7f06f3517f5d7`.
- Existing `M execution_audit.json` was preserved; pre-test SHA256 `690befd7316575e5d33459143b0a03dcd0ad0accff1a0a063c41ef7fc2cdfece`.
- SQLite integrity check returned `ok`; table counts: conversation_sessions 87, conversation_messages 1234, memory_facts 243, memory_events 169, sessions 1172, tasks 46, lessons 2.
- Database pre-test SHA256: `926de76e1b7a24441aec710cc5538f9b995241a4233234e5041bbe98b4e701b7`.
- Corrected Phase 1 finding: EvidenceRetriever exists but was not found invoked in inspected Agent/ConversationManager/Orchestrator/project-knowledge live paths; ACTIVE/INTEGRATED remains unproven. Current saved dialogue search calls dialogue_knowledge directly.
- Phase 1 gate remains open until isolated targeted tests are run and sensitive-file hashes are checked afterward. No test was run by the supplied sync/inspection command.


## Phase 1 retrieval audit correction and local test gate — 2026-12-11

- User-supplied Termux run at `c77022d69d7c87c010dd4d3c7a6552c0e0b7dff2`: **26 targeted tests passed** (runtime audit isolation, P10 knowledge router contract, project-memory knowledge routing).
- `execution_audit.json` SHA256 was unchanged before/after: `690befd7316575e5d33459143b0a03dcd0ad0accff1a0a063c41ef7fc2cdfece`.
- `lab_v4_dev/memory/agent.db` SHA256 was unchanged before/after: `926de76e1b7a24441aec710cc5538f9b995241a4233234e5041bbe98b4e701b7`.
- The only final local Git modification remained the pre-existing `M execution_audit.json`; it was not overwritten.
- Corrected the earlier EvidenceRetriever audit claim: live scope is called from ConversationManager via `retrieve_dialogue_evidence(scope="live")`; saved scope is called from `orchestrator_handlers/sessions.py` for factual recall via `scope="saved"`. `all_saved` exists but no production caller was found in the inspected repository tree.
- The ordinary saved-session topic search calls `search_sessions` without excluding the current session ID. The dedicated previous-dialogue selector does exclude the current ID; the general search contract does not. This is a confirmed boundary gap whose user-visible impact still needs a targeted reproduction.
- Topic identity remains a free-text target-derived `topic_id` within per-session analysis; no dedicated durable topic/workstream/appearance graph tables were found in the active SQLite schema.
- Documentation-only commits on the approved branch now record these corrections and the test gate. No production Python, database, archive, or local audit file was modified by these documentation commits.


## 2026-12-12 — Phase 1 repair follow-through and continuity implementation

**Code checkpoint:** `3d6abd24b7416b14708cead0c76fefffac6c2e55`  
**Documentation checkpoint:** recorded in `docs/PHASE1_PROGRESS.md` by commit `a40161f8617c10aae304c1768ba2d2da5a2bd08d`.  
**CI evidence at code checkpoint:** full suite **1383 passed**; dialogue regressions **664 passed**.

### Implemented

- Saved-session discovery now supports exact exclusion of the active dialogue session. Both the final route selector and the restore handler pass the current live session ID; the generic search API remains opt-in for this exclusion.
- Audit storage now shares the canonical repository/runtime path and atomic event writer. Per-plan logger construction no longer resets the durable journal. Legacy records are read through a compatibility normalizer, and compatibility saves merge rather than replace.
- Durable topic identity now uses conservative normalized labels and deterministic IDs. Topic appearances retain source-message IDs, exchange IDs, speaker, classification, and confidence. Existing SQLite messages receive a one-time backfill. Explicit topic relations retain both topic IDs and the original user evidence.
- Workstream continuity now has project-scoped identities, candidate/confirmed status, session links, saved work-checkpoint links, and an explicit local continuation route. Candidate workstreams are not silently confirmed or merged. Ambiguous matches ask for clarification.
- Task lifecycle records preserve the distinction between assistant suggestions and user approval, execution, test outcome, failure, and unresolved state. Checkpoint-backed completion/test/failure events do not fabricate dialogue messages.
- Executed success and failure checkpoints now preserve `last_result` evidence used by task lifecycle verification.

### Scope boundaries

- The wide `ConversationManager.process` refactor remains out of scope; only the identified selector contract was changed.
- The topic/workstream schema is additive. The migration tests cover early experimental workstream tables and verify preservation of existing links/events.
- Workstream continuation restores context only. It does not execute the saved next step.
- A candidate workstream link from an executed checkpoint is not equivalent to user confirmation.
- The task API does not mark an assistant suggestion approved without a user message that names the task and contains an approval marker.

### Still requires the user's Termux runtime

These checks cannot be established by GitHub CI and remain open until the branch is synchronized and the actual phone database is exercised:

1. Verify the real session 72 exchange count/content against SQLite and the JSON archive; investigate the reported 13-versus-9 discrepancy.
2. Replay the actual session 75 sequence and inspect final route, selected target, and prompt history.
3. Verify SQLite-only orphan recovery when a dialogue checkpoint is interrupted before its JSON detail write.
4. Confirm local-first project-memory and art-topic recall on the actual database, including the three specified project-memory prompts.
5. Replay the exact phone-cleaner request and measure before/after file counts and bytes in accessible Termux locations; do not claim Android RAM or other applications' private caches are cleaned.
6. Verify provider HTTP 401 only on routes that legitimately require a provider. The local-first repairs do not repair provider credentials.
7. Run Android/Termux startup and the full local suite after sync, with the local audit file hash checked before and after.

**No local Termux database or user audit file was accessed or modified during this remote implementation pass.**
