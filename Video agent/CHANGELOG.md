# Changelog

## Unreleased (2026-12-13)
- Native HappyWan storyboards now use [physics-p0-v1](docs/Physics_P0.md) for spatial continuity, shot-level contact and material constraints, risk-specific checklists and five advisory checks. Unmarked legacy prompts retain their original text.

## 6.1.0 closing fixes (2026-12-12 afternoon, after the paid runs)
- Anchor pictures that failed only because the image API was rate limited (Throttling / HTTP 429) are drawn again before the
  storyboard and the film: up to six extra rounds, one picture at a time, waiting 15, 30, 60, 90, 120 and 180 s
  (`pipeline.RATE_LIMIT_WAITS`, `is_rate_limited`). Any other failure still goes to the user. In the reruns, N01 hit 429 seven
  times and ended with all 9 pictures.
- A stage repair that returned an empty list (no scenes, no shots) no longer replaces a real answer just because an empty answer
  breaks no rule; a script or storyboard that stays empty is an error (`crew._items`, `_MUST_HAVE`). Found by the real text-stage
  eval (a 大梁年间 brief came back as an unrelated story); the rerun of the eval passed 5 of 6 (was 2 of 6).
- Project list: a save that changes nothing is skipped, so start-up housekeeping no longer stamps every project with the server
  start time ("全都是 54 分钟前"); a finished project shows 出片于 … from `output.made_at`.

## 6.1.0 (2026-12-12): V6 Rev 4, 产品优化方案 S1-S5 (../V6_Spec.md)
- S1: four core models only (qwen4-max, qwen-image-3.0-pro, happywan-prime, qwen3.8-omni-flash). TTS, AI music and post
  lip-sync provider calls are removed; `Media.tts` / `Media.music` refuse in real mode, `timing.asr_words` no longer calls ASR,
  music is never generated (an earlier AI score of a classic project is still reused). The wan2.7-image-pro fallback is removed
  after the multi-reference test on Leo's key. `state_confirm_models` is two core models (qwen4-max, qwen3.8-omni-flash).
- S2: `app/agents/craft.py` holds the rules distilled from screenwriting-skills (script), clipshot (storyboard, text half) and the
  HappyWan prompt guide (happywan-pe). The director writes one event per shot with `start_state`, `end_state`, `action_count`,
  `intent`, `tone`, and a `beat` per segment; new hard rules `shot_multi_event`, `shot_state_missing`, review notes
  `review_state_static`, `review_slop`. `compose_prompt` follows overview -> @图N reference binding (只参考X，不参考Y) ->
  global setting -> shot lines (lines in 「」, sound effects in { }) -> sound bed -> short negatives; it no longer writes 电影感.
  New `app/tools/eval_text_stage.py` (six fixed briefs, offline and real modes, report under reports/V6/).
- S3: segments 5-45 s per call (default 10 s), up to about one cut per 3 s.
- Storyboard page shows each shot's start / end state and line tone, and each segment's core event.

## Unreleased (2026-12-08): V5.4 polish, from the real run of 《霸总误把女主当成小偷》
- Reports to Agent Eval Studio: when a film is made, QA stops a run or a run fails, `app/studio_report.py` posts the project id
  to Studio (`/api/local-creations/report`, 3 s timeout, fire and forget, silent if Studio is off). Studio reads the project from
  disk, so hand-made projects reach its failure analysis and shot spot queue. Settings: `studio_report` (default on), `studio_url`.
- Dialogue shots always get a voice or the film is blocked. `synth_voices` retries each TTS line 3 times, rejects an empty
  .wav and records a failed line on the shot (`status.audio == "failed"`). `assemble` retries the missing lines once more, then
  refuses ("对白镜头 S02 没有配音（配音 8/11）"). `allow_silent_assemble` (default off) lets a film go out anyway; dialogue is
  then not burned in as a subtitle, because subtitles only follow real speech. `output.voice` and the tool results carry the real
  counts (`{dialogue_shots, voiced, missing, summary}`), so the reply can no longer say "配音完毕" over a gap. Mock voices are
  silent files of the right length, so mock runs are never blocked.
- Storyboard cards: the speaker box follows `dialogue` (a speaker that is not an anchor name, or none, no longer shows
  "无台词"). The QA page counts everything that needs a look (storyboard checks, shots without voice, unresolved gate keys,
  stale stages) through one `attention()` function, so it cannot show 0 while the storyboard warns.
- Key beats: script action lines with a 【...】 marker other than 【镜头N·Ns】 (e.g. 【闪回0.5秒】) must reach the storyboard.
  The director is told the list, `validate.check_beats` flags a dropped one (hard when coverage applies, a review note
  otherwise), `_prune_silent` never removes a shot that carries one, and a beat under 2 s is merged into a neighbour's action.
- New switches (app/v54.py), all defaulting to today's behaviour: `r2v_policy` (off | smart: multi-character or
  character + prop shots use up to 9 reference images, lip-sync shots keep i2v), `kf2v_policy` (always | smart | off:
  smart skips the planned end frame for several state changes, under 3 s, or no real change), `video_qa_mode` (off | spot |
  full: spot checks only dialogue and constrained-prop shots, at most 2 attempts, under the run cap), `prop_constraints`
  (on: a prop's "never drawn as" rules are added to its anchor prompt, the keyframe prompt and the negative prompt; derived for
  half pieces and phones, or set `constraints` on the anchor; a soft `review_prop_conflict` flags a shot prompt that contradicts one).
- Not changed: the HappyWan lip-sync path (post `videoretalk`). Native `driving_audio` on happywan is still unverified and needs a
  paid probe that Leo has to approve.

## Unreleased (2026-12-08): Release v1 verification follow-up (bench_26120894c0a326, dev split only)
- Voices no longer push a film over its length budget: a recorded line longer than the 4-chars-per-second estimate
  still lengthens its shot, and `pipeline.refit_after_voice` now gives that overflow back from picture slack (one
  second at a time from the shot with the most slack above its voice floor) down to target +15%. Lines are never cut,
  no shot is deleted, a shot with a generated video is never shortened, and projects without a target length or the
  demo story are left alone. Seen on the dev split: 45 s planned at 49 s ended at 53 s, 15 s planned at 17 s at 18 s.
- The storyboard reviewer's "two state changes" note now asks to drop the minor change first (text, buttons and logos
  can already be there in the first frame) and to split only when both are needed, matching the director rule;
  "请拆分" made the repair split shots instead.

## Unreleased (2026-12-08): HappyWan video models
- `happywan-prime` and `happywan` (verified live on the project key on 2026-12-08) are in the video catalogue and are
  the SOTA defaults: `video_model = "happywan-prime"`, `video_fallback_model = "happywan"`. `wan3.0-video-prime`,
  `wan3.0-video` and the Wan 2.7 models stay selectable. `allow_model_fallback` stays off.
- `happywan*` uses the `input.media` protocol (first_frame / last_frame / reference_image), like `wan2.7`, `wan3` and
  `happyhorse`.
- Dialogue on a HappyWan model goes through post lip-sync, as on Wan 3.0 (driving_audio next to a first frame is not
  verified on HappyWan yet).
- The capability probe recommends `happywan-prime` (fallback `happywan`) when the key has them; the model comparison
  offers HappyWan pairs.

## Unreleased: Release v1 dev-split failure patterns (imp_2612072e03dea0)
- Ask-first is enforced, not only hinted: when neither the turn nor the stored brief has a subject, production tools
  are refused for that turn and the turn always ends on a question (zh / en fallback if the model did not ask).
- Storyboard: the director and reviewer use one definition of a state change (open/close, wear, take/put, posture,
  position, expression, text/Logo appearing, environment change). Over one change: drop the minor one first, split
  only when both are needed (short films: drop). Lines get their time first, wordless shots take what is left.
- New non-blocking `review_state_changes` note when an action names two kinds of change; it drives the one repair pass.
- `_prune_silent` last resort: when no fully silent shot is left, wordless shots that only carry a state change are
  dropped to bring a short film back within +15% (never spoken shots, at least two shots kept).
- Prompt engineer: video_prompt keeps to the shot's beats and its one change; no appended 随后/然后 steps.

## Unreleased: Omni models as llm_model / vl_model
- `llm.chat` streams any model whose name contains "omni" (DashScope rejects non-streaming calls for them): no
  `response_format` or `enable_thinking`, JSON mode becomes a system-prompt instruction, chunks and usage are folded
  into the usual reply shape. `stream_options` is dropped on a rejection, on the same model.
- Strict mode is unchanged: the selected Omni model is the only one called unless `allow_model_fallback` is on.
- `qwen3.5-omni-plus` and `qwen3.8-omni-flash` are selectable under LLM and VL (tag Omni). `qwen4-max` stays the SOTA default.

## Unreleased: bug-ledger fixes
- BUG-04: the ask-first gate now looks at the project's stored brief as well as the current turn, and the model is
  shown the brief. A first turn that is only an instruction ("生成", "make it, 20s") on a project that has a subject
  goes straight to production; a request with no subject anywhere still gets the questions.
- OBS-07: delivered TTS WAV files get a real RIFF/data length (the streaming placeholder read as 44739 s for a 3.7 s
  line). `media.wav_duration` is unchanged.
- OBS-08: `output.source_resolution` (measured on the AI-generated clips) and `output.upscaled` next to the existing
  `resolution` (the final film). The film tab shows "生成 … → 成片 …".

## Unreleased (2026-12-07): SOTA model presets
- Defaults moved to the models verified on 2026-12-07: `qwen4-max` (LLM and VL), `wan2.7-image-pro`,
  `wan3.0-video-prime` (fallback `wan3.0-video`), `qwen3-tts-flash`, `videoretalk`, `qwen-audio-3.1-asr-flash`,
  `qwen-audio-3.1-tts-next`, `qwen3.5-omni-plus`. `allow_model_fallback` stays off.
- Fix: the old TTS default `qwen3-tts-instruct-flash` returns HTTP 404. It is no longer a default and is flagged in
  the model warnings. TTS no longer switches to it on its own.
- New: `GET /api/models/available` (curated per-domain lists, optional live DashScope ids with `?live=1`) and
  `POST /api/settings/apply-sota` (model names only; keys and other settings are kept).
- New: Settings shows the active models with SOTA / experimental badges and an "Apply SOTA Defaults" button.
- Fix: a 400 saying `enable_thinking` must be true is retried once on the same model.

## 0.2.0 (2026-12-05) — verified end to end against live DashScope (Beijing)
- Fix: Wan 2.7 / 3.0 image-to-video and reference-to-video now use the `input.media` protocol
  (`first_frame`, `driving_audio`, `reference_image`); the old `img_url` / `reference_image_urls`
  fields were rejected with `Field required: input.media`.
- Fix: Qwen3-TTS returns streaming WAVs with a placeholder length header; durations are now derived
  from the file size (was reporting 44,739 s for a 3 s line).
- Fix: the final film's video track could end early (frozen picture under full-length audio) when a
  clip's requested length was a fraction of a frame longer than its source. Clips are now frame-exact,
  crossfade offsets use measured lengths, and every render is verified stream-by-stream.
- New: real transitions in the final cut (叠化 crossfade, 淡入/淡出/黑场 dip-to-black, 闪白, 划像).
- New: 1080p high-quality render (CRF 18, configurable) and an auto-generated ambient score when no BGM is uploaded.
- New UI: live production stage tracker, per-shot generation spinners, a 素材 tab listing every generated
  asset with preview/download, Markdown rendering of agent replies, responsive layout.

## 0.1.0 (2026-12-05)
- First public release.
- Agent mode: producer agent with 19 function-calling tools; screenwriter, anchor designer, director, prompt engineer, QA (vision) sub-agents.
- Anchors (主体) with character sheets / scene plates / prop shots, uploads, locking, per-character voices, asset library.
- Storyboard editing, per-shot regeneration with version history.
- DashScope providers: Wan 2.7 Image (multi-reference), Wan 2.7 I2V with TTS-driven lip-sync, R2V, HappyHorse, Qwen3-TTS.
- Free mock / animatic mode and an offline `--demo` mode.
- ffmpeg assembly with timed subtitles, SRT export, BGM.
- Windows `start.bat`, macOS/Linux `start.sh`, tests and CI.
