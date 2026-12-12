<div align="center">

# Wanjing Agent · Local

**Chat-driven multi-agent AI video creation: one sentence → script → anchors → storyboard → voice → final cut**

An unofficial local replica of the Agent mode of Alibaba Cloud's WonderClip (万镜一刻), built on Alibaba Cloud Model Studio (DashScope): Qwen + Wan 2.7 + Qwen3-TTS.

[中文](README.md) · [English](README_EN.md) · Version 6.3.0 · [AI-Agent-Lab](https://github.com/leochen0109/AI-Agent-Lab)

</div>

> Unofficial open-source project, not affiliated with Alibaba Cloud or WonderClip. Bring your own DashScope API key.

> **V6 note.** Since V6 the agent uses qwen4-max, qwen-image-3.0-pro, happywan-prime (native audio, no dubbing or lip-sync step) and qwen3.8-omni-flash. Scripts are split into 5-45 s segments generated in one call each, with 1-6 s shots that state start and end states. V6.3 adds checks that every mentioned subject has its reference image, explicit requirements are met and duration fits; each segment is reviewed after generation and retried once. The Chinese [README](README.md) is current; the feature list below describes V5.

![home](docs/images/home.png)

## Features

- **Create by chatting.** A producer agent talks with you and dispatches a screenwriter, anchor designer, director, prompt engineer, camera, voice actor, editor and an optional QA agent through function calling. Script, anchors, storyboard and film update live in the right-hand panel.
- **Anchors keep characters consistent.** Characters, scenes and props get reference sheets (turnarounds, empty plates, product shots). Every shot is generated with the relevant sheets as reference images (up to 9). Upload your own photo or product image and lock it.
- **Editable storyboard.** Shot size, angle, camera move, duration, dialogue, narration, cast, transition and prompts per shot; regenerate any single shot; switch between versions.
- **Lip-synced dialogue.** Each character has a voice; lines are voiced with Qwen3-TTS and used as driving audio for Wan 2.7 image-to-video.
- **Automatic editing.** Concatenation, mixing, timed subtitles (plus SRT), background music, fades → MP4.
- **Targeted revisions.** "Make shot 3 a close-up" only re-renders shot 3 and re-assembles.
- **9 skills, 20+ styles, a free animatic mode, a mock mode without keys, an asset library.**
- **Lightweight.** Pure Python + vanilla JS, ffmpeg bundled via imageio-ffmpeg, one-click start on Windows.

## Quick start

```bash
git clone https://github.com/leochen0109/AI-Agent-Lab.git
cd "AI-Agent-Lab/Video agent"
# Windows: double-click start.bat (or demo.bat for an offline demo)
./start.sh          # macOS / Linux
./demo.sh           # offline demo, no key needed
```

Open http://127.0.0.1:8765 → **设置 (Settings)** → paste your DashScope API key → **测试连接 (Test)**. Then type an idea on the home page, e.g. `/电影创作 a fox spirit lends an umbrella on a rainy night`.

The agent brain can be any OpenAI-compatible endpoint with function calling (DeepSeek, OpenAI, LM Studio, …): set LLM Base URL / Key / Model in Settings.

## Workflow quality (V4 to V5.2.2)

The project is accountable for the workflow from request to tool call, not for how a random video generation turns out.

- **Stage traces (W1):** every text stage records model, prompt version, input, raw output, validation and repair under `data/projects/<id>/traces/` (keys scrubbed), also served by `GET /api/projects/{pid}/traces`.
- **Deterministic validators with one repair (W2, W3, W9):** `app/validate.py` checks script, anchors, storyboard and prompts. Failures go back to the same agent once; remaining hard issues stop the run before any paid step until the user accepts them.
- **Deterministic auto-repair:** durations, enum values, total length (trimming visual slack, never spoken time, then dropping silent b-roll), speakers and cast, and anchor names aligned with script speakers. Recorded in `auto_fixes`.
- **Start/end states and state variants (W4, W5, V5-1):** shots carry `start_state` / `end_state`, state changes get planned end frames, and visibly different states (outfit, wet/dry, day/night, storm/calm) become `Base(state)` variant anchors.
- **Edit consistency (W6, V5-3):** an edit marks only the affected prompts, frames, voices, clips and film stale; a voice-only edit does not redraw pictures.
- **Tool-call checks (W7, W8, V5-4):** schema-checked tool arguments, capability checks before paid video calls, one video attempt per shot, voice-over instead of lip-sync on hands-only or object-only close-ups.
- **Boundary requests (V5.2):** content-free requests get 2 to 3 questions first; 1 to 2 shots for films of 6 s or less; conflicting aspect ratios are resolved explicitly; English briefs work.
- **Agent Eval Studio integration, contract I1 to I5:** stage traces, per-project mock media, per-project `llm_usage`, before/after edit snapshots and mock-only seeded projects. See [`../Shared/INTEGRATION_CONTRACT.md`](../Shared/INTEGRATION_CONTRACT.md).

## Docs

- [Architecture](docs/ARCHITECTURE.md): agents, consistency, data model, fault tolerance
- [HTTP API](docs/API.md): drive the agent from scripts
- [Customization](docs/CUSTOMIZATION.md): add skills, styles, providers, tools

## Development

```bash
pip install -r requirements-dev.txt
pytest -q                          # 197 offline tests
python -m app.tools.scan_secrets   # must report 0 finding(s) before pushing
```

`.github/workflows/ci.yml` in this folder dates from the standalone repository. In the AI-Agent-Lab monorepo GitHub only runs workflows from the repository root, so it does not run automatically; run the two commands above locally.

## Companion: agent evaluation platform

[`../Agent Eval Studio/`](../Agent%20Eval%20Studio/) is the sibling general-purpose evaluation platform. It drives this agent live over HTTP (contract I1 to I5) with mock media, or imports `reports/V4/eval_*.json`, and scores the workflow with its own deterministic rules and text judge, plus human spot review, version comparison, failure analysis and regression detection. This agent's self-checks are reference only. Start it with `start.bat` in that folder and open http://127.0.0.1:8790. Its specifications are in its `docs/`.

This agent's current specification is [`docs/V5.2_Spec.md`](docs/V5.2_Spec.md), built on [`V5.1`](docs/V5.1_Spec.md), [`V5.0`](docs/V5.0_Spec.md) and [`V4`](docs/V4_Spec.md); earlier V2 and V3 specifications are kept in `docs/`.

## Acknowledgements

[alibaba/lumenx](https://github.com/alibaba/lumenx) (MIT) for DashScope request formats and style presets; [HKUDS/ViMax](https://github.com/HKUDS/ViMax) (MIT) for the multi-agent decomposition. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## License

[MIT](LICENSE) © 2026 Leo Chen
