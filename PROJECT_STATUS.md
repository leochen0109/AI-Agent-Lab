# Cross-Project Status & Verification Tracker

> **Last Verified:** 2026-12-12 (grounded strictly in actual repository files, Git state, and report outputs — no assumptions).
> **Update Rule:** Update this file only with verified facts (commit hashes, executed test counts, dated report artifacts).

---

## V6.3 verification · 2026-12-12

- Published formal v5 from the 15 v4 members, preserving splits including one hidden sample. Verified v4 version, samples, linked annotations and rubrics against _run/v63_release/paid/before-v5.db. Both Harbor exports passed. All 15 v5 annotations use rubric-video-v2, with 60 usable slices and zero offline items.
- Observed 27 qwen4-max calls and 62 qwen3.8-omni-flash calls including two slice retries. Estimated CNY 2.63 using API usage and mainland list prices. No new films generated.
- Video Agent 370 tests passed and zero secret scan findings. Studio 384 passed including browser tests, three warnings. After extending review parsing, all 26 tests in test_v6_line.py passed. Restart both local services to load Python changes.

- Studio and Video Agent identify as 6.3.0. The Windows static build publishes Next's nested segment files under the dotted names requested by the router. Browser tests use PLAYWRIGHT_CHANNEL=chrome when no bundled Chromium is available.
- A read-only source snapshot returned 11 eligible films including 192133-d4de and 212201-19d6, 73 runnable tasks, and 14 visible members of each v4 manual queue. Candidate discovery never imports a project. Local observation is manual under Executions → Start.
- Native board replay on the stored S4 and Chen Mo projects adjusted their planned integer durations from 115 to 103 seconds and 76 to 69 seconds. These are plans, not newly generated films. The slipper reference was recovered for G01. The scooter's six prompts passed the shared vocabulary check.
- Per-segment review defaults on, with one retry for failed content. Infrastructure failures are separately reported. Settings API tests saved 100, 150 and 200 CNY and rejected a negative cap. The default process-wide pacing is 12 image submissions and 10 video submissions per minute for the two current model IDs, configurable through model_rpm.
- Formal relabel workflow is in Agent Eval Studio/scripts/relabel_v4.py. With no flags it rehearses against SQLite snapshots. Model staging and publication are separate explicit steps. Do not re-run paid work to inspect a version.
- V6.3 pushed to GitHub main as 9ff424f on 2026-12-13 (tag v6.2.0 pushed by Leo). Manual labeling now uses tax-video-v1. First derived task (D10L02, ramen) run to film and labelled pass; open issues: run estimate assumes 720P while the agent renders 1080P, and attribution does not yet compare against anchor images. Earlier release notes below are historical.

## 0. V6.1 status (2026-12-12, after the final retag; sections below are history)

| Item | State |
|---|---|
| Spec | `V6_Spec.md` Rev 6 (target `产品优化方案.txt`); hand-off `V6_交接说明.md` Rev 6; next-session prompt `_run/NEXT_SESSION_PROMPT.md` |
| Paid runs (Leo's machine) | text-stage eval 2/6, fixed, rerun 5/6; 13 films (¥577.56); 3 reruns after anchor rate limits (¥128.72, all anchors drawn); N04 finished by hand |
| Video Agent `6.1.0` | closing fixes: rate-limited anchor pictures redrawn before the film; empty stage repairs never taken; project-list time. 355 offline tests pass |
| Agent Eval Studio `6.1.0` | video taxonomy `tax-video-v1` (3DCodeFactory structure, 10 domains / 56 leaves, sunburst + Table S1 page), `rubric-video-v1` + rubric comparison, exclusion list, film titles, `--retag/--exclude/--titles`. Unit + integration pass; E2E 21 pass (25 failing old E2E deleted, backup `_run/test_ui.before_delete_20261212.py`) |
| Final retag (Leo's machine) | `_run/v6_paid/retag.bat` ended 15:26, return code 0, 53.1 min: 74 rubrics all consistent with `tax-video-v1` (earlier rounds: 70 kept / 4 regenerated; then 37 regenerated with 7 films relabelled) |
| Formal dataset | v4 `dv_26121239845a7a`: 15 real-film samples (9 pass / 6 fail; dev 10, val 4, hidden 1); 13 AI-reviewed, 8 overturned; blocked 6 (3 demo, 3 excluded old films) |
| Harbor | 14 task packages pass the check; the hidden sample (N04) is not exported |
| Runs and spend | 18 real films + 3 demo runs; Studio total ¥1004.68 (today ¥577.56 + ¥128.72) |
| Taxonomy coverage | 71 formal tasks, 2.63 tags per task; 24 of 56 leaves have a main-leaf task, 15 reach the target of 2, 41 gaps, 15 empty leaves |
| Regression (local copies) | Video Agent 355 pass; Studio unit 105 + integration 232 pass (14 skipped, need a real key); frontend build + typecheck ok; E2E 21 pass; secret scan: 0 real keys in the 652 files git would commit |
| V6.1.0 committed | 9373ce9 Video Agent, e5ab932 Agent Eval Studio (local, not pushed) |
| V6.2 ready to commit | Studio 6.2.0: /tasks/ fixes (Spec 11, T1-T9), film URL fix (`/api/line/film`), readable film names, new look (shadcn-admin structure, zinc + ink green #1F4D3F). Video Agent web: direction A after yikeai (black, violet #590BF6, grouped sidebar) + `web/fx.js` particle jellyfish and our own mascot. Tests: Video Agent 355, Studio unit 110 + integration all + E2E 24 pass; secret scan clean. Also: Video Agent `app/fsutil.py` fixes `[WinError 5]` on Windows saves (retry, then overwrite in place). Data in git: `snapshots/ldps_v62_realdata.db.gz`, `snapshots/v6_formal_v4.jsonl` (14 public samples, hidden left out), `Video agent/samples/v6_real_films/` (17 projects: metadata, 480p previews, covers; paths relative); full films as Release `v6.2.0` attachments. Commit, tag and push script `_run/29_commit_v62.bat` |

## 1. Repository & Topology State

| Item | Current Verified State |
|---|---|
| **Git Repository** | Single monorepo `AI-Agent-Lab` (`https://github.com/leochen0109/AI-Agent-Lab.git`) rooted at `AI Agent Lab/`, branch `main` tracking `origin/main` |
| **Release** | **Agent Eval Studio `5.3.0`** on `main` (V5.3: closed-loop auto-improvement, explicit model selection, text-judge half-batch recovery), on top of **`v5.2.2`** (text-judge re-parse and offline re-score of the 54-task Release v1 `71373cf`, Video Agent V5.2.2 fixes `843800f`, Overview per-dataset trend tabs `2b22085`, domain-scoped KPIs + `coding_agent` demo in the snapshot `6ab537b`). Neither `v5.2.2` nor `v5.3.0` is tagged yet; latest tag `v5.2.1`. |
| **Directory Topology** | Parallel sibling folders under `AI Agent Lab/`: `Video agent/`, `Agent Eval Studio/`, and `Shared/`, all tracked by the one monorepo. |
| **Git State Note** | Neither `Video agent/` nor `Agent Eval Studio/` has a nested `.git`; the former `wanjing-agent-local` repo (branch `v4`) is superseded by the monorepo, and all work is committed on `main`. `LDPS_VIDEO_AGENT_DIR` defaults to `../Video agent` when that folder exists, so `.env` no longer has to set it. |

---

## 2. Video Agent (Wanjing Agent Local) — V4 Status

- **Active Spec:** `docs/V4_Spec.md` (Draft, Revision 1; awaiting Leo's formal sign-off on proposed targets/caps).
- **Execution Report:** `reports/V4/V4_Execution_Report.md`.

| Milestone / Item | Verified Status | Evidence / Notes |
|---|---|---|
| **M0–M3 (W1–W9 Implementation)** | **Implemented & Evaluated** | `app/trace.py`, `app/validate.py`, `app/consistency.py`, `app/version.py`, `app/tools/eval_workflow.py` committed on `v4`. |
| **V4 Workflow Evaluation (`v4_release`)** | **Completed (Mock Media, Real LLM)** | `reports/V4/eval_v4_release.json`: 121/123 shots pass hard rules (98% vs. 45/73 baseline), 0 unknown refs (vs. 26 baseline), 8/8 edit conversations passed (vs. 2/8 baseline). |
| **Targeted Follow-up Runs** | **Completed & Committed** | `reports/V4/eval_v4_final2.*`, `eval_v4_targeted3.*` tracked in the monorepo. |
| **M4 Live Smoke Run (¥40 Cap)** | **Completed & Synced to Report** | `reports/V4/m4_live_result.json` (`2026-12-06 12:07:54`): 20 s brief, 5/5 shots `done`, `tool_errors: []`, 19.2 s film (`render/final_121402.mp4`), elapsed 378 s, spent ¥9.01 / ¥40.00. Synced into `V4_Execution_Report.md` §4. |
| **Contract Extensions I1–I4** | **Implemented & Offline-Tested** | `GET /api/projects/{pid}/traces` (I1), per-project `media_mode` (I2), per-project & per-item `llm_usage` (I3), edit `before_snapshot`/`after_snapshot` (I4), documented in `Shared/INTEGRATION_CONTRACT.md` §5; 12 new tests in `tests/test_contract_extensions.py`. |
| **Leo's 30-Shot Text Spot Review** | **Completed (24/30)** | `reports/V4/spot_review.md` & `V4_Execution_Report.md`: 24/30 acceptable (80.0%, target ≥ 26/30); 6 concrete workflow defects flagged. |
| **V4.0 Final Polish (Spot-Review Fixes)** | **Implemented & Verified (153 passed)** | Fixed all 6 defect patterns flagged in Leo's 30-shot spot review (`prompt_ref_outside`, `prompt_lipsync_no_face`, `prompt_first_frame_motion`, `prompt_first_frame_result`, `prompt_video_static`, `prompt_overlay_missing`); 6/6 rejected caught, 0/24 OK false positives; 153 tests passing, 0 secret findings. Known V4 limit deferred to V5: hands-only close-up dialogue may still route to lip-sync in `pipeline.py`. |
| **Secret Scan & Monorepo Push** | **Verified & Released (`v4.0.0`)** | `python -m app.tools.scan_secrets`: 0 findings; tagged `v4.0.0` on `AI-Agent-Lab` `main`. |

---

## 3. Agent Eval Studio (LDPS) — V2.1 & V3 Status

- **Active Spec:** `Agent Eval Studio/docs/V4_Spec.md` (V4.0.0 Unified Release) built on `Agent Eval Studio/docs/V3_Spec.md` (architectural baseline).
- **Historical Specs (Preserved):** `Agent Eval Studio/docs/V1.1_Spec.md`, `V2.0_Spec.md`, `V2.1_Spec.md`.
- **Evidence & Notes:** `Agent Eval Studio/docs/v3_evidence.md`, `Agent Eval Studio/docs/V4_Implementation_Notes.md`.

| Track / Item | Verified Status | Evidence / Notes |
|---|---|---|
| **V2.1 Implementation (Workflow Evaluation)** | **Implemented & Committed** | `workflow_rules.py` (`wf-rules-v1`), `text_judge.py`, `wanjing_workflow.py` (`WF-LIVE`), `mock_workflow.py`, `services/workflow.py`, `frontend/src/app/workflow/`, `ShotReview` model. |
| **V2.1 Automated Tests (Offline)** | **Passing** | Per `docs/v21_evidence.md`: 118 tests passing in CI/cloud (incl. Playwright E2E); 106 local unit/integration tests passing offline. |
| **V2.1 Offline Pre-Check (9 Imported Reports)** | **Completed ($0 Cost)** | All 9 `reports/V4/eval_*.json` imported on temp DB (`LDPS_OFFLINE=1`) and re-checked by `wf-rules-v1`; `v4_release` 30 spot-review shots matched 30/30. |
| **V3/V4 Real-Use Evidence (`docs/v3_evidence.md`)** | **Live I1–I3 Interop + 5× Stability + Full `WF·v4_release` Text Judge (`72.2%`) Verified** | 2026-12-06: Live `WF-LIVE` run (`exe_2612063fadfb23`) verified I1 (`stage_logs_provided: true`, 1 storyboard self-repair), I2 (`media_mode: "mock"` under global `real`, $0 media), I3 (`12 calls, 26711 in / 5677 out`). Fixed P0 `text_judge.py` string-field bug (`text:qwen-max:pdcadd09c`); re-judging the 7 pending `WF·v4_release` requests passed 5/7, lifting `WF·v4_release` from `44.4%` (`needs_review: 7`) to **`72.2% (13/18)`** (`avg_quality: 92.6%`, `needs_review: 0`). |
| **V4.0.2 Unified Release** | **Implemented & Verified (154 offline + 13 E2E = 167 passed)** | 2026-12-06: Separated `workflow_trend` vs `mock_trend` on Overview (per-dataset lines, never connecting mock & real); auto-refresh finished `BenchmarkRun` metrics on `text-judge` (version-safe); live proof of I4 independent edit snapshot evaluation (`eval_v4_final_polish.json`, catching 3 additional edit consistency defects missed by Agent self-checks). |

---

## 4. V5.x Incremental Roadmap (Demo-First, Outcome-Driven)

- **V5.0.1 (Released `v5.0.1` — 333 offline + 15 E2E = 348 passing + Live `v5_0` Strictly Surpasses V4):**
  - **Video Agent (`Video agent/docs/V5.0_Spec.md`):** **166 passed**, 0 secret findings. **Live `eval_v5_0` result:** `111/112 (99.1%)` shots clean, **`88.9% (16/18)`** hard-rule pass, **`8/8 (100%)`** independent I4 edit consistency, `0` unknown refs, `0` tool failures, **`77.8% (14/18)`** Text Judge success rate & **`96.5%`** avg quality (monotonically rising from `WF·baseline 11.1% / 52.3%` → `WF·v4_release 72.2% / 92.6%` → `WF·v5_0 77.8% / 96.5%`).
  - **Agent Eval Studio (`Agent Eval Studio/docs/V5.0_Spec.md`):** **167 offline + 15 Playwright E2E = 182 passed**. Fixed `"无冲突"` false-conflict bug & added 6-shot batching + `max_tokens=4096` + `text_judge_incomplete` guard in `text_judge.py` / `llm.py`.
- **V5.1.0 (Released `v5.1.0` — Frontend Visual & Demo Polish — 340 offline + 19 E2E = 359 passing):**
  - **Agent Eval Studio (`Agent Eval Studio/docs/V5.1_Spec.md`):** **174 offline + 19 Playwright E2E = 193 passed** (`PLATFORM_VERSION = "5.1.0"`). Implemented UI51-1 through UI51-5: green/amber/red Stage Comparison heatmap with chronological columns & Milestones toggle, fixed `capability_gap` banner naming versions on both sides, connected 8-stage Playground pipeline stepper with workflow-mode stage 6/7 copy & Chinese default prompt, hero Workflow Impact Strip, single sidebar Guided Demo trigger with `.demo-focus` card spotlight, fixed duplicate `工具调用` chart label (`Tool Usage` → `工具执行`), Workflow Stage Comparison promoted above collapsible top-5 reports with privacy-safe `../Video agent` path. Visually verified across all 4 pages at 1440×900.
  - **Video Agent (`Video agent/docs/V5.1_Spec.md`):** **166 passed**, 0 secret findings (zero backend Python changes). Implemented VA51-1 through VA51-4 in `web/app.js` & `web/style.css`: 3-color media-mode pills + live `llm_usage` badge, `start_state → end_state` & `shot.notes` badge on storyboard cards, `状态变体 · <parent>` badge on anchor cards, and `project.checks` validation summary pill.
- **V5.2.0 (Released `v5.2.0` + 54-Task Release v1 Live Run Completed — 367 offline + 22 E2E = 389 passing):**
  - **Agent Eval Studio (`Agent Eval Studio/docs/V5.2_Spec.md`):** **183 offline + 22 Playwright E2E = 205 passed** (`PLATFORM_VERSION = "5.2.0"`). Implemented E52-1 through E52-4: `/api/judge-agreement` confusion counts (`tp/tn/fp/fn`), `stage_disagreements`, and top-level `summary` promoted above the `/reviews` queue; `freeze_readiness` counts on datasets & versions; single-task fault isolation (`metrics.failed_tasks`) + `POST /api/benchmarks/{id}/resume`; one-click Markdown & HTML report export (`GET /api/benchmarks/report`).
  - **Video Agent (`Video agent/docs/V5.2_Spec.md`):** **184 passed** (+18 new in `tests/test_v5_2.py`), `0` secret findings. Implemented VA52-1 (`fit_total_duration`, `fit_speakers`) and VA52-2 (under-specified ask-first intake, 5s/120s extreme-duration `shot_budget`, conflicting aspect ratio guidance, English brief compatibility).
  - **First Complete Live 54-Task `WF-LIVE` Release v1 Benchmark (`bench_26120661cc81b8`, `v5.2.1`, 2026-12-07):** Completed `54/54` (`status: done`, `54/54` project-level `media_mode=mock` / ¥0 media cost; report exported to `Agent Eval Studio/docs/v52_release_54_report.md`, sanitized DB snapshot saved to `Agent Eval Studio/snapshots/ldps_v52_release.db.gz`).
    - **V5.2.1 Fixes Applied:** Added Contract Extension **I5** (`supports_project_seed` / `seed_project` in mock mode only) across Video Agent & `wanjing_workflow.py` plus 1× `JSONDecodeError`/short-batch retry in `text_judge.py`.
    - **Verified Final Results:** **`51.9%` (`28/54`)** overall success (balanced across splits: `dev 48.4%`, `val 63.6%`, **`hidden 50.0%`**), **`86.3%`** avg quality, **`77.8%`** hard-rule pass, **`9/10 (90.0%)`** live multi-turn edits, **`391/400 (97.75%)`** clean shots, `0` unknown refs, `needs_review` reduced `12 → 2`. Stage pass rates: `script 100%`, `prompts 100%`, `tools 100%`, `assembly 100%`, `intake 97.7%`, `anchors 97.6%`, `edit 90.0%`, `storyboard 76.2%`.
- **V5.2.2 (on `main`, 2026-12-07 — 390 offline + 22 E2E = 412 passing):**
  - **Agent Eval Studio:** **193 offline + 22 Playwright E2E = 215 passed** (`PLATFORM_VERSION = "5.2.0"`, scoring / rule / rubric / split / text-judge prompt identifiers unchanged, `text:qwen-max:pdcadd09c`).
    - `text_judge.py` re-parse fixes (`71373cf`): broken-JSON debris (`[`), stringified arrays, denied problems ("…一致，没有冲突"), field-name noise, prompt-timing remarks and bare anchor names are no longer conflicts; `start_state` / `end_state` sent to the judge.
    - **54-task Release v1 re-scored offline ($0, stored replies re-parsed, annotations appended):** **`66.7% (36/54)`** success (was `57.4%` before the re-parse, `51.9%` in the v5.2.1 report), **`91.6%`** avg quality, `77.8%` hard-rule pass (unchanged), by split `dev 61.3%` / `val 81.8%` / **`hidden 66.7%`**; `Anchors` false positives cleared `10 → 1`, `Storyboard` `9 → 12` (stringified state-change arrays now counted item by item). Report: `Agent Eval Studio/docs/v52_release_54_report.md`.
    - Overview (`2b22085`): one trend tab per dataset version, single-run baseline scorecard, Workflow Impact on one dataset only; KPIs `pending_reviews` / `active_dataset_versions` scoped to the selected domain; `/workflow/` stage comparison and `/benchmarks/` default selection per dataset (never 18-task and 54-task runs on the same columns); runs list shows the dataset name.
    - Snapshot `ldps_v52_release.db.gz`: `coding_agent` demo restored (5 tasks, `CODE-V1` 0% → `CODE-V2` 100%, both pinned, 1 verified improvement), Release v1 run pinned; 0 secrets.
  - **Video Agent (`843800f`):** **197 passed**, `0` secret findings: hard-first repair choice, silent b-roll pruning for short targets, speaker/anchor name alignment, voice-only edit scope, no-face lip-sync fallback.
- **V5.3.0 (Agent Eval Studio, on `main`, 2026-12-07 — 201 offline + 22 E2E in Studio; 398 offline across the monorepo with Video Agent's 197):**
  - Spec `Agent Eval Studio/docs/V5.3_Spec.md`; `PLATFORM_VERSION = "5.3.0"`; scoring / rule / rubric / split / review-policy identifiers and the text-judge prompt (`pdcadd09c`) unchanged.
  - **E53-1 Closed-loop self-improvement** (`backend/services/improver.py`, `POST /api/improvements/auto-cycle`, `GET /api/improvements/cycles`): reads dev-split failures only (val / hidden never loaded by the improver; val outcomes kept as counts), structured patch (offline `offline-rules-v1` planner or an explicit improver model online, budget-capped), candidate `AUTO-IMP-n` mock versions run on dev + val, promotion gate `dev_after > dev_before` and `val_regressions == 0` (`promoted` / `rejected_regression` / `rejected_no_gain`), real agents get `proposed_patch`; full lineage in `ImprovementRecord.evidence`. Offline demo: `CODE-V1` dev `0% → 20% → 40% → 60%` in 3 promoted iterations; mock `V1` on Release v1 dev `0% → 9.7%` with val `9.1% → 27.3%`, then stops on no further dev gain.
  - **E53-2 Explicit model selection:** `data/runtime_models.json` (names only), `GET/POST /api/models`, Model Selector on `/playground`, `/workflow`, `/improvements`; optional `model` on execution and new benchmark-level text-judge endpoints.
  - **E53-3 Text-judge half-batch recovery:** a batch of more than two shots that still returns truncated JSON after its retry is judged in two halves.
- **V5.4 (Planned):** Second **real** external Agent integration (real LLM-backed `coding_agent` running the full 8-stage pipeline) plus live Docker Compose + PostgreSQL deployment verification.
- **V6.0 (Planned) — Bounded RSI:** the improver may propose changes to its own planning rules inside a fixed, human-approved envelope (frozen judges and promotion gate, held-out meta-benchmark, budget and iteration caps, human sign-off before any change reaches a real agent).

## 5. Open Decisions & Next Actions

1. **Product Owner (Leo):**
   - Review the 12 hidden-set reference executions of `Video Agent Workflow Release v1` (the live run is done) so the release dataset can be frozen, and add human reviews until Judge Calibration is conclusive (`n ≥ 30` real reviews).
   - Decide whether to tag `v5.2.2` on `main`.
2. **Software Engineer (Claude):**
   - V5.3 implemented; stand by for the V5.4 Spec.
3. **Product Architect & Independent QA (Gemini):**
   - Independently review V5.3 (closed loop, model selection, half-batch recovery) and author the V5.4 Spec.
- 2026-12-07: Studio models upgraded (SUT/improver qwen4-max, judge/VLM qwen3.8-max, grouped catalog + probe, same-model thinking retry) and /improvements redesigned (Auto-Improve / Records tabs); Studio offline pytest 205 + E2E 22.
- 2026-12-07: Studio real-data first: Stage 8 closed loop on the real 54-task WF-LIVE run (imp_2612072e03dea0, $0), hidden review prepared, snapshot ldps_v53_realdata.db.gz; UI lists open on real runs (mock behind a toggle); Guided Demo rewritten as an 11-step real-data walkthrough (GET /api/demo/evidence, cue spotlight + auto-scroll, EN/ZH); benchmark task_ids subsets + scripts/verify_wf_live_subset.py (paid, awaiting Leo's local run); Studio offline 213 + E2E 29.
- 2026-12-07: Studio snapshot is 100% real for Video Agent: scripts/purge_mock_data.py removed 106 mock executions, 3 mock runs, 4 mock-bound Stage 8 records (kept 214 real executions, 20 human reviews, 70 access logs, frozen Release v1, imp_2612072e03dea0, coding demo); Datasets / Improvements / Executions filter by domain (coding only under its domain); Studio offline 217 + E2E 32.
- 2026-12-08: Video Agent video SOTA defaults -> happywan-prime (fallback happywan), input.media protocol, wan3.0 stays selectable; dialogue on HappyWan via post lip-sync; Video Agent tests 288 (with 5006646).
- 2026-12-11: V6 (`V6_Spec.md`, hand-off `V6_交接说明.md`): Video Agent 6.0.0 native audio-video pipeline (HappyWan segments, multi-shot prompts, references, review badges; 338 tests) and Studio 6.0.0 post-training loop (`/posttrain/`: taskgen from tax-v2 leaves, rubric-v6 with reasons, wf-rules-v6 loop, attribution, data validity, Harbor-style export; unit + integration green). Nothing committed yet.
