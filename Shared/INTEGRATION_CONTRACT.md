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

### 2.4 Multi-Turn Edit Fixtures (live seeding via I5)
- Edit conversations that start from a pre-built base project (`spec.base` in `eval/edits.json`) are now run live: when the agent reports `supports_project_seed` (`GET /api/meta`), `WF-LIVE` seeds the base project over HTTP with Contract **I5** (§5, mock media only) and then sends the edit turns. The 54-task Release v1 benchmark ran its 10 edit conversations this way (`9/10` passed).
- Only an agent without I5 (or not in mock media) still gets `error.type = "unsupported"` for these fixtures; for such an agent, import the report produced by Video Agent's runner (`python -m app.tools.eval_workflow`).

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

## 5. Contract Evolution (I1 to I6)

**Status: implemented & released** (I1 to I4 in `v4.0.x`, I5 in `v5.2.1`; current monorepo release `v5.2.2`). All five are additive: no existing field, endpoint or report key changed. Tests: `Video agent/tests/test_contract_extensions.py` covers I1 to I4; I5 was verified by the live 54-task run and has no dedicated automated test yet.

### I1. Stage traces: `GET /api/projects/{pid}/traces`

Query: `stage=<name>` (only that stage), `detail=full` (adds each stage's `system` prompt, `input` and raw `replies`). Unknown project: 404.

```json
{
  "project_id": "20261206-120754-cadb",
  "stages": {
    "storyboard": {
      "stage": "storyboard", "run": 1, "model": "qwen3.7-plus", "prompt_version": "<10 hex>", "ts": 1796530192.8,
      "initial_output": {}, "initial_validation": [{"code": "shot_enum", "where": "S02", "message": "..."}],
      "initial_error": "",
      "repair_attempts": [{"attempt": 2, "model": "...", "ts": 0, "output": {}, "validation": [], "error": ""}],
      "final_output": {}, "final_validation": [],
      "passed_first_try": false
    },
    "storyboard#2": {"run": 2}
  },
  "tool_calls": [{"stage": "tool", "name": "write_script", "raw_arguments": "...", "arguments": {}}],
  "video_calls": [{"stage": "video_call", "model": "...", "mode": "..."}]
}
```

- Stage ids are the text-stage names: `script`, `anchors`, `storyboard`, `storyboard_review`, `prompts`. A stage that ran again (a re-plan, another prompt batch) is `name#2`, `name#3`, and so on, in order.
- `initial_*` is attempt 1. `repair_attempts` holds the later attempts (the pipeline makes at most one). `passed_first_try` is true when attempt 1 had no rule violations and no error.
- `final_output` is the attempt the pipeline kept: the repair, unless it errored or has more violations than attempt 1. `final_validation` is that attempt's violations.
- Each `validation` item is `{code, where, message}` as produced by `app/validate.py`.
- Secrets are scrubbed when a trace is written and again when it is served (configured keys, `sk-...` strings, `Bearer ...` tokens become `[redacted]`).
- Not text-stage traces: `tool_calls` (one per Agent tool call) and `video_calls` (one per video request, with its model and mode).

### I2. Per-project media mode: `POST /api/projects`

- New optional body field `"media_mode": "mock" | "real"`. Any other value: 400. Omitted or empty: the project follows the global setting.
- Stored as `media_mode_override` on the project. Order of precedence for a project: the offline demo switch, then `media_mode_override`, then global `media_mode` (and global `auto`). Global settings are never changed.
- `GET /api/projects/{pid}` returns `media_mode` (the effective mode for that project) and `media_mode_override`.
- `GET /api/meta` keeps `version.media_mode` as the global mode and adds `version.supports_project_media_mode: true`. A platform that does not see this field must fall back to the global-mode pre-flight in section 2.1.
- Image, voice, video and music steps of a project use the project's mode. LDPS `WF-LIVE` should send `"media_mode": "mock"` and may then skip the global `media_not_mock` refusal; it should still verify `GET /api/projects/{pid}` reports `media_mode == "mock"`.

### I3. LLM usage per project: `GET /api/projects/{pid}` and `eval_<label>.json`

```json
"llm_usage": {"calls": 12, "input_tokens": 18420, "output_tokens": 5310}
```

- Cumulative over the life of the project. Counts every completed chat or JSON call made by the Agent turn, the text stages (script, anchors, storyboard, reviewer, prompts) and the render workers (keyframe checks). A failed call is not counted. A backend that reports no usage counts the call with 0 tokens.
- Not counted: calls started from a UI button outside an Agent turn that are not text stages (for example a manual QA re-check).
- Existing projects without the field read as zeros.
- In `reports/V4/eval_<label>.json` every item under `requests` and `edits` has `llm_usage` with the same shape (edit conversations start from zero). The report-level `usage` object is unchanged.

### I4. Edit snapshots: `eval_<label>.json`, `edits[*]`

Each edit item gains `before_snapshot` and `after_snapshot` (state before and after the edit turn). Existing keys (`id`, `message`, `tools`, `args`, `passed`, `failures`, `reply`) are unchanged.

```json
{
  "settings": {"aspect": "9:16", "target_duration": 60, "narrative_mode": "dialogue", "language": "zh",
               "style_id": "", "style_name": "", "style_prompt": "", "negative_prompt": ""},
  "anchors": [{"type": "character", "name": "...", "variant_of": "", "description": "", "visual_prompt": "", "gender": "",
               "age": "", "voice": "", "locked": false, "status": {"image": "done"}, "image": "anchors/x.png"}],
  "shots": [{"id": "S01", "scene": "", "characters": [], "props": [], "shot_size": "", "angle": "", "movement": "",
             "duration": 4, "action": "", "beats": [], "start_state": "", "end_state": "", "state_change": false,
             "state_changes": [], "dialogue": "", "speaker": "", "narration": "", "transition": "",
             "image_prompt": "", "video_prompt": "", "end_image_prompt": "",
             "status": {"prompts": "done", "keyframe": "done", "video": "done", "audio": "done"}, "stale_prompts": [],
             "keyframe": "keyframes/S01.png", "end_keyframe": "", "video": "videos/S01.mp4", "audio": "", "narr_audio": "",
             "video_has_voice": false, "video_line": "", "video_voice_stale": false, "notes": []}],
  "output": {"has_film": true, "stale": false}
}
```

- Keys with no value in the project are left out. Asset fields are project-relative paths: the same path before and after means the same file, a different path means it was redone, `status.<stage> == "stale"` means marked stale. No absolute paths and no secrets.
- Together with the edit `message` and `tools`/`args`, this lets a platform check stale propagation without relying on the agent's own `passed` flag.

### I5 — Mock-Only Prepared Project Seeding (`supports_project_seed`)
- `GET /api/meta` exposes `"version": {"supports_project_seed": true}`.
- `POST /api/projects` accepts an optional `seed_project: dict` (`settings`, `script`, `anchors`, `shots`) **strictly when the project's effective `media_mode` is `"mock"`** (otherwise returns HTTP `400`).
- The agent hydrates the project and runs mock-only placeholder rendering/assembly so external evaluators can execute live multi-turn edit benchmarks (`WF-LIVE`) over HTTP without report import or paid media calls.

### I6 — Per-Project Text Models (`supports_project_models`), added 2026-12-08

- Purpose: model evaluation in Agent Eval Studio. The same agent build runs the same tasks with a different underlying text model per project, so models can be compared without touching the global settings.
- `GET /api/meta` exposes `"version": {"supports_project_models": true}` (this changes the build's `version_tag`, as any version field does).
- `POST /api/projects` accepts an optional `"models": {"llm_model": "<name>", "vl_model": "<name>"}`. Only these two keys are allowed; values must be model names (`[A-Za-z0-9][A-Za-z0-9._:/-]{0,63}`, never a key). Anything else: HTTP `400`. Omitted or empty: the project uses the global settings, exactly as before.
- Stored as `models_override` on the project and returned by `GET /api/projects/{pid}`. Every LLM call made inside the project's usage scope (contract I3: Agent turns, text stages, render workers) uses the project's `llm_model` / `vl_model` unless the call names a model explicitly (for example the state-confirmation models). Fallback rules are unchanged (strict unless `allow_model_fallback` is on). Media models are not affected.
- Studio sends `models` only for a model-evaluation run, whose agent version is the build plus the model (`<build key>#llm=<model>`), so caches and comparisons never mix models. An agent without `supports_project_models` makes such a run fail with `error.type = "unsupported"` before any call.
- Backward compatible: no existing field, endpoint or report key changed. Tests: `Video agent/tests/test_contract_extensions.py::test_i6_*`.

### I7: Delivery Integrity Fields (2026-12-08)

- Purpose: Agent Eval Studio checks that a film is honest about what it delivered. Backward compatible: new keys only.
- `output.voice` on a project that has a film: `{"dialogue_shots": n, "voiced": n, "missing": ["S02"], "summary": "配音 8/11，缺 S02", "silent_allowed": false}`.
  A shot is voiced when its `audio` file exists and is not empty, or `video_has_voice` is true.
- A dialogue shot whose voice could not be made has `status.audio == "failed"` and `errors.audio`. The agent refuses to assemble such a project
  unless the setting `allow_silent_assemble` is on; then dialogue is not subtitled.
- Studio side (`backend/evaluation/workflow_rules.py`, `check_delivery`, run inside the `assembly` stage): `dialogue_without_voice` (hard),
  `reply_overstates_voice` (hard), `reply_claims_done_with_gaps` (hard), `reply_count_mismatch` (advisory), plus `beat_not_in_shots`
  (advisory) in the storyboard stage. They run only when the snapshot carries `audio` / `video_has_voice`, so an agent that does not send them is not failed for it.
- Studio's Media Spot Check (`/api/media-spot`) reads `GET /files/{pid}/{rel}` for anchor images and keyframes and sets `run_cap_cny` through `POST /api/settings` before a real task (restored afterwards).


### I8 — V6 Native Audio-Video Projects (2026-12-11, `../V6_Spec.md`)
- New Video Agent projects carry `settings.pipeline = "native"` (global default `pipeline_default`, older projects keep the classic
  pipeline). A native project has `segments: [{id, scene, music, ambience, transition, shot_ids, duration, prompt, refs, fingerprint,
  status, video, video_fp, real, usage}]`; every shot carries `segment` and `offset`, plus `sfx`. There are no keyframes, end frames,
  TTS files or lip-sync outputs: `output.pipeline = "native"`, `output.segments`, `output.real_segments`.
- `GET /api/projects/{pid}` adds `review_modes` (A8: per-stage `auto_pass / auto_fixed / needs_user / user_confirmed / pending`) and
  `est_video_cost_cny` for native projects.
- Traces (I1): the director stage is named `segments`; each HappyWan call is a `video_call` record with `mode: "native"`, `segment`,
  `refs`, `duration`, `has_audio`, `output_duration`, `usage`; assembly writes an `assembly` record.
- Studio scores native projects with `wf-rules-v6` (`backend/evaluation/native_rules.py`) against the task's `rubric-v6`, through
  `POST /api/v6/loop/{task_id}` (drives the agent with `media_mode: "mock"` unless `media: "real"` and `confirm_cost: true`) or
  `POST /api/v6/loop/{task_id}/import` (scores an existing project id, e.g. a real-media film made by hand). The classic WF-LIVE adapter
  and `wf-rules-v1` stay unchanged for classic projects.
- Rev 4 additions (2026-12-12, backward compatible, all optional for readers): a segment may carry `beat` (one-sentence core event) and
  `transition_note`; a native shot may carry `start_state`, `end_state`, `action_count` (1 = one event per shot, A2 invariant), `intent`
  (what the viewer learns or feels) and `tone` (how the line is said). Segments are 5-45 s (`settings.segment_seconds`, default 10).
  Segment prompts cite references as `@图N` (the 12-11 probe form `图N` is still read). TTS, lip-sync, music and ASR are never called
  (`output` of a native film has its sound from the video model only).
- Rev 6 notes (2026-12-12, no field added or changed): Studio's import (`/api/line/b3/import`, `scripts/v6_line.py --import`) reads
  `brief`, `title`, `script.title`, `anchors[].status.image`, `output.video`, `output.made_at`, `cost.spent_cny` and the traces; the film
  name is `script.title`, or the 《name》 / first phrase of `brief` when the title is only the start of the brief. An anchor whose
  `status.image` is `failed` with a rate-limit error is redrawn by the Video Agent before the film (no change for readers).
  Studio categories use `tax-video-v1` (3DCodeFactory structure, 10 domains / 56 leaves); `tax-v6` records stay readable.

### V6.3 (additive)
Native segments retain refs (anchor IDs) and optionally sent_refs (IDs actually submitted, authoritative when present), qc (attempt results). output.segment_qc reports delivery warnings. Local creation sync is manual only. Studio v2 rubric rows expose aggregate (all by default, any for presence). New AI review overrides use {changes, source, fallback_reason}; readers also accept legacy lists.
