# Cross-Project Integration Contract: Video Agent ↔ Agent Eval Studio

| Field | Value |
|---|---|
| **Contract Version** | 1.0 |
| **Date** | 2026-12-06 |
| **Producer (SUT)** | Video Agent (Wanjing Agent Local, FastAPI on `127.0.0.1:8765`) |
| **Consumer (Platform)** | Agent Eval Studio (LDPS, FastAPI on `127.0.0.1:8790`) |
| **Governance** | Any breaking change to HTTP payloads, `/api/meta`, `eval/` fixtures, or `reports/V4/` JSON schemas requires updating this document and notifying both projects. |

---

## 1. Integration Philosophy

1. **Loose Coupling:** Zero shared database tables, zero direct Python imports between repositories. All integration happens via **HTTP REST** or **read-only filesystem artifacts**.
2. **Independence of Evaluation:** Agent Eval Studio never trusts Video Agent's self-reported validator or self-judge conclusions as authoritative. All imported reports are re-evaluated by LDPS's independent Rules Engine (`wf-rules-v1`) and opt-in Text Judge (`text_judge.py`).
3. **Path Portability:** Agent Eval Studio locates Video Agent strictly through configuration (`Agent Eval Studio/backend/core/config.py`):
   - `VIDEO_AGENT_URL` (default: `http://127.0.0.1:8765`)
   - `LDPS_VIDEO_AGENT_DIR` (set to `../Video agent` in `Agent Eval Studio/.env` under the parallel `AI Agent Lab/` layout; note that `config.py`'s legacy fallback `ROOT.parent` points to `AI Agent Lab/`, so `LDPS_VIDEO_AGENT_DIR` must be set explicitly or updated in P0).
4. **Workflow-Only Boundary:** Both live runs and report imports evaluate workflow artifacts (intake, script, anchors, storyboard, prompts, tool calls, edit consistency, assembly handoff). Rendered media files are demonstration evidence only and never determine core Agent workflow scores.

---

## 2. Channel A: HTTP Live Control Plane (`WF-LIVE`)

Used by `Agent Eval Studio/backend/adapters/wanjing_workflow.py` (`WanjingWorkflowAgent`).

### 2.1 Health, Version Identity & Media-Mode Guardrail
- **Endpoint:** `GET {VIDEO_AGENT_URL}/api/meta`
- **Producer Source:** `app/version.py` (`info()`)
- **Required Fields Consumed by LDPS:**
  ```json
  {
    "version": {
      "app_version": "0.x",
      "code": "<12-char-sha256-of-app-py-and-data-json>",
      "qa_version": "<string>",
      "media_mode": "mock | real",
      "models": { "...": "..." },
      "settings": { "...": "..." }
    }
  }
  ```
- **Hard Contract Rules:**
  1. **No Secrets:** `/api/meta` must never expose API keys, private endpoints, or absolute local filesystem paths.
  2. **Mock-Media Pre-Flight Guard:** `WF-LIVE` **refuses to start** (`error.type = "media_not_mock"`) unless `media_mode == "mock"`. This prevents accidental paid image/video generation during workflow benchmarks.
  3. **Version Pinning:** LDPS registers each distinct build as a separate `AgentVersion` (`wanjing-workflow@<tag>`) and includes it in execution cache keys. If `/api/meta` returns no version, single runs are allowed (`version unknown`) but formal Benchmarks are blocked.

### 2.2 Project Creation & Prompt Fidelity
- **Endpoint:** `POST {VIDEO_AGENT_URL}/api/projects`
- **Request Body:** `{"brief": "<raw_task_prompt>", "skill"?: "...", "aspect"?: "...", "target_duration"?: 30, "narrative_mode"?: "..."}`
- **Hard Contract Rules:**
  - LDPS sends the raw task prompt **unchanged** (no hidden evaluation suffix injected by default).
  - `skill`, `aspect`, `target_duration`, and `narrative_mode` are sent **only** when explicitly specified by the task, and LDPS records which keys were supplied in `Execution.config.sent_by_platform`.

### 2.3 Conversation Execution, Polling & Cancellation
- **Send Turn:** `POST {VIDEO_AGENT_URL}/api/projects/{pid}/chat` with `{"text": "<turn_text>"}`.
  - LDPS does **not** automatically press `run_production`; what the Agent chooses to do is part of the evaluated workflow.
- **Poll Project Snapshot:** `GET {VIDEO_AGENT_URL}/api/projects/{pid}`
  - LDPS polls until `running == false` and extracts the normalized stage snapshot (`settings`, `skill`, `script`, `anchors`, `shots`, `chat` tool cards, `output`, `checks`).
- **Cancellation:** `POST {VIDEO_AGENT_URL}/api/projects/{pid}/cancel`
  - Video Agent checks cancellation between steps; LDPS waits up to `LDPS_REAL_STOP_WAIT_S` (default 90 s) and records `cancelled`.

### 2.4 Known Limitation for Multi-Turn Edit Fixtures
- Edit conversations that require starting from a pre-built base project (`spec.base` in `eval/edits.json`) cannot currently be constructed over HTTP alone. `WF-LIVE` explicitly rejects them with `error.type = "unsupported"` and directs the user to import the report produced by Video Agent's runner (`python -m app.tools.eval_workflow`).

---

## 3. Channel B: Read-Only Filesystem Import Plane

Used by `Agent Eval Studio/backend/services/workflow.py` (`POST /api/workflow/fixtures/import`, `POST /api/workflow/reports/import`, `GET /api/workflow/spot-review`).

### 3.1 Fixed Evaluation Fixtures
- **Location:** `{LDPS_VIDEO_AGENT_DIR}/eval/requests.json` and `{LDPS_VIDEO_AGENT_DIR}/eval/edits.json`
- **Contract:**
  - `requests.json`: Array of `{id, brief, skill?, settings?: {aspect?, target_duration?, narrative_mode?}}` (currently 10 requests: 9 built-in skills + *The Last Lamp*).
  - `edits.json`: `{base: <project_snapshot>, conversations: [{id, message, require?, forbid?}]}` (currently 8 edit conversations).
  - Imported into LDPS dataset `"V4 workflow fixtures"` (published, unfrozen, all `dev` split).

### 3.2 Workflow Evaluation Reports
- **Location:** `{LDPS_VIDEO_AGENT_DIR}/reports/V4/eval_<label>.json`
- **Contract:**
  - Each report becomes one `AgentVersion` (`WF·<label>`) and one completed `BenchmarkRun` with origin `imported_report` / `workflow`.
  - Importing calls **zero** LLM/VLM models.
  - Request items provide `script`, `anchor_list`, `storyboard`, `tools`, `tool_failures`, `target_s`, `film`, `last_message`, `pid`. LDPS re-runs `wf-rules-v1` independently; Agent's own `judge` and `rule_issues` are stored for reference only.
  - Edit items currently provide `tools`, `args`, `reply`, `passed`, `failures` without full before/after project snapshots; LDPS marks imported edit consistency checks as `imported-agent-check` (confidence 0.8) and badges the provenance in UI.

### 3.3 Spot Review Alignment
- **Location:** `{LDPS_VIDEO_AGENT_DIR}/reports/V4/spot_review.md`
- **Contract:** For `v4_release`, LDPS reads the exact 30 sampled shots listed in `spot_review.md` and exports reviewer verdicts (`GET /api/workflow/spot-review/export`) in compatible Markdown format for pasting back into the report.

---

## 4. Channel C: Legacy Film Import & Export Bridge (Non-Scoring)

- **Existing Project Import (`POST /api/executions/import-wanjing`):** Reads a completed project folder under `{LDPS_VIDEO_AGENT_DIR}/data/projects/<id>/` for historical traceability and demo artifacts.
- **Unidirectional JSONL Bridge (`app/eval_bridge.py`, `wanjing.eval_export.v1`):** Retained as-is from V3 for backward compatibility; **not** used in V4/V3 workflow scoring.

---

## 5. Planned Contract Evolution (Open Interface Requests)

These extensions are tracked for future milestones and are **not yet implemented** on Video Agent's HTTP API:

| ID | Requested Capability | Owner | Impact on Agent Eval Studio |
|---|---|---|---|
| **I1** | `GET /api/projects/{pid}/traces` exposing per-stage inputs, raw LLM outputs, validation results, and repair attempts (already written to `data/projects/<id>/traces/` by W1). | Video Agent (Claude) | Enables LDPS to distinguish **"Passed First Try"** vs. **"Passed After 1 Repair"** and inspect pre-repair failures. |
| **I2** | Per-project `media_mode` override in `POST /api/projects` (e.g., `{"media_mode": "mock"}`) instead of relying solely on global settings. | Video Agent (Claude) | Eliminates manual global mode switching before running `WF-LIVE` benchmarks. |
| **I3** | Token / LLM call count summary in `GET /api/projects/{pid}` and `eval_*.json` per task. | Video Agent (Claude) | Replaces `cost_known: false` with measured LLM token/cost telemetry in LDPS benchmarks. |
| **I4** | Before/after project snapshots in `eval_*.json` for edit conversations. | Video Agent (Claude) | Allows LDPS to independently verify edit stale-propagation rules instead of relying on `imported-agent-check`. |
