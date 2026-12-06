# Cross-Project Status & Verification Tracker

> **Last Verified:** 2026-12-06 (grounded strictly in actual repository files, Git state, and report outputs — no assumptions).  
> **Update Rule:** Update this file only with verified facts (commit hashes, executed test counts, dated report artifacts).

---

## 1. Repository & Topology State

| Item | Current Verified State |
|---|---|
| **Git Repository** | Single repo `wanjing-agent-local` (`https://github.com/leochen0109/wanjing-agent-local.git`) on branch `v4` |
| **Latest Commit** | `ec6c976` (*V4: shot budget from the target length, anchors never say hands are empty*) |
| **Directory Topology** | Parallel sibling folders under `AI Agent Lab/`: `Video agent/`, `Agent Eval Studio/`, and `Shared/`. |
| **Git State Note** | `Video agent/` holds the existing `.git` repo (`wanjing-agent-local`, branch `v4`); `Agent Eval Studio/` has been separated to a sibling directory and does not yet have its own `.git` initialized. `Agent Eval Studio/.env` should set `LDPS_VIDEO_AGENT_DIR="../Video agent"`. |

---

## 2. Video Agent (Wanjing Agent Local) — V4 Status

- **Active Spec:** `docs/V4_Spec.md` (Draft, Revision 1; awaiting Leo's formal sign-off on proposed targets/caps).
- **Execution Report:** `reports/V4/V4_Execution_Report.md`.

| Milestone / Item | Verified Status | Evidence / Notes |
|---|---|---|
| **M0–M3 (W1–W9 Implementation)** | **Implemented & Evaluated** | `app/trace.py`, `app/validate.py`, `app/consistency.py`, `app/version.py`, `app/tools/eval_workflow.py` committed on `v4`. |
| **V4 Workflow Evaluation (`v4_release`)** | **Completed (Mock Media, Real LLM)** | `reports/V4/eval_v4_release.json`: 121/123 shots pass hard rules (98% vs. 45/73 baseline), 0 unknown refs (vs. 26 baseline), 8/8 edit conversations passed (vs. 2/8 baseline). |
| **Targeted Follow-up Runs** | **Completed (Uncommitted)** | `reports/V4/eval_v4_final2.*`, `eval_v4_targeted3.*` present in workspace (uncommitted). |
| **M4 Live Smoke Run (¥40 Cap)** | **Completed (Uncommitted, Report Not Yet Updated)** | `reports/V4/m4_live_result.json` (`2026-12-06 12:07:54`): 20 s brief, 5/5 shots `done`, `tool_errors: []`, 19.2 s film (`render/final_121402.mp4`), elapsed 378 s, spent ¥9.01 / ¥40.00. `V4_Execution_Report.md` still lists M4 as unstarted and needs syncing. |
| **Leo's 30-Shot Text Spot Review** | **Pending** | `reports/V4/spot_review.md` awaiting Leo's verdicts (target ≥ 26/30). |
| **Secret Scan & Push (`v4`)** | **Pending** | `v4` branch not pushed; pending Leo's approval and `scan_secrets` verification. |

---

## 3. Agent Eval Studio (LDPS) — V2.1 & V3 Status

- **Active Spec (Next Phase):** `Agent Eval Studio/docs/V3_Spec.md` (Draft V3.0 standalone spec).
- **Historical Specs (Preserved):** `Agent Eval Studio/docs/LDPS_Spec_v1.1.md`, `LDPS_Spec_v2.0.md`, `LDPS_Spec_v2.1.md`.
- **Evidence Log:** `Agent Eval Studio/docs/v21_evidence.md`.

| Track / Item | Verified Status | Evidence / Notes |
|---|---|---|
| **V2.1 Implementation (Workflow Evaluation)** | **Implemented (Uncommitted in workspace)** | `workflow_rules.py` (`wf-rules-v1`), `text_judge.py`, `wanjing_workflow.py` (`WF-LIVE`), `mock_workflow.py`, `services/workflow.py`, `frontend/src/app/workflow/`, `ShotReview` model. |
| **V2.1 Automated Tests (Offline)** | **Passing** | Per `docs/v21_evidence.md`: 118 tests passing in CI/cloud (incl. Playwright E2E); 106 local unit/integration tests passing offline. |
| **V2.1 Offline Pre-Check (9 Imported Reports)** | **Completed ($0 Cost)** | All 9 `reports/V4/eval_*.json` imported on temp DB (`LDPS_OFFLINE=1`) and re-checked by `wf-rules-v1`; `v4_release` 30 spot-review shots matched 30/30. |
| **V2.1 Paid / Real-Use Evidence (§6.2)** | **Pending Leo's Approval** | Open: ≥ 3 `WF-LIVE` runs + 1 cancel; Text Judge repeat-scoring stability & AI-human agreement; 30-shot spot review in UI; Release Benchmark Dataset (≥ 50–60 reqs, frozen hidden split); Windows `start.bat` & PostgreSQL/Docker verification. |
| **V3 Implementation (P0–P3)** | **Not Started (Spec Ready)** | `docs/V3_Spec.md` written and awaiting Leo's approval before Claude begins P0 (`DomainPack` registry, V3 migration, boundary enforcement, multi-domain support). |

---

## 4. Open Decisions & Next Actions

1. **Product Owner (Leo):**
   - Review and approve `docs/V3_Spec.md` (Agent Eval Studio V3) and confirm V2.1 §8 / V4 §7 open defaults (especially `LDPS_TEXT_JUDGE_MODEL`, currently defaulting to `qwen-max`).
   - Complete the 30-shot text spot review (`reports/V4/spot_review.md` or via Eval Studio Workflow page) and decide whether to authorize paid Text Judge / `WF-LIVE` verification runs.
   - Initialize an independent Git repository for `Agent Eval Studio/` and clean up legacy `LLM Data Data Processing Solutions/` tracking in `Video agent/` when ready.
2. **Software Engineer (Claude):**
   - Finish active `v4` wrap-up on Video Agent (sync M4 result into `V4_Execution_Report.md`, run `scan_secrets`, prepare clean commits when instructed).
   - After Leo approves `Agent Eval Studio/docs/V3_Spec.md`, execute Agent Eval Studio V3 Phase 0 → Phase 3 (including updating default `LDPS_VIDEO_AGENT_DIR` / `dashscope_key()` fallback for the parallel `AI Agent Lab/` layout).
   - Implement planned integration contract extensions (`I1`–`I4` in `Shared/INTEGRATION_CONTRACT.md`) when prioritized.
3. **Product Architect & Independent QA (Gemini):**
   - Independently review Claude's `v4` wrap-up and future V3 PRs against `Video agent/docs/V4_Spec.md`, `Agent Eval Studio/docs/V3_Spec.md`, and `Shared/INTEGRATION_CONTRACT.md`.
   - Maintain shared context documents and `PROJECT_STATUS.md` as milestones close.
