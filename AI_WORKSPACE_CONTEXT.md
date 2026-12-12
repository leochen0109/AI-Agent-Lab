# AI Workspace Shared Context

> **Purpose:** Single top-level onboarding and governance document for all AI collaborators (**Claude** and **Gemini**) working across the **Video Agent (Wanjing Agent)** and **Agent Eval Studio (LDPS)** workspace. Read this file before planning, writing code, or reviewing deliverables.

---

## 1. Team & AI Role Division

| Role | Owner | Core Responsibilities | Hard Boundaries |
|---|---|---|---|
| **Product Owner** | **Leo (User)** | Product vision, priorities, spec & technical plan approval, paid API budget authorization, human spot reviews, and final acceptance. | Final authority on all requirement changes, target thresholds, and paid runs. |
| **Software Engineer** | **Claude** | Code implementation, architecture execution, automated tests (unit/integration/E2E), bug fixes, performance optimization, and build maintenance. | Must implement strictly according to approved Specs and Acceptance Criteria. **Must not** unilaterally alter product requirements, evaluation boundaries, or unapproved defaults. |
| **Product Architect & Independent QA** | **Gemini** | Requirement analysis, product planning, Spec authoring, technical architecture, Integration Contracts, Acceptance Criteria, test plans, and independent code/test/evidence review of Claude's work. | **In principle, does not directly modify business source code.** Operates as an independent architectural and QA counterbalance. |

---

## 2. Portfolio Overview & Product Positioning

This workspace contains two distinct software products with a strict **System Under Test (SUT) vs. Independent Evaluation Platform** relationship:

1. **Video Agent (Wanjing Agent Local)** — *`Video agent/`*
   - An AI video-production Agent (Producer orchestrator + Screenwriter, Anchor Designer, Director, Prompt Engineer, Camera, Voice, Editor, QA).
   - Serves as the **first demonstration scenario** for Agent Eval Studio.
   - Current specification: `V6_Spec.md` (repo root, Rev 6, target document `产品优化方案.txt`); current release `6.1.0`.
2. **Agent Eval Studio (LLM Data Processing Solution / LDPS)** — *`Agent Eval Studio/`*
   - A **general-purpose LLM Data Processing and Agent Evaluation Platform** designed to support multiple Agent domains (Video Generation Agents, Coding Agents, Customer Service Agents, Data Analysis Agents) via pluggable Domain Packs.
   - Retains the connected **eight-stage end-to-end data pipeline**:
     1. Business Requirement Understanding
     2. Task Taxonomy & Decomposition
     3. Acceptance Criteria & Evaluation Rubric
     4. Agent Execution & Trajectory Collection
     5. Data Annotation & QA
     6. Evaluation Dataset Construction
     7. Independent Evaluation & Benchmarking
     8. Improvement & Regression Testing
   - Current specification: `V6_Spec.md` (repo root, Rev 6; platform `6.1.0`; video taxonomy `tax-video-v1`). Older specs under `Agent Eval Studio/docs/` describe history.

---

## 3. Evaluation Boundary (upgraded 2026-12-12, 产品优化方案 第三章 / V6_Spec.md Rev 4)

> **Principle (current):** Agent Eval Studio serves downstream model teams' post-training data. Evaluation is **end to end**:
> the Agent workflow **and the real film** (picture and native sound) are scored, with task-specific rubrics (`rubric-cat-v6`).
> The earlier rule "evaluate the workflow only, never the film picture" is lifted.

- **Scored:** workflow stages (script, anchors, storyboard, segment prompts, tool calls, assembly) through `llm:text` and `rule:*`
  rows, and the real film through `omni:film` rows (`evaluation_scope: "film"`, weighted). The main / secondary category decides
  what is checked (backend/skills/rubric). Every row states why it is checked and why it has its weight; weights sum to 100.
- **Attribution rule (kept):** every failed item names its stage and owner. Prompt or storyboard written wrong or missing =
  **Agent workflow**; prompt right but the model did not follow it = **base model (video generation)**.
- **Three-layer funnel:** deterministic rules (free) -> rubric items per modality (qwen4-max for text, qwen3.8-omni-flash for the
  film in 15-20 s slices) -> review queue with AI review (review_arbiter, Demo stage) and a dataset gate.
- **Independence rule (kept):** the system under test never grades itself; Studio runs its own rules and models.
- **Data kinds:** real data and demo data are stored and labelled apart; demo data never enters a formal dataset version.
- **History:** rubrics `wf-rubric-v1` and `rubric-v6` keep their old meaning (media advisory); only new identifiers carry the new boundary.

---

## 4. Workspace Topology (Parallel Sibling Layout)

Both projects live as **parallel sibling directories** under `AI Agent Lab/`:

```text
AI Agent Lab/
├── AI_WORKSPACE_CONTEXT.md          # Top-level shared context (this file)
├── PROJECT_STATUS.md                # Live cross-project status & verification tracker
├── Shared/
│   └── INTEGRATION_CONTRACT.md      # Cross-project HTTP & file contract
├── Video agent/                     # Video Agent (tracked by the AI-Agent-Lab monorepo, branch main)
│   ├── AI_CONTEXT.md
│   ├── README.md
│   ├── docs/                        # V5.x / V4 specs, ARCHITECTURE.md, API.md
│   └── app/  eval/  reports/  tests/  web/
└── Agent Eval Studio/               # General-purpose LDPS platform (same monorepo)
    ├── AI_CONTEXT.md
    ├── README.md / README.zh-CN.md
    ├── docs/                        # V5.x / V4 / V3 specs + legacy v1.1/v2.0/v2.1, evidence & reports
    └── backend/  frontend/  web/  tests/
```

**Configuration Rule:** Because the two projects are parallel siblings, Agent Eval Studio must locate Video Agent via environment variables in `Agent Eval Studio/.env`:
- `LDPS_VIDEO_AGENT_DIR="../Video agent"`
- `VIDEO_AGENT_URL="http://127.0.0.1:8765"`
Never hardcode nested parent-child directory assumptions.

---

## 5. Language Policy (Mandatory)

| Artifact Category | Required Language |
|---|---|
| Communication, analysis, reviews, and status reports to Leo | **Chinese (中文)** |
| `README`, project introductions, usage guides, and operational manuals | **Chinese (中文)** *(English mirrors optional)* |
| Specs, Technical Designs, Architecture docs, Integration Contracts, API Definitions, Acceptance Criteria, Test Cases, and AI Context docs | **English** |
| Source code, variable/function/class names, code comments, and docstrings | **English** |

---

## 6. Global Engineering & Governance Rules

1. **Fact-First Discipline:** Never guess project status, test results, or file contents. Always verify against actual code, Git state, and report files.
2. **Zero-Surprise Paid API Policy:** Never invoke paid LLM, VLM, image, or video APIs without explicit authorization from Leo. Live workflow runs must verify `media_mode == "mock"` before execution.
3. **Offline Demonstrability:** Core evaluation, rule checking, mock agents, and guided demos must work 100% offline (`LDPS_OFFLINE=1`, $0 cost).
4. **Data Immutability & Provenance:** Raw executions, events, tool calls, artifacts, annotations, and human reviews are append-only and never overwritten. Clearly distinguish `REAL`, `WORKFLOW`, `IMPORTED`, and `MOCK` origins.
5. **Secret Hygiene:** Never commit API keys or secrets; never persist keys into SQLite/PostgreSQL, traces, or reports. Run `python -m app.tools.scan_secrets` before pushing Video Agent changes.
6. **Cross-Project Boundary:** Changes to shared endpoints, report JSON schemas, or fixture formats must update `Shared/INTEGRATION_CONTRACT.md` first and stay backward-compatible.

---

## 7. Context Map

- Workspace Governance & Roles: `AI_WORKSPACE_CONTEXT.md` (this file)
- Video Agent Context: `Video agent/AI_CONTEXT.md`
- Agent Eval Studio Context: `Agent Eval Studio/AI_CONTEXT.md`
- Cross-Project Interface Contract: `Shared/INTEGRATION_CONTRACT.md`
- Live Milestones & Verification Status: `PROJECT_STATUS.md`
