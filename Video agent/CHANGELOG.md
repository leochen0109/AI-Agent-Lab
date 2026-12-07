# Changelog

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
