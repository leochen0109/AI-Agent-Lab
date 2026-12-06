# Cross-Project Status & Verification Tracker

> **Last Verified:** 2026-12-06 (grounded strictly in actual repository files, Git state, and report outputs — no assumptions).  
> **Update Rule:** Update this file only with verified facts (commit hashes, executed test counts, dated report artifacts).

---

## 1. Repository & Topology State

| Item | Current Verified State |
|---|---|
| **Git Repository** | Single monorepo `AI-Agent-Lab` (`https://github.com/leochen0109/AI-Agent-Lab.git`) rooted at `AI Agent Lab/`, branch `main` tracking `origin/main` |
| **Release Tag** | `v5.0.0` (Ready to tag: Video Agent V5.0 + Agent Eval Studio V5.0.0; 327 offline tests + 15 Playwright E2E passing, 0 secret findings) |
| **Directory Topology** | Parallel sibling folders under `AI Agent Lab/`: `Video agent/`, `Agent Eval Studio/`, and `Shared/`, all tracked by the one monorepo. |
| **Git State Note** | Neither `Video agent/` nor `Agent Eval Studio/` has a nested `.git`; the former `wanjing-agent-local` repo (branch `v4`) is superseded as the working repo by the monorepo. Agent Eval Studio V3 work is **uncommitted** in the working tree. `LDPS_VIDEO_AGENT_DIR` now defaults to `../Video agent` when that folder exists, so `.env` no longer has to set it. |

---

## 2. Video Agent (Wanjing Agent Local) — V4 Status

- **Active Spec:** `docs/V4_Spec.md` (Draft, Revision 1; awaiting Leo's formal sign-off on proposed targets/caps).
- **Execution Report:** `reports/V4/V4_Execution_Report.md`.

| Milestone / Item | Verified Status | Evidence / Notes |
|---|---|---|
| **M0–M3 (W1–W9 Implementation)** | **Implemented & Evaluated** | `app/trace.py`, `app/validate.py`, `app/consistency.py`, `app/version.py`, `app/tools/eval_workflow.py` committed on `v4`. |
| **V4 Workflow Evaluation (`v4_release`)** | **Completed (Mock Media, Real LLM)** | `reports/V4/eval_v4_release.json`: 121/123 shots pass hard rules (98% vs. 45/73 baseline), 0 unknown refs (vs. 26 baseline), 8/8 edit conversations passed (vs. 2/8 baseline). |
| **Targeted Follow-up Runs** | **Completed (Uncommitted)** | `reports/V4/eval_v4_final2.*`, `eval_v4_targeted3.*` present in workspace (uncommitted). |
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
| **V2.1 Implementation (Workflow Evaluation)** | **Implemented (Uncommitted in workspace)** | `workflow_rules.py` (`wf-rules-v1`), `text_judge.py`, `wanjing_workflow.py` (`WF-LIVE`), `mock_workflow.py`, `services/workflow.py`, `frontend/src/app/workflow/`, `ShotReview` model. |
| **V2.1 Automated Tests (Offline)** | **Passing** | Per `docs/v21_evidence.md`: 118 tests passing in CI/cloud (incl. Playwright E2E); 106 local unit/integration tests passing offline. |
| **V2.1 Offline Pre-Check (9 Imported Reports)** | **Completed ($0 Cost)** | All 9 `reports/V4/eval_*.json` imported on temp DB (`LDPS_OFFLINE=1`) and re-checked by `wf-rules-v1`; `v4_release` 30 spot-review shots matched 30/30. |
| **V3/V4 Real-Use Evidence (`docs/v3_evidence.md`)** | **Live I1–I3 Interop + 5× Stability + Full `WF·v4_release` Text Judge (`72.2%`) Verified** | 2026-12-06: Live `WF-LIVE` run (`exe_2612063fadfb23`) verified I1 (`stage_logs_provided: true`, 1 storyboard self-repair), I2 (`media_mode: "mock"` under global `real`, $0 media), I3 (`12 calls, 26711 in / 5677 out`). Fixed P0 `text_judge.py` string-field bug (`text:qwen-max:pdcadd09c`); re-judging the 7 pending `WF·v4_release` requests passed 5/7, lifting `WF·v4_release` from `44.4%` (`needs_review: 7`) to **`72.2% (13/18)`** (`avg_quality: 92.6%`, `needs_review: 0`). |
| **V4.0.2 Unified Release** | **Implemented & Verified (154 offline + 13 E2E = 167 passed)** | 2026-12-06: Separated `workflow_trend` vs `mock_trend` on Overview (per-dataset lines, never connecting mock & real); auto-refresh finished `BenchmarkRun` metrics on `text-judge` (version-safe); live proof of I4 independent edit snapshot evaluation (`eval_v4_final_polish.json`, catching 3 additional edit consistency defects missed by Agent self-checks). |

---

## 4. V5.x Incremental Roadmap (Demo-First, Outcome-Driven)

- **V5.0 (Released `v5.0.0` — 327 offline + 15 E2E = 342 passing + Live `v5_0` Verified):**
  - **Video Agent (`Video agent/docs/V5.0_Spec.md`):** Implemented & verified on Windows (**166 passed**, 0 secret findings): `V5-1` (`anchor_variant_missing` + `ref_state_conflict`), `V5-2` (shot density enforcement), `V5-3` (deterministic `edit_anchor` outfit guard), `V5-4` (no-face close-up lip-sync guard in `pipeline.py`). **Live `eval_v5_0` result:** `111/112 (99.1%)` shots clean, **`88.9% (16/18)`** task-level hard-rule pass rate (vs. `83.3%` in `v4_release`), **`8/8 (100%)`** independent I4 edit consistency, `0` unknown refs, `0` tool failures, `91.6%` avg quality (`66.7%` strict Text Judge threshold).
  - **Agent Eval Studio (`Agent Eval Studio/docs/V5.0_Spec.md`):** Implemented & verified on Windows (**161 offline + 15 Playwright E2E = 176 passed**): `S5-1` (5-step zero-write Guided Demo drawer EN/中文), `S5-2` (milestone pinning, `milestones_only=true`, `workflow_impact` headline strip showing `66% → 99%`, `26 → 0`, `2/8 → 8/8`), `S5-3` (`HumanReview` auto-refreshing finished benchmarks), `S5-4` (`5.0.0` + pre-pinned seed + rebuilt `web/`).
- **V5.1 (Planned):** 54-requirement Release Benchmark Dataset large-sample evaluation, frozen hidden-set governance, and calibrated AI-vs-Human agreement (`n ≥ 30`).
- **V5.2 (Planned):** Second **real** external Agent integration (real Coding or Customer Service Agent) + PostgreSQL/Docker production verification.

## 5. Open Decisions & Next Actions

1. **Product Owner (Leo):**
   - Confirm `V3_Spec.md` & V2.1 §8 / V4 §7 open defaults (especially `LDPS_TEXT_JUDGE_MODEL`, currently defaulting to `qwen-max`).
   - Complete the 30-shot text spot review (`Video agent/reports/V4/spot_review.md` or via Eval Studio Workflow page) and decide whether to authorize paid Text Judge / `WF-LIVE` verification runs.
2. **Software Engineer (Claude):**
   - Run the first live end-to-end `WF-LIVE` verification against the real Video Agent build once Leo authorizes paid LLM calls, confirming `I1`–`I4` live interop.
   - Build the Release Benchmark Dataset (≥ 50–60 requirements) and execute PostgreSQL / Docker migration verification when prioritized.
3. **Product Architect & Independent QA (Gemini):**
   - Independently review Claude's `v4` wrap-up and future V3 PRs against `Video agent/docs/V4_Spec.md`, `Agent Eval Studio/docs/V3_Spec.md`, and `Shared/INTEGRATION_CONTRACT.md`.
   - Maintain shared context documents and `PROJECT_STATUS.md` as milestones close.
   - Review the Agent Eval Studio consumer of `I1`–`I4` (`V3_Implementation_Notes.md` §6) against contract §5, including how `storyboard_review` traces and zero-token `llm_usage` are treated.
