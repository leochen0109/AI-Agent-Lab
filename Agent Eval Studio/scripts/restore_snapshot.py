"""Restore the latest data snapshot into data/ on a fresh checkout (V6.3).

    python scripts/restore_snapshot.py            # only when data/ldps.db does not exist yet
    python scripts/restore_snapshot.py --force    # replace data/ldps.db (the old file is kept as data/ldps.db.before-restore)

start.bat / start.sh call it before the first start, so a clone from GitHub opens with the real Studio data instead of the
offline demo seed. The snapshot is sanitized: 0 API keys, local user folders replaced by <HOME>. Side files the data line
reads (the film exclusion list and the cached model tags) are copied next to the database when they are missing.
Exit code 0 when restored or nothing to do, 2 when there is no snapshot (the caller then seeds demo data).
"""
from __future__ import annotations

import gzip
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SNAP = ROOT / "snapshots"
DATA = ROOT / "data"
SIDE = ("v6_excluded.json", "video_taxonomy_tags.json")


def latest() -> Path | None:
    snaps = sorted(SNAP.glob("ldps_v*_realdata.db.gz"), key=lambda p: int(p.name[6:].split("_")[0]))
    return snaps[-1] if snaps else None


def main(force: bool = False) -> int:
    db = DATA / "ldps.db"
    if db.exists() and not force:
        print(f"[LDPS] {db.relative_to(ROOT)} exists, nothing restored")
        return 0
    src = latest()
    if src is None:
        print("[LDPS] no snapshot in snapshots/")
        return 2
    DATA.mkdir(parents=True, exist_ok=True)
    if db.exists():
        shutil.copy2(db, DATA / "ldps.db.before-restore")
    for extra in ("ldps.db-wal", "ldps.db-shm"):
        (DATA / extra).unlink(missing_ok=True)
    tmp = DATA / "ldps.db.restoring"
    with gzip.open(src, "rb") as f, open(tmp, "wb") as g:
        shutil.copyfileobj(f, g)
    with sqlite3.connect(tmp) as c:
        ok = c.execute("pragma integrity_check").fetchone()[0]
    if ok != "ok":
        tmp.unlink(missing_ok=True)
        print(f"[LDPS] {src.name} failed the integrity check: {ok}")
        return 1
    tmp.replace(db)
    for name in SIDE:
        if (SNAP / name).exists() and not (DATA / name).exists():
            shutil.copy2(SNAP / name, DATA / name)
    print(f"[LDPS] restored {src.name} -> data/ldps.db")
    return 0


if __name__ == "__main__":
    sys.exit(main("--force" in sys.argv))
