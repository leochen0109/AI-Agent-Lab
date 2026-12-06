# V4 Execution Report

Developed on branch `v4` (based on the V3 release `4682d05`, last commit `2684ef8` in the old repository). The project now lives in the AI Agent Lab monorepo (`AI Agent Lab/Video agent/`), where the `v4` commit history is not present: the monorepo has two commits on `main` that contain the V4 files. Nothing from the contract work in section 7 is committed. Status: M0 to M4 done, integration contract extensions I1 to I4 implemented. Automated results are in sections 2 and 4. Nobody has judged the visual quality of any output yet: Leo's spot review (section 7) is still open, so V4 is not signed off.

## 1. What was built

| ID | Result |
| :--- | :--- |
| W1 Stage traces | Every text stage (script, anchors, storyboard, reviewer, prompts) and every tool call is saved under `data/projects/<id>/traces/` with model, prompt version, input, raw replies, validation result and repair attempt. Keys are scrubbed. Paid video requests are traced as `video_call` |
| W2 Validators | `app/validate.py` checks script, anchors, storyboard and prompts. Failures go back to the same agent once with the error list. What is still wrong is stored in `project.checks`, shown in the storyboard panel and returned to the producer, which stops before paid steps until the user accepts the problems in a later turn (`accept_issues`). Reviewer opinions (`review_*`) are shown but never block |
| W3 Shot feasibility | Shots carry `beats` (at most 2) and `state_changes` (at most 1). An independent text reviewer counts actions and state changes per shot; crowded shots are sent back to the director |
| W4 Shot state | Shots carry `start_state` and `end_state`. A shot with a state change gets an end frame right after its first frame, also for wide dialogue shots with overlay voice. Close dialogue shots that need lip-sync driving audio skip it and say why. `qa.shot_has_state_transition` uses the planned state changes instead of the keyword list |
| W5 Reference selection | Director and prompt engineer receive anchor looks. Anchors support state variants (`基础名(状态)`, `variant_of`) drawn from the base picture. Prompt rules flag references outside the shot, missing characters and unknown names; the prompt engineer reports reference conflicts |
| W6 Edit consistency | `app/consistency.py`: any edit (agent or UI) marks prompts, first frame, end frame, voice, clip and film stale. Stale prompts are rewritten by the prompt engineer before use. Assembly refuses a clip that speaks an old line or old voice. Script, duration and narrative-mode changes mark the storyboard for re-planning |
| W7 Tool invocation | Tool arguments are validated against the schema (bad JSON, unknown or missing parameters, wrong types, enum values). Unknown shot, anchor, style, voice and file references return errors. The 18-step limit and result truncation are reported. Video requests are checked before the paid call: probed-unavailable models are replaced by the fallback or refused, inputs must exist, mode needs its inputs, and anything dropped (audio with an end frame, refs beyond 9, duration with kf2v) is recorded in the shot's notes |
| W8 Spend default | One video attempt per shot (`video_max_attempts` = 1, separate from image retries). The default check is `qa.check_video_workflow`: missing or broken file, lip-sync failure marker, silent voiced track, wrong voice line. Model review of video is optional (`video_review`, off by default). Both are in the settings page |
| W9 Skipped output | A shot missing from the prompt engineer's reply is requested again once. If still missing it is marked `prompts: failed` and never filled with the action text; rendering refuses it with a clear error |

Additional fixes found during evaluation: a re-render after an edit used to reselect an older first frame or clip from earlier attempts; `write_script` could replace a finished story when the user only asked to change the style; character anchors baked carried objects into the identity look, which then contradicted most shots. Last round: anchors no longer bake in changing states (wet, tone shifts, empty hands), a prompt that names a character or prop outside its shot now adds that anchor to the shot, and the director gets a shot-count budget derived from the target length (a 20 s film was planned as 14 shots / 40 s before).

## 2. Evaluation (automated)

Setup as in the spec: 10 requests (9 skills plus The Last Lamp) and 8 edit conversations, real LLM (qwen3.7-plus), mocked image, video and voice, deterministic rules, then an LLM judge. The V3 baseline was run on commit `4d304f0`, whose text stages behave like V3. `v4_final2` is the final run on commit `ec6c976`. Earlier optimisation rounds (`v4_run1` to `v4_final`) are kept in this folder.

| Metric | baseline | v4_release | v4_final2 |
| :--- | ---: | ---: | ---: |
| shots | 73 | 123 | 114 |
| shots_passing_rules | 45 | 121 | 114 |
| unknown_references | 26 | 0 | 0 |
| contradicting_references (judge) | 4 | 5 | 2 |
| requests_within_duration | 3 | 8 | 9 |
| films_completed | 10 | 7 | 9 |
| tool_failures | 0 | 0 | 0 |
| crowded_shots (judge) | 45 | 37 | 43 |
| first_frame_not_start (judge) | 6 | 9 | 4 |
| prompt_mismatch (judge) | 1 | 2 | 2 |
| judge_clean_shots | 24 | 78 | 71 |
| scripts_covered | 10 | 10 | 10 |
| edits_passed | 2 | 8 | 7 |
| LLM calls | 120 | 183 | 173 |
| input / output tokens (k) | 312 / 54 | 514 / 137 | 495 / 133 |

Targeted re-check after the last text fixes (`eval_v4_targeted3`, 7 requests): 92 of 92 shots pass the rules, 6 of 7 within target length, 4 judge contradictions.

### Against the proposed targets

| Target | V3 baseline | V4 final | Met |
| :--- | :--- | :--- | :--- |
| Shots passing all hard rules after at most one repair: 100% | 45/73 (62%) | 114/114 (100%) in the final run, 92/92 in the targeted run, 121/123 in the release run | Yes in the final run. The one remaining rule problem is a plan length miss at request level (news plans 30 s for 45 s), which is shown to the user before any paid step |
| Unknown references: 0 | 26 | 0 | Yes |
| Contradicting references (judge): 0 | 4 | 2 | No |
| Edit conversations: 8 of 8 | 2 | 7 (final run), 8 (release run), 6 to 8 across V4 runs | No, flaky: `change_outfit` sometimes leaves the anchor unchanged |
| Spot review: 26 of 30 or better | | 24/30 (80%) | No — 6 issues identified by Leo (see §8 & `reports/V4/spot_review.md`) |

### Why contradictions went from 4 to 5 and then to 2

The judge counts a contradiction when an anchor's description disagrees with what a shot asks for. Baseline contradictions were a missing anchor (a secretary with no anchor), on-screen title text against a no-text rule, and two anchors with a changing state baked in (red lips already painted, condensation). The five in `v4_release` were two baked-in states (a woman described as not wet in a shot where rain wets her, a landscape anchor with the evening tone in a shot that starts cold), one script continuity slip (an empty bottle in the script, a full bottle in the anchor), and two judge nitpicks (a calm sea against a running shot, a crack described as fine against a script line). The causes are now partly fixed: anchors may not describe changing states, empty hands or moving water. Judge noise and a script-level continuity problem remain. The numbers are not a stable signal at this sample size: the same code gave 5 (release), 4 (targeted3, 7 requests) and 2 (final).

### Findings

1. Rule compliance and references improved clearly and consistently across all V4 runs.
2. Films completed was 7 of 10 in the release run and 9 of 10 in the final run (V3 baseline 10 of 10): V3 continued with broken storyboards, V4 stops and asks. The one stop in the final run is a 30 s plan for a 45 s target (news), which needs more shots and is left to the user.
3. The LLM judge is noisy. Its count of crowded shots ranged from 21% to 47% of shots across V4 runs (baseline 62%), and first-frame and contradiction counts move the same way. The judge and the agents use the same model, so the judge is not independent of the work it grades.
4. Cost per evaluation run rose from about 120 to about 175 LLM calls (repairs and the storyboard reviewer).
5. Remaining issues in the final run: news plan 30 s vs 45 s; `change_outfit` fails in 1 of 8 conversations; the judge still flags 43 of 114 shots as crowded (not confirmed by a human).

## 3. Deviations from the spec

1. Script length is only checked on spoken text; total duration is enforced at the storyboard, where shots exist.
2. Some repairs are deterministic instead of a second model call: lines slightly too long for a shot lengthen the shot, a total within 40% of the target (shortening up to 40%) is rescaled, camera values outside the allowed lists are mapped, durations outside 2 to 15 s are clamped, a variant whose base anchor is missing is drawn on its own, and a prompt that names an anchor outside its shot adds that anchor to the shot. Each fix is listed in `project.auto_fixes` or the shot's `auto_fixes`.
3. Edit evaluation `change_action`: V4 draws the first frame before the action, so the check now requires a rewritten first-frame prompt instead of one naming the new action.
4. Open questions in the spec were decided as follows (Leo can change them): the proposed targets and caps were used as written; model video review is optional and off by default; crowded shots are sent back to the director automatically and anything left is reported.

## 4. M4 live generation (automated tool-call check, not a visual evaluation)

Goal per spec: prove that the tool calls succeed against the real models. Visual quality was not graded and nobody has reviewed the film's look yet.

| Item | Attempt 1 | Attempt 2 |
| :--- | :--- | :--- |
| Brief | 20 s narrated warm film, old man mends an umbrella for a girl | same |
| Settings | 720P, 16:9, bgm off, clip waits capped at 6 min, run killed at 15 min | same, 5 clip workers |
| Outcome | Aborted at about 7.5 min by me. The director planned 14 shots / 40 s for a 20 s target and the agent kept re-planning (2 min per loop) | Film made: 5 shots, 19.2 s |
| Wall time | about 450 s, no media beyond anchor images | 378 s (6.3 min) |
| Estimated spend | ¥0.8 | ¥9.01 (video ¥7.0, images ¥1.8) |
| Tool calls | write_script, design_anchors, run_production, plan_storyboard x2 | write_script, design_anchors, run_production: all done, 0 errors |
| API calls | 4 images | 23, all succeeded: 9 images (18 to 60 s each), 5 keyframe checks, 2 narration voices, 5 clips in one wave (wan3.0-video-prime x2 59 to 74 s, wan3.0-video x3 73 to 106 s), 2 ASR checks |

Spend figures come from the app's unit-price table (`qa.UNIT_COST_CNY`), not from the billing console, and the LLM token cost of the text stages is not included (under about ¥0.5). Check the DashScope console for the real amount. Not exercised by M4: spoken dialogue with lip-sync and planned end frames (no dialogue and no state-change shot in this story). Both were exercised live in V3. Verified against the raw record `reports/V4/m4_live_result.json` (run started 2026-12-06 12:07:54, brief `做一个20秒的暖心短片…`, `tool_errors: []`, 5 of 5 shots `done`, output 19.2 s, elapsed 378 s, spent ¥9.01 of the ¥40.00 cap). The film is `final_121402.mp4` in the throw-away project `_run/v4live/m4_1206_120754` (not committed).

Finding from attempt 1, fixed: the director had no shot budget, so short targets were over-planned (14 shots for 20 s). With the budget the same brief now plans 4 to 6 shots / 18 to 21 s in three mocked-media tries.

## 5. Tests

`pytest tests`: 133 passed on commit `ec6c976`; 145 passed after the contract extensions (12 new tests in `tests/test_contract_extensions.py`), run on a sandbox copy of the monorepo folder because the Windows job runner was not available. `python -m app.tools.scan_secrets`: 0 findings (sandbox copy, 3 locations). These are automated checks of rules and workflow. They say nothing about how the pictures and clips look.

## 6. Spend (evaluation)

Image, video and voice were mocked in the evaluation, so media cost was ¥0. LLM usage over all evaluation runs and the baseline was about 4 million input and 1 million output tokens. The price of qwen3.7-plus was not checked; at about ¥0.8 per million input and ¥2 per million output tokens this is roughly ¥5. M4 added the ¥9.01 estimate above.

## 7. Contract extensions I1 to I4 (offline, no paid calls)

Defined in `Shared/INTEGRATION_CONTRACT.md` section 5, all additive:

| ID | What changed | Where |
| :--- | :--- | :--- |
| I1 | `GET /api/projects/{pid}/traces` groups the trace files by stage: `initial_output`, `repair_attempts`, `final_output`, `passed_first_try`, plus `tool_calls` and `video_calls`. `?stage=` and `?detail=full` supported. Output is scrubbed again when served | `app/trace.py` (`view`), `app/main.py` |
| I2 | `POST /api/projects` accepts `media_mode` (`mock` or `real`, else 400), stored as `media_mode_override`. `Media`, the music step, the agent context and `GET /api/projects/{pid}` use the project mode; global settings are never changed. `/api/meta` version block adds `supports_project_media_mode: true` | `app/settings.py` (`project_media_mode`), `app/pipeline.py`, `app/agents/orchestrator.py`, `app/main.py`, `app/version.py`, `app/store.py` |
| I3 | `llm_usage` (`calls`, `input_tokens`, `output_tokens`) on the project, counted through a context scope around agent turns, text stages and render workers. Every request and edit item in `eval_<label>.json` has it | `app/llm.py` (`usage_scope`), `app/store.py`, `app/agents/crew.py`, `app/pipeline.py`, `app/tools/eval_workflow.py` |
| I4 | Edit items in `eval_<label>.json` carry `before_snapshot` and `after_snapshot` (settings, anchors, shot fields and statuses, asset paths relative to the project, output stale flag). The evaluation runner also creates its projects with `media_mode: mock` | `app/tools/eval_workflow.py` (`snapshot_view`) |

Also fixed: the workspace-level `.gitignore` ignores every `data/` folder, which silently excluded `app/data/style_presets.json` from the monorepo. `Video agent/.gitignore` now re-includes `app/data/`. The file is shown as untracked until it is committed.

Not covered by I3: LLM calls from a UI button outside an agent turn that are not text stages (for example a manual QA re-check). The old reports (`eval_baseline` to `eval_v4_final2`) do not have the new fields; they appear in reports produced from now on.

## 8. Open items and sign-off

1. Leo's spot review: **completed (24 of 30 acceptable, target ≥ 26/30)** — recorded in `reports/V4/spot_review.md`. Six shots flagged Not OK: `short_drama S09` (talking in hands-only extreme close-up), `short_drama S16` (unlisted character `顾寒` in prompt), `movie S10` (first frame shows smile instead of calm start state), `news S01` (video prompt drops title overlay), `creative S01` (video prompt contradicts falling end state), `creative S05` (first frame shows end-state mountain contour).
2. Visual review of the M4 film (optional, not part of the V4 targets).
3. Push: nothing from this work is committed or pushed. The `v4` branch of the old repository is not in the monorepo; Leo to decide where V4 is committed.
4. Known remaining issues: contradictions not at 0 (judge noise plus script continuity), `change_outfit` flaky, plans far below target length (news 30 s for 45 s) still stop and ask.

## 9. Spot review verdict (Leo)

24 of 30 acceptable on `v4_release` (target 26 of 30): not met. Rejected: `short_drama S09`, `short_drama S16`, `movie S10`, `news S01`, `creative S01`, `creative S05`. Per-shot verdicts are in `reports/V4/spot_review.md`. The fixes are in section 10; they have not been re-reviewed by Leo.

## 10. V4.0 final polish (offline, no paid calls)

Three fixes for the defect classes behind the six rejected shots (`app/validate.py`, `app/agents/crew.py`):

| Fix | Shots | Change |
| :--- | :--- | :--- |
| 1. Character outside the shot | short_drama S16 | A `【角色】` in any prompt that the shot's `characters` does not list is a hard rule failure (`prompt_ref_outside`, message names the shot's characters or "无" and asks to delete the mention). It goes through the one repair call and, if still there, blocks paid steps until the user accepts it. The automatic fix from the previous round now adds only props, never characters. Prompt rule added: a shot with no characters has no character anchor in its picture |
| 2. Lip-sync in a hands or object close-up | short_drama S09 | Prompt rule: a 特写/大特写 that shows only hands or objects writes no speaking, mouth shape, demeanour or expression; the line is a voice-over. Check `prompt_lipsync_no_face`: 特写/大特写, hands or a prop without a face in the first frame, and speaking or expression words in `video_prompt` |
| 3. Start state and change discipline | movie S10, creative S05, news S01, creative S01 | Prompt rules: the first frame is a still of `start_state` only, with no end-state outcome and no 逐渐/愈发/由…变为… wording; `video_prompt` must carry out the action and reach `end_state` and must not say the subject stays absolutely still when it moves or something appears. Checks: `prompt_first_frame_motion` (process words in `image_prompt`), `prompt_first_frame_result` (a smile or tears in the first frame that only the end state has; "保持微笑" is exempt), `prompt_video_static` (the subject is said not to move while the end state or action has movement; the camera standing still is allowed), `prompt_overlay_missing` (the end state adds a title, subtitle or logo and `video_prompt` never mentions it) |

Replay on the stored reports (rules only, no model calls): in Leo's 30-shot sample the new checks flag exactly the 6 rejected shots and none of the 24 accepted ones (this is now a unit test). Across all shots they flag 12 of 123 in `v4_release`, 13 of 114 in `v4_final2` and 9 of 92 in `v4_targeted3`. The extra flags outside the sample are mostly first frames that already show the end-state smile or tears, plus one more lip-sync shot on a hand holding a bottle (`mv S12`); these were read and look like real defects of the same kinds, but Leo has not reviewed them. Each flagged shot costs one extra prompt call in a real run.

Tests: 153 passed (145 before, 8 new in `tests/test_v4_text_stages.py`: one per rejected shot, one for valid shots that must not be flagged, one replay of the full sample; the old auto-add test now checks that characters are not added). `scan_secrets`: 0 findings. Both run on a sandbox copy of the folder because the Windows job runner is not available.

Not verified: whether the agents follow the new rules with the real model. That needs a new evaluation run (real LLM, mock media, about ¥2 to ¥3 of tokens, about 16 minutes) and a new spot review. Not changed: the pipeline still decides lip-sync driving from shot size and dialogue, so a hands-only close-up with a line could still be sent with driving audio at render time.
