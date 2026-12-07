# Agent Eval Studio — Portable Data Snapshots

This folder stores clean, sanitized, gzip-compressed SQLite snapshots (`0` API keys / secrets verified) so you can sync verified benchmark runs across machines without re-running paid LLM evaluations or committing live WAL files under `data/`.

## Included Snapshot

- **`ldps_v52_release.db.gz`** (1.9 MB compressed / 13.8 MB uncompressed, 2026-12-07)
  - Contains all V4 / V5.0 imported workflow milestones (`WF·baseline` → `WF·v5_0`), Coding Agent multi-domain demo, and the complete **54-task `WF-LIVE` Release v1 benchmark** (`bench_26120661cc81b8`: 54/54 project-level mock media, `66.7%` overall success, `91.6%` avg quality, `9/10 (90%)` live Contract I5 edits, `391/400 (97.75%)` clean shots, `0` unknown refs; success by split dev `61.3%` / val `81.8%` / hidden `66.7%`).
  - The stored text-judge replies were re-parsed offline with the current parser ($0, no model call: stray `[` debris, stringified arrays, "没有冲突" confirmations, field-name noise, prompt-timing remarks and bare anchor names are no longer read as problems). Re-scored annotations were appended (the earlier ones are kept), and the run's results and metrics were refreshed. Report: `docs/v52_release_54_report.md`.
  - The `coding_agent` demo is included (5 fixture tasks, `CODE-V1` 0% → `CODE-V2` 100%, both pinned as milestones, 1 verified improvement), built offline with the same steps as `backend/seed.py`; the Release v1 run is pinned too, so "Milestones only" shows it. 0 secrets.

## One-Line Restore (Before Starting Eval Studio)

> Stop `Agent Eval Studio` first if it is running, then run the command from the `Agent Eval Studio/` directory.

**Windows (PowerShell):**
```powershell
New-Item -ItemType Directory -Force data | Out-Null; Remove-Item data\ldps.db-wal, data\ldps.db-shm -ErrorAction SilentlyContinue; .\.venv\Scripts\python.exe -c "import gzip, shutil; shutil.copyfileobj(gzip.open('snapshots/ldps_v52_release.db.gz','rb'), open('data/ldps.db','wb'))"
```

**macOS / Linux (Bash):**
```bash
mkdir -p data && rm -f data/ldps.db-wal data/ldps.db-shm && gunzip -c snapshots/ldps_v52_release.db.gz > data/ldps.db
```

Then start the server normally (`start.bat` / `./start.sh`) and open http://127.0.0.1:8790.
