# LLM Data Processing Solution (LDPS) · Specification v3.0

**Agent Eval Studio — General-Purpose LLM Data Processing & Agent Evaluation Platform**

| Field | Value |
|---|---|
| **Version** | 3.0 (Standalone Single Source of Truth) |
| **Date** | 2026-12-06 |
| **Status** | Draft for Review |
| **Baseline** | Agent Eval Studio V2.1 (`LDPS_Spec_v1.1.md`, `LDPS_Spec_v2.0.md`, `LDPS_Spec_v2.1.md`, implemented codebase) |
| **Primary Demonstration Scenario** | Video Generation Agent (Wanjing Agent V4 Workflow Evaluation) |
| **Scope of This Document** | Product, architectural, data, evaluation, UX, governance, and delivery specification for V3 |

> **Governance Note:** This document reconciles and supersedes the incremental delta specifications (`LDPS_Spec_v1.1.md`, `LDPS_Spec_v2.0.md`, `LDPS_Spec_v2.1.md`) as a single, coherent, standalone specification for V3 development. Previous specification files are preserved unchanged for historical reference.

---

## Table of Contents

1. [Product Vision, Positioning & Objectives](#1-product-vision-positioning--objectives)
2. [Core Evaluation Philosophy & Video Agent Evaluation Boundaries](#2-core-evaluation-philosophy--video-agent-evaluation-boundaries)
3. [Eight-Stage End-to-End Pipeline & Module Specifications](#3-eight-stage-end-to-end-pipeline--module-specifications)
4. [Unified Data Model, Traceability & Version Management](#4-unified-data-model-traceability--version-management)
5. [Agent Trajectory, Stage Snapshot & Tool-Call Collection](#5-agent-trajectory-stage-snapshot--tool-call-collection)
6. [Annotation Workflow, Independent Evaluation & Quality Assurance](#6-annotation-workflow-independent-evaluation--quality-assurance)
7. [Dataset Lifecycle & Train / Validation / Hidden-Test Separation](#7-dataset-lifecycle--train--validation--hidden-test-separation)
8. [Independent Benchmarking, Metrics & Failure Attribution](#8-independent-benchmarking-metrics--failure-attribution)
9. [Continuous Improvement & Regression Testing](#9-continuous-improvement--regression-testing)
10. [UI/UX, Visualization, Executive Dashboard & Guided Demo](#10-uiux-visualization-executive-dashboard--guided-demo)
11. [Technical Architecture & V2.1 Integration](#11-technical-architecture--v21-integration)
12. [Cost Governance, Execution Provenance & Paid-API Authorization](#12-cost-governance-execution-provenance--paid-api-authorization)
13. [Security, Privacy & Data Governance](#13-security-privacy--data-governance)
14. [Testing Strategy & Acceptance Criteria](#14-testing-strategy--acceptance-criteria)
15. [Phased Implementation Roadmap](#15-phased-implementation-roadmap)
16. [Appendix A: V2.1 Foundation vs. V3 Extensions Matrix](#16-appendix-a-v21-foundation-vs-v3-extensions-matrix)
17. [Appendix B: Major Changes from Previous Specifications](#17-appendix-b-major-changes-from-previous-specifications)

---

## 1. Product Vision, Positioning & Objectives

### 1.1 Product Positioning

**LDPS V3 (Agent Eval Studio)** is a **general-purpose LLM Data Processing and Agent Evaluation Platform**. It turns unstructured business requirements into versioned, leakage-safe evaluation datasets, executes candidate Agent versions (or imports external evaluation traces), grades Agent workflow quality through independent deterministic rules and calibrated judges, routes uncertain or high-stakes samples to human QA, and closes the loop from benchmark regression analysis to verified product improvements.

The platform is architected to evaluate diverse classes of AI Agents through pluggable **Domain Packs**:

| Agent Domain | Role in V3 | Example Workflow Stages & Artifacts |
|---|---|---|
| **Video Generation Agents** | **First Demonstration Scenario** (fully implemented flagship Domain Pack) | Intake, Script, Anchors, Storyboard, Prompts, Tool Calls, Edit Consistency, Assembly Handoff |
| **Coding Agents** | Supported target domain (extensible Domain Pack) | Requirement Parsing, Repo Planning, File Edits / Diffs, Tool/Shell Calls, Test Execution, Patch Handoff |
| **Customer Service Agents** | Supported target domain (extensible Domain Pack) | Intent Classification, Policy Lookup, CRM/Ticket Tool Calls, Multi-Turn Resolution, Escalation Handoff |
| **Data Analysis Agents** | Supported target domain (extensible Domain Pack) | Question Clarification, Schema Discovery, SQL/Python Generation, Tool Execution, Chart/Insight Handoff |

> **Positioning Principle:** The Video Agent is our first reference implementation and demonstration scenario—not the platform's entire scope. Core platform abstractions (Requirements, Taxonomies, Tasks, Rubrics, Executions, Trajectories, Annotations, Human Reviews, Datasets, Benchmarks, Failure Attribution, and Improvements) are domain-agnostic.

### 1.2 Core Objectives

V3 must enable engineering, product, and data teams to answer five operational questions with auditable evidence:

1. **Workflow Correctness:** Given a real user requirement or multi-turn edit instruction, did the Agent execute every workflow stage (understanding, planning, artifact synthesis, tool selection, parameter construction, error handling, and handoff) accurately and consistently?
2. **Pinpoint Failure Attribution:** When an execution fails, what was the **first failing stage** in the Agent's workflow, and what concrete evidence proves it?
3. **Trustworthy Version Comparison:** Across a fixed, versioned dataset and fixed evaluation stack, what improved, what regressed, and what remained unresolved between Agent Version A and Agent Version B?
4. **Judge Reliability:** How stable are automated judges across repeated runs, and what is their agreement rate with human domain experts?
5. **Closed-Loop Improvement:** Did a targeted engineering fix resolve the root-cause failure category without introducing regressions elsewhere?

### 1.3 Core Engineering & Product Principles

1. **Preserve the V2.1 Foundation:** Build directly on the existing FastAPI + SQLAlchemy 2 + Next.js 16 static export + ECharts implementation. Do not duplicate or rewrite working V2.1 subsystems.
2. **Connected End-to-End Pipeline First:** Prioritize a cohesive, traceable eight-stage data pipeline over isolated point features.
3. **Explicit Provenance Everywhere:** Every execution, task, artifact, and benchmark clearly distinguishes **Real Live**, **Workflow (Real LLM + Mock External Service)**, **Mock Simulator**, and **Imported Report** origins. Mock or imported data is never misrepresented as live production evidence.
4. **Offline-First Demonstrability:** Every core flow—including the guided executive demo, stage inspection, rule evaluation, spot review, and version benchmarking—must run completely offline without paid API calls.
5. **Explicit Authorization for Paid Calls:** No paid LLM, VLM, or external generation API may be invoked implicitly. Paid operations require explicit user confirmation and display cost estimates and caps beforehand.
6. **Evidence-Backed Traceability:** Every score, pass/fail verdict, benchmark metric, and improvement verification links back to immutable raw execution data, exact rubric version, judge version, scoring version, and agent version.
7. **Pragmatic Scope Discipline:** Avoid premature infrastructure bloat (e.g., distributed schedulers, Kubernetes, or heavy orchestration frameworks like LangGraph) while keeping database and storage interfaces clean and portable (SQLite default, PostgreSQL via `DATABASE_URL`).

---

## 2. Core Evaluation Philosophy & Video Agent Evaluation Boundaries

### 2.1 Guiding Principle

> **Core Evaluation Principle:** LDPS V3 evaluates **the Agent's workflow quality**, not the intrinsic stochastic generation quality of external foundation models or downstream rendering services.

An AI Agent's responsibility is to understand user intent, plan and decompose work, produce structured intermediate representations, choose the right tools, construct valid parameters, handle errors and multi-turn edits cleanly, and hand off a contract-compliant final output. When an Agent invokes an external service (such as a video diffusion model, an image generator, or a third-party API), the Agent owns the **invocation contract and orchestration**, not the external model's stochastic output aesthetics.

### 2.2 Video Agent Evaluation Scope (In-Scope vs. Out-of-Scope)

For the Video Generation Agent demonstration scenario (Wanjing Agent), the evaluation boundary is strictly defined as follows:

| Category | In-Scope (Evaluated as Agent Workflow Quality) | Out-of-Scope (External Video Model Responsibility) |
|---|---|---|
| **Intent & Intake** | User requirement understanding, preservation of explicit settings (aspect ratio, target duration, narrative mode, skill), asking clarifying questions when under-specified | — |
| **Planning & Decomposition** | Task classification, skill adherence, scene/beat structure, duration budgeting | — |
| **Script Generation** | Valid schema, speaker attribution, dialogue/narration duration feasibility, character consistency | Literary/artistic subjectivity beyond structural & skill compliance |
| **Anchor / Asset Design** | Coverage of all speaking characters, scenes, and props; valid types; usable visual descriptions; state-variant modeling without parent/reference conflicts | Visual aesthetics or photorealism of generated reference images |
| **Storyboard Generation** | Shot-level structure, allowed shot size / camera angle / movement enums, 2–15 s duration bounds, single speaker per shot, speech-to-duration fit with safety margin, total duration within ±15% of target, valid anchor references, action/state-change density | Intrinsic motion realism, physics plausibility, or visual composition of rendered clips |
| **Prompt Generation** | Presence of first-frame (`image_prompt`) and motion (`video_prompt`) prompts (plus `end_image_prompt` when state changes), non-verbatim transformation of raw action text, valid `【Anchor】` references, start-state vs. delta separation, no anchor/shot contradictions | Whether the external diffusion model faithfully renders every prompt nuance on a single random seed |
| **Tool Selection & Parameters** | Correct tool choice, schema-valid parameters, absence of failed or silently dropped tool calls, adherence to expected/forbidden tool rules during edits | Internal latency spikes or stochastic visual quality of the external video generation endpoint |
| **Workflow Execution & Error Handling** | Multi-turn edit handling, surgical scope (leaving unrelated shots untouched), downstream stale-flag propagation (`audio`, `keyframe`, `video`, `film`), step-limit notification, clean cancellation and retry tracking | — |
| **Final Output Handoff (Assembly)** | Presence and structural integrity of final output package, subtitle/dialogue consistency with the current script, absence of assembly/API parameter rejection errors | Visual aesthetics, image fidelity, lip-sync realism, limb anatomy, lighting beauty, or random video "gacha" quality |

### 2.3 Failure Attribution Boundary Rules

The boundary between Agent workflow failures and external-service output quality is enforced across all rubrics, judges, metrics, and benchmark reports:

1. **Agent Workflow Failure (Counts Against Agent Score):**
   - Selecting the wrong tool or omitting a required tool call.
   - Calling a tool with invalid, missing, or contradictory parameters (e.g., referencing a non-existent anchor, exceeding shot duration bounds, passing malformed aspect ratio).
   - Failing to mark downstream artifacts stale after a user edit, or needlessly regenerating unrelated shots.
   - Producing a script/storyboard/prompt that violates hard stage contracts or semantic workflow consistency.
   - Handoff/assembly failure caused by Agent orchestration (e.g., subtitles out of sync with edited script, corrupted handoff payload).
2. **External Service Quality (Does NOT Count Against Agent Workflow Score):**
   - Correct tool selection and valid parameters, but the external video model produces an aesthetically poor, blurry, or physically awkward clip on that random seed.
   - Visual fidelity, artistic style appeal, or lip-sync realism of generated video frames.
3. **Role of Generated Media Artifacts:**
   - Generated videos, keyframes, and audio files **may be stored and displayed as demonstration artifacts or execution evidence** (for stakeholder demos, trace inspection, and verifying that handoff succeeded).
   - Generated media **must never directly determine the Agent's core workflow evaluation score**.
   - Legacy VLM visual film scoring from V1.1/V2.0 (`VLMJudge` frame-sampling aesthetic/subject scoring) is **formally deprecated from core Agent scoring**. Its code remains isolated for optional, non-scoring artifact inspection only and is never blended into workflow benchmark metrics.

---

## 3. Eight-Stage End-to-End Pipeline & Module Specifications

LDPS V3 preserves and strengthens the **eight-stage connected data pipeline**. Each stage consumes typed artifacts from upstream stages, applies versioned processing logic, emits immutable outputs, and records lineage links.

```mermaid
flowchart LR
    S1["1. Business Requirement<br/>Understanding"] --> S2["2. Task Taxonomy &<br/>Decomposition"]
    S2 --> S3["3. Acceptance Criteria &<br/>Evaluation Rubric"]
    S3 --> S4["4. Agent Execution &<br/>Trajectory Collection"]
    S4 --> S5["5. Data Annotation &<br/>QA"]
    S5 --> S6["6. Evaluation Dataset<br/>Construction"]
    S6 --> S7["7. Independent Evaluation &<br/>Benchmarking"]
    S7 --> S8["8. Improvement &<br/>Regression Testing"]
    S8 -.->|"Regression samples &<br/>new requirements"| S1
    S8 -.->|"Regression samples"| S6
```

### Stage 1: Business Requirement Understanding

- **Purpose:** Capture raw user and domain requirements, extract structured intent and constraints without altering original user text, detect missing information/ambiguities, and manage requirement lifecycle before task generation.
- **Inputs:** Natural language user requests, multi-turn edit scenarios, imported real transcripts, expert-authored requirements, or fixture files (`eval/requests.json`, `eval/edits.json`).
- **Processing Logic:**
  - Parse intent, scenario, domain, explicit constraints/settings, missing info, and ambiguities using deterministic rule parser (`rule-parser-v1`) or opt-in LLM parser (`llm-parser-qwen-v1`).
  - Preserve original raw text verbatim (never inject hidden evaluation suffixes into the raw prompt unless explicitly configured and versioned).
  - Run near-duplicate detection (character 3-gram Jaccard ≥ 0.6) to flag overlapping requirements and assign leakage-control `group_key`.
  - Enforce lifecycle: `draft → confirmed → published` (editable only in `draft`).
- **Outputs:** Versioned `Requirement` records with `origin` (`real`, `expert`, `synthetic`, `edge_case`), `domain`, `parsed` slots, `missing_info`, `ambiguities`, `parser_version`, and `provenance`.
- **Dependencies:** Domain Pack parser lexicon (optional; falls back to generic parser).
- **Functional Requirements:**
  - **[Existing V2.1]** Natural language intake, rule/LLM parsing, draft/confirm/publish lifecycle, near-duplicate warning, LLM/template/edge-case candidate task generation, fixture import.
  - **[V3 Extension]** Multi-domain requirement tagging (`domain_id`: `video_agent`, `coding_agent`, `cs_agent`, `data_agent`); first-class multi-turn conversation requirement schema (`turns[]`, `base_state_ref`, `expected_tools`, `expected_stale_targets`, `should_ask_clarification`).

### Stage 2: Task Taxonomy & Decomposition

- **Purpose:** Organize evaluation tasks into a versioned capability taxonomy and decompose complex requirements into independently verifiable workflow stages and subtasks.
- **Inputs:** Published `Requirement` records, active `TaxonomyNode` tree (`tax-v1` or domain-specific taxonomy version), Domain Pack stage contract.
- **Processing Logic:**
  - Classify each task into a two-level (or N-level) `TaxonomyNode` (parent category + subcategory), assign difficulty (`easy`, `medium`, `hard`), and tag required capabilities.
  - Decompose the task into ordered `Subtask` items mapped to workflow stages (e.g., for Video Agent: Intake, Script, Anchors, Storyboard, Prompts, Tool Calls, Edit Consistency, Assembly).
  - Compute task `fingerprint` (normalized content hash) for exact deduplication and inherit `group_key` from the parent requirement family.
- **Outputs:** Structured `Task` and `Subtask` entities linked to `Requirement` and `TaxonomyNode`.
- **Dependencies:** Stage 1 (`Requirement`).
- **Functional Requirements:**
  - **[Existing V2.1]** Editable taxonomy tree with coverage sunburst, gap detection, task explorer with filtering, rule-based decomposition, workflow task spec in `Task.input_requirements.workflow`.
  - **[V3 Extension]** Domain-scoped taxonomies (`TaxonomyNode.domain_id`) supporting Video, Coding, Customer Service, and Data Analysis Agent trees side-by-side without collision; explicit multi-stage decomposition templates per Domain Pack.

### Stage 3: Acceptance Criteria & Evaluation Rubric

- **Purpose:** Define transparent, versioned, workflow-centric acceptance criteria separating deterministic hard constraints from semantic soft quality checks.
- **Inputs:** Structured `Task`, `Subtask` list, Domain Pack stage contract (e.g., Video Agent V4 §2 contract), existing rubric templates.
- **Processing Logic:**
  - Generate weighted `Rubric` + `RubricCriterion` sets anchored to workflow stages (`wf-rubric-v1` for Video Agent workflow tasks; domain-specific templates for other domains).
  - Strictly separate:
    - **Hard Constraints (`type=hard`):** Deterministically checked by the independent Rules Engine (schema validity, parameter bounds, reference integrity, required/forbidden tool calls, stale propagation, assembly consistency). Any hard failure fails that stage and the task.
    - **Soft Workflow Quality (`type=soft`):** Evaluated by an independent Text/Semantic Judge or human reviewer (e.g., skill adherence, script coverage, action/state-change density, start-state vs. motion-delta prompt separation, anchor conflict absence).
  - Explicitly exclude external-service intrinsic generation quality (e.g., video visual aesthetics) from core rubric weights.
  - Enforce approval gate: edits create `version = n + 1` in `draft`; only `approved` rubrics may be used for scoring.
- **Outputs:** Versioned, approved `Rubric` and `RubricCriterion` records.
- **Dependencies:** Stage 2 (`Task`, `Subtask`).
- **Functional Requirements:**
  - **[Existing V2.1]** Rubric Editor, version-on-edit, draft/approved enforcement (F4), per-stage workflow rubric (`wf-rubric-v1`).
  - **[V3 Extension]** Stage-grouped rubric authoring UI; explicit `evaluation_scope` field (`agent_workflow` vs. `advisory_artifact`) enforcing that `advisory_artifact` checks carry zero weight in Agent core scores; Domain Pack rubric template registry.

### Stage 4: Agent Execution & Trajectory Collection

- **Purpose:** Execute candidate Agent versions against tasks (or import external evaluation runs) and capture complete, immutable, stage-by-stage trajectories, tool calls, intermediate artifacts, and operational telemetry.
- **Inputs:** `Task`, `AgentVersion`, execution `config`, execution mode (`workflow_live`, `real_live`, `mock`, `import`).
- **Processing Logic:**
  - Resolve `AgentAdapter` for the target `AgentVersion` and verify agent health and version identity (`/api/meta`).
  - **Cost & Boundary Guardrail (Workflow-Run Mode):** Before launching a Video Agent live workflow run (`WF-LIVE`), verify the Agent reports `media_mode == mock`; refuse execution otherwise so no paid image/video generation is triggered accidentally.
  - Send raw user prompt verbatim; record any platform-supplied settings in `sent_by_platform`.
  - Stream live trajectory events (`ExecutionEvent`) in memory during execution (avoiding DB write locks), then persist immutable `Execution`, `ExecutionEvent`, `ToolCall`, `Artifact`, and normalized `stage_snapshots` (`Execution.output.workflow`).
  - Enforce execution state machine (`pending → running → succeeded | failed | timeout | cancelled | needs_review`), cancellation (`POST /api/executions/{id}/cancel`), cost caps, and startup crash recovery.
- **Outputs:** Immutable `Execution`, `ExecutionEvent[]`, `ToolCall[]`, `Artifact[]`, and normalized stage snapshot payload.
- **Dependencies:** Stage 2 (`Task`), Stage 3 (`Rubric` for downstream scoring), `AgentVersion`.
- **Functional Requirements:**
  - **[Existing V2.1]** Unified `AgentAdapter`, `MockVideoAgent` V1/V2/V3 with deliberate workflow faults, `WanjingWorkflowAdapter` (`WF-LIVE`), report importer (`POST /api/workflow/reports/import`), live event streaming, cancellation, cost cap, startup recovery.
  - **[V3 Extension]** First-class **Stage Capture Protocol** (ingesting per-stage inputs, raw outputs, and self-repair attempts when Agent exposes stage logs, e.g., Wanjing I1); clear 4-way execution provenance (`live_workflow`, `live_full`, `mock`, `imported_report`); pluggable adapter SDK for Coding, Customer Service, and Data Analysis agents; accurate LLM token/call-based cost telemetry (recording `cost_unknown` rather than video-second heuristics when unavailable).

### Stage 5: Data Annotation & QA

- **Purpose:** Produce independent, versioned, evidence-backed stage verdicts by combining deterministic rules, opt-in semantic text judging, and human QA / spot review.
- **Inputs:** Immutable `Execution` + stage snapshots + `ToolCall[]`, approved `Rubric`, Rules Engine (`wf-rules-v1`), Text Judge (`text:<model>:p<hash>`).
- **Processing Logic:**
  1. **Independent Rules Engine (Zero-Cost, Automatic):** Run platform-owned deterministic checks per stage. Never trust the Agent's self-reported validator verdicts as authoritative (imported self-checks are tagged `imported-agent-check` with capped confidence and visible provenance badge).
  2. **Independent Text/Semantic Judge (Opt-In, Paid):** Run only on explicit user authorization (UI button or `text_judge: true` with cost confirmation). Reads structured text artifacts only (never rendered video frames). Uses a model distinct from the Agent's LLM where configured. When not run, rule-passing executions are marked `needs_review` (`text_judge_pending`).
  3. **Per-Stage Verdict & First-Failing-Stage Attribution:** Compute `pass | fail | needs_review | not_applicable` for every stage; assign `failure_category` to the **earliest failing stage** in workflow order.
  4. **Review Routing (`review-policy-v2`):** Route executions to `ReviewItem` queue on low confidence (< 0.7), judge conflict (Δ ≥ 0.5), hidden-set gate, unknown failure, insufficient evidence (> 30% N/A weight), unstable repeat verdict, or deterministic 10% spot check.
  5. **Human QA & Shot-Level Spot Review:** Reviewers confirm, override per criterion/stage, or reject samples (`HumanReview`), or perform side-by-side text spot reviews (`ShotReview`). Human verdicts are append-only and take precedence over AI annotations without overwriting them.
- **Outputs:** Append-only `Annotation`, `ReviewItem`, `HumanReview`, and `ShotReview` records; AI-vs-Human agreement metrics and repeat-scoring stability statistics.
- **Dependencies:** Stage 3 (`Rubric`), Stage 4 (`Execution`).
- **Functional Requirements:**
  - **[Existing V2.1]** `workflow_rules.py` (`wf-rules-v1`), `text_judge.py`, per-stage verdicts, `ReviewItem` queue, `HumanReview` overrides, `ShotReview` spot review & markdown export, repeat-scoring stability (`POST /api/executions/{eid}/rescore`), AI-vs-Human agreement (`/api/judge-agreement`).
  - **[V3 Extension]** Unified **Workflow Review Workspace** replacing video-first review as the primary QA view (side-by-side stage diffs, prompt-vs-storyboard text inspection, optional collapsible video preview marked "Artifact Evidence — Not Scored"); support for tracking `passed_first_try` vs. `passed_after_repair` when Agent stage logs are available; domain-extensible rule packs and text judge prompts.

### Stage 6: Evaluation Dataset Construction

- **Purpose:** Curate verified tasks and reference executions into immutable, versioned, leakage-safe datasets separated into development, validation, and hidden test splits.
- **Inputs:** Published `Task` records, approved `Rubric` versions, verified `Execution` / `HumanReview` records, regression tasks promoted from Stage 8.
- **Processing Logic:**
  - Group tasks by requirement family (`group_key`) and near-duplicate union-find (3-gram Jaccard ≥ 0.6) so variants never split across sets.
  - Deterministically assign whole groups via `split-v2` hash (`dev 60% / val 20% / hidden 20%`); assigned groups never move.
  - Pin each `DatasetSample` to its exact `rubric_id`, `sample_type` (`success`, `failure`, `regression`, `edge`, `difficult`, `reference`), and `reference_execution_id`.
  - Support two explicit dataset tiers:
    - **Regression / Fixture Sets** (e.g., `V4 workflow fixtures`, 18 cases): published, unfrozen, all-visible for rapid iteration.
    - **Release Benchmark Sets** (≥ 50–60 distinct requirements): published and **frozen** with mandatory gates (`hidden ≥ 10` AND `hidden ≥ 15%`, every hidden sample has a human-reviewed reference execution, named approver required).
  - Mask hidden samples everywhere outside the audited hidden-review workflow (`AccessLog`).
- **Outputs:** `Dataset`, immutable `DatasetVersion` (`draft → published → frozen`), and `DatasetSample[]`.
- **Dependencies:** Stage 2 (`Task`), Stage 3 (`Rubric`), Stage 5 (`HumanReview` for freeze gates).
- **Functional Requirements:**
  - **[Existing V2.1]** Leakage-safe `split-v2`, publish immutability, freeze governance & unfreeze approver (F1, F2), hidden masking & `AccessLog` (F3), fixture dataset import, regression sample addition.
  - **[V3 Extension]** Explicit `dataset_tier` (`regression` vs. `release`) metadata so governance rules and UI badges clearly distinguish unfrozen fixture sets from frozen release benchmarks; domain-scoped dataset filtering (`domain_id`); dataset coverage matrix by taxonomy node and workflow stage.

### Stage 7: Independent Evaluation & Benchmarking

- **Purpose:** Run reproducible, version-pinned evaluations comparing multiple Agent versions on identical datasets, rubrics, and judges, surfacing stage-level pass rates, regressions, latency, and cost.
- **Inputs:** `DatasetVersion`, target splits (`dev`, `val`, `hidden`), `AgentVersion` (with verified version identity), pinned `Rubric` versions, judge & scoring versions, optional `baseline_run_id`.
- **Processing Logic:**
  - Require verified `AgentVersion` identity (block formal benchmarks if version is unknown).
  - Display pre-run cost estimate and require explicit user confirmation if any paid Agent or Text Judge call will occur.
  - Reuse cached executions and annotations **only** when `(task_id, agent_version_id, config_hash)` and `(rubric_id, judge_version, scoring_version)` match identically.
  - Compute aggregate and per-stage metrics: Overall Workflow Success Rate, Hard Rule Pass Rate, Stage-by-Stage Pass Rates, First-Failing-Stage Distribution, Text Judge Semantic Score, Unknown/Contradictory Reference Count, Edit Consistency Pass Rate, Regression Rate vs. Baseline, Latency, Token/LLM Cost, and Retry Rate.
  - Emit **Comparability Warnings** whenever two compared benchmark runs differ in dataset version, rubric version, rules version, text judge version, scoring version, or execution mode (e.g., `mock` vs. `workflow_live` vs. `imported_report`).
- **Outputs:** `BenchmarkRun` and per-sample `EvaluationResult` records; structured comparison reports.
- **Dependencies:** Stage 4 (`Execution`), Stage 5 (`Annotation` / `HumanReview`), Stage 6 (`DatasetVersion`).
- **Functional Requirements:**
  - **[Existing V2.1]** Benchmark runner, execution/annotation caching, `/api/benchmarks/compare`, comparability warnings, cancellation, cost estimation, filters by category/difficulty/source, imported report benchmarks (`WF·<label>`).
  - **[V3 Extension]** Stage-by-stage comparison matrix as the default benchmark view for workflow datasets; explicit separation of `workflow_live`, `imported_report`, and `mock` runs in comparison charts; filterable summary KPIs (fixing V2.1 limit where filters applied only to per-task table, not summary cards).

### Stage 8: Improvement & Regression Testing

- **Purpose:** Convert failure attribution and benchmark deltas into tracked engineering improvements, verify fixes on frozen/regression benchmarks, and feed newly discovered failures back into the dataset lifecycle.
- **Inputs:** `BenchmarkRun` results, stage-level failure clusters, representative failed `Execution` traces.
- **Processing Logic:**
  - Aggregate failures by **first failing stage**, rule violation code, taxonomy category, and difficulty.
  - Generate structured improvement proposals (deterministic template or opt-in LLM) linked to concrete evidence execution IDs.
  - Track human decision lifecycle: `proposed → accepted → implemented → verified | rejected`.
  - Upon implementation of a new `AgentVersion`, trigger regression benchmark against the same `DatasetVersion` and `before_run_id`.
  - Compute verification outcome: overall and per-stage delta, resolved tasks, newly regressed tasks, and unresolved failures.
  - Promote newly discovered or high-value failure tasks back into Stage 6 as `sample_type=regression` in a new `DatasetVersion`.
- **Outputs:** `ImprovementRecord` with verified before/after deltas; new regression `DatasetVersion` entries.
- **Dependencies:** Stage 7 (`BenchmarkRun`), feeding back to Stage 1 and Stage 6.
- **Functional Requirements:**
  - **[Existing V2.1]** Failure Analysis page, AI/template improvement suggestions (`/api/improvements/suggest`), improvement lifecycle tracking, before/after run verification, one-click add failed tasks as regression samples.
  - **[V3 Extension]** Stage-level root-cause clustering (grouping by `stage + rule_code`, e.g., `storyboard:line_too_long`, `anchors:unknown_ref`); automated regression gate summary ("Safe to Release / Regressions Detected") comparing `before_run_id` vs. `after_run_id` across both regression fixtures and frozen release hidden sets.

---

## 4. Unified Data Model, Traceability & Version Management

### 4.1 Entity Relationship & Lineage Architecture

LDPS V3 preserves the portable SQLAlchemy 2 relational schema (`backend/models.py`, supporting SQLite and PostgreSQL) and enforces strict separation between **immutable raw observations**, **versioned automated evaluations**, and **append-only human judgments**.

```mermaid
erDiagram
    DomainPack ||--o{ Requirement : "scopes"
    DomainPack ||--o{ TaxonomyNode : "defines"
    Requirement ||--o{ Task : "generates"
    TaxonomyNode ||--o{ Task : "classifies"
    Task ||--o{ Subtask : "decomposes_into"
    Task ||--o{ Rubric : "evaluated_by"
    Rubric ||--o{ RubricCriterion : "contains"
    Agent ||--o{ AgentVersion : "releases"
    Task ||--o{ Execution : "run_as"
    AgentVersion ||--o{ Execution : "executed_by"
    Execution ||--o{ ExecutionEvent : "streams"
    Execution ||--o{ ToolCall : "invokes"
    Execution ||--o{ Artifact : "produces"
    Execution ||--o{ Annotation : "scored_by"
    Rubric ||--o{ Annotation : "pinned_in"
    Execution ||--o{ ReviewItem : "routed_to"
    Execution ||--o{ HumanReview : "verified_by"
    Execution ||--o{ ShotReview : "spot_reviewed_by"
    Dataset ||--o{ DatasetVersion : "versions"
    DatasetVersion ||--o{ DatasetSample : "contains"
    Task ||--o{ DatasetSample : "included_in"
    DatasetVersion ||--o{ BenchmarkRun : "benchmarks"
    AgentVersion ||--o{ BenchmarkRun : "evaluated_in"
    BenchmarkRun ||--o{ EvaluationResult : "records"
    BenchmarkRun ||--o{ ImprovementRecord : "before_or_after"
```

### 4.2 Core Entities (Existing V2.1 + V3 Extensions)

All entities share stable prefixed primary keys (`req_`, `task_`, `rub_`, `exe_`, `ann_`, `ds_`, `dsv_`, `bm_`, `imp_`), `created_at`, and `updated_at`.

| Entity | Status | Key Fields & V3 Refinements |
|---|---|---|
| `DomainPack` | **[V3 Extension]** | `id` (`video_agent`, `coding_agent`, `cs_agent`, `data_agent`), `name`, `stages[]` (ordered workflow stage IDs), `rules_version`, `rubric_template_version`, `active` |
| `Requirement` | **[V2.1 + V3]** | Existing fields (`text`, `language`, `source`, `origin`, `parsed`, `missing_info`, `ambiguities`, `parser_version`, `provenance`, `status`); **V3:** `domain_id` (default `video_agent`) |
| `TaxonomyNode` | **[V2.1 + V3]** | Existing fields (`parent_id`, `name`, `level`, `capabilities`, `keywords`, `taxonomy_version`); **V3:** `domain_id` |
| `Task` | **[V2.1 + V3]** | Existing fields (`requirement_id`, `title`, `prompt`, `taxonomy_node_id`, `difficulty`, `input_requirements`, `expected_deliverables`, `constraints`, `origin`, `fingerprint`, `group_key`, `status`); **V3:** `domain_id`, `task_kind` (`single_turn`, `multi_turn_edit`) |
| `Subtask` | **[V2.1]** | `task_id`, `order`, `description`, `aspect` / `stage_id`, `check_type` (`rule`, `text_judge`), `expected` |
| `Rubric` / `RubricCriterion` | **[V2.1 + V3]** | Existing fields (`version`, `status`, `approved_by`, `code`, `dimension`, `verification`, `weight`, `threshold`, `type`); **V3:** `stage_id`, `evaluation_scope` (`agent_workflow` \| `advisory_artifact`) |
| `Agent` / `AgentVersion` | **[V2.1 + V3]** | Existing fields (`key`, `label`, `version`, `kind`, `profile`, `released_at`); **V3:** `domain_id`, `model_config` (LLM model names per stage) |
| `Execution` | **[V2.1 + V3]** | Existing fields (`task_id`, `agent_version_id`, `mode`, `origin`, `status`, `input`, `config`, `config_hash`, `cache_key`, `latency_s`, `est_cost_usd`, `retry_count`, `error`, `output`, `context`); **V3:** explicit `execution_source` (`live_workflow`, `live_full`, `mock`, `imported_report`), `media_mode` (`mock`, `real`, `none`), `cost_status` (`measured`, `estimated`, `unknown`), `token_usage` (JSON) |
| `ExecutionEvent` | **[V2.1]** | Append-only timeline (`seq`, `ts`, `stage`, `kind`, `message`, `data`) |
| `ToolCall` | **[V2.1 + V3]** | Existing fields (`seq`, `name`, `args`, `result`, `status`, `latency_s`); **V3:** `stage_id`, `validation_status` (`valid`, `invalid_args`, `failed`, `dropped`) |
| `Artifact` | **[V2.1 + V3]** | Existing fields (`kind`, `label`, `path`, `bytes`, `sha256`, `duration_s`, `width`, `height`, `has_audio`, `origin`, `meta`); **V3:** `evidence_role` (`workflow_input`, `workflow_stage_output`, `handoff_deliverable`, `demo_media_non_scoring`) |
| `Annotation` | **[V2.1 + V3]** | Append-only AI evaluation (`rubric_id`, `judge`, `judge_version`, `scoring_version`, `results[]`, `weighted_score`, `hard_pass`, `success`, `verdict`, `failure_category`, `failure_reason`, `confidence`, `review_reasons`); **V3:** `stage_verdicts` (JSON map of `stage_id -> {status, hard_issues, soft_score, repair_used}`) |
| `ReviewItem` / `HumanReview` | **[V2.1]** | Queue routing and append-only human confirmation/override/rejection; final verdict resolves `HumanReview > latest Annotation` without mutating raw records |
| `ShotReview` | **[V2.1 + V3]** | Append-only granular text spot review (`execution_id`, `shot_id` / `unit_id`, `reviewer`, `verdict`, `reason`); generalized in V3 so non-video domains can spot-review analogous units (e.g., code hunk, dialog turn, SQL query) |
| `Dataset` / `DatasetVersion` / `DatasetSample` | **[V2.1 + V3]** | Existing fields (`status`, `split_policy`, `rubric_version`, `checks`, `frozen_by`, `split`, `sample_type`, `reference_execution_id`, `rubric_id`); **V3:** `domain_id`, `dataset_tier` (`regression`, `release`) |
| `BenchmarkRun` / `EvaluationResult` | **[V2.1 + V3]** | Existing version-pinned benchmark and per-sample rows; **V3:** `stage_metrics` (JSON pass rates & first-fail counts per stage), `execution_source_summary` |
| `ImprovementRecord` | **[V2.1]** | `title`, `problem`, `evidence`, `proposal`, `proposed_by`, `status`, `before/after` agent version & run, `outcome`, `decided_by` |
| `AccessLog` | **[V2.1]** | Immutable audit log of hidden-sample reads and reviews (`actor`, `action`, `execution_id`, `task_id`) |
| `PipelineRun` | **[V2.1]** | Live Playground 8-stage execution state and report |

### 4.3 Provenance & Data Origin Taxonomy

Every core entity carries explicit provenance labels rendered as UI badges:

| Label | Meaning | Allowed as Real Workflow Evidence? |
|---|---|---|
| `REAL` | Real user requirement, or live Agent run with real external services (`live_full`) | Yes (workflow stages + handoff; media remains non-scoring) |
| `WORKFLOW` | Live Agent run using **real LLM + mocked external media/service** (`live_workflow`) | Yes (primary evidence for workflow evaluation) |
| `IMPORTED` | Imported from an external Agent runner report (e.g., `reports/V4/eval_*.json`) | Yes, with source provenance badge & re-evaluated by LDPS rules |
| `MOCK` | Deterministic offline simulator (`MockVideoAgent` V1/V2/V3) | **No** — offline demo & automated testing only |
| `EXPERT` | Human domain-expert authored requirement or fixture | Yes |
| `SYNTHETIC` | AI-generated task variant | Yes (tracked separately from `REAL` to prevent distribution masking) |
| `EDGE` | Constructed boundary/adversarial case | Yes |
| `VERIFIED` | Human-reviewed verdict (`HumanReview` or `ShotReview`) | Authoritative ground truth |

### 4.4 Version Management & Reproducibility

Every evaluation result is pinned to a complete **Version Tuple** (`backend/core/versions.py`):
- `domain_pack_version` (e.g., `video-pack-v1`)
- `taxonomy_version` (e.g., `tax-v1`)
- `rubric_id` + `rubric_version` (e.g., `wf-rubric-v1`)
- `rules_version` (e.g., `wf-rules-v1`)
- `text_judge_version` (auto-derived: `text:<model>:p<sha256(prompt)[:8]>`)
- `scoring_version` (e.g., `wf-scoring-v1`)
- `agent_version_id` (from Agent `/api/meta` build/model fingerprint)
- `dataset_version_id` + `split_policy` (`split-v2`)

Changing any component in this tuple produces a new version identifier, prevents stale cache reuse, preserves historical records untouched, and triggers comparability warnings when contrasting runs across mismatched versions.

---

## 5. Agent Trajectory, Stage Snapshot & Tool-Call Collection

### 5.1 Unified Agent Adapter Contract

All Agents—whether Video, Coding, Customer Service, Data Analysis, or Mock—connect through `AgentAdapter` (`backend/adapters/base.py`):

```python
class AgentAdapter:
    key: str
    domain_id: str
    mode: str  # "mock" | "workflow" | "real"
    def health(self) -> dict: ...           # returns {"ok", "version", "media_mode", "models"}
    def run(self, task: dict, config: dict, workdir: Path, emit: Emit) -> ExecutionResult: ...
```

### 5.2 Stage Snapshot Protocol (Video Agent Reference & Generalization)

To evaluate **workflow quality** rather than only final outputs, executions must capture a structured **Stage Snapshot** (`Execution.output.workflow`) alongside chronological `ExecutionEvent` and `ToolCall` logs:

1. **Input Fidelity:** Raw prompt sent verbatim; platform-supplied parameters explicitly recorded in `sent_by_platform`.
2. **Stage Artifacts (Video Agent Domain Pack):**
   - `intake`: Project settings (`aspect`, `target_duration`, `narrative_mode`), `skill`, clarifying question text if any.
   - `script`: Structured scenes, locations, lines (`action` / `dialogue` / `narration`), speakers.
   - `anchors`: Character/scene/prop definitions, `visual_prompt`, `variant_of`, `voice`.
   - `storyboard`: Shot list with `id`, `scene`, `characters`, `props`, `shot_size`, `angle`, `movement`, `duration`, `action`, `dialogue`, `speaker`, `narration`, `start_state`, `end_state`.
   - `prompts`: Per-shot `image_prompt`, `video_prompt`, `end_image_prompt`, prompt generation status.
   - `tools`: Ordered tool invocations with `name`, `args`, `result`, `status`, `error`, `latency_s`.
   - `edit`: For multi-turn edit tasks, before/after state diff, stale flags (`audio`, `keyframe`, `video`, `film_stale`), untouched shot verification.
   - `assembly`: Handoff manifest, subtitle-to-script alignment, final deliverable presence/integrity.
3. **Self-Repair Observability (V3 Extension, dependent on Agent Stage Log API `I1`):**
   - When an Agent exposes per-stage raw outputs and internal repair iterations, LDPS captures `initial_output`, `repair_attempts`, and `final_output` per stage, distinguishing **"Passed First Try"** from **"Passed After 1 Repair"**.
   - When `I1` is unavailable, LDPS gracefully degrades to final project snapshot capture and marks repair metrics as `not_provided_by_agent`.

### 5.3 Execution Modes & Guardrails

| Mode | Agent Behavior | External Service / Media | Paid Cost? | Primary Use |
|---|---|---|---|---|
| **Mock Simulator (`MOCK`)** | Deterministic RNG with configurable workflow fault injection (V1/V2/V3) | Mocked locally | $0 (Offline) | Guided demo, UI/API testing, offline training |
| **Workflow Live (`WF-LIVE`)** | Real Agent LLM orchestration over HTTP | **Must be `media_mode=mock`** (hard-enforced pre-flight check) | Paid LLM only (requires confirmation) | Primary live workflow evaluation |
| **Report Import (`IMPORTED`)** | Pre-run report from Agent's own runner (`reports/V4/eval_*.json`) | As recorded in report | $0 on import | Fast batch ingestion & independent re-checking |
| **Full Live (`REAL`)** | Real Agent + real external media/service | Real external API | Paid LLM + Media (explicit confirmation + cap) | Sparse smoke verification that external tool calls succeed end-to-end (media quality still non-scoring) |

---

## 6. Annotation Workflow, Independent Evaluation & Quality Assurance

### 6.1 Independence Principle

**The system under test must never grade itself.** Even when an Agent runs internal validators or exports self-judged reports, LDPS V3 runs its own independent Rules Engine and Text Judge. Agent self-checks may be displayed for reference only, clearly badged as `imported-agent-check` (never authoritative for platform pass/fail verdicts unless no raw before/after snapshot exists, in which case confidence is capped and provenance is explicitly flagged in the UI).

### 6.2 Tier 1: Independent Deterministic Rules Engine (`wf-rules-v1` & Domain Packs)

Anything verifiable by deterministic code belongs in the Rules Engine—never delegated to an LLM.

**Video Agent Domain Pack Rules (Preserved from V2.1 `workflow_rules.py` and formalized for V3):**

| Stage | Deterministic Hard Rules | Advisory / Version-Gated Checks |
|---|---|---|
| **Intake** | Explicit settings (`aspect`, `target_duration`, `narrative_mode`) and `skill` carried into project; under-specified tasks ask clarifying questions (`should_ask`); sufficiently specified tasks proceed without stalling (`asked_needlessly`) | — |
| **Script** | Non-empty scenes and lines; valid line types (`action`, `dialogue`, `narration`); dialogue has speaker; total spoken duration ≤ `target × 1.15` | — |
| **Anchors** | Non-empty unique names; valid type (`character`, `scene`, `prop`); usable visual description (≥ 6 chars); valid `variant_of` parent; every speaking character and script location has a matching anchor | — |
| **Storyboard** | Non-empty shots; action present; valid `shot_size`, `angle`, `movement` enums; shot duration in `[2, 15]` s; all `scene`/`characters`/`props` references exist and match type; dialogue has on-screen speaker and single speaker per shot; speech duration + `LINE_MARGIN_S` (default 0.5 s) ≤ shot duration; total duration within ±15% of target | Undefined state variant falling back to root anchor; script line omitted from shots; `start_state`/`end_state` checks marked `not_provided` on older Agent versions |
| **Prompts** | Every shot has non-empty `image_prompt` and `video_prompt` (not failed); prompts do not copy raw `action` verbatim; all `【Anchor】` references exist in anchor registry | `end_image_prompt` requirement on state-change shots (version-gated) |
| **Tool Calls** | Valid tool names and arguments; zero failed or silently dropped calls; matches task's required/forbidden tool expectations | Step-limit notification check (when exposed by Agent logs) |
| **Edit Consistency** | Target field updated; affected downstream artifacts (`audio`, `keyframe`, `video`, `film`) marked stale or renewed; unrelated shots untouched; forbidden full-regeneration tools not invoked | Provenance badge when evaluated from imported summary without raw before/after diff |
| **Assembly Handoff** | Final handoff manifest/file intact when requested; subtitle dialogue matches current script; no API parameter rejection errors | Rendered video aesthetics explicitly **excluded** |

### 6.3 Tier 2: Independent Text / Semantic Judge (`text_judge.py`)

- **Input:** Structured text artifacts only (skill, script, anchors, storyboard, prompts, tool trace). **Never inspects video frames or rendered images.**
- **Evaluation Dimensions (Video Agent):**
  1. Action & state-change density per shot (≤ 2 sequential actions, ≤ 1 discrete state change).
  2. `first_frame_ok`: `image_prompt` depicts the pre-action starting state, not the outcome.
  3. `video_prompt_ok`: `video_prompt` describes only the motion/change delta consistent with the shot.
  4. `matches_shot`: Prompts align with shot action, framing, and cast.
  5. `reference_conflicts`: Zero contradictions between referenced anchor appearance and shot context (e.g., raincoat on vs. off, night vs. day).
  6. `covers_script` & `follows_skill`: Storyboard covers key plot beats; script follows skill guidelines.
  7. `missing_variants`: Flags characters/scenes needing distinct state variants.
- **Model Independence & Cost Control:** Recommended to use a different model family/tier from the Agent under test; invoked **only** upon explicit user request with cost confirmation.
- **Offline / Missing-Key Behavior:** Never falls back to fake scores on real/workflow executions. Marks semantic score as `N/A` and verdict as `needs_review` (`text_judge_pending` or `text_judge_unavailable`).

### 6.4 Scoring & Verdict Algorithm (`wf-scoring-v1`)

1. **Per-Stage Verdict:** Each applicable stage receives `pass` (0 hard issues, and soft checks pass if applicable), `fail` (≥ 1 hard issue or soft score below threshold), `needs_review` (pending text judge or insufficient evidence), or `not_applicable`.
2. **Task-Level Workflow Success:**
   $$\text{Success} = (\text{Execution Status} = \text{succeeded}) \land (\text{All Hard Stage Rules Pass}) \land (\text{Semantic Text Judge Score} \ge 0.70)$$
3. **N/A Guard:** If N/A criteria exceed 30% of rubric weight (or text judge has not been run on a rule-passing run), verdict is `needs_review`, never auto-passed.
4. **Stability & Calibration:**
   - **Repeat Scoring:** Run Text Judge $N$ times (default $N = 5$) on the same workflow snapshot; report verdict agreement rate and score standard deviation. Disagreement routes to human review (`unstable_verdict`).
   - **AI-vs-Human Agreement:** Track per-judge-version agreement rate against `HumanReview` and `ShotReview` ground truth (target ≥ 80% once $n \ge 30$ real/workflow samples; displayed without statistical conclusion when $n < 30$).

### 6.5 Human QA & Spot Review Workflow

- **Review Queue (`review-policy-v2`):** Deterministic routing on `low_confidence`, `judge_conflict`, `hidden_set_gate`, `unknown_failure`, `insufficient_evidence`, `unstable_verdict`, and `spot_check` (10% hash).
- **Workflow Spot Review (`ShotReview`):** Side-by-side text inspection of storyboard + anchors + prompts per shot (or equivalent unit in other domains), recording `ok | not_ok` + structured reason. Supports deterministic 30-shot sampling and Markdown export compatible with Agent release reports (e.g., `reports/V4/spot_review.md`).
- **Immutability:** Human reviews are append-only; the latest `HumanReview` overrides automated verdicts for reporting while preserving full audit history.

---

## 7. Dataset Lifecycle & Train / Validation / Hidden-Test Separation

### 7.1 Dataset Tiers

| Tier | Example | Split Policy | Freeze Governance | Visibility |
|---|---|---|---|---|
| **Regression / Fixture Set** | `V4 workflow fixtures` (10 requests + 8 edit conversations) | All `dev` (visible) | Published, unfrozen (evolves with contract) | Fully visible for rapid debugging and CI |
| **Release Benchmark Set** | `Video Agent Workflow Release v1` (≥ 50–60 distinct requirements) | `split-v2` (`dev 60% / val 20% / hidden 20%`) | Published → **Frozen** (requires approver + gates) | `hidden` split masked across all UI & APIs |

### 7.2 Leakage Prevention (`split-v2`)

1. All tasks derived from the same `Requirement` share a `group_key`.
2. Distinct requirements with character 3-gram Jaccard similarity ≥ 0.6 are merged into one leakage group via union-find.
3. Group assignment uses deterministic hashing (`sha256(group_key) % 100`: `<60 → dev`, `<80 → val`, `≥80 → hidden`).
4. Once assigned, a group **never moves** between splits across dataset versions.

### 7.3 Immutability, Freeze Gates & Hidden Masking

- **Publish Gate:** Transitions `draft → published` (immutable; edits require creating `version = n + 1` with changelog). Runs automated checks for duplicate fingerprints, cross-split leakage, and category/difficulty balance.
- **Freeze Gate (Release Tier):** Transitions `published → frozen` only when:
  1. `hidden` split has `≥ 10` samples AND `≥ 15%` of total samples (configurable via `.env`).
  2. Every `hidden` sample has a `reference_execution_id` with a completed `HumanReview`.
  3. A named approver (`frozen_by`) is recorded.
  - Unfreezing requires an explicit approver and audit entry; calling `publish` on a frozen version is rejected (`409 Conflict`).
- **Hidden Sample Masking:**
  - Hidden prompts, transcripts, and stage snapshots are masked with placeholders on all general endpoints (`/requirements`, `/tasks`, `/datasets`, `/benchmarks`, `/executions`, `/reviews`).
  - Aggregate and per-split scores remain visible.
  - Only the dedicated `/api/hidden-review/{eid}` endpoint reveals hidden content, requiring a reviewer identity and writing an immutable `AccessLog` entry.

---

## 8. Independent Benchmarking, Metrics & Failure Attribution

### 8.1 Core Workflow Benchmark Metrics

All core metrics measure **Agent workflow quality**, explicitly excluding external video model visual aesthetics:

| Metric | Definition | Target (Video Agent V4 Reference) |
|---|---|---|
| **Overall Workflow Success Rate** | % of tasks passing all hard stage rules AND semantic text judge ≥ 0.70 | Tracked across versions |
| **Hard-Rule Shot / Unit Pass Rate** | % of shots (or domain units) passing 100% of deterministic hard rules (with optional split: First-Try vs. After-1-Repair) | 100% after ≤ 1 repair |
| **Per-Stage Pass Rate** | Pass rate broken down by stage (`Intake`, `Script`, `Anchors`, `Storyboard`, `Prompts`, `Tool Calls`, `Edit Consistency`, `Assembly`) | Monotonic improvement |
| **Unknown / Contradictory Reference Count** | Count of undefined or contradictory anchor/entity references across storyboard and prompts | 0 |
| **Edit Consistency Pass Rate** | % of multi-turn edit tasks modifying target fields, marking downstream stale, and leaving unrelated units untouched | 8 / 8 (100%) on fixtures |
| **Human Spot-Review Acceptance Rate** | % of sampled shots/units rated `ok` in text-only human spot review | ≥ 26 / 30 (≥ 86.7%) |
| **Semantic Text Judge Score** | Mean normalized text-judge score across non-N/A tasks | ≥ 0.70 |
| **Regression Rate** | % of tasks passing in baseline `before_run_id` that fail in candidate run | 0% |
| **Operational Telemetry** | Average latency (s), LLM token/API cost (USD or `unknown`), tool retry rate | Monitored |

### 8.2 First-Failing-Stage Attribution Logic

Because workflow stages are causally sequential (a bad script causes bad anchors, which cause bad storyboards and prompts), attributing every downstream symptom separately distorts root-cause analysis. LDPS V3 enforces **First-Failing-Stage Attribution**:

1. Evaluate all stages in canonical Domain Pack order:
   `Intake → Script → Anchors → Storyboard → Prompts → Tool Calls → Edit Consistency → Assembly`.
2. Record **all** stage verdicts and issues for detailed inspection.
3. Assign the execution's primary `failure_category` to the **first stage in workflow order that failed**.
4. **Boundary Check:** If all workflow stages and tool invocations succeeded cleanly, any downstream visual defect in a rendered demonstration video is **never** attributed as an Agent failure.

### 8.3 Benchmark Comparability Guards

When comparing two or more `BenchmarkRun` records (`/api/benchmarks/compare`), the platform checks and surfaces explicit warnings if any of the following differ:
- `dataset_version_id` or evaluated `splits`
- `rubric_version` or `rules_version`
- `text_judge_version` or `scoring_version`
- `execution_source` (e.g., comparing `mock` vs. `live_workflow` vs. `imported_report`)
- Agent version capability gaps (e.g., rules requiring `start_state`/`end_state` are marked `not_provided` on legacy V3 runs and excluded from head-to-head V3 vs. V4 success-rate deltas).

---

## 9. Continuous Improvement & Regression Testing

LDPS V3 operationalizes the continuous improvement loop:

$$\text{Benchmark} \rightarrow \text{First-Fail Attribution} \rightarrow \text{Root-Cause Proposal} \rightarrow \text{Engineering Fix} \rightarrow \text{Regression Re-Evaluation} \rightarrow \text{Dataset Update}$$

1. **Failure Clustering:** Group failed tasks by `(first_failing_stage, rule_code, taxonomy_category, difficulty)` and link directly to representative traces.
2. **Proposal Generation:** Create `ImprovementRecord` items (via deterministic rule templates or opt-in LLM) citing concrete `execution_id` and `benchmark_run_id` evidence.
3. **Human Decision Gate:** Proposals require explicit human acceptance (`proposed → accepted → implemented`) before engineering work is logged as verified.
4. **Regression Verification:** Re-run the exact same `DatasetVersion` with the updated `AgentVersion` and link `before_run_id → after_run_id`. Compute:
   - Per-stage pass-rate deltas
   - Fixed tasks (`fail → pass`)
   - Regressed tasks (`pass → fail`)
   - Persistent failures (`fail → fail`)
5. **Dataset Feedback Loop:** One-click promotion of failed or newly regressed tasks into a new `DatasetVersion` as `sample_type=regression`.

---

## 10. UI/UX, Visualization, Executive Dashboard & Guided Demo

### 10.1 Design System & Navigation

Retain the clean, modern AI SaaS design system from V2.1 (Next.js 16 + Tailwind CSS 4 + Apache ECharts, Light/Dark themes, `EN / 中文` toggle, persistent sidebar navigation, query-parameter routing for static export).

**Information Architecture (13 Pages — 12 Existing V2.1 + V3 Enhancements):**

| Page | Status | Primary Purpose in V3 |
|---|---|---|
| **Executive Overview** | **[V2.1 + V3]** | Domain selector, workflow KPIs, version pass-rate trend, first-failing-stage distribution, recent executions with provenance badges, 1-click drill-down to traces |
| **Workflow Evaluation** | **[V2.1 + V3]** | Primary stage-by-stage evaluation workspace: import fixtures/reports, inspect per-stage outputs (Intake → Assembly), run opt-in Text Judge, compare versions stage-by-stage, perform 30-shot text spot review & export verdicts |
| **Live Evaluation Playground** | **[V2.1 + V3]** | Guided 8-stage live walkthrough: enter requirement → watch Parse, Taxonomy, Decompose, Rubric, Execute (Mock or WF-LIVE), Stage Capture, Rules/Text Evaluation, Final Report → 1-click add to Dataset |
| **Requirements** | **[V2.1 + V3]** | Intake, parse preview, draft/confirm/publish, near-duplicate hints, variant & edge-case generation, multi-turn edit authoring |
| **Task Explorer** | **[V2.1]** | Search/filter tasks by domain, taxonomy, difficulty, origin; inspect parsed slots, subtasks, rubric, and run history |
| **Taxonomy Explorer** | **[V2.1 + V3]** | Domain-scoped capability sunburst, coverage gaps, editable keywords/capabilities |
| **Rubric Editor** | **[V2.1 + V3]** | Stage-grouped hard/soft criteria editor, version-on-edit, draft/approve workflow, explicit `agent_workflow` vs. `advisory_artifact` scope indicator |
| **Execution Trace Viewer** | **[V2.1 + V3]** | Three-pane trace viewer: (1) Stage & step timeline, (2) Stage snapshot / tool-call args & results / rule issues, (3) Artifacts panel (JSON/SRT + optional collapsible demo video explicitly labeled *"Demonstration Artifact — Not Scored"*) |
| **Human QA & Review** | **[V2.1 + V3]** | Unified workflow review queue (stage-level confirm/override/reject), audited hidden-sample review modal, AI-vs-Human agreement panel per judge version |
| **Dataset Manager** | **[V2.1 + V3]** | Regression vs. Release dataset tiers, split distribution (`dev/val/hidden`), leakage checks, publish/freeze governance |
| **Benchmark Comparison** | **[V2.1 + V3]** | Stage-by-stage grouped bars, version trend lines, category/stage × version heatmap, quality vs. cost scatter, per-task diff with regression highlights, comparability warnings, filterable summary KPIs |
| **Failure Analysis** | **[V2.1 + V3]** | First-failing-stage Pareto chart, rule-code breakdown, failure heatmaps by taxonomy & difficulty, drill-down to failing stage traces |
| **Improvement Tracker** | **[V2.1]** | Root-cause proposals, approval workflow, before/after verification summary with fixed & regressed task lists |

### 10.2 Guided Offline Executive Demo (3–5 Minutes, $0 Cost)

The platform must ship with an out-of-the-box, **zero-API-cost offline guided demo** (`start.bat` / `./start.sh`, `LDPS_OFFLINE=1`):

1. **Executive Overview (0:30):** Show platform positioning across domains, provenance badges (`MOCK`, `IMPORTED`, `WORKFLOW`, `VERIFIED`), and stage-level progression across Mock V1 → V2 → V3 (and imported V4 workflow reports if present).
2. **Guided Playground Walkthrough (1:30):** Select a preset requirement (e.g., *"30-second sci-fi short film about a lighthouse keeper"*) and run Mock V1 vs. Mock V2 in **Workflow Mode**. Watch all 8 stages execute in real time:
   - Mock V1 triggers deterministic workflow faults (e.g., undefined anchor reference in storyboard, dialogue exceeding shot duration) → fails at `Anchors` / `Storyboard`.
   - Mock V2 passes all hard stage rules with clean script, anchors, storyboard, prompts, and tool calls.
3. **Trace & Boundary Inspection (1:00):** Open V1's three-pane trace viewer to inspect the exact failing stage and rule evidence, noting that any generated video artifact is explicitly marked as non-scoring demonstration evidence.
4. **Workflow Spot Review & Stage Benchmark (1:00):** Open Workflow Evaluation to show stage-by-stage version comparison (`baseline` → `v4_release`), 0 unknown references, 8/8 edit consistency, and text-only shot spot review.
5. **Closed-Loop Improvement & Regression (0:45):** Show Benchmark regressions (V3 fixing one stage while regressing another) and linked `ImprovementRecord` verification.

---

## 11. Technical Architecture & V2.1 Integration

### 11.1 System Architecture (Preserving V2.1 Stack)

```text
┌────────────────────────────────── Browser ──────────────────────────────────┐
│ Next.js 16 + React 19 + TypeScript + Tailwind 4 + Apache ECharts            │
│ Static export (web/) served by FastAPI · Light/Dark · EN/中文 · Polling     │
└────────────────────────────────────▲────────────────────────────────────────┘
                                     │ Same-origin /api/*
┌────────────────────────────────────┴─────────────────── FastAPI (backend/) ─┐
│ api/routes.py          REST API + OpenAPI (/docs) + Hidden Masking          │
│ domains/ [V3 NEW]      DomainPack registry (video_agent, coding, cs, data)  │
│ services/              requirement · taxonomy · decomposition · rubric      │
│                        execution · annotation · dataset · benchmark         │
│                        analysis · playground · workflow · visibility · llm  │
│ evaluation/            workflow_rules (wf-rules-v1) · text_judge            │
│                        scoring (wf-scoring-v1) · legacy judges (isolated)   │
│ adapters/              AgentAdapter · MockWorkflow · WanjingWorkflow        │
│                        [V3] Coding / CS / Data Agent adapter templates      │
│ core/                  config · db (SQLAlchemy 2) · ids · versions · media  │
└──────────────┬───────────────────────────┬──────────────────────────────────┘
               │ SQLAlchemy 2              │ HTTP / Files
       SQLite (data/ldps.db)        data/artifacts/ (sha256)
       or PostgreSQL                External Agents (e.g. Wanjing :8765)
                                    Opt-in LLM APIs (DashScope / OpenAI-compat)
```

### 11.2 Domain Pack Plugin Architecture (`backend/domains/`) — [V3 Extension]

To make V3 genuinely general-purpose without over-engineering, domain-specific logic is encapsulated in lightweight Python **Domain Packs** registered at startup:

```python
class DomainPack(Protocol):
    id: str                                # e.g., "video_agent", "coding_agent"
    name: str
    stages: list[StageDefinition]          # ordered workflow stages for attribution
    def parse_requirement(self, text: str) -> dict: ...
    def default_taxonomy(self) -> list[dict]: ...
    def build_rubric_criteria(self, task: dict) -> list[dict]: ...
    def evaluate_rules(self, snapshot: dict, task_spec: dict) -> list[RuleIssue]: ...
    def build_text_judge_prompt(self, snapshot: dict, task_spec: dict) -> tuple[str, str]: ...
```

- **V3 P0 ships with:** Full `video_agent` Domain Pack (wrapping existing V2.1 `workflow_rules.py`, `text_judge.py`, `services/workflow.py`) + reference skeleton packs (`coding_agent`, `cs_agent`, `data_agent`) demonstrating multi-domain extensibility without bloated code.

### 11.3 Database Migration & Compatibility

- Existing `data/ldps.db` from V2.1 must upgrade **in place** via `backend/migrate.py` with automatic backup (`data/ldps.db.pre-v3.bak`).
- All new V3 columns (`domain_id`, `dataset_tier`, `execution_source`, `evaluation_scope`, `stage_verdicts`, `token_usage`, `cost_status`) have safe defaults (`domain_id='video_agent'`, `evaluation_scope='agent_workflow'`, etc.) so zero existing records are lost or invalidated.

### 11.4 REST API Contract (Existing V2.1 vs. V3 Extensions)

| Area | Existing V2.1 Endpoints (Preserved) | Proposed V3 Extensions |
|---|---|---|
| **Domains & Meta** | `GET /api/meta`, `GET /api/overview`, `GET /api/agents` | `GET /api/domains`, `GET /api/domains/{id}/stages`; optional `?domain_id=` filter on `/overview`, `/tasks`, `/taxonomy`, `/datasets`, `/benchmarks` |
| **Playground** | `POST/GET /api/playground/runs`, `POST .../add-to-dataset` | Support `mode=workflow` and `domain_id` in playground runs |
| **Requirements & Tasks** | `GET/POST/PATCH /api/requirements`, `.../confirm`, `.../publish`, `.../generate-tasks`, `GET/PATCH /api/tasks` | Multi-turn edit requirement payload (`turns`, `expected_tools`, `expected_stale`) |
| **Taxonomy & Rubrics** | `GET/POST/PATCH /api/taxonomy`, `GET/POST/PUT /api/rubrics`, `.../approve` | Stage-grouped rubric generation; `evaluation_scope` validation |
| **Executions & Workflow** | `POST /api/tasks/{tid}/execute`, `GET /api/executions`, `.../cancel`, `.../rescore`, `.../workflow`, `.../text-judge`, `.../shots/{sid}/review`, `GET /api/workflow/status`, `POST /api/workflow/fixtures/import`, `POST /api/workflow/reports/import`, `GET /api/workflow/spot-review`, `.../export` | `GET /api/executions/{eid}/stages` (domain-agnostic stage snapshot endpoint); `POST /api/executions/{eid}/import-stage-logs` (for Agent I1 stage-repair logs) |
| **QA & Hidden Access** | `GET/POST /api/reviews`, `GET /api/hidden-review/{eid}`, `GET /api/access-logs`, `GET /api/judge-agreement` | Stage-level override payload in `POST /api/reviews/{eid}` |
| **Datasets** | `GET/POST /api/datasets`, `.../versions`, `.../publish`, `.../hidden-review/prepare`, `.../freeze` | `dataset_tier` (`regression` \| `release`) parameter and tier-specific validation |
| **Benchmarks & Improvements** | `POST/GET /api/benchmarks`, `.../compare`, `.../estimate`, `.../cancel`, `.../regressions`, `GET /api/failures`, `GET/POST/PATCH /api/improvements`, `.../suggest` | Stage-level comparison matrix in `/api/benchmarks/compare`; filter-aware summary metrics; `GET /api/failures?group_by=stage_rule` |

---

## 12. Cost Governance, Execution Provenance & Paid-API Authorization

1. **Zero-Surprise Paid API Policy:**
   - All paid operations (Live LLM parsing/task generation, `WF-LIVE` Agent runs, `REAL` full runs, Text Judge invocations, LLM improvement proposals) require **explicit user opt-in and confirmation**.
   - Batch operations (benchmarks, bulk text judging) must call `/api/benchmarks/estimate` first and display estimated call count and cost before starting.
2. **Hard Media-Mode Guardrail:**
   - Before starting any `WF-LIVE` Video Agent execution, LDPS queries `{VIDEO_AGENT_URL}/api/meta` and **aborts with HTTP 409** if `media_mode != "mock"`.
3. **Accurate Cost Accounting:**
   - LLM-only workflow runs compute cost from reported token/call counts (`token_usage`) when provided by the Agent or LLM client.
   - When token/call counts are unavailable, `cost_status` is set to `unknown` rather than fabricating estimates from legacy video-second multipliers.
4. **Offline Mode (`LDPS_OFFLINE=1`):**
   - Guarantees zero outbound API calls; disables paid triggers in the UI with clear tooltips while keeping all mock, imported, rule-evaluation, spot-review, and benchmark features fully operational.

---

## 13. Security, Privacy & Data Governance

- **Secret Hygiene:** API keys (`DASHSCOPE_API_KEY`, `OPENAI_API_KEY`, etc.) are read exclusively from environment variables or local `.env` (git-ignored) and are never persisted in SQLite/PostgreSQL, execution logs, or exported reports.
- **Hidden Test Integrity:** Hidden test data is masked at the API serialization layer (`services/visibility.py`), not merely hidden in frontend CSS. All authorized hidden-sample inspections write immutable `AccessLog` records.
- **Data Immutability & Auditability:** Raw `Execution`, `ExecutionEvent`, `ToolCall`, `Artifact`, `Annotation`, `HumanReview`, and `ShotReview` rows are append-only. Published and frozen `DatasetVersion` records are immutable.
- **Artifact Integrity:** Every stored artifact records `sha256` and `bytes` for tamper detection and deduplication.
- **Multi-User / Auth Boundary (Scope Discipline):** Local single-team deployment does not mandate full RBAC/SSO in V3, but API schemas preserve `actor` / `reviewer` / `approved_by` identity fields and clean middleware hooks for future enterprise auth integration.

---

## 14. Testing Strategy & Acceptance Criteria

### 14.1 Automated Testing (Must Pass Offline, $0 Cost)

| Test Suite | Coverage Requirements |
|---|---|
| **Unit Tests** (`tests/unit/`) | Domain Pack registry; every deterministic workflow rule (`wf-rules-v1`) with ≥ 1 passing and ≥ 1 failing fixture; `wf-scoring-v1` boundary math; first-failing-stage attribution order; N/A and `needs_review` logic; leakage-safe `split-v2` hashing |
| **Integration Tests** (`tests/integration/`) | Mocked external Agent HTTP server verifying: `WF-LIVE` refuses non-mock `media_mode`; raw prompt sent unmodified; stage snapshots and tool calls persisted; fake Text Judge verifying version hashing and N/A fallback; dataset publish/freeze/hidden-masking/AccessLog gates; in-place V2.1 → V3 DB migration (`migrate.py`) preserving all prior records; benchmark comparability warnings |
| **E2E Browser Tests** (`tests/e2e/` Playwright) | Executive Overview drill-down; Live Playground 8-stage offline run; Workflow page fixture/report import, stage inspection, and spot-review export; Benchmark stage-comparison & regression diff; Hidden sample masking verification; `EN / 中文` and Light/Dark theme toggles |
| **Regression Guarantee** | All existing V2.1 tests (106+ local unit/integration tests + Playwright E2E tests) remain passing. |

### 14.2 Real-Use Verification Evidence (Tracked in `docs/v3_evidence.md`)

Automated tests do not replace real-world validation. Before declaring V3 production-ready, record dated, version-pinned evidence for:
1. **Live Workflow Runs & Cancellation:** ≥ 3 `WF-LIVE` runs (real LLM + mock media) including 1 clean cancellation, plus 1 sparse `REAL` end-to-end smoke run proving external tool invocation succeeds (with explicit user cost approval).
2. **Human Spot Review:** 30-shot text spot review completed on the release candidate (target ≥ 26/30 acceptable) with verdicts exported cleanly.
3. **Judge Calibration:** Text Judge repeat-scoring stability ($N = 5$) and AI-vs-Human agreement rate computed on reviewed samples (target ≥ 80% once $n \ge 30$).
4. **Frozen Release Dataset:** Release benchmark dataset created (≥ 50–60 distinct requirements), hidden split meeting ≥ 10 & ≥ 15% gates, all hidden samples human-reviewed, and frozen by a named approver.
5. **Closed-Loop Verification:** ≥ 1 human-confirmed `ImprovementRecord` verified via before/after benchmark comparison.
6. **Deployment Verification:** Clean one-command startup on Windows (`start.bat`) and PostgreSQL via `docker compose up`.

---

## 15. Phased Implementation Roadmap

| Phase | Focus | Key Deliverables | Exit Criteria |
|---|---|---|---|
| **Phase 0: Schema, Domain Packs & Boundary Enforcement** | General-purpose foundation & strict Video Agent boundary | `DomainPack` registry (`video_agent` wrapping V2.1 + skeleton packs); V3 in-place `migrate.py`; explicit `execution_source`, `dataset_tier`, `evaluation_scope`; deprecate VLM visual scoring from core workflow metrics; label demo videos as non-scoring evidence | All V2.1 tests pass; V2.1 DB migrates cleanly; zero visual-quality metrics in workflow scores |
| **Phase 1: Unified Workflow Pipeline & Stage Observability** | End-to-end 8-stage cohesion | Stage-grouped Rubric Editor; domain-agnostic `/api/executions/{eid}/stages` endpoint; multi-turn edit authoring in Requirements; Playground workflow mode; accurate LLM token/call cost tracking (`unknown` fallback); Stage Log (`I1`) ingestion hook | Full 8-stage workflow runs offline end-to-end in Playground and Workflow UI |
| **Phase 2: Evaluation, QA & Benchmark Maturity** | Trustworthy stage benchmarking & human QA | Workflow-first Human QA view; filter-aware Benchmark summary KPIs; stage-by-stage comparison matrix; `stage + rule_code` failure clustering; Text Judge repeat-scoring & agreement reporting | Stage comparison, spot review, and failure clustering verified by integration + Playwright tests |
| **Phase 3: Multi-Domain Expansion & Release Evidence** | General-purpose proof & release readiness | Reference mock adapter + fixture pack for a second domain (e.g., Coding or Customer Service Agent) proving domain-agnostic pipeline; build Release Benchmark Dataset (≥ 50–60 requirements); complete `docs/v3_evidence.md` checklist & PostgreSQL/Docker verification | Second domain runs through all 8 stages; `v3_evidence.md` checklist signed off |

---

## 16. Appendix A: V2.1 Foundation vs. V3 Extensions Matrix

| Capability | V2.1 Status (Reused As-Is) | V3 Extension / Refinement |
|---|---|---|
| Eight-stage end-to-end pipeline | Implemented across 12 pages & 14 backend services | Formalized as domain-agnostic connected pipeline with typed stage contracts |
| Workflow-run mode (`WF-LIVE`, mock media guard) | Implemented (`adapters/wanjing_workflow.py`) | Elevated to primary execution mode; explicit `execution_source` & `cost_status` fields |
| Stage capture (`Execution.output.workflow`) | Implemented for Video Agent snapshots | Generalized `/stages` API + optional Agent self-repair log (`I1`) ingestion |
| Independent Rules Engine (`wf-rules-v1`) | Implemented (`evaluation/workflow_rules.py`) | Encapsulated inside `video_agent` Domain Pack; extensible to other domains |
| Independent Text Judge (`text_judge.py`) | Implemented (opt-in paid call, prompt-hashed version) | Domain-pluggable prompts; repeat-scoring & AI-human agreement integration |
| Per-stage verdicts & first-fail attribution | Implemented for Video Agent stages | Enforced uniformly across Failure Analysis, Benchmarks, and Improvements |
| Fixtures & report import | Implemented (`POST /api/workflow/fixtures/import`, `reports/import`) | Clear `IMPORTED` provenance badges & comparability warnings |
| Spot review (`ShotReview`) | Implemented (30-shot text review + Markdown export) | Generalized unit spot review for non-video domains |
| Hidden test masking & `AccessLog` | Implemented (`services/visibility.py`, `AccessLog`) | Preserved intact; paired with `dataset_tier` (`regression` vs. `release`) |
| Mock Agents (V1/V2/V3) | Implemented (deterministic RNG + workflow faults) | Extended to full offline guided executive demo + second-domain mock adapter |
| Agent version comparison & regressions | Implemented (`BenchmarkRun`, `ImprovementRecord`) | Stage-by-stage comparison matrix; filter-aware summary KPIs; `stage + rule_code` clustering |
| Legacy VLM visual film scoring | Present in `evaluation/judges.py` (downgraded in v2.1) | Explicitly isolated & excluded from core Agent workflow scoring; media labeled non-scoring evidence |

---

## 17. Appendix B: Major Changes from Previous Specifications

1. **Single Coherent Specification:** Consolidates `LDPS_Spec_v1.1.md`, `LDPS_Spec_v2.0.md`, and `LDPS_Spec_v2.1.md` into one standalone V3 source of truth without requiring readers to reconcile three delta documents.
2. **General-Purpose Platform Positioning:** Elevates LDPS from a Video-Agent-first tool with theoretical extensibility into a general-purpose **LLM Data Processing & Agent Evaluation Platform** powered by pluggable **Domain Packs** (Video, Coding, Customer Service, Data Analysis Agents), with Video Agent explicitly positioned as the first demonstration scenario.
3. **Strict Video Agent Evaluation Boundary:** Codifies throughout every layer—rubrics, rules, text judge, metrics, failure attribution, UI labels, and benchmarks—that LDPS evaluates **Agent workflow quality** (intake, decomposition, script, anchors, storyboard, prompts, tool selection/parameters, error/edit handling, handoff) and **excludes underlying video model visual/aesthetic quality**. Generated videos are strictly demonstration artifacts / execution evidence, never scoring inputs.
4. **Explicit Provenance & Cost Governance:** Formalizes four distinct execution sources (`live_workflow`, `live_full`, `mock`, `imported_report`), enforces zero-surprise paid API authorization, replaces video-second cost heuristics with token/call-based accounting (`unknown` fallback), and guarantees a full offline guided executive demo.
5. **Reconciliation with Implemented V2.1 Reality:** Aligns the spec with what V2.1 actually delivered (such as importing external Agent fixtures and reports while re-checking them independently, `ShotReview` spot review, and `WF-LIVE` mock-media guarding) and clearly separates existing V2.1 capabilities from proposed V3 extensions.
