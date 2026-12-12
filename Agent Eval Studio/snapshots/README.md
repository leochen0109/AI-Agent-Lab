# Agent Eval Studio — Portable Data Snapshots

This folder stores clean, sanitized, gzip-compressed SQLite snapshots (`0` API keys / secrets verified) so you can sync verified benchmark runs across machines without re-running paid LLM evaluations or committing live WAL files under `data/`.

## Update 2026-12-13 (V6.3, formal dataset v5) · restored automatically on first start

- `ldps_v63_realdata.db.gz` (about 0.69 MB): the live database after V6.3, integrity check ok, 0 keys by the `sk-` / `Bearer` / `AKIA` / `ghp_` scan, local user folders replaced by `<HOME>` (19 cells; paths under the repo made relative). It holds the formal version v5 (15 real samples relabelled with `rubric-video-v2`), 72 published tasks with their `tax-video-v1` categories, 19 real film runs including the derived ramen task, the annotations, AI reviews and the first human category label.
- `v6_excluded.json` and `video_taxonomy_tags.json`: side files the data line reads (films kept out of new versions, cached qwen4-max tags). They are copied into `data/` when missing.
- **A fresh clone needs no manual step**: `start.bat` / `start.sh` run `scripts/restore_snapshot.py` when `data/ldps.db` does not exist, which restores the newest `ldps_v*_realdata.db.gz`. The offline demo seed is only used when no snapshot is present. To replace an existing local database with the snapshot: stop Studio, then `python scripts/restore_snapshot.py --force` (the old file is kept as `data/ldps.db.before-restore`).
- Films are not in git. Records, rubrics, labels and datasets show without them; playing a film needs it in `Video agent/data/projects/<id>/render/`.

## Update 2026-12-12 (V6.2, formal dataset v4)

- `ldps_v62_realdata.db.gz` (about 0.55 MB): the live database after V6.1 and V6.2, integrity check ok, 0 keys by the `sk-` scan. Local absolute paths were made relative to the repo root (13 cells; the user folder reads `<HOME>`). It holds the formal version v4 `dv_26121239845a7a` (15 real samples: dev 10, val 4, hidden 1; 9 pass, 6 fail), the 71-task taxonomy tags, the 18 real film runs and the reviews. Hidden samples stay masked in the UI as before.
- `v6_formal_v4.jsonl`: the 14 public samples of v4 (dev + val, the hidden one is left out), one line each: task (title, prompt, category), Rubric and its criteria, the execution (project id, duration, cost, the path of its folder and preview under `Video agent/samples/v6_real_films/`), the label, the annotation and the review.
- Films: metadata and 480p previews are in `Video agent/samples/v6_real_films/`, full 1080p films are attachments of the GitHub Release `v6.2.0`.

Restore it the same way as below, with `ldps_v62_realdata.db.gz` in place of `ldps_v53_realdata.db.gz`. Film playback in the labeling page needs the full films in `Video agent/data/projects/<id>/render/`: download them from the release and put each one there as `final_restored.mp4`.

## Update 2026-12-08 (tax-v2, merged into Task samples)

What is in `ldps_v53_realdata.db.gz` (2.4 MB compressed, integrity check ok, 0 API keys or secrets by a pattern scan on `sk-`, `Bearer`, `AKIA`, `DASHSCOPE_API_KEY`). A fresh rebuild from the live database after the UI merge produced the same content, so the file was not re-committed.

- 18 level-3 sub-class nodes (`tx2_*` in `taxonomy_nodes`) and the `requirement_tags` table with all 75 video requirements tagged (0 need review, 0 calibrated by a person yet). Five non-video requirements are skipped on purpose.
- Tasks, Rubrics, dataset versions and the frozen Release v1 / Core-14 are unchanged (hash-checked before and after tagging). Hidden test samples stay masked and never appear in a labeling queue or an export.
- No local-creation noise to clean: 0 local-context executions and 0 stale records (mock project folders stay hidden on disk by default).

Where to look after a restore (there is no separate tax-v2 tab any more):

| Page | What it shows |
| --- | --- |
| `/taxonomy/` | tax-v1 coverage as grouped bars (empty sub-classes are the gaps), then the tax-v2 sub-class bars with a compact trait filter, the Chinese definition and boundary rules of the picked sub-class, real cases, and the requirement-to-Rubric case chain. |
| `/labeling/?tab=task` | One label card per Task sample: sub-class (grouped dropdown, 18 options), up to two secondary tags, traits in four rows (subject / audio / constraint / clarity), then difficulty, keep and ambiguity. The AI pre-label is shown in plain words. A reason is required when you change any of it. |
| `/labeling/` queue switch | Core-14 and Release v1 queues, a low-confidence (`needs_review`) first filter, skip (S) and keyboard shortcuts. The header shows the human agreement rate, which excludes auto-adopted `demo-seed` labels. |

Quick check after restoring: `/api/taxonomy/v2` should list 18 leaves with 75 primary tags in total, and `/api/labeling/tax2/agreement` should report `human: 0` until someone labels.

## Included Snapshot

- **`ldps_v53_realdata.db.gz`** (1.75 MB compressed, 2026-12-07): Video Agent data is 100% real. `scripts/purge_mock_data.py` removed the Video Agent mock data (106 mock executions of Mock V1 / V2 / V3 with their annotations, events, tool calls, artifact rows and 20 review items; the 3 mock benchmark runs on Video Agent Core; 4 mock-bound Stage 8 records; 2 Playground pipeline runs) and kept 214 real executions, Leo's 20 human reviews (12/12 hidden), 70 access logs, 31 shot reviews, the frozen Release v1 (`dsv_26120677929b0b`, approver Leon), the real Stage 8 record `imp_2612072e03dea0`, and the `coding_agent` demo (CODE-V1 / CODE-V2, shown only under the Coding Agent domain). The emptied Video Agent Core dataset was then dropped too (`--drop-dataset "Video Agent Core"`: its version, samples, 33 never-executed tasks with their rubrics and 19 requirements; the one task with a real run, the imported film 《最后的灯》, is kept). `backend/seed.py` still builds it for offline tests and demos. Mock agent definitions stay, so the offline Playground still works. Earlier history of this file: it supersedes `ldps_v52_release.db.gz` (still in git history) and contains everything below, plus:
  - A V5.3 closed-loop cycle on the real 54-task `WF-LIVE` run (`cyc_261207d3ee4e76`, built offline for $0): the improver read dev-split failures only and, because the agent is real, recorded a `proposed_patch` improvement (`imp_2612072e03dea0`: storyboard `crowded` + `total_off_target`, 5 dev tasks, 6 predicted fixes) for engineering to apply and a later `WF-LIVE` run to verify. Stage 8 now has a record bound to a real run.
  - Release v1 hidden review prepared (the "Prepare hidden review" step, no human verdict): each of the 12 hidden samples has a real `WF-LIVE` reference execution queued for a person. The hidden gate passes (12 of 54, 22%); freezing waits only for those 12 reviews and a named approver.
  - Human reviews and the freeze were done by Leo in the UI (commit 23ea2bb), never by a script.
  - Next steps on this data: `docs/release_v1_freeze_checklist.md` (the 12 hidden reviews and the freeze) and `scripts/verify_wf_live_subset.py` (paid 8-task `WF-LIVE` verification, judge pinned to `qwen-max`, linked to `imp_2612072e03dea0`).
  - The Guided Demo reads its evidence ids from this data (`GET /api/demo/evidence`), so every step lands on a real record after a restore.

Earlier content (kept in the new snapshot):

- **`ldps_v52_release.db.gz`** (2026-12-07)
  - Contains all V4 / V5.0 imported workflow milestones (`WF·baseline` → `WF·v5_0`), Coding Agent multi-domain demo, and the complete **54-task `WF-LIVE` Release v1 benchmark** (`bench_26120661cc81b8`: 54/54 project-level mock media, `66.7%` overall success, `91.6%` avg quality, `9/10 (90%)` live Contract I5 edits, `391/400 (97.75%)` clean shots, `0` unknown refs; success by split dev `61.3%` / val `81.8%` / hidden `66.7%`).
  - The stored text-judge replies were re-parsed offline with the current parser ($0, no model call: stray `[` debris, stringified arrays, "没有冲突" confirmations, field-name noise, prompt-timing remarks and bare anchor names are no longer read as problems). Re-scored annotations were appended (the earlier ones are kept), and the run's results and metrics were refreshed. Report: `docs/v52_release_54_report.md`.
  - The `coding_agent` demo is included (5 fixture tasks, `CODE-V1` 0% → `CODE-V2` 100%, both pinned as milestones, 1 verified improvement), built offline with the same steps as `backend/seed.py`; the Release v1 run is pinned too, so "Milestones only" shows it. 0 secrets.

## Default Focus (2026-12-08 Studio cleanup)

The UI opens on the active frozen release, **Release v1** (`dsv_26120677929b0b`, Frozen, 54 tasks), and shows readable release names (`Video Agent v5.2` for `WF·c392dc`; the exact label and build stay in the tooltip). Legacy V4 records (the `V4 workflow fixtures` dataset, the imported V4 reports `WF·baseline` … `WF·v5_0`, the builds `WF·6fa2d4` / `WF·6063b6` / `WF·b0fa71` and the film run) are **not deleted**: they sit behind the collapsed **Legacy V4** toggle on `/`, `/benchmarks`, `/datasets`, `/reviews` and `/workflow` (`?legacy=1`). The data in this snapshot is unchanged by the cleanup: it is display and scope only (`GET /api/focus`, `GET /api/overview?scope=release`).

**2026-12-08 verification run added** (`scripts/verify_wf_live_subset.py --yes`): `bench_26120894c0a326`, `WF-LIVE verify 03dea0 · Release v1 (8 tasks: 5 dev failed + 3 val)`, agent `WF·5ffef2` = Video Agent v5.3 · build 5ffef2 (an intermediate v5.3 build: `5.3.0+5ffef240`, monorepo `7f13a90`, `qwen4-max`, project-level mock media), judge pinned to `text:qwen-max:pdcadd09c` (same as the v5.2 baseline), linked to `imp_2612072e03dea0` (status `verified`, gate `regressions_detected`). Same 8 tasks: **1/8 → 2/8** (12.5% → 25%): fixed `task_26120662400794` and `task_2612068d031a94` (dev; the second one's text-judge call had not returned during the run and was completed afterwards with one `qwen-max` call, pass 0.97, an AI verdict, not a human review), newly regressed `task_26120602784faf` (val guard, first failing stage Anchors), 5 still failing (Storyboard). Average quality on the 8 tasks 0.803 → 0.827, storyboard stage 50%. The Stage 8 record's stored outcome was computed at link time (before that judge call) and still lists 1 fixed; re-linking the run refreshes it. About 15 model calls, 45k input and 17k output tokens per task, median about 3.5 min per task. Everything above is kept; 0 secrets.

## Core-14 Standard Subset and Version Trend (2026-12-08)

**Core-14** (`backend/services/subsets.py`) is the standard quick-regression set: 14 of Release v1's 42 dev + val tasks (11 dev, 3 val; hidden never included), picked by a fixed rule before any result was looked at: one task per category, edge_case 2, edit 2 dev + 1 val, order `sha256(task_id + "core-v1")`. Runs on Core-14 are a task subset of the same frozen version (`dsv_26120677929b0b`), so splits, rubrics and references are Release v1's. Trends group runs by dataset version **and** task subset, so a 54-task run, the 8-task verification and Core-14 runs never share a line.

| Version | Set | Source | Success | Avg quality | Storyboard stage |
|---|---|---|---|---|---|
| Mock V1 / V2 / V3 | Core-14 | **MOCK** deterministic simulator (`scripts/build_core14.py`, $0); the real V1-V3 builds predate the monorepo and were never scored | 7.1% / 28.6% / 28.6% | 0.479 / 0.788 / 0.714 | – |
| V4 baseline → run 1 → run 2 → release → final polish → v5.0 | V4 workflow fixtures (18) | real, imported from the agent's own reports | 11.1% → 33.3% → 38.9% → 72.2% → 55.6% → 77.8% | 0.523 → 0.965 | – |
| v5.2 (`WF·c392dc`) | Release v1 (54) | real WF-LIVE `bench_26120661cc81b8` | 66.7% | 0.916 | 76.2% |
| v5.2 (`WF·c392dc`) | Core-14 | sliced from the 54-task run (`bench_261208d0afe1e9`, same executions, no new run) | 71.4% (10/14) | 0.926 | 63.6% |
| v5.3 · build 0b9716 (round 1) | Core-14 | real WF-LIVE `bench_261208c9d52f33`, before the round-1 fixes | 57.1% (8/14) | 0.850 | 45.5% |
| **v5.3** (`WF·c0fd59`, `5.3.0+c0fd59bc`, monorepo `f704539`) | Core-14 | real WF-LIVE `bench_2612081eb2279d` (pinned milestone) | **92.9% (13/14)** | **0.972** | **100%** |

v5.3 vs v5.2 on Core-14, task by task: 3 fixed (`task_26120662400794`, `task_261206a56fa2bf`, `task_261206c44f271e`), 0 regressed, 1 still failing (`task_261206a5b0e82c`, semantic storyboard; it failed for v5.2 too); every stage pass rate 100% (v5.2: storyboard 63.6%), hard pass 100%, dev 90.9% / val 100%. Judge pinned to `text:qwen-max:pdcadd09c` for every Video Agent row above Core-14 and Release v1. Two of the 14 text-judge calls did not return during the run; they were completed afterwards with the same judge version (AI verdicts, both pass; without them the run read 11/14). Round-1 fixes (dev evidence only, generic, no task-specific code): a script that came back as a bare scene list now gets its title from the brief instead of stopping the one-turn run; storyboard and voice track use one speech-time figure (`validate.speech_s`), and the mock voice no longer times English lines by letters. The mock-voice change also changes how long mocked lines are in WF-LIVE runs, so v5.2 (old mock voice) and v5.3 were scored under slightly different mock media timing.

## One-Line Restore (Before Starting Eval Studio)

> Stop `Agent Eval Studio` first if it is running, then run the command from the `Agent Eval Studio/` directory.

**Windows (PowerShell):**
```powershell
New-Item -ItemType Directory -Force data | Out-Null; Remove-Item data\ldps.db-wal, data\ldps.db-shm -ErrorAction SilentlyContinue; .\.venv\Scripts\python.exe -c "import gzip, shutil; shutil.copyfileobj(gzip.open('snapshots/ldps_v53_realdata.db.gz','rb'), open('data/ldps.db','wb'))"
```

**macOS / Linux (Bash):**
```bash
mkdir -p data && rm -f data/ldps.db-wal data/ldps.db-shm && gunzip -c snapshots/ldps_v53_realdata.db.gz > data/ldps.db
```

Then start the server normally (`start.bat` / `./start.sh`) and open http://127.0.0.1:8790.

## Demo-Ready Presets (2026-12-08)

`ldps_v53_realdata.db.gz` was re-exported (about 2.5 MB, `0` secrets by the `sk-[A-Za-z0-9]{16,}` scan, integrity check ok) with presets built offline for $0 by `python -m backend.services.demo_seed` (idempotent, additive, no paid call). Nothing that existed was changed: the 12/12 hidden reviews (20 human reviews, all confirm), access logs, the frozen Release v1, the baseline `bench_26120661cc81b8` and `imp_2612072e03dea0` are as before.

- **/models/**: a text evaluation in local mode (Core-5): `qwen4-max` is **real**, sliced from the Core-14 v5.3 run (`bench_2612081eb2279d`); `qwen-max` and `qwen3.8-flash` are **local simulations** (mock workflow with demo presets, marked "Local simulation"). Real and simulated columns are never compared; badges are given within one source only. Also an Omni evaluation (`qwen3.8-omni-flash` vs `qwen3.5-omni-plus`, Omni-5, 5 synthetic image / audio items with known answers), fully simulated and marked. Omni results live in `model_evals.data` (role `omni`). The Omni probe shows "not probed" until someone runs it once.
- **/labeling/**: 40 labels with source `demo-seed` (10 Core-14 task labels, 30 stage-quality labels): the AI pre-label adopted automatically, not human labels. They show as "AI pre-label (auto-adopted)" and are excluded from the human agreement rate; the page also shows the hidden-set review agreement 20/20.
- **/improvements/**: iteration 2 of cycle `cyc_261207d3ee4e76`, an engineering iteration (not the auto-improver): v5.2 to v5.3 on Core-14, 71.4% to 92.9%, 0 regressions, gate `safe_to_release`, status `promoted`. Iteration 1 (8-task exploration) is shown as a small sample.
- **/benchmarks/**: cost estimates backfilled (`cost_per_task_est_usd` and `cost_basis`, tokens x `qwen4-max` estimated price; runs without token data stay "unknown", not $0), and the two debug rounds (`bench_26120894c0a326`, `bench_261208c9d52f33`) are marked `debug_round` and folded by default.

Live evaluations are never started by the snapshot or by a test: they need a configured Bailian key, show an estimate and wait for explicit confirmation in the page.
