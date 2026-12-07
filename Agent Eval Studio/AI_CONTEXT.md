# Agent Eval Studio (LDPS) — AI Context

> **Read First:** `../AI_WORKSPACE_CONTEXT.md` (roles, evaluation boundaries, language policy) and `../Shared/INTEGRATION_CONTRACT.md` (HTTP & file contracts with Video Agent).

---

## 1. Project Identity & Positioning

- **Project:** Agent Eval Studio / LLM Data Processing Solution (LDPS), FastAPI + Next.js 16 static export on `http://127.0.0.1:8790`.
- **Positioning:** A **general-purpose LLM Data Processing and Agent Evaluation Platform** designed to evaluate multiple Agent classes (**Video Generation Agents**, **Coding Agents**, **Customer Service Agents**, **Data Analysis Agents**) via pluggable **Domain Packs**.
- **First Demonstration Scenario:** Video Generation Agent (Wanjing Agent V4 workflow evaluation).
- **Platform Version:** `5.3.0` (`backend/core/versions.py` `PLATFORM_VERSION`, reported by `GET /api/meta`).
- **Specifications:** `docs/V5.3_Spec.md` (current release delta: E53-1 closed-loop auto-improvement on dev-only evidence with a promotion gate, E53-2 explicit model selection, E53-3 text-judge half-batch recovery; bounded RSI reserved for V6.0) on top of `docs/V5.2_Spec.md` (V5.2 delta: E52-1 judge calibration + freeze readiness, E52-2 fault isolation + resume, E52-3 report export, E52-4 version 5.2.0) on top of `docs/V5.1_Spec.md` (V5.1 delta: UI51-1 to UI51-5 frontend and demo polish, no scoring changes) on top of `docs/V5.0_Spec.md` (V5.0 delta: S5-1 guided executive demo, S5-2 milestone trend filter and Workflow Impact strip, S5-3 human reviews refresh finished benchmarks, S5-4 platform 5.0.0) on top of `docs/V4_Spec.md` (V4 delta: R1 WF-LIVE availability under project-level mock media, R2 release-tier benchmark dataset, R3 version alignment and deployment portability) on top of `docs/V3_Spec.md` (complete architecture; reconciles historical `docs/V1.1_Spec.md`, `docs/V2.0_Spec.md`, `docs/V2.1_Spec.md`).

---

## 2. Preserved Eight-Stage Connected Pipeline

All architecture, data models, APIs, and UI views must preserve this connected end-to-end pipeline (not eight isolated tools):

1. **Business Requirement Understanding** (`services/requirement.py`)
2. **Task Taxonomy & Decomposition** (`services/taxonomy.py`, `services/decomposition.py`)
3. **Acceptance Criteria & Evaluation Rubric** (`services/rubric.py`)
4. **Agent Execution & Trajectory Collection** (`services/execution.py`, `adapters/`)
5. **Data Annotation & QA** (`services/annotation.py`, `evaluation/workflow_rules.py`, `evaluation/text_judge.py`)
6. **Evaluation Dataset Construction** (`services/dataset.py`, `services/visibility.py`)
7. **Independent Evaluation & Benchmarking** (`services/benchmark.py`)
8. **Improvement & Regression Testing** (`services/analysis.py`)

---

## 3. Technical Stack & Codebase Map (V2.1 Foundation)

```text
backend/
├── main.py                      # FastAPI app, serves prebuilt web/ and /api
├── api/routes.py                # REST API contract (OpenAPI at /docs) + hidden masking
├── models.py                    # Portable SQLAlchemy 2 schema (SQLite default, PostgreSQL via DATABASE_URL)
├── migrate.py                   # In-place DB migration with automatic backup (never drop/recreate data)
├── seed.py                      # Offline sample data & preset V1/V2/V3 benchmarks
├── core/
│   ├── config.py                # Env vars > .env > defaults (VIDEO_AGENT_URL, LDPS_VIDEO_AGENT_DIR, LDPS_OFFLINE)
│   ├── versions.py              # Version tuples (tax-v1, split-v2, review-policy-v2, wf-rules-v1, wf-rubric-v1, wf-scoring-v1)
│   └── db.py, ids.py, media.py  # SQLite WAL + 30s busy timeout, prefixed IDs, ffmpeg helpers
├── domains/                     # [V3] Domain Packs: video_agent (full), coding_agent (reference + fixtures/), cs/data (skeletons)
├── adapters/
│   ├── base.py                  # Unified AgentAdapter interface
│   ├── mock_agent.py            # Deterministic Mock V1/V2/V3 (film mode)
│   ├── mock_workflow.py         # Deterministic Mock V1/V2/V3 with deliberate workflow faults
│   ├── mock_coding.py           # [V3] Deterministic Mock Coding Agent CODE-V1 (faults) / CODE-V2 (clean)
│   ├── wanjing.py               # Legacy full film adapter (non-scoring media)
│   └── wanjing_workflow.py      # WF-LIVE adapter (enforces media_mode == "mock", raw prompt fidelity)
├── evaluation/
│   ├── workflow_rules.py        # Independent deterministic stage rules (wf-rules-v1)
│   ├── text_judge.py            # Opt-in paid Text Semantic Judge (text:<model>:p<hash>)
│   ├── scoring.py               # Pure scoring functions
│   └── judges.py                # Legacy rule/heuristic/VLM judges (VLM visual scoring excluded from workflow core)
└── services/                    # 14 domain services (requirement..analysis, playground, workflow, visibility, recovery, llm)
frontend/                        # Next.js 16 + React 19 + TypeScript + Tailwind 4 + Apache ECharts (static export -> web/)
web/                             # Prebuilt static UI served by FastAPI (no Node required at runtime)
tests/                           # unit/, integration/, e2e/ (Playwright) — all run offline
docs/                            # V5.0_Spec.md, V4_Spec.md, V3_Spec.md, legacy specs, V3_Implementation_Notes.md, architecture.md, data_model.md, workflow.md, demo_script.md, v2/v21/v3_evidence.md
```

---

## 4. Non-Negotiable Platform Invariants

1. **Workflow-Only Scoring for Video Agent:** Evaluate workflow stages and tool contracts only. Underlying video model aesthetics/fidelity are out of scope. Generated videos may be displayed as non-scoring demonstration artifacts / execution evidence only.
2. **Independence of Grading:** Never trust an Agent's self-reported validator or self-judge as authoritative. Imported Agent checks must be explicitly labeled (`imported-agent-check`).
3. **First-Failing-Stage Attribution:** Primary `failure_category` is the earliest failing stage in workflow order (`Intake → Script → Anchors → Storyboard → Prompts → Tool Calls → Edit Consistency → Assembly`).
4. **Explicit Provenance:** Always label and separate `REAL` (`live_full`), `WORKFLOW` (`live_workflow`), `IMPORTED` (`imported_report`), `MOCK`, `EXPERT`, `SYNTHETIC`, `EDGE`, and `VERIFIED`. Never present mock or imported data as live real runs.
5. **Immutability & Traceability:** Raw `Execution`, `ExecutionEvent`, `ToolCall`, `Artifact`, `Annotation`, `HumanReview`, and `ShotReview` rows are append-only. Published/frozen `DatasetVersion` records are immutable. Every score pins exact rubric, rules, judge, scoring, and agent versions.
6. **Hidden Test Integrity:** Hidden samples are masked at the API layer (`services/visibility.py`) everywhere except `/api/hidden-review/{eid}`, which writes an `AccessLog`. Freeze requires `hidden >= 10` AND `hidden >= 15%` + human-reviewed reference execution for every hidden sample + named approver.
7. **Offline-First & Zero-Surprise Paid Calls:** `LDPS_OFFLINE=1` must run all demos and tests at $0 cost. Paid calls (Text Judge, LLM parser/taskgen, `WF-LIVE`, `REAL`) require explicit user confirmation and cost preview; `WF-LIVE` aborts if `media_mode != "mock"`.
8. **Advisory Media (V3):** VLM / rendered-media judgements are `advisory` evidence; `advisory_artifact` criteria weigh 0. Every execution carries `execution_source`, `media_mode`, `cost_status`.
9. **In-Place DB Upgrades:** Schema changes in V3 must ship with `backend/migrate.py` preserving existing `data/ldps.db` records.

---

## 5. Local Commands & Verification

- **One-Command Start:** `start.bat` / `./start.sh` → `http://127.0.0.1:8790`
- **V3 progress:** `docs/V3_Implementation_Notes.md` (what is built, behaviour changes awaiting Leo, remaining scope).
- **Offline Test Suite:** `python -m pytest` (runs on temp DB, offline, $0 cost)
- **Rebuild Static UI:** `cd frontend && npm run build` (outputs to `../web`)
- **Offline Seed:** `LDPS_FAST=1 LDPS_OFFLINE=1 python -m backend.seed`

---

## 6. AI Working Boundaries

- **Claude (Software Engineer):** Implements `docs/V5.3_Spec.md` (E53-1 to E53-3), `docs/V5.2_Spec.md` (E52-1 to E52-4), `docs/V5.1_Spec.md` (UI51-1 to UI51-5) and `docs/V5.0_Spec.md` (S5-1 to S5-4) after `docs/V4_Spec.md` (R1 to R3) on the V3 architecture (`docs/V3_Spec.md`) without duplicating working capabilities. Keeps all existing tests green and adds unit/integration/E2E coverage for new features.
- **Gemini (Product Architect & Independent QA):** Owns `docs/V5.0_Spec.md`, `docs/V4_Spec.md` and `docs/V3_Spec.md`, Domain Pack design, Acceptance Criteria, and independent QA review of Claude's PRs and evidence. Does not directly modify business source code.
- **Language Policy:** Code, identifiers, comments, docstrings, Specs, and technical docs in **English**; `README.zh-CN.md` / user guides and communication with Leo in **Chinese**.
