# Video Agent (Wanjing Agent Local) — AI Context

> **Read First:** `../AI_WORKSPACE_CONTEXT.md` (roles, evaluation boundaries, language policy) and `../Shared/INTEGRATION_CONTRACT.md` (HTTP & file contracts with Agent Eval Studio).

---

## 1. Project Identity & Scope

- **Project:** Wanjing Agent Local (`wanjing-agent-local`, FastAPI on `http://127.0.0.1:8765`).
- **Role in Portfolio:** Primary demonstration **System Under Test (SUT)** for Agent Eval Studio.
- **Version:** 5.3.0 (`pyproject.toml`, reported by `GET /api/meta` as `version.app_version`).
- **Active Specification:** `docs/V5.3_Spec.md` (English creation, explicit model selection, first-frame alignment), built on `docs/V5.2_Spec.md`, `docs/V5.1_Spec.md`, `docs/V5.0_Spec.md` and `docs/V4_Spec.md` (W1 to W9).
- **Integration:** Contract I1 to I5 in `../Shared/INTEGRATION_CONTRACT.md` (stage traces endpoint, per-project `media_mode`, per-project `llm_usage`, edit before/after snapshots, mock-only `seed_project`).
- **Core Objective (V4 onward):** Given a user request or multi-turn edit instruction, produce a valid, internally consistent, and traceable **script, anchors (with state variants), storyboard (with start/end states), prompts, and tool calls** *before* any video is rendered.
- **Non-Goals (V4 onward):**
  - Judging or optimizing intrinsic video model visual quality (motion physics, anatomy, lip-sync realism, random "gacha" aesthetics).
  - Blind A/B video preference gates, human lip-sync pass rate, and video QA precision targets (retired in V4).
  - Modifying Agent Eval Studio (`../Agent Eval Studio/`), which is a parallel sibling project with its own spec and lifecycle.

---

## 2. Architecture & Codebase Map

```text
app/
├── main.py                  # FastAPI entrypoint, REST API (:8765), serves web/
├── agents/
│   ├── orchestrator.py      # Producer Agent (LLM tool-calling loop, 19 tools, 18-step limit)
│   ├── crew.py              # Expert Agents: Screenwriter, Anchor Designer, Director, Prompt Engineer, QA
│   └── skills.py            # 9 built-in video skills
├── validate.py              # W2: Deterministic validators (script, anchors, storyboard, prompts)
├── consistency.py           # W6: Downstream stale propagation on edits (prompts/frames/voice/video/film)
├── trace.py                 # W1: Per-stage trace logger -> data/projects/<id>/traces/ (keys scrubbed)
├── pipeline.py              # Media production pipeline (render_anchors, render_keyframes, synth_voices, render_videos, assemble)
├── qa.py                    # W8: Workflow-level video checks (check_video_workflow); optional model video review (off by default)
├── llm.py                   # OpenAI-compatible LLM client (Qwen / fallbacks)
├── providers/dashscope.py   # Wan 2.7 / HappyHorse / Qwen3-TTS providers (with mock media support)
├── store.py                 # Project persistence -> data/projects/<id>/project.json + assets
├── settings.py              # Settings & media_mode ("mock" | "real")
├── version.py               # /api/meta version fingerprint (app_version, code hash, qa_version, media_mode, models)
├── eval_bridge.py           # Legacy V3 unidirectional JSONL export bridge (keep intact, do not couple)
└── tools/
    ├── eval_workflow.py     # V4 workflow evaluation runner (10 requests + 8 edits -> reports/V4/eval_<label>.json)
    └── scan_secrets.py      # Secret scanner (must report 0 findings before commit/push)
eval/
├── requests.json            # 10 fixed request fixtures (9 skills + The Last Lamp)
└── edits.json               # Base project + 8 multi-turn edit conversations
reports/V4/                  # Evaluation JSON/MD reports, spot_review.md, V4_Execution_Report.md, m4_live_result.json
```

---

## 3. V4 Stage Quality Contract (W1–W9 Summary)

1. **W1 Stage Traces:** Every text stage and tool call logs model, prompt version, input, raw output, validation result, and repair attempt under `data/projects/<id>/traces/` with API keys scrubbed.
2. **W2 Validators + Single Repair:** Deterministic checks on script, anchors, storyboard, prompts; on failure, return errors to the same agent once. Unresolved errors are stored in `project.checks` and block paid media steps until user confirms (`accept_issues`).
3. **W3 Shot Feasibility:** Max 2 sequential `beats` and max 1 `state_change` per shot; crowded shots sent back to Director.
4. **W4 Shot State & End Frames:** Shots carry `start_state` and `end_state`; state-change shots plan end frames directly.
5. **W5 Reference Selection:** Director and Prompt Engineer see anchor `visual_prompt` descriptions; state variants (`variant_of`) prevent reference contradictions.
6. **W6 Edit Consistency:** Any edit (via Agent or UI) marks all affected downstream items stale; stale prompts are rewritten by Prompt Engineer; assembly refuses clips speaking stale lines/voices.
7. **W7 Tool Invocation:** Strict schema validation on tool arguments; unknown references return errors; 18-step limit and truncation reported; capability probe checked before paid video calls.
8. **W8 Spend Default:** `video_max_attempts = 1`; default QA checks only workflow errors; model video review is optional and off by default.
9. **W9 Skipped Output:** Missing shot prompts are retried once; if still missing, marked `prompts: failed` (never silently replaced with raw action text).

---

## 4. Local Commands & Verification

- **Run Server:** `start.bat` / `./start.sh` (or `python run.py` → `http://127.0.0.1:8765`)
- **Automated Tests (Offline):** `python -m pytest` (197 tests as of v5.2.2)
- **Secret Scan (Mandatory before push):** `python -m app.tools.scan_secrets` (must report 0 findings)
- **Workflow Eval Runner (Paid LLM, Mock Media — requires Leo's authorization):** `python -m app.tools.eval_workflow`

---

## 5. AI Working Boundaries

- **Claude (Software Engineer):** Implements V5.x fixes, tests, and agreed contract extensions (I1–I5 in `../Shared/INTEGRATION_CONTRACT.md`). Must never break `/api/meta`, `eval/` fixture schemas, or `reports/V4/` JSON compatibility without updating `../Shared/INTEGRATION_CONTRACT.md`. Never run paid LLM/video commands without Leo's explicit approval.
- **Gemini (Product Architect & Independent QA):** Reviews code, traces, evaluation reports, and contract compliance against `docs/V5.2_Spec.md` and its predecessors. Does not directly edit Video Agent business code.
- **Language Policy:** Code, comments, docstrings, Specs, and technical docs in **English**; `README.md` / user guides and communication with Leo in **Chinese**.
