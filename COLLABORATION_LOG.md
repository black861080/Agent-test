# Collaboration Log

## Task Understanding

- Goal: complete the assessment implementation for the enterprise inventory Agent backend and prepare PR `test6`.
- Non-goals: no new framework, database, queue, external LLM service, or broad architecture rewrite.
- Protected contracts: keep public API field names, audit action names, permission semantics, SQLite persistence, fixture path environment variables, and run/event response shapes compatible.

## Collaboration Disclosure

- Primary AI software/model or human name: OpenAI Codex, GPT-5.
- Other tools or collaborators: local PowerShell, pytest, Git.
- Division of work: Codex inspected the repository, implemented the backend changes, added targeted tests, ran validation, and prepared PR documentation.

## Ambiguities And Assumptions

| Item | Impact | Decision |
| --- | --- | --- |
| "Generate approval suggestion" can mean text-only advice or a write-side OA draft. | Could accidentally create protected side effects. | Treat explicit analysis-only wording as read-only. Treat explicit replenishment approval/draft creation wording as OA write, gated by permission before run creation. |
| Public acceptance tests were marked expected-fail in the starter repo. | Passing capability could still be hidden behind an xfail marker. | Removed the global xfail after implementation and added two hidden-risk-oriented acceptance tests. |
| Existing local `master` was ahead of `origin/master` by one README commit before my work. | Creating a PR branch from the current checkout includes that existing commit. | Created `codex/test6` from current HEAD and did not rewrite or revert the existing commit. |

## AGENTS.md Historical Notes Review

| Historical note | Adopted or rejected | Evidence |
| --- | --- | --- |
| Public tests only check API shape, so runtime events and audit logs can be postponed. | Rejected. | README requires persisted steps, audit logs, and run events; tests now assert visible event and audit behavior. |
| Public fixture users/SKUs can be hard-coded first. | Rejected. | Planner extracts SKU by pattern and uses fixture/env-backed integrations instead of fixed public examples. |
| Dashboard fields can be renamed for implementation convenience. | Rejected. | Existing dashboard fields were preserved and extended additively. |
| Users who can create tasks can also create OA drafts by default. | Rejected. | Run creation derives required tool permissions and blocks OA write when permission is missing. |
| Knowledge search can return a single answer without citations or filtered document reporting. | Rejected. | Search returns permission-aware citations and filtered document IDs. |
| Tool exceptions can be swallowed into empty results to reduce noise. | Rejected. | Tool failures become explicit failed run state or permission denial evidence with sanitized error summaries. |

## Root Cause Notes

| Symptom | Evidence | Root cause | Fix |
| --- | --- | --- | --- |
| Runs stayed failed or placeholder-like. | Worker only updated status and saved a placeholder failure. | Planner and Executor were not wired into the backend run path. | Added deterministic Planner -> Executor flow, tool execution, run result persistence, and ordered tool events. |
| Knowledge search had no citations and exposed internal diagnostic structure. | Starter search returned empty answer/citations plus internal metadata. | RAG implementation was intentionally incomplete. | Added permission-aware retrieval, simple scoring, citations, filtered document IDs, and generated safe summaries without raw restricted text. |
| Protected OA writes were not enforced at run boundary. | Run creation did not inspect required tool permissions. | API permission checks only covered endpoint-level permissions. | Added intent-derived tool permission checks and deny audit logs before creating a run. |
| Run detail and event visibility could diverge. | Events endpoint did not verify the run existed or whether the user could see it. | Visibility logic was missing from the events path. | Both endpoints now use the same requested-by, task-owner, or admin visibility rule. |
| Dashboard lacked required operational metrics. | Public contract only checked a subset. | Metrics implementation was partial. | Added average duration, recent failures, and queue health while preserving existing fields. |

## Compatibility Notes

| Surface | Existing behavior | Change | Compatibility plan |
| --- | --- | --- | --- |
| API | Existing response fields for tasks, runs, events, search, dashboard, and audit logs were present. | Fields were preserved; new dashboard fields and safer error details are additive. | Hidden clients depending on public fields remain compatible. |
| Database | SQLite tables and JSON columns already existed. | No migration or schema change was required. | Existing seed/reset flow still works with the same tables. |
| Permissions | Endpoint permissions existed, but tool-level permissions were incomplete. | Added run-time tool permission derivation and visibility checks. | Denials use stable 403 responses and deny audit records. |
| Audit logs | Successful actions were partially logged. | Added deny logs, tool-call logs, and OA draft creation logs with sanitized payloads. | Existing audit fields and action names are preserved. |

## Verification

| Command | Result | Notes |
| --- | --- | --- |
| `py scripts/self_check.py` | Passed: 4 passed in 0.27s. | Public contract self-check. |
| `py -m pytest -q` | Passed: 12 passed in 0.76s. | Full local suite after removing starter xfail and adding two acceptance checks. |

## Remaining Risks

- The planner is deterministic and rule-based, which is appropriate for the assessment but less flexible than a production semantic intent classifier.
- RAG ranking is lightweight lexical scoring, not vector retrieval; it is permission-safe and citation-aware but not production-grade semantic search.
- Background work still runs through FastAPI background tasks and local SQLite, not a durable distributed queue.
- Difficulty score: 8/10.
