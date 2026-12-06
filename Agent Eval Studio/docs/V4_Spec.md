# Agent Eval Studio (LDPS) · Specification v4.0

**Unified V4 Integrated Release — Production Readiness, Live Contract Interop & Release-Tier Governance**

| Field | Value |
|---|---|
| **Version** | 4.0 (Unified Release Baseline with Video Agent V4) |
| **Date** | 2026-12-06 |
| **Status** | Approved by Product Owner (Leo) for V4 Integrated Release |
| **Architectural Baseline** | `docs/V3_Spec.md` (v3.0 standalone architecture — all 8 pipeline stages, Domain Packs, Workflow-Only evaluation boundary, and V2.1/V3 invariants remain in full force) |
| **Cross-Project Contract** | `../Shared/INTEGRATION_CONTRACT.md` (v1.0, including I1–I4) |
| **Author** | Gemini (Product Architect & Independent QA) |

> **Relationship to `V3_Spec.md`:** `docs/V3_Spec.md` remains the complete architectural and domain specification of the eight-stage general-purpose platform. `docs/V4_Spec.md` defines the **V4 Integrated Release** delta that aligns Agent Eval Studio (`4.0.0`) with Video Agent V4 (`v4.0`), closes live-interop and release-dataset gaps, and establishes the `v4.0.0` release acceptance gates.

---

## 1. Objectives of the V4 Integrated Release

With V3 Phase 0–3 offline capabilities implemented and verified (128 offline backend tests + 13 Playwright E2E tests passing, live `WF-LIVE` I1–I3 interop and 5× Text Judge stability verified in `docs/v3_evidence.md`), V4 focuses strictly on **production readiness and version alignment**:

1. **Seamless Live Interop (`I1–I4`):** Eliminate the last UI friction blocking `WF-LIVE` when Video Agent runs in global `real` mode with project-level mock media support (`supports_project_media_mode: true`).
2. **Release-Tier Dataset Governance:** Ship a curated, offline-seedable **Release Benchmark Dataset** (`≥ 50` distinct requirements, `dataset_tier = "release"`, `hidden ≥ 10` and `≥ 15%`) so leakage-safe hidden-test governance and freeze gates are operational out of the box.
3. **Deployment & Migration Portability:** Verify SQLite and PostgreSQL schema migration portability (`backend/migrate.py`) and container configuration (`Dockerfile` / `docker-compose.yml`).
4. **Unified `v4.0.0` Release Alignment:** Align platform version metadata (`4.0.0`), documentation, and verification evidence (`docs/v4_evidence.md` / `PROJECT_STATUS.md`) with Video Agent V4 for a unified `AI Agent Lab v4.0.0` GitHub release.

---

## 2. Preserved Non-Negotiable Invariants

All core invariants from `V3_Spec.md` remain strictly enforced:
- **General-Purpose Platform:** Eight-stage connected pipeline supporting multiple Agent domains via `DomainPack` (`video_agent` flagship, `coding_agent` reference, `cs_agent` & `data_agent` skeletons).
- **Workflow-Only Boundary for Video Agent:** Evaluate Agent workflow stages and tool contracts only; underlying video model visual aesthetics remain out of scope, and rendered media is strictly non-scoring demonstration evidence.
- **Backward Compatibility:** Keep existing `versions.py` rubric, rules, and scoring identifiers (`wf-rules-v1`, `wf-rubric-v1`, `wf-scoring-v1`, `code-rules-v1`, `split-v2`, `review-policy-v2`) intact so all historical annotations, caches, and databases remain 100% compatible.
- **Zero-Surprise Paid APIs & Offline Demonstrability:** All automated tests and core demos run at $0 cost with `LDPS_OFFLINE=1`; paid calls require explicit user authorization.

---

## 3. V4 Functional & Technical Requirements

### R1. Live `WF-LIVE` UI Availability Fix (Contract I2 Alignment)
- **Problem Verified in `docs/v3_evidence.md` §1:** When Video Agent reports global `media_mode = "real"` and `supports_project_media_mode = true`, `wanjing_workflow.py` executes safely with project-scoped `media_mode = "mock"`, but `GET /api/workflow/status` (`live.runnable`) and `GET /api/agents` (`av_wf_live.selectable`) still return `false`.
- **Requirement:**
  - `live.runnable` and `av_wf_live.selectable` MUST evaluate to `true` whenever:
    `health.ok and (health.media_mode == "mock" or health.supports_project_media_mode)`.
  - Preserve the hard server-side safety guard in `wanjing_workflow.py`: refuse execution if neither global nor project-level mock media is supported, and verify effective `media_mode == "mock"` on `GET /api/projects/{pid}` before sending any chat turn.
  - Update the Workflow UI (`frontend/src/app/workflow/page.tsx` and `zh.ts`) to clearly indicate when project-level mock media is active under a global `real` setting.

### R2. Offline-Seedable Release Benchmark Dataset (`release` Tier)
- **Requirement:**
  - Add a curated fixture file `backend/domains/fixtures/video_release_v1.json` containing **54 distinct, non-duplicate Video Agent workflow requirements** spanning all 9 built-in video skills, multi-turn edit scenarios, and edge cases.
  - Provide an idempotent loader/endpoint (e.g., `POST /api/domains/video_agent/release-dataset/import`) that creates dataset `"Video Agent Workflow Release v1"` with:
    - `domain_id = "video_agent"`
    - `dataset_tier = "release"`
    - `split_policy = "split-v2"`
    - Verified split distribution: `hidden >= 10` AND `hidden / total >= 0.15`, zero duplicate fingerprints, zero cross-split leakage.
    - Published status (ready for human reference review and freeze governance without breaking existing seeded datasets or tests).

### R3. Platform Version Alignment (`4.0.0`) & Deployment Portability
- **Requirement:**
  - Report platform version `4.0.0` in `GET /api/meta` (preserving all internal rubric/rules/scoring version keys).
  - Verify `backend/migrate.py` uses portable SQL DDL compatible with both SQLite and PostgreSQL, is idempotent across repeated invocations, and preserves all existing rows and scores.
  - Verify `Dockerfile` and `docker-compose.yml` align with the current `backend/` + prebuilt `web/` layout.
  - Keep `README.md`, `README.zh-CN.md`, and `AI_CONTEXT.md` aligned with `V4_Spec.md`.

---

## 4. Acceptance Criteria (Offline Automated + Real-Use Evidence)

### 4.1 Automated Offline Acceptance Criteria ($0 Cost)
1. **R1 Test:** With fake Video Agent returning global `media_mode="real"` + `supports_project_media_mode=true`, both `GET /api/workflow/status` (`live.runnable`) and `GET /api/agents` (`av_wf_live.selectable`) return `true`; when `supports_project_media_mode` is `false` and `media_mode="real"`, both return `false`.
2. **R2 Test:** Importing `video_release_v1.json` creates `"Video Agent Workflow Release v1"` (`dataset_tier="release"`, 54 tasks, `hidden >= 10`, `hidden >= 15%`, 0 cross-split leaks, idempotent on re-import, freeze blocked until hidden samples have human-reviewed references).
3. **R3 Test:** `GET /api/meta` reports platform version `4.0.0`; `migrate.py` passes portable/idempotent migration unit tests.
4. **Zero Regressions:** All existing 128+ offline backend tests pass (`LDPS_OFFLINE=1 LDPS_FAST=1 pytest --ignore=tests/e2e`), and `frontend` static export (`web/`) rebuilds cleanly.

### 4.2 Real-Use Evidence (Carried Forward from `docs/v3_evidence.md`)
- Live `WF-LIVE` interop proving I1–I3 (`exe_2612063fadfb23`, $0 media, 12 LLM calls, storyboard self-repair captured): **Verified**.
- Text Judge 5× repeat-scoring stability (`agreement = 1.0`, `std = 0.0`): **Verified**.
- Leo's 30-shot text spot review (`24/30`, defects fed back to Video Agent V4 polish): **Verified**.
- Sparse live full smoke run (Video Agent M4, ¥9.01, 0 tool errors): **Verified**.

---

## 5. Deferred to V5 (Out of Scope for V4)
- Connecting a **real external Coding Agent or Customer Service Agent** (beyond V3's offline mock Coding Agent proof).
- Multi-user authentication / RBAC and cloud object storage (S3/OSS) for artifacts.
- Automated CI runner executing live paid benchmarks on schedule.
