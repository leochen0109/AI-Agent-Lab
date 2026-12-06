# Cross-Project Status & Verification Tracker

> **Last Verified:** 2026-12-06 (grounded strictly in actual repository files, Git state, and report outputs — no assumptions).  
> **Update Rule:** Update this file only with verified facts (commit hashes, executed test counts, dated report artifacts).

---

## 1. Repository & Topology State

| Item | Current Verified State |
|---|---|
| **Git Repository** | Single monorepo `AI-Agent-Lab` (`https://github.com/leochen0109/AI-Agent-Lab.git`) rooted at `AI Agent Lab/`, branch `main` tracking `origin/main` |
| **Latest Commit** | `62ef54a` (*docs: unify spec naming convention to V<version>_Spec.md across projects*, 2026-12-06) |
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
| **Secret Scan & Monorepo Push** | **Verified & Ready** | `python -m app.tools.scan_secrets`: 0 findings; pushed to `AI-Agent-Lab` `main`. |

---

## 3. Agent Eval Studio (LDPS) — V2.1 & V3 Status

- **Active Spec (Next Phase):** `Agent Eval Studio/docs/V3_Spec.md` (Draft V3.0 standalone spec).
- **Historical Specs (Preserved):** `Agent Eval Studio/docs/V1.1_Spec.md`, `V2.0_Spec.md`, `V2.1_Spec.md`.
- **Evidence Log:** `Agent Eval Studio/docs/v21_evidence.md`.

| Track / Item | Verified Status | Evidence / Notes |
|---|---|---|
| **V2.1 Implementation (Workflow Evaluation)** | **Implemented (Uncommitted in workspace)** | `workflow_rules.py` (`wf-rules-v1`), `text_judge.py`, `wanjing_workflow.py` (`WF-LIVE`), `mock_workflow.py`, `services/workflow.py`, `frontend/src/app/workflow/`, `ShotReview` model. |
| **V2.1 Automated Tests (Offline)** | **Passing** | Per `docs/v21_evidence.md`: 118 tests passing in CI/cloud (incl. Playwright E2E); 106 local unit/integration tests passing offline. |
| **V2.1 Offline Pre-Check (9 Imported Reports)** | **Completed ($0 Cost)** | All 9 `reports/V4/eval_*.json` imported on temp DB (`LDPS_OFFLINE=1`) and re-checked by `wf-rules-v1`; `v4_release` 30 spot-review shots matched 30/30. |
| **V3 Real-Use Evidence (`docs/v3_evidence.md`)** | **Live I1–I3 Interop + 5× Stability + Spot Review Verified** | 2026-12-06: Live `WF-LIVE` run (`exe_2612063fadfb23`) verified I1 (`stage_logs_provided: true`, captured 1 storyboard self-repair), I2 (`media_mode: "mock"` under global `real`, $0 media), I3 (`12 calls, 26711 in / 5677 out`). Text Judge 5× rescore: `agreement = 1.0`, `std = 0.0` (`wf-rules-v1+text:qwen-max:pa0f3567f`). Minor UI bug logged: `workflow/status` `runnable` & `WF-LIVE` `selectable` should also accept `supports_project_media_mode`. |
| **V3 Implementation (P0–P3)** | **P0–P2 done; P3 offline multi-domain proof done; P3 real-use evidence not started (Uncommitted)** | 2026-12-06: Domain Packs (`video_agent` full, `coding_agent` reference with mock CODE-V1/V2 + 5 fixtures, `cs_agent` / `data_agent` skeletons), v3 migration, provenance, advisory VLM, stage-level human review, multi-turn edit authoring, Playground workflow / domain modes, filter-aware KPIs, I1–I4 consumer aligned with contract §5. **128 offline tests** (`LDPS_OFFLINE=1 LDPS_FAST=1 pytest --ignore=tests/e2e`) + **13 Playwright E2E** passing (141 in one uninterrupted run). Details: `Agent Eval Studio/docs/V3_Implementation_Notes.md`. |

---

## 4. Open Decisions & Next Actions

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
