"""Remove Video Agent mock data from a Studio database or snapshot, keeping every real record.

    python scripts/purge_mock_data.py snapshots/ldps_v53_realdata.db.gz          (purges the snapshot in place)
    python scripts/purge_mock_data.py data/ldps.db                                (stop Studio first; a .bak is written)
    python scripts/purge_mock_data.py <db> --dry-run                               (counts only, changes nothing)
    python scripts/purge_mock_data.py <db> --drop-dataset "Video Agent Core"       (also drop a dataset left without runs)

What is removed (Video Agent domain only):
  - executions of mock agent versions (Mock V1 / V2 / V3, the mock workflow simulator, Playground mock runs) and every row
    that hangs off them: annotations, review items, events, tool calls, artifact rows, evaluation results;
  - benchmark runs of mock agent versions (or that scored mock executions), and other runs' baseline links to them;
  - Stage 8 improvement records bound to those runs (before / after run, or an auto-cycle built on them);
  - Playground pipeline runs whose executions were all mock.
What is kept: real executions (live_workflow, imported_report, live_full), human reviews, shot reviews, access logs,
datasets and their versions (frozen ones untouched), tasks, rubrics, requirements, agent version definitions (the
offline Playground and tests still use the mock agents), and the whole coding_agent domain.

--drop-dataset NAME_OR_ID removes a dataset that no benchmark run uses and that has no frozen version: its versions and
samples, and its tasks that belong to no other dataset and were never executed (with their rubrics, criteria, subtasks
and requirements left without tasks). A task that has an execution is kept, so no real run loses its task.

Safety: the purge aborts without writing if a human review, shot review or access log, or a frozen dataset version's
reference execution points at a mock execution. Idempotent: a second run removes nothing. Standard library only."""
from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile

PROTECTED = ("human_reviews", "shot_reviews", "access_logs")      # human or audit records: never deleted, abort instead
MOCK_EXEC_SQL = """
    SELECT e.id FROM executions e
    JOIN agent_versions av ON av.id = e.agent_version_id
    LEFT JOIN tasks t ON t.id = e.task_id
    WHERE av.kind = 'mock' AND COALESCE(av.domain_id, 'video_agent') != 'coding_agent'
      AND COALESCE(t.domain_id, 'video_agent') != 'coding_agent'"""


def tables(c: sqlite3.Connection) -> dict[str, list[str]]:
    return {t: [r[1] for r in c.execute(f"PRAGMA table_info({t})")]
            for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def ids(c, sql, *a) -> set[str]:
    return {r[0] for r in c.execute(sql, a)}


def inlist(n: int) -> str:
    return ",".join("?" * n)


def snapshot_counts(c) -> dict:
    q = lambda s: c.execute(s).fetchone()[0]  # noqa: E731
    return {
        "real_executions": q("SELECT COUNT(*) FROM executions WHERE execution_source IN ('live_workflow','imported_report','live_full')"),
        "human_reviews": q("SELECT COUNT(*) FROM human_reviews"), "shot_reviews": q("SELECT COUNT(*) FROM shot_reviews"),
        "access_logs": q("SELECT COUNT(*) FROM access_logs"),
        "frozen_versions": q("SELECT COUNT(*) FROM dataset_versions WHERE status='frozen'"),
        "coding_executions": q("SELECT COUNT(*) FROM executions e JOIN agent_versions av ON av.id=e.agent_version_id WHERE av.domain_id='coding_agent'"),
        "coding_runs": q("SELECT COUNT(*) FROM benchmark_runs WHERE domain_id='coding_agent'"),
    }


def purge(c: sqlite3.Connection, dry: bool) -> dict:
    T = tables(c)
    mock_exe = ids(c, MOCK_EXEC_SQL)
    mock_av = ids(c, "SELECT id FROM agent_versions WHERE kind='mock' AND COALESCE(domain_id,'video_agent') != 'coding_agent'")
    runs = ids(c, f"SELECT id FROM benchmark_runs WHERE agent_version_id IN ({inlist(len(mock_av))}) "
                  "AND COALESCE(domain_id,'video_agent') != 'coding_agent'", *mock_av) if mock_av else set()
    if mock_exe:
        runs |= ids(c, f"SELECT DISTINCT r.benchmark_run_id FROM evaluation_results r JOIN benchmark_runs b ON b.id = r.benchmark_run_id "
                       f"WHERE r.execution_id IN ({inlist(len(mock_exe))}) AND COALESCE(b.domain_id,'video_agent') != 'coding_agent'", *mock_exe)
    # a real run that also scored mock executions would lose results: refuse rather than half-delete it
    for rid in runs:
        real = c.execute("SELECT COUNT(*) FROM evaluation_results r JOIN executions e ON e.id=r.execution_id "
                         "WHERE r.benchmark_run_id=? AND e.execution_source IN ('live_workflow','imported_report','live_full')", (rid,)).fetchone()[0]
        if real:
            raise SystemExit(f"abort: run {rid} mixes real and mock executions; resolve it by hand first")

    # safety: human / audit records and frozen references must not point at what is removed
    problems = []
    for t in PROTECTED:
        if t in T and mock_exe:
            n = c.execute(f"SELECT COUNT(*) FROM {t} WHERE execution_id IN ({inlist(len(mock_exe))})", tuple(mock_exe)).fetchone()[0]
            if n:
                problems.append(f"{n} {t} row(s) point at mock executions")
    if mock_exe:
        n = c.execute(f"SELECT COUNT(*) FROM dataset_samples s JOIN dataset_versions v ON v.id=s.version_id WHERE v.status='frozen' "
                      f"AND s.reference_execution_id IN ({inlist(len(mock_exe))})", tuple(mock_exe)).fetchone()[0]
        if n:
            problems.append(f"{n} frozen dataset sample(s) use a mock execution as their reference")
    if problems:
        raise SystemExit("abort, nothing written: " + "; ".join(problems))

    # Stage 8 records bound to the removed runs
    imps = set()
    for iid, before, after, ev in c.execute("SELECT id, before_run_id, after_run_id, evidence FROM improvements"):
        try:
            e = json.loads(ev) if isinstance(ev, str) else (ev or {})
        except ValueError:
            e = {}
        linked = {before, after, e.get("benchmark_run_id"), e.get("baseline_run_id"), e.get("reference_run_id")}
        if linked & runs:
            imps.add(iid)
    pipes = set()
    if "pipeline_runs" in T:
        for pid, ex in c.execute("SELECT id, execution_ids FROM pipeline_runs"):
            try:
                ex = json.loads(ex) if isinstance(ex, str) else (ex or [])
            except ValueError:
                ex = []
            if ex and set(ex) <= mock_exe:
                pipes.add(pid)

    plan = {"executions": len(mock_exe), "benchmark_runs": len(runs), "improvements": len(imps), "pipeline_runs": len(pipes)}
    if dry:
        return plan
    E, R = tuple(mock_exe), tuple(runs)
    removed: dict[str, int] = {}

    def run(sql, args, key):
        if args:
            removed[key] = removed.get(key, 0) + c.execute(sql, args).rowcount
    # rows hanging off the removed runs and executions (every table with such a column, so new tables are covered)
    for t, cols in T.items():
        if t in PROTECTED or t in ("executions", "benchmark_runs"):
            continue
        if "benchmark_run_id" in cols:
            run(f"DELETE FROM {t} WHERE benchmark_run_id IN ({inlist(len(R))})", R, t)
        if "execution_id" in cols:
            run(f"DELETE FROM {t} WHERE execution_id IN ({inlist(len(E))})", E, t)
    if E:   # non-frozen versions only (frozen ones were checked above): drop a mock reference, keep the sample
        removed["dataset_samples.reference_cleared"] = c.execute(
            f"UPDATE dataset_samples SET reference_execution_id=NULL WHERE reference_execution_id IN ({inlist(len(E))})", E).rowcount
    run(f"UPDATE benchmark_runs SET baseline_run_id=NULL WHERE baseline_run_id IN ({inlist(len(R))})", R, "benchmark_runs.baseline_cleared")
    run(f"DELETE FROM improvements WHERE id IN ({inlist(len(imps))})", tuple(imps), "improvements")
    run(f"DELETE FROM pipeline_runs WHERE id IN ({inlist(len(pipes))})", tuple(pipes), "pipeline_runs")
    run(f"DELETE FROM benchmark_runs WHERE id IN ({inlist(len(R))})", R, "benchmark_runs")
    run(f"DELETE FROM executions WHERE id IN ({inlist(len(E))})", E, "executions")
    return {k: v for k, v in removed.items() if v}


def drop_dataset(c: sqlite3.Connection, key: str, dry: bool) -> dict:
    row = c.execute("SELECT id, name FROM datasets WHERE id=? OR name=?", (key, key)).fetchall()
    if not row:
        return {}                                                        # already gone: idempotent
    if len(row) > 1:
        raise SystemExit(f"abort: '{key}' matches {len(row)} datasets; pass the id")
    did = row[0][0]
    vs = ids(c, "SELECT id FROM dataset_versions WHERE dataset_id=?", did)
    V = tuple(vs)
    if V:
        if c.execute(f"SELECT COUNT(*) FROM benchmark_runs WHERE dataset_version_id IN ({inlist(len(V))})", V).fetchone()[0]:
            raise SystemExit(f"abort: dataset {did} still has benchmark runs; purge or move them first")
        if c.execute(f"SELECT COUNT(*) FROM dataset_versions WHERE status='frozen' AND id IN ({inlist(len(V))})", V).fetchone()[0]:
            raise SystemExit(f"abort: dataset {did} has a frozen version; unfreeze it (with an approver) first")
    mine = ids(c, f"SELECT task_id FROM dataset_samples WHERE version_id IN ({inlist(len(V))})", *V) if V else set()
    shared = ids(c, f"SELECT task_id FROM dataset_samples WHERE version_id NOT IN ({inlist(len(V))})", *V) if V else set()
    executed = ids(c, "SELECT DISTINCT task_id FROM executions")
    tasks = tuple(mine - shared - executed)
    reqs = ids(c, f"SELECT DISTINCT requirement_id FROM tasks WHERE id IN ({inlist(len(tasks))})", *tasks) if tasks else set()
    if reqs:   # requirements that would still have a task (kept tasks, other datasets) stay
        reqs -= ids(c, f"SELECT DISTINCT requirement_id FROM tasks WHERE requirement_id IN ({inlist(len(reqs))}) "
                       f"AND id NOT IN ({inlist(len(tasks))})", *reqs, *tasks)
    plan = {"datasets": 1, "dataset_versions": len(V), "tasks": len(tasks), "requirements": len(reqs),
            "tasks_kept_with_executions": len(mine & executed)}
    if dry:
        return plan
    out = dict(plan)
    rub = tuple(ids(c, f"SELECT id FROM rubrics WHERE task_id IN ({inlist(len(tasks))})", *tasks)) if tasks else ()
    if V:
        c.execute(f"DELETE FROM dataset_samples WHERE version_id IN ({inlist(len(V))})", V)
        c.execute(f"DELETE FROM dataset_versions WHERE id IN ({inlist(len(V))})", V)
    c.execute("DELETE FROM datasets WHERE id=?", (did,))
    if rub:
        c.execute(f"DELETE FROM rubric_criteria WHERE rubric_id IN ({inlist(len(rub))})", rub)
        c.execute(f"DELETE FROM rubrics WHERE id IN ({inlist(len(rub))})", rub)
    if tasks:
        c.execute(f"DELETE FROM subtasks WHERE task_id IN ({inlist(len(tasks))})", tasks)
        c.execute(f"DELETE FROM tasks WHERE id IN ({inlist(len(tasks))})", tasks)
    if reqs:
        R = tuple(reqs)
        c.execute(f"DELETE FROM requirements WHERE id IN ({inlist(len(R))})", R)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("db", help="a .db file or a .db.gz snapshot")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-backup", action="store_true", help="for a .db file: do not write <db>.pre-purge.bak")
    ap.add_argument("--drop-dataset", action="append", default=[], metavar="NAME_OR_ID",
                    help="also remove a dataset without runs and its never-executed exclusive tasks (repeatable)")
    a = ap.parse_args()
    src = a.db
    gz = src.endswith(".gz")
    work = src
    tmp = None
    if gz:
        tmp = tempfile.mkdtemp()
        work = os.path.join(tmp, "work.db")
        with gzip.open(src, "rb") as f, open(work, "wb") as o:
            shutil.copyfileobj(f, o)
    elif not a.dry_run and not a.no_backup:
        shutil.copy2(src, src + ".pre-purge.bak")
        for ext in ("-wal", "-shm"):
            if os.path.exists(src + ext):
                shutil.copy2(src + ext, src + ".pre-purge.bak" + ext)
    c = sqlite3.connect(work)
    c.execute("PRAGMA foreign_keys=OFF")
    before = snapshot_counts(c)
    try:
        with c:
            out = purge(c, a.dry_run)
            for key in a.drop_dataset:
                d = drop_dataset(c, key, a.dry_run)
                if d:
                    out[f"dataset:{key}"] = d
    except SystemExit:
        c.close()
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
        raise
    after = snapshot_counts(c)
    left = c.execute(f"SELECT COUNT(*) FROM ({MOCK_EXEC_SQL})").fetchone()[0]
    print(("would remove: " if a.dry_run else "removed: ") + json.dumps(out, sort_keys=True))
    if a.dry_run:
        c.close()
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
        return
    assert left == 0, f"{left} mock Video Agent executions left"
    assert before == after, f"preserved counts changed: {before} -> {after}"
    print("kept: " + json.dumps(after, sort_keys=True))
    c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    c.execute("VACUUM")
    c.close()
    if gz:
        if re.search(rb"sk-[A-Za-z0-9]{16,}", open(work, "rb").read()):
            raise SystemExit("abort: the database contains something that looks like an API key; snapshot not written")
        with open(work, "rb") as f, gzip.open(src, "wb", compresslevel=9) as o:
            shutil.copyfileobj(f, o)
        shutil.rmtree(tmp, ignore_errors=True)
        print(f"snapshot rewritten: {src}")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    main()
