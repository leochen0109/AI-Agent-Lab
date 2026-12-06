# Agent Eval Studio V3: Implementation Notes (Phase 0 to Phase 3 offline proof)

| Field | Value |
|---|---|
| Date | 2026-12-06 |
| Spec | `docs/V3_Spec.md` (v3.0) |
| Implementer | Claude (Software Engineer) |
| State | Round 1 (P0–P2 backend) approved by Leo and Gemini QA; round 2 (P1–P2 UI/API close-out, I1–I4 consumer, P3 offline proof) uncommitted, pending review |

## 1. Verified results

- Offline backend suite: **119 passed** (106 V2.1 tests + 13 new in `tests/integration/test_v3_platform.py`), `LDPS_OFFLINE=1`, $0.
- Playwright E2E against the rebuilt `web/`: **12 passed** (run in a cloud workspace; the local VM cannot download Chromium).
- In-place migration on a copy of the real `data/ldps.db` (which was still v1.1-shaped): upgraded v1.1 to v3 in one pass,
  `.pre-v2.bak` and `.pre-v3.bak` written, row counts, IDs and every annotation score identical before and after, second run
  reports "already v3". The real `data/ldps.db` itself was **not** touched; it migrates (with backups) on the next app start.

## 2. What was built

### Phase 0: schema, Domain Packs, boundary
- `backend/domains/`: `DomainPack` / `StageDefinition` protocol (`base.py`), flagship `video_agent` pack wrapping
  `wf-rules-v1`, `text_judge`, `wf-rubric-v1` unchanged (`video.py`), skeleton `coding_agent`, `cs_agent`, `data_agent`
  packs with generic deterministic stage rules (`skeletons.py`), registry + DB mirror table `domain_packs`.
- Canonical stage order (spec §8.2): `intake, script, anchors, storyboard, prompts, tools, edit, assembly`
  (`scoring.WF_ORDER` now equals the pack order; edit and assembly never co-occur, so no verdict changes).
- New columns, all with safe defaults (`migrate.V3_COLUMNS`): `domain_id` (requirements, taxonomy, tasks, agent versions,
  datasets, benchmark runs), `task_kind`, `stage_id` + `evaluation_scope` (criteria), `execution_source`, `media_mode`,
  `cost_status`, `token_usage` (executions), `stage_id` + `validation_status` (tool calls), `evidence_role` (artifacts),
  `stage_verdicts` (annotations), `dataset_tier` (datasets), `stage_metrics` + `execution_source_summary` (benchmark runs).
- `migrate.upgrade_v3`: adds columns, back-fills only from data the rows already hold, idempotent, `.pre-v3.bak` backup.
- Provenance on every write path (`execution.stamp_provenance`, `execution.tool_call`): live runs, imports, report imports.
- Config: `LDPS_VIDEO_AGENT_DIR` defaults to `../Video agent` when that folder exists (parallel layout), relative values
  resolve against the project; `dashscope_key()` fallback and `import-wanjing` follow it.

### Phase 1/2 (backend)
- `GET /api/domains`, `GET /api/domains/{id}/stages`, `?domain_id=` on `/overview` and `/failures`.
- `GET /api/executions/{eid}/stages` (domain-agnostic stage verdicts, issues, tool calls by stage, artifact roles,
  provenance, first failing stage, repair status) and `POST /api/executions/{eid}/import-stage-logs` (contract I1 hook,
  append-only `ExecutionEvent(kind="stage_log")`; without logs: `not_provided_by_agent`).
- `GET /api/failures?group_by=stage_rule`: clusters by (first failing stage, hard rule code).
- `/api/benchmarks/compare`: `stage_matrix`, per-run `execution_source_summary`, new warnings `rubric_version`,
  `rules_version`, `text_judge_version`, `splits`, `execution_source`, `capability_gap` (identical runs still warn nothing).
- `GET /api/benchmarks/{bid}?category=&difficulty=&split=&origin=&failure_category=` returns `filtered_metrics`.
- Improvement verification outcome adds the regression gate: `gate` (`safe_to_release` / `regressions_detected`),
  fixed / newly regressed / persistent tasks, per-stage delta.
- Benchmark metrics add `workflow.repair` and `workflow.state_fields_provided`.

### UI (rebuilt static export in `web/`; old builds moved to `_to_delete/`)
- Execution source badges (WORKFLOW / REAL / IMPORTED / MOCK) in the executions list, trace header, overview, compare.
- Trace viewer: artifact evidence roles ("not scored" / "handoff"), a note under the video, cost status and media mode,
  a "Stage summary" card from `/stages` with the first failing stage ringed.
- Overview: domain selector and scored-executions-by-source line. Datasets: tier tag. Failures: root-cause table
  (first failing stage x rule). Benchmarks: stage-by-stage comparison matrix. Chinese strings added to `zh.ts`.

## 3. Behaviour changes (round 1, approved 2026-12-06)

1. **VLM scores are advisory only (spec §2.3, §3 Stage 3).** On real-media film runs (and `use_vlm` on mock), the VLM
   still runs and its disagreement with the rule judge still routes the run to a person, but its numbers never become the
   score. Real-film soft criteria are therefore N/A and the run goes to `needs_review`. The judge bundle is versioned
   `...vlm:<model>:p..:f..~advisory`, so old and new film annotations are never mixed in caches or comparisons.
2. **Repeat scoring moved to the text judge (spec §6.4).** `POST /executions/{eid}/rescore` now works only for workflow
   runs and calls the text judge N times; on film runs it returns 409. The V2 test of VLM repeat scoring was replaced.
3. **Regression-tier datasets cannot be frozen (spec §7.1).** `V4 workflow fixtures` and `Playground additions` are
   `regression`; every other dataset (and the API default) is `release`, so existing freeze workflows are unchanged.
4. **Rubric editor guard.** A workflow rubric refuses a `vlm:*` row unless it is marked `advisory_artifact`; advisory rows
   are stored as soft with weight 0.
5. **Cost status.** Mock runs are `measured` ($0 by construction); workflow and imported runs are `unknown` per task
   (report token totals are kept at run level in `execution_source_summary.reported_usage`); full live runs `estimated`.

## 4. Round 2 (2026-12-06): Phase 1–2 close-out and Phase 3 offline proof

### Verified results
- `LDPS_OFFLINE=1 LDPS_FAST=1 python -m pytest --ignore=tests/e2e`: **128 passed** on the local VM (run in two halves for the
  shell's time limit) and in one uninterrupted cloud run. New: `tests/integration/test_v3_phase3.py` (9 tests).
- Playwright E2E against the final `web/` build: **13 passed** (1 new: workflow mode + coding domain from the UI).
- Full suite in one process (backend + E2E, shared DB, so cross-file ordering is exercised): **141 passed** on the final code (140 twice before the I1–I4 alignment).
- No paid API call was made; everything ran with `LDPS_OFFLINE=1`.

### Phase 1–2 UI / API
- **Rubric Editor:** rows grouped by workflow stage (pack order), `evaluation_scope` column; advisory rows are forced to
  weight 0 / soft in the UI and again by the server; the workflow-rubric guard is shown inline and blocks Save; domain picker.
- **Requirements multi-turn authoring:** `POST /api/requirements` with `conversation` = `{turns[], base_state_ref
  ("fixture:edits.base" | "none" | inline snapshot), expected_tools {require, forbid}, expected_stale [{shot|anchor, fields}],
  untouched[], changed[{path, contains|equals|differs}], film_renewed, should_ask_clarification}`; draft editing via
  `PATCH .../{rid}` with `conversation`; confirm creates one `task_kind="multi_turn_edit"` workflow task whose expectations
  are checked by `workflow_rules.check_edit`. UI: "Multi-turn edit" toggle on the add card, draft conversation editor.
  `should_ask_clarification` is stored but not scored for edit tasks (the intake stage does not apply to edits).
- **Playground:** `mode` (`workflow` default in the UI, `film`) and `domain_id` (`video_agent`, `coding_agent`); mock agents by
  default ($0); WF-LIVE selectable in workflow mode behind a paid-call confirmation; agents of another domain are refused (400).
- **Human QA:** `POST /api/reviews/{eid}` accepts `stage_overrides: [{stage, verdict: pass|fail, reason}]` (reason required to
  fail); they become criterion overrides tagged with the stage, the failure category is recomputed as the new first failing
  stage, the AI annotation is untouched. `/stages` shows `by: human`. Reviews page is stage-first for workflow runs with the
  demo video collapsed under "Demonstration Artifact — Not Scored"; nav renamed "Human QA".
- **Agreement:** rows carry `rules_version`, `text_judge_version`, `kind` (workflow / domain / film). Live-workflow and imported
  runs now count as real evidence (before: only full-real film runs did); mock stays apart.
- **Benchmark KPIs:** per-run summary cards switch to `filtered_metrics` when category / difficulty / source filters are set.
- **Domain switching:** Overview, Tasks, Benchmarks, Failures, Rubric Editor default to `video_agent` and filter by the chosen
  domain; `/api/tasks`, `/api/benchmarks`, `/api/executions`, `/api/taxonomy` accept `domain_id`; a benchmark refuses a
  dataset and agent of different domains (409); compare warns `domain` if runs of two domains are selected.
- Stage metrics now apply human stage overrides and the final (human) failure category, consistent with all other reporting.
- Fixed a pre-existing flaky check: a review item no longer stores `text_judge_pending` among its reasons when it was opened
  for another reason (e.g. the 10% spot check); it stays on the annotation.

### Phase 3: coding_agent offline proof
- `backend/domains/coding.py` (`coding-pack-v1`, rules `code-rules-v1`, rubric `code-rubric-v1`): stages Requirement Parsing,
  Repo Planning, File Edits, Tool / Shell Calls, Test Execution, Patch Handoff, each with deterministic hard rules
  (`constraint_dropped`, `plan_missed_file`, `plan_out_of_scope`, `diff_not_applied`, `edit_out_of_scope`,
  `required_file_unedited`, `tool_failed` / `tool_not_called` / `tool_not_allowed`, `test_not_run`, `test_failed`, `no_patch`,
  `patch_mismatch`). Fixtures: `backend/domains/fixtures/coding_tasks.json` (5 tasks: 2 bug fixes, feature, refactor, tests).
- `backend/adapters/mock_coding.py`: CODE-V1 (seeded deliberate faults, at least one per task) and CODE-V2 (clean). MOCK.
- `backend/services/coding.py`: agents, domain-scoped taxonomy (`tax-code-v1`), tasks, the `Coding Agent fixtures` regression
  dataset; `POST /api/domains/{id}/fixtures/import`. Generic decomposition / rubric (`stage:<id>` rows) and
  `stage-scoring-v1` serve any non-video pack.
- All 8 pipeline stages verified by `test_coding_agent_runs_the_whole_pipeline_offline`: requirement → domain taxonomy →
  stage subtasks → stage rubric → execution → rule stage verdicts and first-failing-stage attribution → regression dataset →
  CODE-V1 vs CODE-V2 comparison (0% → 100%, stage matrix) → improvement verified (`safe_to_release`) → failures promoted back
  as regression samples. The offline seed now includes this domain.

## 5. Not done yet (remaining V3 scope)

- Phase 3 real-use evidence (`docs/v3_evidence.md`): >= 3 WF-LIVE runs + 1 cancel, a sparse REAL smoke run, 30-shot spot review,
  text judge repeat-scoring and agreement on real samples, the Release Benchmark Dataset (>= 50 requirements, frozen), a
  human-confirmed improvement, Windows `start.bat` and PostgreSQL / Docker verification (the v3 `ALTER TABLE` path is written
  for PostgreSQL but tested only on SQLite). All of these need Leo, and several need paid-call authorization.
- Customer service and data analysis packs remain skeletons (no mock adapter or fixtures).
- Playground workflow mode for a typed coding requirement reads expectations from the text (`coding.spec_from_text`); it is a
  demo aid, not a substitute for authored fixtures.

## 6. Contract I1–I4: consumer side, aligned with `Shared/INTEGRATION_CONTRACT.md` §5

While this round was in progress, `Shared/INTEGRATION_CONTRACT.md` §5 was updated (outside this work) to define I1–I4, and it
reports them implemented in Video Agent (offline-tested, uncommitted). The consumer was first written against assumed shapes,
then aligned with the contract before hand-off: I1 rerun keys (`storyboard#2`) and validation lists, I3 `llm_usage` with
`input_tokens` / `output_tokens` (the earlier guess `usage` / `prompt_tokens` would have missed it), I4 `output.has_film`.
Older spellings are still accepted. Nothing in `Shared/` or `Video agent/` was edited by this work.

| ID | Contract | Consumer behaviour (fallback when absent) |
|---|---|---|
| I1 | `GET /api/projects/{pid}/traces` → `{"stages": {"storyboard": rec, "storyboard#2": rec, ...}, "tool_calls", "video_calls"}`; `rec` has `initial_output`, `initial_validation`, `repair_attempts`, `final_output`, `final_validation`, `passed_first_try`. | Fetched after a WF-LIVE run and stored as append-only `stage_log` events; for a rerun stage the last run stands and the run count is kept. `/stages` shows first-try vs after-repair, runs and violation counts. `storyboard_review` (the agent's own reviewer) is listed in `config.stage_logs_unmapped`, never merged into our storyboard verdict. 404 / error: `not_provided_by_agent`. |
| I2 | `version.supports_project_media_mode: true`; `POST /api/projects` accepts `"media_mode": "mock"`; the project reports its effective `media_mode`. | Sends `media_mode: "mock"` (recorded in `sent_by_platform`), then re-reads the project and cancels with `media_not_mock` unless it reports `mock`. Without the flag: unchanged hard refusal unless the global mode is `mock`. |
| I3 | `llm_usage: {calls, input_tokens, output_tokens}` on the project and on every report request / edit item. | Stored as `Execution.token_usage`; `cost_status = "measured"` only when token counts are non-zero (zeros mean "not reported"); USD stays unknown unless a `cost_usd` is given. Absent: `unknown`. |
| I4 | Report edit items carry `before_snapshot` / `after_snapshot` (`settings`, `anchors`, `shots`, `output {has_film, stale}`). | Edit consistency checked independently by `workflow_rules.check_edit` (judge `wf-rules`, confidence 1.0); the agent's `passed` / `failures` kept as `agent_reported`. Absent: `imported-agent-check` as before. |

Not yet verified against the real Video Agent build (only against `tests/fake_wanjing.py`, which mimics the contract): the first
WF-LIVE run after Video Agent's I1–I4 change is committed should confirm it end to end.
