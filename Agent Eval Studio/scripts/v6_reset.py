"""V6 S6: archive the Studio database, verify the copy restores, then clear run data.

    python scripts/v6_reset.py --archive-only     # step 1-2: copy + gzip snapshot + restore check, nothing cleared
    python scripts/v6_reset.py --clear            # step 3: clear run data (refuses unless a verified archive exists)
    python scripts/v6_reset.py --restore FILE     # put an archived copy back as data/ldps.db (the current one is archived first)

Kept (configuration and input, Spec 1 rule 5 and 产品优化方案 S6): taxonomy nodes, requirement tags (tagging), requirements
(real request corpus), tasks with their rubrics and subtasks (task bank and rubric templates), agents and agent versions
(model configuration), domain packs.
Cleared (run data): executions and everything hanging off them, annotations, reviews, labels, datasets, benchmarks,
evaluation results, improvements, pipeline runs, shot reviews, access logs, post-training records.
Old data is never deleted: the archive under data/archive/ holds the full database and a gzip snapshot, and the restore check
opens the copy, runs PRAGMA integrity_check and compares every table's row count with the source.
"""
from __future__ import annotations

import argparse
import gzip
import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "ldps.db"
ARCHIVE = ROOT / "data" / "archive"

CLEAR = ("execution_events", "tool_calls", "artifacts", "annotations", "review_items", "human_reviews", "dataset_samples",
         "dataset_versions", "datasets", "labels", "label_queues", "model_evals", "benchmark_runs", "evaluation_results",
         "improvements", "pipeline_runs", "shot_reviews", "access_logs", "posttrain_records", "executions")
KEEP = ("taxonomy_nodes", "requirement_tags", "requirements", "tasks", "subtasks", "rubrics", "rubric_criteria", "agents",
        "agent_versions", "domain_packs")


def counts(path: Path) -> dict[str, int]:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        names = [r[0] for r in con.execute("select name from sqlite_master where type='table' order by name")]
        return {n: con.execute(f'select count(*) from "{n}"').fetchone()[0] for n in names}
    finally:
        con.close()


def archive() -> dict:
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    copy = ARCHIVE / f"ldps_{stamp}.db"
    src = sqlite3.connect(DB)
    dst = sqlite3.connect(copy)
    src.backup(dst)                      # consistent copy that includes anything still in the WAL
    dst.execute("pragma journal_mode=delete")   # a standalone file: no -wal / -shm next to the archive
    dst.close()
    src.close()
    snap = copy.with_suffix(".db.gz")
    with open(copy, "rb") as fi, gzip.open(snap, "wb", compresslevel=6) as fo:
        shutil.copyfileobj(fi, fo)
    rec = verify(copy, snap)
    (ARCHIVE / f"ldps_{stamp}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"archived to {copy.name} (+ {snap.name}); restore check: {'OK' if rec['ok'] else 'FAILED'}")
    return rec


def verify(copy: Path, snap: Path) -> dict:
    """The copy and the snapshot both open, pass integrity_check and hold the same rows as the source."""
    want = counts(DB)
    got = counts(copy)
    trial = copy.with_name(copy.stem + "_restore_check.db")
    with gzip.open(snap, "rb") as fi, open(trial, "wb") as fo:
        shutil.copyfileobj(fi, fo)
    con = sqlite3.connect(trial)
    integrity = con.execute("pragma integrity_check").fetchone()[0]
    con.close()
    for side in ("-wal", "-shm"):
        try:
            Path(str(trial) + side).unlink(missing_ok=True)
        except OSError:
            pass
    from_snap = counts(trial)
    try:
        trial.unlink()
    except OSError:
        pass                              # a connected folder may refuse deletes; the trial copy is harmless
    ok = integrity == "ok" and got == want and from_snap == want
    return {"ok": ok, "source": str(DB.name), "copy": copy.name, "snapshot": snap.name, "integrity": integrity,
            "rows": want, "at": time.strftime("%Y-%m-%d %H:%M:%S")}


def latest_verified() -> dict | None:
    recs = sorted(ARCHIVE.glob("ldps_*.json"))
    for f in reversed(recs):
        r = json.loads(f.read_text(encoding="utf-8"))
        if r.get("ok") and (ARCHIVE / r["copy"]).exists():
            return r
    return None


def clear() -> dict:
    rec = latest_verified()
    if not rec:
        raise SystemExit("没有已校验的归档副本：先运行 --archive-only")
    if counts(DB) != rec["rows"]:
        raise SystemExit("数据库在归档之后又有变化：请重新运行 --archive-only 再清空")
    con = sqlite3.connect(DB)
    have = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    done = {}
    con.execute("pragma foreign_keys=off")
    for t in CLEAR:
        if t in have:
            done[t] = con.execute(f'delete from "{t}"').rowcount
    con.commit()
    con.execute("vacuum")
    con.close()
    after = counts(DB)
    print("cleared:", {k: v for k, v in done.items() if v})
    print("kept:", {k: after.get(k) for k in KEEP if k in after})
    return {"cleared": done, "kept": {k: after.get(k) for k in KEEP if k in after}, "archive": rec["copy"]}


def restore(name: str) -> None:
    src = ARCHIVE / name
    if not src.exists():
        raise SystemExit(f"找不到 {src}")
    archive()                             # never lose the current state either
    con = sqlite3.connect(src)
    dst = sqlite3.connect(DB)
    con.backup(dst)
    dst.close()
    con.close()
    print(f"restored {name} -> {DB.name}")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--archive-only", action="store_true")
    g.add_argument("--clear", action="store_true")
    g.add_argument("--restore")
    a = ap.parse_args(argv)
    if a.archive_only:
        r = archive()
        sys.exit(0 if r["ok"] else 1)
    if a.clear:
        clear()
    else:
        restore(a.restore)


if __name__ == "__main__":
    main()
