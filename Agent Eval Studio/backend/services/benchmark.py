"""Module 7: benchmark runner, metrics, comparison and regression detection."""
from __future__ import annotations

import statistics
import threading
import time
import traceback

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import config as settings
from ..core.db import session
from ..core.ids import new_id
from ..core.versions import RUBRIC_TEMPLATE, SCORING_VERSION, WORKFLOW_RUBRIC, WORKFLOW_SCORING
from ..evaluation import judges
from ..models import AgentVersion, BenchmarkRun, DatasetSample, DatasetVersion, EvaluationResult, Task
from . import annotation, execution, visibility


# runs with a live thread, and runs a user asked to cancel
ACTIVE: set[str] = set()
CANCEL: set[str] = set()


# run-level settings that steer the benchmark itself and are never passed to the agent or folded into the cache key
RUN_ONLY_KEYS = ("pinned", "task_ids", "debug_round")


def samples_of(s: Session, dataset_version_id: str, splits: list[str] | None = None,
               task_ids: list[str] | None = None) -> list[DatasetSample]:
    """The samples a run covers. task_ids (optional) narrows it to a verification subset of the same dataset version,
    so the subset stays comparable task by task with a full run on that version."""
    rows = list(s.scalars(select(DatasetSample).where(DatasetSample.version_id == dataset_version_id,
                                                      DatasetSample.split.in_(splits or ["dev", "val", "hidden"]))))
    return [x for x in rows if x.task_id in set(task_ids)] if task_ids else rows


def is_workflow_dataset(s: Session, dataset_version_id: str) -> bool:
    from . import workflow
    smp = s.scalar(select(DatasetSample).where(DatasetSample.version_id == dataset_version_id).limit(1))
    return bool(smp and workflow.is_workflow(s.get(Task, smp.task_id)))


def estimate(s: Session, dataset_version_id: str, av: AgentVersion, splits: list[str] | None = None,
             run_config: dict | None = None) -> dict:
    """What a real benchmark is likely to cost: only samples without a reusable execution cost anything."""
    new, seconds = 0, 0.0
    samples = samples_of(s, dataset_version_id, splits, (run_config or {}).get("task_ids"))
    if execution.is_workflow_agent(av):
        new = sum(1 for smp in samples if not execution.cached(s, av, s.get(Task, smp.task_id), run_config))
        return {"samples": len(samples), "new_executions": new, "video_seconds": 0, "total_usd": None,
                "cap_per_execution_usd": None, "max_usd": None, "llm_only": True,
                "text_judge": bool((run_config or {}).get("text_judge")),
                "basis": "language model calls only (media is mocked); the price per run is not known until the first run "
                         "is measured (spec v2.1 §7)"}
    for smp in samples:
        task = s.get(Task, smp.task_id)
        if execution.cached(s, av, task, run_config):
            continue
        new += 1
        seconds += float(str((task.constraints or {}).get("duration_s") or 10).rstrip("~"))
    return {"samples": len(samples), "new_executions": new, "video_seconds": seconds,
            "total_usd": round(min(seconds * settings.REAL_COST_PER_S_USD, new * settings.REAL_COST_CAP_USD), 2),
            "cap_per_execution_usd": settings.REAL_COST_CAP_USD, "max_usd": round(new * settings.REAL_COST_CAP_USD, 2),
            "basis": f"estimate: {settings.REAL_COST_PER_S_USD:g} USD per second of video; the agent's own bill is what counts"}


def create(s: Session, dataset_version_id: str, agent_version_id: str, splits: list[str] | None = None,
           baseline_run_id: str | None = None, name: str = "", config: dict | None = None) -> BenchmarkRun:
    av = s.get(AgentVersion, agent_version_id)
    dv = s.get(DatasetVersion, dataset_version_id)
    if dv.status == "draft":
        raise ValueError("benchmark needs a published or frozen dataset version")
    from ..models import Dataset
    ds = s.get(Dataset, dv.dataset_id)
    dom = (ds.domain_id if ds else None) or "video_agent"
    if (av.domain_id or "video_agent") != dom:
        raise ValueError(f"this dataset belongs to the {dom} domain and {av.label} is a {av.domain_id} agent: "
                         "domains are never mixed in one benchmark")
    if dom != "video_agent":
        from .. import domains
        from .annotation import domain_versions
        pack = domains.get(dom)
        jv, sv = domain_versions(pack)
        run = BenchmarkRun(id=new_id("bench"), name=name or f"{av.label} on v{dv.version}", dataset_version_id=dv.id,
                           agent_version_id=av.id, rubric_version=pack.rubric_template_version, judge_version=jv,
                           scoring_version=sv, splits=splits or ["dev", "val", "hidden"], config=config or {},
                           status="pending", baseline_run_id=baseline_run_id, progress={"done": 0, "total": 0}, domain_id=dom)
        s.add(run)
        s.flush()
        return run
    wf = is_workflow_dataset(s, dv.id)
    if (wf and not (execution.is_workflow_agent(av) or av.kind == "mock")) or (not wf and execution.is_workflow_agent(av)):
        raise ValueError("workflow fixtures run only with a workflow agent version (WF-LIVE or a mock), and film tasks "
                         "only with a film agent version")
    run = BenchmarkRun(id=new_id("bench"), name=name or f"{av.label} on v{dv.version}", dataset_version_id=dv.id,
                       agent_version_id=av.id, rubric_version=WORKFLOW_RUBRIC if wf else RUBRIC_TEMPLATE,
                       judge_version=judges.workflow_version() if wf else judges.judge_version(av.kind),
                       scoring_version=WORKFLOW_SCORING if wf else SCORING_VERSION, splits=splits or ["dev", "val", "hidden"],
                       config=config or {},
                       status="pending", baseline_run_id=baseline_run_id, progress={"done": 0, "total": 0},
                       domain_id=dom)
    s.add(run)
    s.flush()
    return run


def execute_run(run_id: str) -> None:
    ACTIVE.add(run_id)
    try:
        _execute_run(run_id)
    finally:
        ACTIVE.discard(run_id)
        CANCEL.discard(run_id)


class VersionChanged(RuntimeError):
    """The agent's version moved during the run: every later sample would be another agent, so the whole run stops."""


def _close(run_id: str, status: str, error: str = "", skipped: list | None = None, failed: list | None = None) -> None:
    with session() as s:
        r = s.get(BenchmarkRun, run_id)
        m = metrics(s, run_id)
        if error:
            m["error"] = error
        if skipped:
            m["skipped_tasks"] = skipped
        if failed:
            m["failed_tasks"] = failed
        r.metrics, r.status, r.ended_at = m, status, time.time()
        stamp_v3(s, r)


def stamp_v3(s: Session, run: BenchmarkRun) -> None:
    """spec v3 §4.2: stage metrics and where the executions came from, stored on the run."""
    m = run.metrics or {}
    wf = m.get("workflow") or {}
    run.stage_metrics = {k: wf[k] for k in ("stage_pass_rate", "stage_counts", "first_failing_stage") if k in wf}
    run.execution_source_summary = source_summary(s, run.id, run.config or {})


def source_summary(s: Session, run_id: str, run_config: dict | None = None) -> dict:
    """How many executions of each source, media mode and cost status, plus any token totals the agent reported."""
    from ..models import Execution
    ids = [r.execution_id for r in results(s, run_id)]
    out: dict = {"sources": {}, "media_modes": {}, "cost_status": {}}
    for e in s.scalars(select(Execution).where(Execution.id.in_(ids))) if ids else []:
        for key, val in (("sources", e.execution_source), ("media_modes", e.media_mode), ("cost_status", e.cost_status)):
            out[key][val or "unknown"] = out[key].get(val or "unknown", 0) + 1
    usage = (run_config or {}).get("usage") or {}
    if usage:
        out["reported_usage"] = {k: usage[k] for k in ("calls", "prompt_tokens", "completion_tokens", "models") if k in usage}
    out["mixed_sources"] = len(out["sources"]) > 1
    return out


def _execute_run(run_id: str) -> None:
    with session() as s:
        run = s.get(BenchmarkRun, run_id)
        if run.status != "pending":
            return
        run.status, run.started_at = "running", run.started_at or time.time()
        samples = samples_of(s, run.dataset_version_id, run.splits, (run.config or {}).get("task_ids"))
        # spec v5.2 E52-2: a resumed run only does the samples that have no result yet (no duplicate results)
        have = set(s.scalars(select(EvaluationResult.task_id).where(EvaluationResult.benchmark_run_id == run_id)))
        total, todo = len(samples), [x for x in samples if x.task_id not in have]
        run.progress = {"done": total - len(todo), "total": total}
    already = total - len(todo)

    def cancelled() -> bool:
        return run_id in CANCEL

    skipped: list[str] = []
    failed: list[dict] = []
    try:
        for i, smp in enumerate(todo, already + 1):
            if cancelled():
                break
            try:
                with session() as s:
                    task = s.get(Task, smp.task_id)
                    av = s.get(AgentVersion, run.agent_version_id)
                    exe = execution.execute(s, task, av, context="benchmark", cfg={k: v for k, v in (run.config or {}).items() if k not in RUN_ONLY_KEYS}, reuse_cache=True,
                                            should_cancel=cancelled)
                    if (exe.error or {}).get("type") == "version_changed":
                        raise VersionChanged(exe.error["message"])
                    if not annotation.should_evaluate(exe):
                        if cancelled():
                            break
                        skipped.append(task.id)                # this one run was cancelled by hand
                    else:
                        _record(s, run_id, smp, task, exe)
            except VersionChanged:
                raise
            except Exception as e:  # noqa: BLE001
                # spec v5.2 E52-2: one task's error (a timeout, bad JSON) is that task's; the other samples still run
                traceback.print_exc()
                failed.append({"task_id": smp.task_id, "error": f"{type(e).__name__}: {str(e)[:300]}"})
            with session() as s:
                s.get(BenchmarkRun, run_id).progress = {"done": i, "total": total}
        if cancelled():
            _close(run_id, "cancelled", skipped=skipped, failed=failed)
        elif failed and len(failed) == len(todo) and not already:
            _close(run_id, "failed", "every sample raised an error; nothing was scored", skipped, failed)
        else:
            _close(run_id, "done", skipped=skipped, failed=failed)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        _close(run_id, "failed", str(e)[:500], skipped, failed)


def _record(s: Session, run_id: str, smp: DatasetSample, task: Task, exe) -> None:
    # score against the rubric version frozen into the dataset sample (reproducible)
    # a cached annotation counts only if rubric, judges and scoring all match (spec v2 §4.1)
    r = s.get(BenchmarkRun, run_id)
    text_judge = bool((r.config or {}).get("text_judge"))
    # without the text judge, a workflow annotation that waits for it is as good as a new one would be
    last = next((a for a in reversed(annotation.annotations(s, exe.id))
                 if (smp.rubric_id is None or a.rubric_id == smp.rubric_id)
                 and a.judge_version == r.judge_version and a.scoring_version == r.scoring_version
                 and (annotation.reusable(a) or (not text_judge and a.scoring_version == WORKFLOW_SCORING))), None) \
        or annotation.evaluate(s, exe, rubric_id=smp.rubric_id, use_text_judge=text_judge)
    fin = annotation.final_verdict(s, exe.id)
    if fin.get("source") == "ai_annotation" or fin.get("annotation_id") != last.id:
        fin = {"success": last.success, "weighted_score": last.weighted_score, "failure_category": last.failure_category} \
            if fin.get("source") == "ai_annotation" else fin
    s.add(EvaluationResult(id=new_id("er"), benchmark_run_id=run_id, task_id=task.id, execution_id=exe.id,
                           split=smp.split, success=bool(fin["success"]), weighted_score=float(fin["weighted_score"]),
                           hard_pass=bool(last.hard_pass), failure_category=fin.get("failure_category") or "",
                           latency_s=exe.latency_s, cost_usd=exe.est_cost_usd, retry_count=exe.retry_count))


# keys the runner or importer adds to metrics that metrics() itself does not compute: kept on a refresh
EXTRA_METRIC_KEYS = ("error", "skipped_tasks", "not_in_report", "failed_tasks")


def refresh_for_execution(s: Session, execution_id: str) -> dict:
    """An execution got a new annotation after its benchmark finished (text judge, repeat scoring): bring every finished
    run that scored it up to date, so its results, metrics and stage metrics match what the execution now says.

    Only annotations made with the run's own judge and scoring versions may stand in for the old one (the same rule as
    the cache in _record); a run pinned to other versions keeps its snapshot. A human review still wins over the AI, and
    runs still in progress are left to their runner.
    Returns {"refreshed": [run ids whose results changed], "skipped": [{"run_id", "reason"}]}."""
    changed, skipped = [], []
    rows = list(s.scalars(select(EvaluationResult).where(EvaluationResult.execution_id == execution_id)))
    for er in rows:
        run = s.get(BenchmarkRun, er.benchmark_run_id)
        if not run or run.status not in ("done", "cancelled", "failed"):
            if run:
                skipped.append({"run_id": run.id, "reason": "still running"})
            continue
        smp = s.scalar(select(DatasetSample).where(DatasetSample.version_id == run.dataset_version_id,
                                                   DatasetSample.task_id == er.task_id))
        ann = next((a for a in reversed(annotation.annotations(s, execution_id))
                    if a.judge_version == run.judge_version and a.scoring_version == run.scoring_version
                    and (smp is None or smp.rubric_id is None or a.rubric_id == smp.rubric_id)), None)
        if ann is None:
            skipped.append({"run_id": run.id, "reason": f"the run is pinned to judge {run.judge_version}; the new annotation "
                                                       "uses another version, so it would not be comparable (re-run the benchmark)"})
            continue
        fin = annotation.final_verdict(s, execution_id) or {}
        if fin.get("source") != "human_review":
            fin = {"success": ann.success, "weighted_score": ann.weighted_score, "failure_category": ann.failure_category}
        new = (bool(fin["success"]), float(fin["weighted_score"]), bool(ann.hard_pass), fin.get("failure_category") or "")
        if new == (er.success, er.weighted_score, er.hard_pass, er.failure_category):
            continue
        er.success, er.weighted_score, er.hard_pass, er.failure_category = new
        changed.append(run.id)
    s.flush()
    for rid in dict.fromkeys(changed):
        run = s.get(BenchmarkRun, rid)
        old = run.metrics or {}
        m = metrics(s, rid)
        m.update({k: old[k] for k in EXTRA_METRIC_KEYS if k in old})
        run.metrics = m
        stamp_v3(s, run)
    # runs that use this run as their baseline compare against it: their regression figures move too
    for rid in list(dict.fromkeys(changed)):
        for child in s.scalars(select(BenchmarkRun).where(BenchmarkRun.baseline_run_id == rid,
                                                         BenchmarkRun.status.in_(["done", "cancelled", "failed"]))):
            old = child.metrics or {}
            m = metrics(s, child.id)
            m.update({k: old[k] for k in EXTRA_METRIC_KEYS if k in old})
            child.metrics = m
    s.flush()
    return {"refreshed": list(dict.fromkeys(changed)), "skipped": skipped}


def set_pinned(s: Session, run: BenchmarkRun, pinned: bool | None = None) -> bool:
    """spec v5.0 S5-2: mark a run as an Overview milestone (None toggles). Only config["pinned"] changes; results,
    metrics and the configuration executions are cached on stay as they were."""
    cfg = dict(run.config or {})
    cfg["pinned"] = (not bool(cfg.get("pinned"))) if pinned is None else bool(pinned)
    run.config = cfg                                   # a new dict, so the JSON column is written
    s.flush()
    return cfg["pinned"]


def resume(s: Session, run_id: str) -> dict:
    """spec v5.2 E52-2: pick a cancelled or failed run up where it stopped. Results already recorded stay; the runner
    does only the samples without one. Raises ValueError when the run is not resumable (the route answers 409)."""
    run = s.get(BenchmarkRun, run_id)
    if run is None:
        raise LookupError("unknown run")
    if run.status not in ("cancelled", "failed") or run_id in ACTIVE:
        raise ValueError(f"only a cancelled or failed run can be resumed (this run is {run.status})")
    total = len(samples_of(s, run.dataset_version_id, run.splits, (run.config or {}).get("task_ids")))
    done = len(set(s.scalars(select(EvaluationResult.task_id).where(EvaluationResult.benchmark_run_id == run_id))))
    m = dict(run.metrics or {})
    m.pop("error", None)
    run.metrics = m
    run.status, run.ended_at, run.progress = "pending", None, {"done": done, "total": total}
    s.flush()
    return {"run_id": run.id, "status": run.status, "done": done, "total": total, "remaining": total - done}


def start(run_id: str, background: bool = True) -> None:
    if background:
        ACTIVE.add(run_id)
        threading.Thread(target=execute_run, args=(run_id,), daemon=True).start()
    else:
        execute_run(run_id)


def request_cancel(s: Session, run: BenchmarkRun) -> str:
    if run.status not in ("pending", "running"):
        raise ValueError(f"this benchmark already finished ({run.status})")
    if run.id in ACTIVE:
        CANCEL.add(run.id)
        return "cancel_requested"
    run.status, run.ended_at, run.metrics = "cancelled", time.time(), metrics(s, run.id)
    s.flush()
    return "cancelled"


def results(s: Session, run_id: str) -> list[EvaluationResult]:
    return list(s.scalars(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == run_id)))


COST_PRICE_MODEL = "qwen4-max"      # the text model the real workflow runs used; the estimate says so (cost_basis)


def cost_estimate(s: Session, rs: list, model: str | None = None) -> dict:
    """Per-task cost for the cost axis. A reported cost wins; otherwise the run's measured tokens at the estimated
    price of the text model (2026-12-08). Runs with neither (Mock, old imported reports) have no cost data: they are not
    $0, they are unknown, and the charts keep them off the cost axis. Raw executions are never rewritten."""
    from ..models import Execution
    price = settings.MODEL_PRICES.get(model or COST_PRICE_MODEL) or settings.MODEL_PRICES[COST_PRICE_MODEL]
    exe = {e.id: e for e in s.scalars(select(Execution).where(Execution.id.in_([r.execution_id for r in rs])))}
    vals, from_tokens = [], 0
    for r in rs:
        if r.cost_usd and r.cost_usd > 0:
            vals.append(r.cost_usd)
            continue
        tu = (exe[r.execution_id].token_usage if r.execution_id in exe else None) or {}
        tin, tout = tu.get("input_tokens") or 0, tu.get("output_tokens") or 0
        if tin or tout:
            vals.append(tin * price[0] / 1e6 + tout * price[1] / 1e6)
            from_tokens += 1
    if not vals:
        return {"cost_per_task_est_usd": None, "cost_basis": "none", "cost_coverage": 0.0}
    basis = f"tokens × {model or COST_PRICE_MODEL} estimated price" if from_tokens else "reported cost"
    if from_tokens and from_tokens < len(vals):
        basis = f"reported cost, and tokens × {model or COST_PRICE_MODEL} estimated price where none was reported"
    return {"cost_per_task_est_usd": round(statistics.mean(vals), 4), "cost_basis": basis, "cost_coverage": round(len(vals) / len(rs), 3)}


# the two intermediate rounds of the v5.3 work: an 8-task exploration (5 dev failures + 3 val) and Core-14 round 1 of the
# build before the final one. Kept as records; marked so default views and the trend leave them out.
DEBUG_ROUNDS = ("bench_26120894c0a326", "bench_261208c9d52f33")


def mark_debug_rounds(s: Session) -> int:
    n = 0
    for rid in DEBUG_ROUNDS:
        run = s.get(BenchmarkRun, rid)
        if run and not (run.config or {}).get("debug_round"):
            run.config = {**(run.config or {}), "debug_round": True}
            n += 1
    s.flush()
    return n


def backfill_costs(s: Session) -> int:
    """Idempotent: adds the cost-estimate keys to finished runs' metrics. No other metric is touched."""
    n = 0
    for run in s.scalars(select(BenchmarkRun).where(BenchmarkRun.status == "done")):
        m = dict(run.metrics or {})
        if not m or "cost_basis" in m:
            continue
        rs = results(s, run.id)
        if rs:
            m.update(cost_estimate(s, rs, (run.config or {}).get("model_override", {}).get("llm_model")
                                   if isinstance((run.config or {}).get("model_override"), dict) else None))
            run.metrics = m
            n += 1
    s.flush()
    return n


def metrics(s: Session, run_id: str) -> dict:
    rs = results(s, run_id)
    if not rs:
        return {}
    tasks = {t.id: t for t in s.scalars(select(Task).where(Task.id.in_([r.task_id for r in rs])))}
    from ..models import Execution
    waiting = {e.id: e.status == "needs_review" for e in s.scalars(select(Execution).where(Execution.id.in_([r.execution_id for r in rs])))}
    n = len(rs)
    cat: dict[str, list] = {}
    diff: dict[str, list] = {}
    fails: dict[str, int] = {}
    for r in rs:
        t = tasks[r.task_id]
        cat.setdefault(t.subcategory, []).append(r.success)
        diff.setdefault(t.difficulty, []).append(r.success)
        if not r.success:
            # a finished run whose verdict waits for a person or the text judge is not an unexplained failure
            k = r.failure_category or ("Needs review" if waiting.get(r.execution_id) else "Unclassified")
            fails[k] = fails.get(k, 0) + 1
    m = {
        "tasks": n,
        "success_rate": round(sum(r.success for r in rs) / n, 4),
        "hard_pass_rate": round(sum(r.hard_pass for r in rs) / n, 4),
        "avg_quality": round(statistics.mean(r.weighted_score for r in rs), 4),
        "failure_rate": round(1 - sum(r.success for r in rs) / n, 4),
        "avg_latency_s": round(statistics.mean(r.latency_s for r in rs), 1),
        "cost_per_task_usd": round(statistics.mean(r.cost_usd for r in rs), 3),
        **cost_estimate(s, rs, ((s.get(BenchmarkRun, run_id).config or {}).get("model_override") or {}).get("llm_model")),
        "retry_rate": round(sum(1 for r in rs if r.retry_count) / n, 4),
        "category_success": {k: round(sum(v) / len(v), 4) for k, v in sorted(cat.items())},
        "category_counts": {k: len(v) for k, v in sorted(cat.items())},
        "difficulty_success": {k: round(sum(v) / len(v), 4) for k, v in diff.items()},
        "failure_categories": dict(sorted(fails.items(), key=lambda kv: -kv[1])),
        "by_split": {sp: round(sum(r.success for r in rs if r.split == sp) / max(1, sum(1 for r in rs if r.split == sp)), 4)
                     for sp in sorted({r.split for r in rs})},
    }
    run = s.get(BenchmarkRun, run_id)
    from . import workflow
    wf = workflow.stage_metrics(s, [r.execution_id for r in rs])
    if wf:
        m["workflow"] = wf
        m["needs_review"] = wf.get("text_judge_pending", 0)
    if run.baseline_run_id:
        base = {r.task_id: r for r in results(s, run.baseline_run_id)}
        common = [r for r in rs if r.task_id in base]
        regressed = [r.task_id for r in common if base[r.task_id].success and not r.success]
        improved = [r.task_id for r in common if not base[r.task_id].success and r.success]
        m["regression_rate"] = round(len(regressed) / max(1, len(common)), 4)
        m["regressed_tasks"] = regressed
        m["improved_tasks"] = improved
        m["baseline_run_id"] = run.baseline_run_id
    return m


FILTERS = ("category", "difficulty", "split", "origin", "failure_category")


def summary(rows: list[dict]) -> dict:
    """Summary KPIs over a (filtered) set of result rows, so the cards match the table (spec v3 Stage 7)."""
    n = len(rows)
    if not n:
        return {"tasks": 0}
    fails: dict[str, int] = {}
    for r in rows:
        if not r["success"]:
            fails[r["failure_category"] or "Unclassified"] = fails.get(r["failure_category"] or "Unclassified", 0) + 1
    return {"tasks": n, "success_rate": round(sum(r["success"] for r in rows) / n, 4),
            "hard_pass_rate": round(sum(r["hard_pass"] for r in rows) / n, 4),
            "avg_quality": round(statistics.mean(r["weighted_score"] for r in rows), 4),
            "avg_latency_s": round(statistics.mean(r["latency_s"] for r in rows), 1),
            "cost_per_task_usd": round(statistics.mean(r["cost_usd"] for r in rows), 3),
            "failure_categories": dict(sorted(fails.items(), key=lambda kv: -kv[1]))}


def detail(s: Session, run: BenchmarkRun, filters: dict | None = None) -> dict:
    d = run.to_dict()
    d["agent"] = s.get(AgentVersion, run.agent_version_id).to_dict()
    dv = s.get(DatasetVersion, run.dataset_version_id)
    d["dataset_version"] = {"id": dv.id, "version": dv.version, "status": dv.status, "dataset_id": dv.dataset_id}
    hidden = visibility.hidden_task_ids(s)
    rows = []
    for r in results(s, run.id):
        t = s.get(Task, r.task_id)
        locked = r.split == "hidden" or r.task_id in hidden
        rows.append({**r.to_dict(), "title": visibility.MASK if locked else t.title,
                     "subcategory": t.subcategory, "parent_category": t.parent_category, "difficulty": t.difficulty,
                     "origin": t.origin})
    d["results"] = rows
    f = {k: v for k, v in (filters or {}).items() if k in FILTERS and v}
    if f:
        keep = [r for r in rows if all(str(r.get("subcategory" if k == "category" else k) or "") == str(v)
                                       or (k == "category" and r.get("parent_category") == v) for k, v in f.items())]
        d["filters"], d["filtered_metrics"] = f, summary(keep)
    else:
        d["filtered_metrics"] = summary(rows)
    if not run.execution_source_summary:
        d["execution_source_summary"] = source_summary(s, run.id, run.config)
    return d


def comparability(runs: list[BenchmarkRun], s: Session | None = None) -> list[dict]:
    """Reasons why score differences between these runs may not be caused by the agent (spec v3 §8.3)."""
    out = []
    for kind, field, text in (("judge_version", "judge_version", "These runs were scored by different judge versions."),
                              ("scoring_version", "scoring_version", "These runs used different scoring rules."),
                              ("dataset_version", "dataset_version_id", "These runs used different dataset versions."),
                              ("rubric_version", "rubric_version", "These runs used different rubric templates.")):
        values = sorted({getattr(r, field) for r in runs})
        if len(values) > 1:
            out.append({"type": kind, "message": text, "values": values})
    # the workflow judge bundle is "<rules>+<text judge>": say which half differs
    parts = [str(r.judge_version).split("+", 1) for r in runs if str(r.judge_version).startswith("wf-rules")]
    if len(parts) == len(runs) and len(runs) > 1:
        if len({p[0] for p in parts}) > 1:
            out.append({"type": "rules_version", "message": "These runs used different rule sets.", "values": sorted({p[0] for p in parts})})
        if len({p[-1] for p in parts}) > 1:
            out.append({"type": "text_judge_version", "message": "These runs used different text judges.",
                        "values": sorted({p[-1] for p in parts})})
    doms = sorted({r.domain_id or "video_agent" for r in runs})
    if len(doms) > 1:
        out.append({"type": "domain", "message": "These runs belong to different domains: their scores are not comparable.",
                    "values": doms})
    splits = sorted({",".join(sorted(r.splits or [])) for r in runs})
    if len(splits) > 1:
        out.append({"type": "splits", "message": "These runs evaluated different splits.", "values": splits})
    if s is not None:
        srcs = [tuple(sorted((r.execution_source_summary or source_summary(s, r.id, r.config)).get("sources", {}))) for r in runs]
        if len(set(srcs)) > 1:
            out.append({"type": "execution_source",
                        "message": "These runs come from different execution sources (mock, live workflow, imported report "
                                   "or full live): compare them only with that in mind.",
                        "values": sorted({"+".join(x) or "none" for x in srcs})})
        # spec v5.1 UI51-1: a gap only when the runs really differ. Runs whose metrics predate the field say nothing,
        # and the values name the agent versions on each side instead of repeating "provided".
        side: dict[bool, list[str]] = {}
        for r in runs:
            wf = (r.metrics or {}).get("workflow") or {}
            if "state_fields_provided" in wf:
                lab = s.get(AgentVersion, r.agent_version_id).label
                names = side.setdefault(bool(wf["state_fields_provided"]), [])
                if lab not in names:
                    names.append(lab)
        if len(side) > 1:
            out.append({"type": "capability_gap", "message": "Some agent versions do not provide start/end state fields; "
                                                             "those checks are not_provided and excluded from deltas.",
                        "values": [f"provided: {', '.join(side[True])}", f"not provided: {', '.join(side[False])}"],
                        "provided": side[True], "not_provided": side[False]})
    return out


def compare(s: Session, ids: list[str]) -> dict:
    runs = [s.get(BenchmarkRun, i) for i in ids]
    runs = [r for r in runs if r]
    # spec v5.1 UI51-1: columns read left to right in release order (baseline first), whatever order they were ticked in
    rel = {r.id: (s.get(AgentVersion, r.agent_version_id).released_at or 0, r.created_at) for r in runs}
    runs.sort(key=lambda r: rel[r.id])
    labels: list[str] = []
    for r in runs:
        base = label = s.get(AgentVersion, r.agent_version_id).label
        n = 2
        while label in labels:
            label, n = f"{base} #{n}", n + 1
        labels.append(label)
    by_task: dict[str, dict] = {}
    hidden = visibility.hidden_task_ids(s)
    for r, label in zip(runs, labels):
        for e in results(s, r.id):
            t = s.get(Task, e.task_id)
            locked = e.split == "hidden" or e.task_id in hidden
            row = by_task.setdefault(e.task_id, {"task_id": e.task_id, "title": visibility.MASK if locked else t.title,
                                                 "subcategory": t.subcategory, "parent_category": t.parent_category,
                                                 "difficulty": t.difficulty, "origin": t.origin, "split": e.split, "scores": {}})
            row["scores"][label] = {"success": e.success, "score": e.weighted_score, "execution_id": e.execution_id,
                                    "failure_category": e.failure_category}
    from .. import domains
    doms = sorted({r.domain_id or "video_agent" for r in runs})
    pack = domains.get(doms[0]) if len(doms) == 1 and domains.exists(doms[0]) else None
    stage_ids: list[str] = []
    for r in runs:
        for st in ((r.metrics or {}).get("workflow") or {}).get("stage_pass_rate", {}):
            if st not in stage_ids:
                stage_ids.append(st)
    order = pack.stage_ids() if pack else []
    stage_ids.sort(key=lambda x: order.index(x) if x in order else 99)

    def first_fail(r, st):
        wf = (r.metrics or {}).get("workflow") or {}
        if "first_failing_by_stage" in wf:
            return wf["first_failing_by_stage"].get(st, 0)
        return wf.get("first_failing_stage", {}).get(pack.stage_name(st) if pack else st, 0)
    matrix = [{"stage": st, "name": pack.stage_name(st) if pack else st,
               "rates": {l: ((r.metrics or {}).get("workflow") or {}).get("stage_pass_rate", {}).get(st) for r, l in zip(runs, labels)},
               "first_fail": {l: first_fail(r, st) for r, l in zip(runs, labels)}} for st in stage_ids]
    return {"domain_ids": doms, "runs": [{**r.to_dict(), "label": l, "execution_source_summary": r.execution_source_summary or source_summary(s, r.id, r.config)}
                     for r, l in zip(runs, labels)], "labels": labels,
            "stage_matrix": matrix,
            "warnings": comparability(runs, s),
            "tasks": sorted(by_task.values(), key=lambda x: (x["subcategory"], x["title"]))}
