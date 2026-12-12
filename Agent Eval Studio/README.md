# Agent Eval Studio · LLM Data Processing Solution

English | [简体中文](README.zh-CN.md)

An agent evaluation and continuous-improvement platform. The first scenario is a video agent: turn real
requirements into structured, versioned evaluation tasks, run them through agent versions, score every
result against a weighted rubric, route uncertain cases to human review, and compare versions on a frozen
benchmark so you know whether a change actually helped, what broke, and what to fix next.

**Current version 6.3.0 (V6 line, 2026-12-13).** Since V6 the platform supplies post-training data for a model team:
video taxonomy `tax-video-v1` (3DCodeFactory structure, 10 domains, 56 leaves) with coverage and gap-driven task derivation;
per-task rubrics `rubric-video-v2` that state how each check is verified and how per-segment results are combined;
a three-layer labeling funnel (rules, qwen4-max for text, qwen3.8-omni-flash for the film, then review) with attribution
to the stage that failed; versioned datasets and Harbor export. The UI is Chinese only; see
[README.zh-CN.md](README.zh-CN.md) and [`../V6_Spec.md`](../V6_Spec.md). The notes below describe 5.3 and earlier.

Version **5.3.0**. Specifications: [`docs/V5.3_Spec.md`](docs/V5.3_Spec.md) (V5.3: Stage 8 closed-loop auto-improvement that
reads dev failures only and promotes a candidate only when dev rises with no val regression; explicit model selection
(`GET/POST /api/models`); half-batch recovery of truncated text-judge JSON; bounded RSI reserved for V6.0),
[`docs/V5.2_Spec.md`](docs/V5.2_Spec.md) (V5.2 release operations: judge
calibration confusion counts and hidden-set freeze readiness, per-task fault isolation and `POST /api/benchmarks/{id}/resume`,
`GET /api/benchmarks/report?ids=…&format=md|html&lang=en|zh` report export), [`docs/V5.1_Spec.md`](docs/V5.1_Spec.md) (V5.1 frontend polish: heat-tinted
stage matrices in release order, connected Playground pipeline, Overview hero strip, Workflow page reorder, demo spotlight;
no scoring, rule, judge or table changes), [`docs/V5.0_Spec.md`](docs/V5.0_Spec.md) (V5.0 executive demo polish: guided
walkthrough, milestone trend and Workflow Impact strip, human reviews refresh finished benchmarks), on top of
[`docs/V4_Spec.md`](docs/V4_Spec.md) (V4 integrated release: live WF-LIVE interop,
release-tier benchmark dataset, deployment portability) and [`docs/V3_Spec.md`](docs/V3_Spec.md) (the complete
architecture: eight-stage pipeline, Domain Packs, workflow-only evaluation boundary). Earlier delta specifications
([`V2.1`](docs/V2.1_Spec.md), [`V2.0`](docs/V2.0_Spec.md), [`V1.1`](docs/V1.1_Spec.md)) are kept for history.
Implementation notes: [`docs/V3_Implementation_Notes.md`](docs/V3_Implementation_Notes.md).

What V5.0 adds (all offline, $0):
- Guided Demo (sidebar and Overview header): a 5-step, 3-minute walkthrough with one-click deep links and talking points
  (Overview, Live Playground, stage trace, real workflow comparison, Coding Agent CODE-V1 vs CODE-V2), in English and Chinese.
  It only navigates; it calls no API.
- Milestones: `POST /api/benchmarks/{id}/pin` toggles (or sets with `{"pinned": true|false}`) `config.pinned`;
  `GET /api/overview?milestones_only=true` draws only pinned runs. It is a view filter: no run is hidden from other
  pages or deleted, and KPIs still use every run. The seed pins its preset runs (V1 to V3, CODE-V1, CODE-V2).
- Workflow Impact strip: `GET /api/overview` returns `workflow_impact`, the earliest vs latest real workflow run in release
  order (shots clean %, unknown refs, edit consistency, with deltas), following the Milestones / All runs view.
- `POST /api/reviews/{eid}` now refreshes `EvaluationResult` and `BenchmarkRun.metrics` of every finished benchmark that
  scored the execution (the same helper as the text judge) and returns `refreshed_runs` / `skipped_runs`. AI annotations
  are never modified.
- `GET /api/meta` reports `platform_version: 5.3.0` and `spec: docs/V5.3_Spec.md`; rule, rubric, scoring and split
  identifiers are unchanged.

What V4 added (all offline, $0):
- WF-LIVE is offered whenever media will be mock: globally, or per project when the video agent supports it (contract I2).
  The adapter still refuses any run without mock media and checks the created project before the first turn.
- `Video Agent Workflow Release v1`: 54 distinct workflow requirements (9 skills x 4, 8 edge cases, 10 multi-turn edits),
  release tier, split-v2 with 12 hidden samples. Seeded automatically; `POST /api/domains/video_agent/release-dataset/import`
  re-imports it idempotently. Freezing it still needs human-reviewed references for every hidden sample.
- `GET /api/meta` reports `platform_version: 4.0.0`; every rule, rubric, scoring and split identifier is unchanged, so old
  databases, annotations and caches stay comparable. Migration DDL is portable between SQLite and PostgreSQL.
The v2.1 code is implemented and tested (see "Workflow evaluation" below); its decisions in §8 are not confirmed yet.
The v2 code (defects F1 to F7, items U1 to U11, design decisions §4) is implemented and covered by automated tests.
The real-use evidence in §6.2 (V1 to V6) is a separate matter: see [`docs/v2_evidence.md`](docs/v2_evidence.md) and, for v2.1,
[`docs/v21_evidence.md`](docs/v21_evidence.md) for what has been checked and what is still open.

```
Requirement → Task → Taxonomy → Subtasks → Rubric → Agent execution → Trajectory + artifacts
            → AI annotation → Human review → Dataset version → Benchmark → Failure analysis → Improvement → Regression test
```

## What you get

| Page | What it does |
|---|---|
| Overview | KPIs (tasks, executions, success rate, quality, pending reviews, dataset versions, latest benchmark, real runs), version trend, failure and category distributions, recent executions. Every KPI and chart drills down. |
| Workflow | Spec v2.1. Import the video agent's fixtures and its own evaluation reports, re-check every stage (intake, script, anchors, storyboard, prompts, tool calls, assembly, edits) with this platform's rules, compare versions stage by stage, run the text judge on request, and review a sample of shots as text. |
| Live Playground | Type a requirement and watch 8 real stages run: parsing, taxonomy, decomposition, rubric, execution (mock V1/V2/V3 and the real 万镜 Agent), artifacts, AI evaluation, final report. Add the task to a dataset in one click. |
| Requirements | Add real or expert requirements and preview the parse. Publish at once, or save a draft, correct what was parsed, confirm, then publish. Near-duplicate tasks are shown as a hint. Generate template variants (SYNTHETIC), edge cases (EDGE) or model-written candidates that a person accepts one by one. |
| Task Explorer | Search and filter tasks; task detail with provenance, parsed slots, subtasks, rubric, all executions, and run buttons per agent version. |
| Taxonomy | V6.1 video taxonomy `tax-video-v1`: the 3DCodeFactory structure (10 domains, 56 leaves, leaf ids kept) named in Chinese for video briefs; sunburst (domains inside, leaves outside) plus the paper's Table S1 numbers and our real films and formal samples. The tax-v1/v2 explorer is legacy (`/tasks/?tab=legacy-tree`). |
| Rubric Editor | Edit criteria, weights, hard/soft type and verification method. Saving creates a new version; results keep pointing at the version they were scored with. |
| Executions | Every run with filters; the three-pane trace viewer (timeline, step / tool-call detail, video and artifacts) with per-criterion evidence from every judge. Cancel a running one, evaluate again, repeat the scoring to measure stability, import a finished 万镜 project. |
| Video Review | Queue routed by review-policy-v2; play the video, re-score criteria, confirm / override / reject. The human verdict becomes final and is labelled VERIFIED. Hidden samples are opened under a reviewer name, and each opening is logged. Shows AI vs human agreement per judge version. |
| Datasets | Versioned datasets with leakage-safe dev / val / hidden splits, quality checks, publish (immutable) and freeze. Freezing needs an approver, enough hidden samples, and a human-reviewed reference run for each of them. Start a new version from an earlier one, run a benchmark. |
| Benchmarks | V1 vs V2 vs V3 (and REAL): grouped metrics, release trend, category × version heatmap, quality vs cost, per-task diff with regressions highlighted and filters by category, difficulty and source. Real runs show a cost estimate and need confirmation; a run can be cancelled; failed tasks can be added to a dataset as regression samples. Warns when two runs used different judges, scoring or data. |
| Failure Analysis | Failure taxonomy distribution, failure rate by task type and difficulty, category × version heatmap, how failures change across versions, worst cases with links to traces. |
| Improvements | Proposals generated from benchmark failures (template or Qwen), accept / implement / verify against the next run, with improved and regressed categories. |

The UI is available in English and Simplified Chinese: switch with the `EN / 中文` button at the bottom of the
sidebar (the choice is remembered; the first visit follows the browser language). Text written by users or
generated by models (requirements, VLM evidence, LLM proposals) is shown as written; fixed backend templates such
as rubric criteria and rule-judge evidence are shown in the selected language.

Data is always labelled: REAL (real user request or real agent run), EXPERT, SYNTHETIC, EDGE, MOCK (deterministic
simulator, watermarked "MOCK · Vx" in the video itself) and VERIFIED (human-reviewed). Mock results are never shown
as real ones.

## Quick start

Windows: double-click `start.bat`. macOS / Linux: `./start.sh`. Then open http://127.0.0.1:8790.

The first start creates `.venv`, installs the Python dependencies, builds the UI if `web/` is missing and npm is
available, and seeds sample data plus three preset benchmarks (about 3 minutes, all offline). Later starts take a
few seconds.

Upgrading from v1.1: just start it. An existing `data/ldps.db` is upgraded in place at the first start (also by
`python -m backend.migrate`); the old file is kept as `data/ldps.db.pre-v2.bak`. No record is deleted; old scores keep
their judge version (`judges-v1`) and requirements stored as "confirmed" become "published".

Requirements: Python 3.11+. Node.js 20+ only if you want to rebuild the UI (`web/` is a static export served by
FastAPI, so no Node at runtime). ffmpeg is bundled through `imageio-ffmpeg`.

Manual run:

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt     # Windows: .venv\Scripts\pip
cd frontend && npm install && npm run build && cd ..                  # writes ../web
LDPS_FAST=1 .venv/bin/python -m backend.seed                          # --reset to rebuild from scratch
.venv/bin/python -m uvicorn backend.main:app --port 8790
```

Frontend development with hot reload: run the backend on 8790, then
`cd frontend && NEXT_PUBLIC_API=http://127.0.0.1:8790 npm run dev` and open http://localhost:3000.

## The 3-minute demo

See [`docs/demo_script.md`](docs/demo_script.md) ([中文版](docs/demo_script.zh-CN.md)). Short version: Playground → "Beach demo" → Run evaluation.

Input: "Generate a 10-second cinematic video of a person running on a beach at sunset, with a 16:9 aspect ratio."

| Step | Result (reproduced by `tests/integration/test_playground_flow.py`) |
|---|---|
| Parse | subject person, setting beach · sunset, action running, style cinematic, 10 s, 16:9 |
| Classify | Video Generation / Text-to-Video, difficulty medium |
| Rubric | 7 criteria: 3 hard (duration, aspect ratio, playable), 4 soft (subject, setting, action, style), weights sum to 100 |
| V1 | renders a 6 s clip → hard constraint "duration" fails → task fails, category Constraint Violation |
| V2 | all hard constraints pass, quality ≥ 0.70 → success |
| Benchmarks | on the published "Video Agent Core" v1 set: V1 12 %, V2 73 %, V3 85 % success (seeded offline, before any real import); V3 fixes subtitle tasks but regresses some 9:16 tasks (regression rate > 0), visible in Benchmarks and Improvements |

## Real agent and model judges

- Real video agent: start the sibling [万镜 Agent](https://github.com/leochen0109/wanjing-agent-local) (`../start.bat`,
  port 8765). Its status shows in the sidebar; tick "REAL" in the Playground or use the run buttons on a task. Real runs
  call paid DashScope APIs and take minutes, so the UI asks first. They are labelled REAL and stored with their
  transcript, tool calls, keyframes, subtitles, the final film, the agent's settings and the retry count.
- Agent versions: the agent reports its version at `/api/meta`, and each build is registered separately
  (`REAL·xxxxxx`), so results from different builds are never mixed or reused. An agent that reports no version can
  do single runs but not benchmarks.
- Cancel and cost cap: a run or a benchmark can be cancelled (finished results are kept). A run whose estimated cost
  passes `LDPS_REAL_COST_CAP_USD` (15 USD) is stopped. The agent checks for a cancel only between its steps, so a
  step already in progress still finishes and is billed; the platform waits and records whether the agent stopped.
  All amounts are estimates; the agent's own bill is what counts.
- Import an existing 万镜 project: the button on the Executions page, or `POST /api/executions/import-wanjing` (no body:
  newest finished project next to this folder). `backend.seed` imports finished projects automatically.
- Qwen parser, task writer and Qwen3-VL judge: set `DASHSCOPE_API_KEY` (or let LDPS reuse the key saved by 万镜 Agent).
  Without a key, or with `LDPS_OFFLINE=1`, everything runs on the rule parser, templates, the rule judge and the
  heuristic judge for mock output. Real executions without a VLM get N/A on visual criteria and are routed to human
  review (insufficient evidence).

## Workflow evaluation (spec v2.1)

The video agent now owns workflow quality, not video quality, so the main thing to evaluate is what it writes and calls
before any video is made. The agent has its own runner (`python -m app.tools.eval_workflow`), fixtures (`eval/`) and
reports (`reports/V4/eval_<label>.json`, real LLM with mocked media). This platform builds on them:

- Fixtures: `Workflow → Import / update fixtures` makes the 10 requests and 8 edit conversations into tasks in the
  dataset "V4 workflow fixtures": published, not frozen, all visible (a regression set).
- Reports: each report becomes one agent version (`WF·<label>`) and one finished benchmark run. Importing calls no model.
- Rules (`backend/evaluation/workflow_rules.py`, `wf-rules-v1`) are written here from the agent's V4 §2 contract and
  do not use the agent's own validators. The first stage that fails is the failure category.
- The text judge (`text:<model>:p<hash>`) is a paid call and runs only when you ask: the stage view's
  "Run text judge" button, or a benchmark with `text_judge: true`. Until then a run whose rules all pass is
  `needs_review` ("waiting for the text judge"), and it is not added to the review queue.
- Live runs (agent `WF-LIVE`) send the task text unchanged, plus skill and settings only when the task states them.
  They refuse to start unless the agent reports media mode `mock`, so no image or video is ever paid for. The language
  model is still paid. Edit conversations that start from the agent's prepared base project run live when the agent
  supports Contract I5 (`supports_project_seed`, mock media only): WF-LIVE seeds the base project over HTTP, then sends the
  edit turns (the 54-task Release v1 ran its 10 edit conversations this way, 9 passed). For an agent without I5, import
  the report of its own runner instead.
- Spot review: per-shot OK / Not OK with a reason. For `v4_release` it uses the same 30 shots as the agent's
  `reports/V4/spot_review.md`, and "Export verdicts" gives text to paste back there.
- Mock V1 / V2 / V3 produce workflow outputs with deliberate faults, so all of this also works offline.

## How scoring works (scoring-v1)

- Each criterion scores 0 to 1 or N/A. Hard criteria are checked by rules on the actual file: duration within
  max(0.5 s, 5 %) (15 % when the request says "about"), aspect ratio within 2 %, first frame decodes, short side ≥
  resolution, subtitle track or SRT, audio track. Soft criteria use the VLM judge (real runs) or the heuristic judge
  (mock runs, reads the mock manifest, labelled). The VLM also checks that the picture is intact, so it can disagree
  with the file check and send the run to a human.
- Weighted score = Σ weight × score over non-N/A criteria. Success = execution succeeded, every hard criterion passes,
  and weighted score ≥ 0.70. If more than 30 % of the weight is N/A the verdict is "needs review".
- Only an approved rubric version is used for scoring. A saved draft has no effect until it is approved.
- Judge versions are built from the model name, a hash of the prompt and the frame-sampling settings. A stored score
  is reused only when rubric, judge version and scoring version all match; old scores are kept, never rewritten.
- Repeat scoring scores one video N times (default 5) with the same judges and reports verdict agreement and the
  standard deviation. If the verdicts differ, the run goes to review (`unstable_verdict`).
- Review routing (review-policy-v2): low confidence (< 0.7), judge conflict (Δ ≥ 0.5), samples entering the hidden test
  set, unknown failures, insufficient evidence, unstable verdicts, and a deterministic 10 % spot check.
- AI vs human agreement is counted per judge version, with the human review as the reference. Runs the AI could not
  judge are counted apart. Below 30 real samples the number is shown without a conclusion; the target is 80 %.
- Splits (split-v2): requirement families plus near-duplicates (character 3-gram Jaccard ≥ 0.6) are grouped and hashed
  into dev 60 % / val 20 % / hidden 20 %. An assigned split never moves. Freezing needs at least 10 hidden samples and
  at least 15 %; a version that falls short is blocked, with the number still needed.
- Hidden samples show a placeholder on every page (benchmarks included); scores stay visible. The only way to read one
  is the review entry, which asks for a name and writes an access log. This is a guard against accidental tuning, not
  access control: the platform has no user accounts.

Every annotation stores the rubric version, judge bundle and scoring version; every benchmark run stores the dataset
version, rubric, judges and scoring version, and reuses cached executions.

## Project layout

```
start.bat / start.sh     one-command start
backend/
  main.py                FastAPI app, serves web/ and /api
  api/routes.py          REST API (spec §5.10), OpenAPI at /docs
  core/                  config, db (SQLAlchemy 2), ids, versions, media (ffmpeg)
  models.py              all entities (spec §5.3–5.4)
  migrate.py             upgrades an older database in place
  services/              requirement, taxonomy, decomposition, rubric, execution, annotation,
                         dataset, benchmark, analysis, playground, llm, visibility (hidden samples),
                         recovery (cleans up after a restart)
  adapters/              mock_agent (V1/V2/V3), wanjing (real agent over HTTP)
  evaluation/            judges (rule / heuristic / VLM), scoring (pure functions)
  seed.py                sample data and preset benchmarks
frontend/                Next.js 16 + React 19 + TypeScript + Tailwind 4 + ECharts (static export → web/)
web/                     prebuilt UI
tests/                   unit / integration / e2e (Playwright)
docs/                    V5.0_Spec.md, V4_Spec.md, V3_Spec.md, legacy specs (v1.1/v2.0/v2.1), implementation notes, architecture, data model, workflow, demo script, evidence
data/                    SQLite DB and artifacts (created at runtime, git-ignored)
```

## Tests

```bash
pip install -r requirements-dev.txt && python -m playwright install chromium
LDPS_OFFLINE=1 LDPS_FAST=1 python -m pytest --ignore=tests/e2e   # 201 offline tests: unit and API integration
python -m pytest tests/e2e   # 22 Playwright browser tests of the pages and main flows (build web/ first)
```

The suite runs offline on a temporary data directory. The e2e test is skipped when `web/` is not built or no browser is
installed.

## Configuration

See [`.env.example`](.env.example) (repeat count, cost cap, hidden-set minimum, agreement target and more). PostgreSQL: set `DATABASE_URL=postgresql+psycopg://…` and
`pip install "psycopg[binary]"`, or use `docker compose up --build` (after building the UI).

## Limits

- The heuristic judge for mock output reads the mock's own manifest; it demonstrates the pipeline but is not a visual
  judge. Visual criteria on real videos need the Qwen3-VL judge (DashScope key) or a human reviewer.
- Mock tasks such as trim / export / understanding are simulated as rendered clips; only the real agent produces real
  edits.
- The PostgreSQL path is wired (SQLAlchemy + docker-compose). Automated tests run on SQLite; the migration DDL and the whole
  schema are also compiled for PostgreSQL offline (`tests/unit/test_v4_migration_portability.py`), but no live PostgreSQL
  run is part of the test suite yet.
- Cost figures are estimates (`LDPS_REAL_COST_PER_S_USD`, taken from one imported film).
- Benchmark filters by category, difficulty and source apply to the per-task comparison, not to the summary cards.
