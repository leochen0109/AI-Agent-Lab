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
   - Current specification: `Video agent/docs/V5.2_Spec.md` (on top of `V5.1`, `V5.0` and `V4_Spec.md`); current release `v5.2.2`.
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
   - Current specification: `Agent Eval Studio/docs/V5.2_Spec.md` (platform `5.2.0`, on top of `V5.1`, `V5.0`, `V4_Spec.md` and the `V3_Spec.md` architecture that consolidates `v1.1`, `v2.0`, `v2.1`).

---

## 3. Critical Evaluation Boundary (Non-Negotiable)

> **Principle:** For the Video Agent, we evaluate **Agent Workflow Quality**, **NOT** the intrinsic stochastic generation quality of the underlying video model.

- **In-Scope (Agent Responsibility):** User requirement understanding (Intake), task classification & decomposition, script generation, anchor/variant design, storyboard generation, prompt generation, tool selection & invocation, parameter construction & validation, multi-turn edit consistency & stale propagation, error handling, and final output handoff/assembly.
- **Out-of-Scope (External Service Responsibility):** The underlying video/image diffusion model is treated as an external service. Random generation aesthetics, image fidelity, physics/motion realism, and lip-sync realism are **outside** the Agent's core evaluation score.
- **Attribution Rule:**
  - Wrong tool choice, invalid parameters, missing stale marks, or broken stage contracts = **Agent workflow failure**.
  - Correct tool invocation with valid parameters, but poor random video aesthetics = **NOT an Agent workflow failure**.
- **Role of Generated Media:** Videos/keyframes may be retained as demonstration artifacts or execution evidence, but **must never directly determine the Agent's core evaluation score**.
- **Independence Rule:** The system under test must never grade itself. Agent Eval Studio runs its own independent deterministic rules and text judge; imported Agent self-checks are reference-only and clearly labeled.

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
