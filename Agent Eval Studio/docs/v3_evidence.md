# Agent Eval Studio V3 — Real-Use Verification Evidence

> Records dated, version-pinned real-use evidence per `docs/V3_Spec.md` §14.2 (automated offline tests are tracked separately in `docs/V3_Implementation_Notes.md`).

| Field | Value |
|---|---|
| **Date** | 2026-12-06 |
| **Platform Build** | Agent Eval Studio V3 (Phase 0–3 offline proof + I1–I4 consumer, `main` @ `6052824`) |
| **Video Agent Build** | Wanjing Agent Local V4 (`0.1.0+b0fa71fa`, code `3001246ed3c1`, `supports_project_media_mode: true`) |
| **Rules / Scoring / Rubric** | `wf-rules-v1` · `wf-scoring-v1` · `wf-rubric-v1` |
| **Text Judge** | `wf-rules-v1+text:qwen-max:pa0f3567f` |

---

## 1. Live `WF-LIVE` Interop Verification (Contract I1–I3)

- **Execution ID:** `exe_2612063fadfb23` (Task `task_26120670b9116e`, 15 s brief: *"做一个15秒的暖心短片：雨后窗台，一只橘猫看着窗外彩虹，旁白讲述。"*)
- **Authorization:** Explicitly authorized by Leo (Product Owner) on 2026-12-06.
- **Verified Contract Results:**
  - **I2 (Per-Project `media_mode: "mock"`):** Video Agent global mode was `"real"`; Eval Studio sent `media_mode: "mock"` on `POST /api/projects`, verified effective `media_mode == "mock"`, and completed with **$0 media cost**.
  - **I1 (Stage Traces `GET /api/projects/{pid}/traces`):** `stage_logs_provided: true` persisted as append-only `stage_log` events:
    - `script`: `pass`, `passed_first_try: true` (`repair_attempts: 0`)
    - `anchors`: `pass`, `passed_first_try: true` (`repair_attempts: 0`)
    - `storyboard`: `pass`, `passed_first_try: false`, `passed_after_repair: true` (`repair_attempts: 1`, `initial_violations: 3`)
    - `prompts`: `pass`, `passed_first_try: true` (`repair_attempts: 0`)
    - `intake`, `tools`, `assembly`: `pass` (`hard_pass: true`, `weighted_score: 1.0` before Text Judge)
  - **I3 (Per-Project `llm_usage`):** `cost_status: "measured"`, `token_usage: {"calls": 12, "input_tokens": 26711, "output_tokens": 5677}`.
- **Minor UI QA Finding Logged:** When Video Agent global `media_mode == "real"` and `supports_project_media_mode == true`, `GET /api/workflow/status` (`live.runnable`) and `GET /api/agents` (`av_wf_live.selectable`) still returned `false` (checking global mode only), even though `wanjing_workflow.py` accepts `project_mock`. Tracked as a small UI polish item for Claude.

---

## 2. Text Judge & 5× Repeat-Scoring Stability

- **Target Execution:** `exe_2612063fadfb23`
- **Endpoint:** `POST /api/executions/exe_2612063fadfb23/rescore` (`n = 5`, `confirm_paid = true`)
- **Judge Version:** `wf-rules-v1+text:qwen-max:pa0f3567f` (pre-fix) → **`wf-rules-v1+text:qwen-max:pdcadd09c`** (v4.0.1 fix)
- **Stability Results (`n = 5`):** `agreement = 1.0 (100%)`, `score_std = 0.00` (`unstable: false`).
- **v4.0.1 Bug Fix & Live Re-Evaluation (`WF·v4_release`):**
  - Live `qwen-max` evaluation exposed a P0 bug where string-typed `actions`/`state_changes` were measured by character count (`len(str)`), scoring valid shots as `0.0`.
  - Fixed in `backend/evaluation/text_judge.py` (defensive list normalization + stricter array prompt → new judge version `text:qwen-max:pdcadd09c`).
  - Re-judging the 7 hard-passing `WF·v4_release` requests yielded **5/7 pass** (scores `1.0, 1.0, 1.0, 1.0, 0.9824`) and 2 genuine semantic failures (`Storyboard 0.7237`, `Anchors 0.6842`), lifting `WF·v4_release` real end-to-end success from `44.4% (8/18)` (`needs_review: 7`) to **`72.2% (13/18)`** (`avg_quality: 92.6%`, `needs_review: 0`).

---

## 3. Human Spot Review (30 Shots, Text-Only)

- **Run:** `WF·v4_release` (`bench_26120686c889ed`), sample aligned with `Video agent/reports/V4/spot_review.md`.
- **Reviewer:** Leo (Product Owner)
- **Result:** **24 / 30 acceptable (80.0%)** against proposed target ≥ 26 / 30 (86.7%).
- **6 Flagged Shots:** `short_drama S09`, `short_drama S16`, `movie S10`, `news S01`, `creative S01`, `creative S05` (full reasons recorded in `Video agent/reports/V4/spot_review.md`).

---

## 4. §14.2 Checklist Status

- [x] Live `WF-LIVE` end-to-end interop proving I1–I3 (`exe_2612063fadfb23`, 1 run completed; 2 more + 1 cancel optional for full §14.2 batch)
- [x] Sparse `REAL` smoke run proving tool calls succeed (shared with Video Agent M4: `Video agent/reports/V4/m4_live_result.json`, ¥9.01, 0 tool errors)
- [x] 30-shot text-only human spot review completed by Leo (24/30 acceptable, exported & recorded)
- [x] Text Judge 5× repeat-scoring stability verified (`agreement = 1.0`, `std = 0.0`)
- [ ] Release Benchmark Dataset (≥ 50–60 distinct requirements, frozen hidden split)
- [ ] AI-vs-Human agreement statistic on ≥ 30 reviewed real/workflow samples
- [ ] PostgreSQL / Docker deployment verification of V3 `ALTER TABLE` migration
