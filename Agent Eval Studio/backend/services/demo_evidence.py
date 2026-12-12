"""Guided Demo evidence (read-only, offline, $0): concrete ids for each demo step, picked from real agent data.

The Guided Demo lands every step on a real record: the latest real workflow benchmark, a before/after pair of real runs
on one dataset, a failed real execution whose first failing stage is the most common one, an open human review of a real
run, the release dataset version that holds the hidden split, and the latest closed-loop cycle on a real run.
It only reads: no model call, no write, no hidden content (ids and aggregate labels only). Missing pieces are None and
the demo falls back to the page's own defaults."""
from __future__ import annotations

from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import domains
from ..models import (AgentVersion, BenchmarkRun, DatasetVersion, EvaluationResult, Execution, ReviewItem, Task)
from . import improver, visibility

REAL_SOURCES = ("live_workflow", "live_full", "imported_report")


def _real(r: BenchmarkRun) -> bool:
    return any(k in REAL_SOURCES for k in ((r.execution_source_summary or {}).get("sources") or {}))


def _live(r: BenchmarkRun) -> bool:
    return any(k in ("live_workflow", "live_full") for k in ((r.execution_source_summary or {}).get("sources") or {}))


def evidence(s: Session) -> dict:
    video = domains.DEFAULT_DOMAIN
    runs = [r for r in s.scalars(select(BenchmarkRun).order_by(BenchmarkRun.created_at))
            if r.status == "done" and (r.domain_id or video) == video and _real(r)]
    live = [r for r in runs if _live(r)]
    head = (live or runs or [None])[-1]
    # before / after: the first and the last released real run on the dataset version with the most real runs
    from . import subsets
    gk = {r.id: subsets.group_key(r, s.get(DatasetVersion, r.dataset_version_id)) for r in runs}
    per_dv = Counter(gk[r.id] for r in runs)                  # same caliber: a subset run pairs only with its own group
    pair = None
    # 2026-12-08 cleanup: the active frozen release comes first once it has two real runs (the release baseline and
    # a verification run), so the demo lands on the release in focus rather than the legacy V4 fixtures
    from .focus import active_release
    release_v = active_release(s)
    if per_dv and per_dv.most_common(1)[0][1] >= 2:
        core = f"{release_v.id}|{subsets.CORE}" if release_v is not None else None
        dv = next((g for g in (core, release_v.id if release_v is not None else None) if g and per_dv.get(g, 0) >= 2), None) \
            or per_dv.most_common(1)[0][0]
        # in release order of the agent version (an imported report may be imported after a later release)
        rel = lambda r: ((s.get(AgentVersion, r.agent_version_id).released_at or r.created_at), r.created_at)  # noqa: E731
        on = sorted((r for r in runs if gk[r.id] == dv), key=rel)
        pair = [on[0].id, on[-1].id]
    hidden = visibility.hidden_task_ids(s)
    failed_eid = stage = None
    if head:
        res = [x for x in s.scalars(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == head.id))
               if not x.success and x.failure_category and x.task_id not in hidden]
        common = Counter(x.failure_category for x in res).most_common(1)
        if common:
            stage = common[0][0]
            dev_first = sorted((x for x in res if x.failure_category == stage), key=lambda x: (x.split != "dev", x.weighted_score or 0))
            failed_eid = dev_first[0].execution_id
    review_eid = None
    head_exes = {x.execution_id for x in s.scalars(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == head.id))} if head else set()
    for it in s.scalars(select(ReviewItem).where(ReviewItem.status == "open").order_by(ReviewItem.priority, ReviewItem.created_at.desc())):
        e = s.get(Execution, it.execution_id)
        if e and e.mode == "real" and e.task_id not in hidden:
            review_eid = review_eid or it.execution_id
            if it.execution_id in head_exes:
                review_eid = it.execution_id
                break
    version = s.get(DatasetVersion, head.dataset_version_id) if head else None
    cycle = next((c for c in improver.cycles(s) if c.get("agent_kind") == "real"), None)
    task = next((t for t in s.scalars(select(Task).where(Task.source == "real", Task.domain_id == video).order_by(Task.created_at))
                 if t.id not in hidden), None)
    coding = [r.id for r in s.scalars(select(BenchmarkRun).order_by(BenchmarkRun.created_at))
              if r.status == "done" and r.domain_id == "coding_agent"]
    tx_node, tx_case, tx_task = _taxonomy_case(s)
    return {
        "taxonomy_node_id": tx_node, "taxonomy_case_id": tx_case, "taxonomy_task_id": tx_task,
        "real_run_id": head.id if head else None,
        "real_run_is_live": bool(head and _live(head)),
        "compare_ids": pair,
        "failed_execution_id": failed_eid, "failure_stage": stage,
        "review_execution_id": review_eid,
        "dataset_version_id": version.id if version else None,
        "cycle_id": cycle["cycle_id"] if cycle else None,
        "real_task_id": task.id if task else None,
        "coding_run_ids": coding[-2:] if len(coding) >= 2 else None,
        "cost_usd": 0.0,
    }


def _taxonomy_case(s: Session) -> tuple[str | None, str | None, str | None]:
    """tax-v2: a visible tagged requirement with the most runs (a real one first), so the demo lands on a full case chain; and one
    of its tasks that sits in the Core-14 labeling queue (any visible task when none does), so the labeling step opens on it.
    Only ids are returned; hidden samples are never picked."""
    from . import subsets, taxonomy_v2
    core = set(subsets.SUBSETS[subsets.CORE]["task_ids"])
    rows = [c for c in taxonomy_v2.cases(s, limit=1000)["cases"] if not c["hidden"]]
    if not rows:
        return None, None, None
    best = max(rows, key=lambda c: (c["runs"], c["origin"] == "real", c["tag"]["status"] != "needs_review"))
    in_core = [c for c in rows if any(x["id"] in core and not x["hidden"] for x in c["tasks"])]
    lab = max(in_core or [best], key=lambda c: (c["runs"], c["origin"] == "real"))
    task = next((x["id"] for x in lab["tasks"] if x["id"] in core and not x["hidden"]), None) or next((x["id"] for x in lab["tasks"] if not x["hidden"]), None)
    return best["tag"]["primary"]["id"], best["requirement_id"], task


__all__ = ["evidence", "REAL_SOURCES"]



def v6_line(s):
    """V6 Rev 4 (S11): the guided demo follows the six-page navigation; its evidence comes from services/v6line.py
    (GET /api/line/demo-evidence). The older evidence above stays for the routes that are still reachable by URL."""
    from . import v6line
    return v6line.demo_evidence(s)
