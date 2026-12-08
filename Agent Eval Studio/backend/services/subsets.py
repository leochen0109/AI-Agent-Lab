"""Named task subsets of a dataset version, and the "same caliber" rule for trends (2026-12-08).

Core-14 is the standard quick-regression set of Release v1 (dsv_26120677929b0b): 14 of its 42 dev + val tasks, picked
by a fixed rule before any result on them was looked at: one task per category (11 categories), edge_case two, edit
three (two dev, one val); inside a category the order is sha256(task_id + "core-v1"). Hidden tasks are never in it, so
daily regression runs do not wear out the hidden test split. It is a subset of the same dataset version, so its splits,
rubrics and references are exactly those of Release v1.

Same caliber: a run that covers only part of its dataset version (a named subset, or any task_ids list) is its own
trend group, "<dataset version>|<subset>", and is never drawn on one line with a run over the full version (the
"54 tasks vs 8 tasks" chart). slice_run() re-reads a full run on a subset without executing anything: new result rows
point at the same executions and annotations, so the numbers are the full run's own, restricted to those tasks."""
from __future__ import annotations

import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.ids import new_id
from ..models import BenchmarkRun, DatasetVersion, EvaluationResult

CORE = "core-14"
SUBSETS = {
    CORE: {
        "label": "Core-14",
        "dataset_version_id": "dsv_26120677929b0b",
        "rule": "Release v1 dev+val; one task per category, edge_case 2, edit 2 dev + 1 val; order sha256(task_id+'core-v1')",
        "task_ids": [
            "task_26120662400794", "task_2612064e00087f", "task_261206c44f271e", "task_261206a56fa2bf",
            "task_2612066e0f869b", "task_261206c5e825ff", "task_261206bf436ba8", "task_2612064b16a886",
            "task_261206cd45a2b2", "task_261206774da506", "task_261206a5b0e82c", "task_2612067689a266",
            "task_2612062425291b", "task_261206734237de",
        ],
    },
}


def subset_of(run: BenchmarkRun, dv: DatasetVersion | None = None) -> str | None:
    """The run's subset key: a named subset, "<n>-task subset" for any other task list, None for the full version."""
    cfg = run.config or {}
    if cfg.get("subset"):
        return str(cfg["subset"])
    ids = cfg.get("task_ids") or []
    if ids and (dv is None or len(ids) < (dv.sample_count or 0)):
        return f"{len(ids)}-task subset"
    return None


def subset_label(key: str | None) -> str | None:
    if not key:
        return None
    return SUBSETS.get(key, {}).get("label") or key


def group_key(run: BenchmarkRun, dv: DatasetVersion | None = None) -> str:
    sub = subset_of(run, dv)
    return f"{run.dataset_version_id}|{sub}" if sub else run.dataset_version_id


def slice_run(s: Session, source_run_id: str, subset: str = CORE, name: str = "", pinned: bool = True) -> BenchmarkRun:
    """A finished full run re-read on a named subset: no execution, no model call, $0. Idempotent per (source, subset)."""
    from . import benchmark
    src = s.get(BenchmarkRun, source_run_id)
    spec = SUBSETS[subset]
    if src is None or src.status != "done" or src.dataset_version_id != spec["dataset_version_id"]:
        raise ValueError(f"{source_run_id} is not a finished run on {spec['dataset_version_id']}")
    for r in s.scalars(select(BenchmarkRun).where(BenchmarkRun.dataset_version_id == src.dataset_version_id)):
        if (r.config or {}).get("derived_from") == src.id and (r.config or {}).get("subset") == subset:
            return r
    rows = [x for x in s.scalars(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == src.id))
            if x.task_id in set(spec["task_ids"])]
    if len(rows) != len(spec["task_ids"]):
        raise ValueError(f"{src.id} has {len(rows)} of the {len(spec['task_ids'])} {subset} tasks")
    cfg = {k: v for k, v in (src.config or {}).items() if k not in ("pinned",)}
    cfg.update({"subset": subset, "task_ids": list(spec["task_ids"]), "derived_from": src.id, "pinned": pinned,
                "derived_note": "sliced from the full run: same executions and annotations, no new execution, $0"})
    run = BenchmarkRun(id=new_id("bench"), name=name or f"{src.name.split(' · ')[0]} · Release v1 {spec['label']} (sliced)",
                       dataset_version_id=src.dataset_version_id, agent_version_id=src.agent_version_id,
                       rubric_version=src.rubric_version, judge_version=src.judge_version, scoring_version=src.scoring_version,
                       splits=["dev", "val"], config=cfg, status="done", progress={"done": len(rows), "total": len(rows)},
                       started_at=src.started_at, ended_at=time.time(), domain_id=src.domain_id)
    s.add(run)
    s.flush()
    for x in rows:
        s.add(EvaluationResult(id=new_id("er"), benchmark_run_id=run.id, task_id=x.task_id, execution_id=x.execution_id,
                               split=x.split, success=x.success, weighted_score=x.weighted_score, hard_pass=x.hard_pass,
                               failure_category=x.failure_category, latency_s=x.latency_s, cost_usd=x.cost_usd,
                               retry_count=x.retry_count))
    s.flush()
    run.metrics = benchmark.metrics(s, run.id)
    benchmark.stamp_v3(s, run)
    s.flush()
    return run


__all__ = ["CORE", "SUBSETS", "subset_of", "subset_label", "group_key", "slice_run"]
