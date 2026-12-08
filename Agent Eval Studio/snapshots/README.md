# Agent Eval Studio — Portable Data Snapshots

This folder stores clean, sanitized, gzip-compressed SQLite snapshots (`0` API keys / secrets verified) so you can sync verified benchmark runs across machines without re-running paid LLM evaluations or committing live WAL files under `data/`.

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

**2026-12-08 verification run added** (`scripts/verify_wf_live_subset.py --yes`): `bench_26120894c0a326`, `WF-LIVE verify 03dea0 · Release v1 (8 tasks: 5 dev failed + 3 val)`, agent `WF·5ffef2` = **Video Agent v5.3** (`5.3.0+5ffef240`, monorepo `7f13a90`, `qwen4-max`, project-level mock media), judge pinned to `text:qwen-max:pdcadd09c` (same as the v5.2 baseline), linked to `imp_2612072e03dea0` (status `verified`, gate `regressions_detected`). Same 8 tasks: **1/8 → 2/8** (12.5% → 25%): fixed `task_26120662400794` and `task_2612068d031a94` (dev; the second one's text-judge call had not returned during the run and was completed afterwards with one `qwen-max` call, pass 0.97, an AI verdict, not a human review), newly regressed `task_26120602784faf` (val guard, first failing stage Anchors), 5 still failing (Storyboard). Average quality on the 8 tasks 0.803 → 0.827, storyboard stage 50%. The Stage 8 record's stored outcome was computed at link time (before that judge call) and still lists 1 fixed; re-linking the run refreshes it. About 15 model calls, 45k input and 17k output tokens per task, median about 3.5 min per task. Everything above is kept; 0 secrets.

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
