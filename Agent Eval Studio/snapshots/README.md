# Agent Eval Studio — Portable Data Snapshots

This folder stores clean, sanitized, gzip-compressed SQLite snapshots (`0` API keys / secrets verified) so you can sync verified benchmark runs across machines without re-running paid LLM evaluations or committing live WAL files under `data/`.

## Included Snapshot

- **`ldps_v52_release.db.gz`** (1.8 MB compressed / 13.1 MB uncompressed, 2026-12-07)
  - Contains all V4 / V5.0 imported workflow milestones (`WF·baseline` → `WF·v5_0`), Coding Agent multi-domain demo, and the complete **54-task `WF-LIVE` Release v1 benchmark** (`bench_26120661cc81b8`: 54/54 project-level mock media, `51.9%` overall success, `86.3%` avg quality, `9/10 (90%)` live Contract I5 edits, `391/400 (97.75%)` clean shots, `0` unknown refs, `hidden 50.0%` balanced with `dev/val`).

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
