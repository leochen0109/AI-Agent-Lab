"""Model evaluation (2026-12-08): several underlying text models on one task set, side by side.

Each model is one benchmark run of the SAME running video agent build on the same tasks, with the same judge, where
only the project's text model differs (contract I6: POST /api/projects {"models": {"llm_model": ...}}). The run's
agent version is a variant of the build ("<build key>#llm=<model>") so results, caches and comparisons never mix
models. Cost columns are ESTIMATES (config.MODEL_PRICES x measured tokens); latency is measured per execution.

Media models (image / video) are not scored here: workflow runs use mock media and rendered-media quality is outside
the workflow score. Their earlier A/B comparisons and the model probe are shown read-only (media_comparisons, probes)."""
from __future__ import annotations

import json
import statistics
import threading
import time
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import config
from ..core.db import session
from ..core.ids import new_id
from ..models import (AgentVersion, BenchmarkRun, EvaluationResult, Execution, ModelEval, Task)
from . import annotation, benchmark, execution, subsets, visibility

# Core-5 (2026-12-08): a 5-task quick screen inside Core-14, by a fixed rule chosen before any model was run on it:
# the first task in sha256(task_id + "core-v1") order of each of these Core-14 slots: one edit conversation (val),
# one edge case, one single-turn val task, one easy and one hard dev task. Five tasks: 1 task = 20 points; a screen,
# not a verdict.
CORE5 = ["task_261206bf436ba8", "task_261206c44f271e", "task_2612064b16a886", "task_261206a5b0e82c", "task_261206734237de"]
subsets.SUBSETS.setdefault("core-5", {"label": "Core-5", "dataset_version_id": subsets.SUBSETS[subsets.CORE]["dataset_version_id"],
                                      "rule": "5 of Core-14: edit (val), edge case, single-turn val, easy dev, hard dev; first by sha256 order",
                                      "task_ids": CORE5})
TOKENS_PER_TASK = (45000, 17000)      # measured on Release v1 WF-LIVE runs; used only when a model has no runs yet


# ---------------------------------------------------------------- local (offline) mode, 2026-12-08
# A model evaluation that spends nothing. A model with real measured data is read from it (a slice of a finished real
# run); every other model is SIMULATED by the deterministic mock workflow with a preset that scales its fault rates and
# sets its latency and token use. Presets are DEMO SETTINGS, not measurements: simulated columns are always marked, are
# never compared with real columns for "best", and are replaced the day a real run of that model exists.
REAL_SOURCES = {"qwen4-max": "bench_2612081eb2279d"}      # v5.3 (WF·c0fd59) WF-LIVE Core-14 round 2: its agent model was qwen4-max
LOCAL_PRESETS = {
    "qwen-max":      {"fault_scale": 0.45, "latency_s": (70, 130), "calls": 12, "tokens_in": 30000, "tokens_out": 8000},
    "qwen3.8-flash": {"fault_scale": 1.10, "latency_s": (30, 62), "calls": 14, "tokens_in": 33000, "tokens_out": 11000},
}
LOCAL_DEFAULT = {"fault_scale": 0.8, "latency_s": (60, 120), "calls": 12, "tokens_in": 30000, "tokens_out": 9000}
LOCAL_JUDGE = "local-rules"


def source_of(run: BenchmarkRun | None) -> str:
    """"real" (measured, sliced from a finished real run) or "simulated" (local mode, mock workflow)."""
    cfg = (run.config or {}) if run else {}
    return "simulated" if cfg.get("model_source") == "simulated" else "real"


def _price(model: str) -> tuple[float, float] | None:
    p = config.MODEL_PRICES.get(model)
    return (float(p[0]), float(p[1])) if p else None


def _usd(model: str, tin: float, tout: float) -> float | None:
    p = _price(model)
    return round((tin * p[0] + tout * p[1]) / 1e6, 4) if p else None


def variant(s: Session, base: AgentVersion, model: str) -> AgentVersion:
    """The build with its own text model: key "<base key>#llm=<model>"."""
    if not config.valid_model_name(model):
        raise ValueError(f"{model!r} is not a model name")
    key = f"{base.key}#llm={model}"
    av = s.scalar(select(AgentVersion).where(AgentVersion.key == key))
    if av:
        return av
    av = AgentVersion(id=new_id("av"), agent_id=base.agent_id, key=key, label=f"{base.label}·{model}"[:40],
                      version=base.version, kind=base.kind, released_at=base.released_at, domain_id=base.domain_id,
                      profile={**(base.profile or {}), "model_override": {"llm_model": model}, "base_av_id": base.id},
                      description=f"{base.description} Text model: {model} (model evaluation).")
    s.add(av)
    s.flush()
    return av


def estimate(s: Session, models: list[str], subset: str) -> dict:
    spec = subsets.SUBSETS.get(subset)
    if not spec:
        raise ValueError(f"unknown task set {subset!r}")
    n = len(spec["task_ids"])
    rows = []
    for m in models:
        usd = _usd(m, *TOKENS_PER_TASK)
        rows.append({"model": m, "tasks": n, "usd_per_task": usd, "usd": round(usd * n, 2) if usd is not None else None,
                     "priced": usd is not None})
    total = sum(r["usd"] or 0 for r in rows)
    return {"subset": subset, "tasks": n, "models": rows, "usd_total": round(total, 2), "minutes": round(n * len(models) * 3.5),
            "basis": f"{TOKENS_PER_TASK[0] // 1000}k input + {TOKENS_PER_TASK[1] // 1000}k output tokens per task at the estimated prices"}


def create(s: Session, models: list[str], subset: str, judge_model: str, name: str = "", who: str = "") -> ModelEval:
    models = list(dict.fromkeys(m for m in models if m))
    if len(models) < 2:
        raise ValueError("pick at least two models to compare")
    if judge_model in models:
        raise ValueError("the judge must not be one of the models under test")
    base = execution.resolve_agent(s, execution.WF_PREFIX + "current")
    spec = subsets.SUBSETS[subset]
    me = ModelEval(id=new_id("me"), name=name or f"{' vs '.join(models)} · {spec['label']}", role="llm", models=models,
                   dataset_version_id=spec["dataset_version_id"], subset=subset, judge_model=judge_model, status="pending",
                   estimate=estimate(s, models, subset), created_by=who)
    s.add(me)
    s.flush()
    from ..evaluation import text_judge
    run_ids = {}
    with text_judge.using_model(judge_model):
        for m in models:
            av = variant(s, base, m)
            run = benchmark.create(s, spec["dataset_version_id"], av.id, ["dev", "val"], name=f"{me.name} · {m}",
                                   config={"task_ids": list(spec["task_ids"]), "subset": subset, "text_judge": True,
                                           "model_eval_id": me.id, "model_override": {"llm_model": m}})
            run_ids[m] = run.id
    me.run_ids = run_ids
    s.flush()
    return me


def create_local(s: Session, models: list[str], subset: str = "core-5", name: str = "", who: str = "") -> ModelEval:
    """Local mode: no model call, no money. Idempotent in practice: it always creates a new evaluation record."""
    models = list(dict.fromkeys(m for m in models if m))
    if len(models) < 2:
        raise ValueError("pick at least two models to compare")
    spec = subsets.SUBSETS.get(subset)
    if not spec:
        raise ValueError(f"unknown task set {subset!r}")
    from ..models import DatasetVersion
    if s.get(DatasetVersion, spec["dataset_version_id"]) is None:
        raise ValueError("this database has no Release v1 data: the task set cannot run here")
    me = ModelEval(id=new_id("me"), name=name or f"{' vs '.join(models)} · {spec['label']} · local", role="llm", models=models,
                   dataset_version_id=spec["dataset_version_id"], subset=subset, judge_model=LOCAL_JUDGE, status="running",
                   estimate={"mode": "local", "usd_total": 0.0, "note": "no model call; simulated columns are marked"}, created_by=who)
    s.add(me)
    s.flush()
    from .. import domains  # noqa: F401
    base = s.scalar(select(AgentVersion).where(AgentVersion.key == "mock-video-agent@2.1"))
    run_ids = {}
    for m in models:
        src = REAL_SOURCES.get(m)
        if src and s.get(BenchmarkRun, src) and s.get(BenchmarkRun, src).status == "done":
            run = subsets.slice_run(s, src, subset, name=f"{m} · {spec['label']} (real, sliced from {s.get(BenchmarkRun, src).name.split(' · ')[0]})", pinned=False)
            run.config = {**(run.config or {}), "model_eval_id": me.id, "model_source": "real_slice", "model_override": {"llm_model": m}}
            run_ids[m] = run.id
            continue
        preset = {**LOCAL_DEFAULT, **LOCAL_PRESETS.get(m, {}), "model": m}
        key = f"{base.key}#local-llm={m}"
        av = s.scalar(select(AgentVersion).where(AgentVersion.key == key))
        if av is None:
            av = AgentVersion(id=new_id("av"), agent_id=base.agent_id, key=key, label=f"Local sim · {m}"[:40], version=base.version,
                              kind="mock", released_at=base.released_at, domain_id=base.domain_id,
                              profile={**(base.profile or {}), "local_model_sim": {**preset, "latency_s": list(preset["latency_s"])},
                                       "model_override": {"llm_model": m}, "base_av_id": base.id, "sim_base_key": base.key},
                              description=f"LOCAL SIMULATION of the text model {m} on the mock workflow. Demo preset, not a measurement.")
            s.add(av)
            s.flush()
        run = benchmark.create(s, spec["dataset_version_id"], av.id, ["dev", "val"], name=f"{m} · {spec['label']} (local simulation)",
                               config={"task_ids": list(spec["task_ids"]), "subset": subset, "model_eval_id": me.id,
                                       "model_source": "simulated", "model_override": {"llm_model": m}})
        run_ids[m] = run.id
    me.run_ids = run_ids
    s.flush()
    return me


def run_local(me_id: str) -> None:
    """Executes the simulated columns of a local evaluation (offline, seconds) and marks the evaluation done."""
    with session() as s:
        runs = dict(s.get(ModelEval, me_id).run_ids)
        todo = [rid for rid in runs.values() if s.get(BenchmarkRun, rid).status == "pending"]
    for rid in todo:
        benchmark.start(rid, background=False)
    with session() as s:
        me = s.get(ModelEval, me_id)
        sts = {s.get(BenchmarkRun, r).status for r in runs.values()}
        me.status = "done" if sts == {"done"} else "failed"


def start(me_id: str) -> None:
    """One model after another in a background thread (the agent is not loaded with parallel runs)."""
    def go():
        from ..evaluation import text_judge
        with session() as s:
            me = s.get(ModelEval, me_id)
            me.status = "running"
            judge, runs = me.judge_model, dict(me.run_ids)
        for _, rid in runs.items():
            with text_judge.using_model(judge):
                benchmark.start(rid, background=False)
        with session() as s:
            me = s.get(ModelEval, me_id)
            sts = {s.get(BenchmarkRun, r).status for r in runs.values()}
            me.status = "done" if sts == {"done"} else "failed" if "failed" in sts else "cancelled"
    threading.Thread(target=go, daemon=True).start()


def _pctl(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    k = (len(xs) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (k - lo), 1)


def _model_row(s: Session, model: str, run: BenchmarkRun) -> dict:
    rs = list(s.scalars(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == run.id)))
    exes = [s.get(Execution, r.execution_id) for r in rs]
    lat = [e.latency_s for e in exes if e and e.latency_s]
    tin = [float((e.token_usage or {}).get("input_tokens") or 0) for e in exes if e]
    tout = [float((e.token_usage or {}).get("output_tokens") or 0) for e in exes if e]
    calls = [float((e.token_usage or {}).get("calls") or 0) for e in exes if e]
    m = run.metrics or {}
    n = len(rs) or 1
    usd = _usd(model, sum(tin) / n, sum(tout) / n) if rs else None
    sr = m.get("success_rate")
    return {"model": model, "run_id": run.id, "status": run.status, "progress": run.progress, "tasks": len(rs),
            "source": source_of(run),
            "success_rate": sr, "avg_quality": m.get("avg_quality"), "hard_pass_rate": m.get("hard_pass_rate"),
            "stage_pass_rate": (m.get("workflow") or {}).get("stage_pass_rate") or {},
            "first_failing_stage": (m.get("workflow") or {}).get("first_failing_stage") or {},
            "latency_p50_s": _pctl(lat, .5), "latency_p95_s": _pctl(lat, .95),
            "tokens_in_per_task": round(sum(tin) / n) if rs else None, "tokens_out_per_task": round(sum(tout) / n) if rs else None,
            "calls_per_task": round(sum(calls) / n, 1) if rs else None,
            "usd_per_task_est": usd, "success_per_usd": round(sr / usd, 2) if usd and sr is not None else None,
            "priced": _price(model) is not None}


def detail(s: Session, me_id: str) -> dict:
    me = s.get(ModelEval, me_id)
    if me is None:
        raise ValueError("unknown model evaluation")
    if me.role not in ("omni", "media"):
        reconcile(s, me)
    rows = [_model_row(s, m, s.get(BenchmarkRun, rid)) for m, rid in (me.run_ids or {}).items() if s.get(BenchmarkRun, rid)]
    done = [r for r in rows if r["tasks"]]
    # real and simulated columns are never compared: badges go to the best of each kind (real only, when both exist)
    kinds = {r["source"] for r in done}
    pool = [r for r in done if r["source"] == "real"] if "real" in kinds and len(kinds) > 1 else done
    best_value = max((r for r in pool if r["success_per_usd"] is not None), key=lambda r: r["success_per_usd"], default=None)
    best_success = max(pool, key=lambda r: (r["success_rate"] or 0, r["avg_quality"] or 0), default=None)
    hidden = visibility.hidden_task_ids(s)
    tasks = []
    for tid in subsets.SUBSETS[me.subset]["task_ids"]:
        if tid in hidden:
            continue
        t = s.get(Task, tid)
        cells = {}
        for m, rid in (me.run_ids or {}).items():
            er = s.scalar(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == rid, EvaluationResult.task_id == tid))
            if er:
                cells[m] = {"success": er.success, "score": er.weighted_score, "failure": er.failure_category, "execution_id": er.execution_id}
        tasks.append({"task_id": tid, "title": t.title if t else tid, "category": t.subcategory if t else "",
                      "difficulty": t.difficulty if t else "", "cells": cells})
    by_source = {}
    for kind in kinds:      # badges inside one source only; a group of one has nothing to be best of
        grp = [r for r in done if r["source"] == kind]
        if len(grp) < 2:
            continue
        bv = max((r for r in grp if r["success_per_usd"] is not None), key=lambda r: r["success_per_usd"], default=None)
        bs = max(grp, key=lambda r: (r["success_rate"] or 0, r["avg_quality"] or 0))
        by_source[kind] = {"best_value": bv and bv["model"], "best_success": bs["model"]}
    return {**me.to_dict(), "rows": rows, "tasks": tasks, "by_source": by_source, "best_value": best_value and best_value["model"],
            "best_success": best_success and best_success["model"],
            "cost_note": "estimated from measured tokens x config.MODEL_PRICES; the provider's bill is the truth"}


def task_side_by_side(s: Session, me_id: str, task_id: str) -> dict:
    me = s.get(ModelEval, me_id)
    if me is None:
        raise ValueError("unknown model evaluation")
    if task_id in visibility.hidden_task_ids(s):
        raise PermissionError("hidden test task")
    t = s.get(Task, task_id)
    cols = []
    for m, rid in (me.run_ids or {}).items():
        er = s.scalar(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == rid, EvaluationResult.task_id == task_id))
        if not er:
            cols.append({"model": m, "missing": True})
            continue
        e = s.get(Execution, er.execution_id)
        anns = annotation.annotations(s, e.id)
        a = anns[-1] if anns else None
        wf = (e.output or {}).get("workflow") or {}
        cols.append({"model": m, "execution_id": e.id, "success": er.success, "score": er.weighted_score,
                     "failure": er.failure_category, "reason": (a.failure_reason if a else "") or "",
                     "stages": {k: (v or {}).get("status") for k, v in ((a.stage_verdicts if a else {}) or {}).items()},
                     "latency_s": e.latency_s, "tokens": e.token_usage or {},
                     "title": (wf.get("script") or {}).get("title", ""),
                     "shots": [{"id": x.get("id"), "duration": x.get("duration"), "action": x.get("action", ""),
                                "line": x.get("dialogue") or x.get("narration") or ""} for x in (wf.get("shots") or [])][:20],
                     "last_message": str(wf.get("last_message") or "")[:400]})
    return {"task_id": task_id, "title": t.title if t else task_id, "prompt": t.prompt if t else "", "columns": cols}


TERMINAL = ("done", "failed", "cancelled")


def reconcile(s: Session, me: ModelEval, force: bool = False) -> bool:
    """2026-12-08: an evaluation must never stay "running" when nothing is running it any more.
    The status follows its child runs: if one is still being executed (benchmark.ACTIVE) it is left alone; if every child run
    is finished (or there are none) the evaluation is closed: done when all done, else failed when any failed, else
    cancelled. force=True is the user's "cancel": anything not done ends as cancelled, whatever the children say.
    Returns True when the status changed."""
    if me.status not in ("pending", "running"):
        return False
    runs = [s.get(BenchmarkRun, rid) for rid in (me.run_ids or {}).values()]
    runs = [r for r in runs if r is not None]
    if any(r.id in benchmark.ACTIVE for r in runs):
        return False
    if not force and any(r.status not in TERMINAL for r in runs):
        return False                      # between two models of a live evaluation: the thread starts the next one
    sts = {r.status for r in runs}
    if runs and sts == {"done"}:
        me.status = "done"
    elif force:
        me.status = "cancelled"
    elif "failed" in sts or not runs:
        me.status = "failed"
    else:
        me.status = "cancelled"
    s.flush()
    return True


def listing(s: Session) -> list[dict]:
    out = []
    for me in s.scalars(select(ModelEval).order_by(ModelEval.created_at.desc())):
        if me.role not in ("omni", "media"):
            reconcile(s, me)
        rows = [_model_row(s, m, s.get(BenchmarkRun, rid)) for m, rid in (me.run_ids or {}).items() if s.get(BenchmarkRun, rid)]
        out.append({**me.to_dict(), "summary": [{k: r[k] for k in ("model", "success_rate", "avg_quality", "status")} for r in rows]})
    return out


def probes() -> dict:
    """Read-only: the video agent's model probe and its earlier media A/B comparisons (advisory, never scored)."""
    root = Path(config.VIDEO_AGENT_DIR) / "data"
    out = {"probe": None, "media": []}
    try:
        out["probe"] = json.loads((root / "model_capabilities.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    for d in sorted((root / "model_compare").glob("*/results.json")) if (root / "model_compare").exists() else []:
        try:
            r = json.loads(d.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        items = [{"type": it.get("type"), "shot": it.get("shot"),
                  "clips": {m: {k: c.get(k) for k in ("ok", "elapsed_s", "est_cost_cny")} for m, c in (it.get("clips") or {}).items()}}
                 for it in r.get("items") or []]
        out["media"].append({"run_id": r.get("run_id") or d.parent.name, "models": r.get("models"), "resolution": r.get("resolution"),
                             "started": r.get("started"), "spent_cny": r.get("spent_cny"), "items": items,
                             "choices": r.get("choices") or {}})
    return out


__all__ = ["CORE5", "estimate", "create", "start", "detail", "task_side_by_side", "listing", "probes", "variant"]
