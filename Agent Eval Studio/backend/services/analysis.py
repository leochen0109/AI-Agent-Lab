"""Overview KPIs, failure analysis (Module 8 input) and improvement records."""
from __future__ import annotations

import time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import config
from ..core.ids import new_id
from ..evaluation.scoring import FAILURE_TAXONOMY
from ..models import (AgentVersion, Annotation, BenchmarkRun, Dataset, DatasetVersion, Execution, HumanReview, ImprovementRecord, ReviewItem, Task)
from . import annotation, llm, visibility

WF_STAGE_NAMES = {"Intake", "Script", "Anchors", "Storyboard", "Prompts", "Tool Calls", "Edit Consistency", "Assembly"}


def stage_names() -> set[str]:
    """Stage display names of every registered Domain Pack (failure categories that are stages)."""
    from .. import domains
    return {st.name for p in domains.all_packs() for st in p.stages}


def _final_rows(s: Session, context: str | None = None, domain_id: str | None = None, include_local: bool = False) -> list[dict]:
    q = select(Execution)
    if context:
        q = q.where(Execution.context == context)
    rows = []
    avs = {a.id: a for a in s.scalars(select(AgentVersion))}
    tasks = {t.id: t for t in s.scalars(select(Task))}
    hidden = visibility.hidden_task_ids(s)
    for e in s.scalars(q):
        if e.execution_source == "local_creation" and not include_local:      # hand-made projects never touch benchmark figures
            continue
        fin = annotation.final_verdict(s, e.id)
        if not fin:
            continue
        t = tasks.get(e.task_id)
        if domain_id and (t.domain_id if t else "") != domain_id:
            continue
        rows.append({"execution_source": e.execution_source, "domain_id": t.domain_id if t else "", "execution_id": e.id, "agent": avs[e.agent_version_id].label, "mode": e.mode, "origin": e.origin,
                     "status": e.status, "success": fin["success"], "score": fin["weighted_score"],
                     "failure_category": fin.get("failure_category") or "", "verdict": fin.get("verdict"), "category": t.subcategory if t else "",
                     "parent": t.parent_category if t else "", "difficulty": t.difficulty if t else "",
                     "task_id": e.task_id, "title": visibility.MASK if e.task_id in hidden else (t.title if t else ""),
                     "hidden": e.task_id in hidden, "created_at": e.created_at,
                     "latency_s": e.latency_s, "cost": e.est_cost_usd, "verified": fin["source"] == "human_review"})
    return rows


def overview(s: Session, domain_id: str | None = None, milestones_only: bool = False, release_only: bool = False) -> dict:
    from . import focus
    # 2026-12-08 cleanup: release_only keeps the active frozen release and the builds evaluated on it (legacy V4 runs,
    # tasks and reviews are left out of every figure). Without an active release it changes nothing.
    sc = focus.scope(s) if release_only else focus.Scope()
    rows = _final_rows(s, domain_id=domain_id)
    if sc.active:
        legacy_exe = {e.id for e in s.scalars(select(Execution)) if sc.execution_legacy(e)}
        rows = [r for r in rows if r["execution_id"] not in legacy_exe]
    from . import subsets
    every = [r for r in s.scalars(select(BenchmarkRun).where(BenchmarkRun.status == "done").order_by(BenchmarkRun.created_at))
             if not domain_id or (r.domain_id or "video_agent") == domain_id]
    avs = {a.id: a for a in s.scalars(select(AgentVersion))}
    # 2026-12-08: intermediate debugging rounds (config.debug_round) stay in the database and on their own page, but are
    # not the "current version" and not part of the trend, so a half-fixed build never reads as a regression
    debug_rounds = [r for r in every if (r.config or {}).get("debug_round")]
    every = [r for r in every if not (r.config or {}).get("debug_round")]
    focus_runs = [r for r in every if not sc.run_legacy(r)]
    latest = max(focus_runs, key=lambda r: r.created_at) if focus_runs else None      # the KPI: the run made most recently
    # the trend keeps the V4 fixture history (its own dataset tab) even in release focus; only stray rebuilds stay out
    runs = [r for r in every if avs[r.agent_version_id].key not in focus.LEGACY_KEYS] if sc.active else focus_runs
    # the trend axis is release order: an old baseline imported today still sits left of the releases that followed it
    runs = sorted(runs, key=lambda r: (avs[r.agent_version_id].released_at or 0, r.created_at))
    dvs = {v.id: v for v in s.scalars(select(DatasetVersion).where(DatasetVersion.id.in_({r.dataset_version_id for r in runs})))} if runs else {}
    dsets = {d.id: d for d in s.scalars(select(Dataset))}
    trend = []
    for r in runs:
        dv = dvs.get(r.dataset_version_id)
        ds = dsets.get(dv.dataset_id) if dv else None
        m, wf = r.metrics or {}, (r.metrics or {}).get("workflow") or {}
        sub = subsets.subset_of(r, dv)
        trend.append({"run_id": r.id, "label": avs[r.agent_version_id].label, "name": r.name, "created_at": r.created_at,
                      # same caliber (2026-12-08): a subset run is its own group, never one line with a full run
                      "group": subsets.group_key(r, dv), "subset": sub, "subset_label": subsets.subset_label(sub),
                      "display_name": focus.run_display_name(r, avs[r.agent_version_id], ds.name if ds else "", subsets.subset_label(sub)),
                      "legacy": sc.run_legacy(r) if sc.active else False,
                      "task_count": len((r.config or {}).get("task_ids") or []) or (dv.sample_count if dv else None),
                      "success_rate": m.get("success_rate"), "avg_quality": m.get("avg_quality"),
                      "series": trend_series(avs[r.agent_version_id], r),
                      "released_at": avs[r.agent_version_id].released_at,
                      "dataset": dataset_label(ds.name if ds else "?", dv.version) if dv else "",
                      "dataset_version_id": r.dataset_version_id, "pinned": is_pinned(r),
                      # Overview v5.2.x: what the per-dataset tabs and the single-run baseline card show
                      "dataset_tier": (ds.dataset_tier if ds else None) or "release", "sample_count": dv.sample_count if dv else None,
                      "by_split": m.get("by_split") or {}, "hard_pass_rate": m.get("hard_pass_rate"),
                      "shots_clean_rate": wf.get("shots_clean_rate"), "unknown_refs": wf.get("unknown_refs"),
                      "edits": wf.get("edits"), "edits_passed": wf.get("edits_passed"),
                      "stage_pass_rate": (r.stage_metrics or {}).get("stage_pass_rate") or {}})
    pinned_count = sum(p["pinned"] for p in trend)
    if milestones_only:
        # spec v5.0 S5-2: a view filter only. Unpinned runs stay in the database and in every other figure on the page.
        trend = [p for p in trend if p["pinned"]]
    wf_trend = [p for p in trend if p["series"] == "workflow"]
    cats: dict = {}
    task_q = select(Task).where(Task.domain_id == domain_id) if domain_id else select(Task)
    for t in s.scalars(task_q):
        if t.id in sc.legacy_task_ids:
            continue
        cats.setdefault(t.parent_category or "Other", {}).setdefault(t.subcategory, 0)
        cats[t.parent_category or "Other"][t.subcategory] += 1
    fails: dict = {}
    for r in rows:
        if not r["success"]:
            k = r["failure_category"] or "Unclassified"
            fails[k] = fails.get(k, 0) + 1
    n = len(rows) or 1
    recent = sorted(rows, key=lambda r: -r["created_at"])[:12]
    return {
        "kpi": {
            "total_tasks": s.scalar(select(func.count()).select_from(Task).where(*([Task.domain_id == domain_id] if domain_id else [])))
            - (sum(1 for t in s.scalars(task_q) if t.id in sc.legacy_task_ids) if sc.active else 0),
            "total_executions": len(rows) if domain_id or sc.active else s.scalar(select(func.count()).select_from(Execution)),
            "real_executions": sum(1 for r in rows if r["mode"] == "real") if domain_id or sc.active
            else s.scalar(select(func.count()).select_from(Execution).where(Execution.mode == "real")),
            "task_success_rate": round(sum(r["success"] for r in rows) / n, 4),
            "avg_quality": round(sum(r["score"] for r in rows) / n, 4),
            "pending_reviews": _pending_reviews(s, domain_id, sc),
            "active_dataset_versions": _active_versions(s, domain_id, sc),
            "latest_benchmark": next((p for p in trend if latest and p["run_id"] == latest.id), None),
        },
        "trend": trend,                                    # every run, as before (backward compatible)
        # spec v4 overview fix: simulator runs and real workflow runs are never drawn on one line
        "workflow_trend": wf_trend,
        "mock_trend": [p for p in trend if p["series"] == "mock"],
        "categories": cats,
        "failures": fails,
        "recent": recent,
        "by_origin": {o: sum(1 for r in rows if r["origin"] == o) for o in sorted({r["origin"] for r in rows})},
        # spec v3 §10.1: provenance badges and the first failing workflow stage across all scored runs
        "by_execution_source": {o: sum(1 for r in rows if r["execution_source"] == o)
                                for o in sorted({r["execution_source"] for r in rows})},
        "first_failing_stage": {k: v for k, v in fails.items() if k in stage_names()},
        "domain_id": domain_id,
        "milestones_only": milestones_only,
        "pinned_count": pinned_count,
        "debug_rounds": len(debug_rounds),
        "workflow_impact": workflow_impact(s, wf_trend),
        "focus": {"release_only": sc.active, "release_version_id": sc.release.id if sc.active else None},
    }


def _pending_reviews(s: Session, domain_id: str | None, sc=None) -> int:
    """Open review items; with a domain, only those whose execution's task is in it (coding_agent never shows video's)."""
    q = select(func.count()).select_from(ReviewItem).where(ReviewItem.status == "open")
    if domain_id:
        q = q.join(Execution, Execution.id == ReviewItem.execution_id).join(Task, Task.id == Execution.task_id) \
            .where(Task.domain_id == domain_id)
    if sc is not None and sc.active:                  # release focus: legacy items are not "pending" on this view
        items = s.scalars(select(ReviewItem).where(ReviewItem.status == "open"))
        exes = [s.get(Execution, it.execution_id) for it in items]
        return sum(1 for e in exes if e and not sc.execution_legacy(e)
                   and (not domain_id or (s.get(Task, e.task_id).domain_id or "") == domain_id))
    return s.scalar(q) or 0


def _active_versions(s: Session, domain_id: str | None, sc=None) -> int:
    """Published or frozen dataset versions; with a domain, only versions of that domain's datasets."""
    q = select(func.count()).select_from(DatasetVersion).where(DatasetVersion.status.in_(["published", "frozen"]))
    if domain_id:
        q = q.join(Dataset, Dataset.id == DatasetVersion.dataset_id).where(Dataset.domain_id == domain_id)
    if sc is not None and sc.active and sc.legacy_dataset_ids:
        q = q.where(DatasetVersion.dataset_id.notin_(sc.legacy_dataset_ids))
    return s.scalar(q) or 0


def is_pinned(run: BenchmarkRun) -> bool:
    return bool((run.config or {}).get("pinned"))


IMPACT_KEYS = ("shots_clean_rate", "unknown_refs", "edit_consistency")


def _impact_figures(run: BenchmarkRun) -> dict:
    wf = (run.metrics or {}).get("workflow") or {}
    edits = wf.get("edits") or 0
    return {"shots_clean_rate": wf.get("shots_clean_rate"), "shots": wf.get("shots"), "shots_clean": wf.get("shots_clean"),
            "unknown_refs": wf.get("unknown_refs"), "edits": edits, "edits_passed": wf.get("edits_passed") or 0,
            "edit_consistency": round((wf.get("edits_passed") or 0) / edits, 4) if edits else None,
            "success_rate": (run.metrics or {}).get("success_rate")}


def dataset_label(name: str, version) -> str:
    """"<dataset> v<n>", without doubling a version the name already carries ("… Release v1" stays "… Release v1")."""
    suffix = f" v{version}"
    return name if str(name).lower().endswith(suffix.lower()) else f"{name}{suffix}"


def workflow_impact(s: Session, wf_trend: list[dict]) -> dict | None:
    """spec v5.0 S5-2: the headline workflow leap, earliest vs latest real workflow run in release order (the trend's
    order, so it follows the Milestones / All runs view). None until there are two runs to compare.

    Same dataset first: runs on different datasets are not comparable (an 18-task regression suite against a harder
    54-task release suite reads as a drop that is not one). The pair comes from the dataset version with the most runs
    (two at least; ties go to the one run most recently); only when no dataset has two runs do the earliest and latest
    runs across datasets stand in, flagged same_dataset false."""
    if len(wf_trend) < 2:
        return None
    groups: dict[str, list[dict]] = {}
    for p in wf_trend:
        groups.setdefault(p.get("group") or p["dataset_version_id"], []).append(p)
    multi = [g for g in groups.values() if len(g) >= 2]
    from .subsets import CORE
    core = [g for g in multi if g[0].get("subset") == CORE]          # the standard quick-regression set first
    pool = core[0] if core else max(multi, key=lambda g: (len(g), max(p["created_at"] for p in g))) if multi else wf_trend
    first, last = pool[0], pool[-1]
    a, b = _impact_figures(s.get(BenchmarkRun, first["run_id"])), _impact_figures(s.get(BenchmarkRun, last["run_id"]))
    side = lambda p, f: {"run_id": p["run_id"], "label": p["label"], "dataset": p["dataset"], "pinned": p["pinned"],
                         "subset_label": p.get("subset_label"), **f}
    delta = {k: (round(b[k] - a[k], 4) if a[k] is not None and b[k] is not None else None) for k in IMPACT_KEYS}
    return {"baseline": side(first, a), "latest": side(last, b), "delta": delta,
            "same_dataset": (first.get("group") or first["dataset_version_id"]) == (last.get("group") or last["dataset_version_id"])}


def trend_series(av: AgentVersion, run: BenchmarkRun) -> str:
    """"mock": the deterministic simulator (demo and tests only). "workflow": real-LLM workflow runs, live (WF-LIVE) or
    imported from the agent's own reports. "film": the legacy full-media REAL film runs, which belong to neither line."""
    if av.kind == "mock":
        return "mock"
    from ..core.versions import WORKFLOW_RUBRIC
    return "workflow" if run.rubric_version == WORKFLOW_RUBRIC or (av.profile or {}).get("eval_mode") == "workflow" else "film"


def same_agent(label: str, wanted: str) -> bool:
    """Every real build has its own label (REAL·1a2b3c); asking for "REAL" means all of them."""
    return label == wanted or label.split("·")[0] == wanted


def stage_rule_clusters(s: Session, failed: list[dict]) -> list[dict]:
    """spec v3 §3 Stage 8: failures grouped by (first failing stage, rule code), e.g. storyboard:line_too_long.
    Only the first failing stage counts, so one root cause is not counted again for every downstream symptom.
    Works for every Domain Pack: the stage comes from the pack of the run's task."""
    from .. import domains
    clusters: dict[str, dict] = {}
    for r in failed:
        pack = domains.get(r.get("domain_id")) if domains.exists(r.get("domain_id")) else domains.get(None)
        stage = next((k for k in pack.stage_ids() if pack.stage_name(k) == r["failure_category"]), None)
        if not stage:
            continue
        ann = s.scalar(select(Annotation).where(Annotation.execution_id == r["execution_id"])
                       .order_by(Annotation.created_at.desc()).limit(1))
        row = next((x for x in (ann.results if ann else []) or [] if x.get("verification") in (f"wf:{stage}", f"stage:{stage}")), None)
        codes = sorted({i["code"] for i in (row or {}).get("issues") or [] if i.get("hard")})
        if not codes:   # failed on the text judge, or overridden by a person
            sem = next((x for x in (ann.results if ann else []) or [] if x.get("verification") == "wf:semantic"), None)
            codes = ["text_judge"] if sem and sem.get("passed") is False else ["unclassified"]
        for code in codes:
            key = f"{stage}:{code}"
            c = clusters.setdefault(key, {"key": key, "domain_id": pack.id, "stage": stage, "stage_name": pack.stage_name(stage),
                                          "order": pack.stage_ids().index(stage), "rule_code": code, "count": 0, "agents": {},
                                          "execution_ids": []})
            c["count"] += 1
            c["agents"][r["agent"]] = c["agents"].get(r["agent"], 0) + 1
            if len(c["execution_ids"]) < 8:
                c["execution_ids"].append(r["execution_id"])
    return sorted(clusters.values(), key=lambda c: (-c["count"], c["order"], c["rule_code"]))


def failures(s: Session, agent: str | None = None, run_ids: list[str] | None = None, domain_id: str | None = None,
             group_by: str | None = None, mode: str | None = None) -> dict:
    rows = _final_rows(s, domain_id=domain_id, include_local=True)          # local creations are part of the failure picture
    if mode in ("real", "mock"):
        rows = [r for r in rows if r["mode"] == mode]
    if run_ids:
        from ..models import EvaluationResult
        ex_ids = {e.execution_id for e in s.scalars(select(EvaluationResult).where(EvaluationResult.benchmark_run_id.in_(run_ids)))}
        rows = [r for r in rows if r["execution_id"] in ex_ids]
    if agent:
        rows = [r for r in rows if same_agent(r["agent"], agent)]
    # a local creation whose hard rules all passed but whose text judge has not run is "needs review", not a failure
    failed = [r for r in rows if not r["success"] and not (r["execution_source"] == "local_creation" and r.get("verdict") == "needs_review")]
    agents = sorted({r["agent"] for r in rows})
    cats = sorted({r["category"] for r in rows})
    heat = []
    for i, c in enumerate(cats):
        for j, a in enumerate(agents):
            sub = [r for r in rows if r["category"] == c and r["agent"] == a]
            if sub:
                heat.append([j, i, round(1 - sum(x["success"] for x in sub) / len(sub), 3), len(sub)])
    by_fc: dict = {}
    for r in failed:
        by_fc.setdefault(r["failure_category"] or "Unclassified", []).append(r)
    return {
        "taxonomy": FAILURE_TAXONOMY,
        "total": len(rows), "failed": len(failed), "local_creation": {"total": sum(1 for r in rows if r["execution_source"] == "local_creation"),
                                                                       "failed": sum(1 for r in failed if r["execution_source"] == "local_creation")},
        "by_category": {k: len(v) for k, v in sorted(by_fc.items(), key=lambda kv: -len(kv[1]))},
        "by_agent": {a: {k: sum(1 for r in failed if r["agent"] == a and (r["failure_category"] or "Unclassified") == k)
                         for k in by_fc} for a in agents},
        "by_task_type": {c: round(sum(1 for r in rows if r["category"] == c and not r["success"]) / max(1, sum(1 for r in rows if r["category"] == c)), 3) for c in cats},
        "by_difficulty": {d: round(sum(1 for r in rows if r["difficulty"] == d and not r["success"]) / max(1, sum(1 for r in rows if r["difficulty"] == d)), 3)
                          for d in ("easy", "medium", "hard") if any(r["difficulty"] == d for r in rows)},
        "heatmap": {"agents": agents, "categories": cats, "cells": heat},
        "examples": {k: sorted(v, key=lambda r: r["score"])[:5] for k, v in by_fc.items()},
        **({"stage_rule_clusters": stage_rule_clusters(s, failed)} if group_by == "stage_rule" else {}),
    }


SUGGEST = {
    "Constraint Violation": "让生成参数直接继承解析出的时长 / 画幅，并在导出前用规则 Judge 自检；不满足时自动重渲染。",
    "Tool Usage": "为渲染与导出工具增加指数退避重试和幂等任务 ID，失败时保留中间结果以便断点续跑。",
    "Planning": "在分镜规划后增加一致性检查：主体 / 场景必须覆盖需求中的全部实体，否则重新规划。",
    "Intent Understanding": "在需求解析阶段输出结构化槽位并回显给用户确认；缺失主体或场景时先澄清再执行。",
    "Quality": "对动作和风格类失败样本加入提示词模板与参考图；对困难动作启用多候选生成 + VLM 选优。",
    "Delivery": "导出后校验文件可解码与 moov 位置，失败自动重新封装。",
    "Execution": "为长任务增加超时预算与进度心跳，超时自动降级为分段生成。",
}


def suggest(s: Session, run_id: str) -> list[ImprovementRecord]:
    run = s.get(BenchmarkRun, run_id)
    av = s.get(AgentVersion, run.agent_version_id)
    m = run.metrics or {}
    out = []
    worst_cat = ", ".join(f"{c} {v:.0%}" for c, v in sorted(m.get("category_success", {}).items(), key=lambda kv: kv[1])[:2])
    for fc, cnt in list(m.get("failure_categories", {}).items())[:3]:
        if fc in ("Unclassified",) or cnt < 1:
            continue
        from ..models import EvaluationResult
        ex = [e.execution_id for e in s.scalars(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == run_id,
                                                                              EvaluationResult.failure_category == fc)).all()][:6]
        proposal = SUGGEST.get(fc, "人工分析代表性样本后制定方案。")
        by = "ai-template"
        if llm.available():
            try:
                q = llm.chat_json("You are a video-agent product engineer. Reply JSON {\"proposal\": \"...\"} in Chinese, 1-2 sentences, concrete.",
                                  f"Agent {av.key}. Failure category {fc} occurs {cnt} times. Weakest task categories: {worst_cat}. Suggest a fix.")
                proposal, by = q.get("proposal") or proposal, "ai-llm"
            except Exception:
                pass
        rec = ImprovementRecord(id=new_id("imp"), title=f"{av.label} · {fc}（{cnt} 例）",
                                problem=f"{av.key} 在基准 {run.name} 中有 {cnt} 个任务失败于 {fc}：{FAILURE_TAXONOMY.get(fc, '')}。最弱类别：{worst_cat}",
                                evidence={"benchmark_run_id": run_id, "execution_ids": ex}, proposal=proposal, proposed_by=by,
                                status="proposed", before_agent_version=av.key, before_run_id=run_id)
        s.add(rec)
        out.append(rec)
    s.flush()
    return out


def verify(s: Session, rec: ImprovementRecord, after_run_id: str, who: str) -> ImprovementRecord:
    before, after = s.get(BenchmarkRun, rec.before_run_id), s.get(BenchmarkRun, after_run_id)
    mb, ma = before.metrics, after.metrics
    cats = sorted(set(mb.get("category_success", {})) | set(ma.get("category_success", {})))
    delta = {c: round(ma.get("category_success", {}).get(c, 0) - mb.get("category_success", {}).get(c, 0), 4) for c in cats}
    rec.after_run_id = after_run_id
    rec.after_agent_version = s.get(AgentVersion, after.agent_version_id).key
    from .benchmark import results as bench_results
    b = {r.task_id: r.success for r in bench_results(s, before.id)}
    a = {r.task_id: r.success for r in bench_results(s, after.id)}
    common = sorted(set(b) & set(a))
    fixed = [t for t in common if not b[t] and a[t]]
    regressed = [t for t in common if b[t] and not a[t]]
    persistent = [t for t in common if not b[t] and not a[t]]
    sb = ((mb.get("workflow") or {}).get("stage_pass_rate") or {})
    sa = ((ma.get("workflow") or {}).get("stage_pass_rate") or {})
    stage_delta = {k: round(sa.get(k, 0) - sb.get(k, 0), 4) for k in sorted(set(sb) | set(sa))}
    rec.outcome = {"success_rate": [mb.get("success_rate"), ma.get("success_rate")],
                   "avg_quality": [mb.get("avg_quality"), ma.get("avg_quality")],
                   "improved_categories": {c: d for c, d in delta.items() if d > 0.001},
                   "regressed_categories": {c: d for c, d in delta.items() if d < -0.001},
                   "regression_rate": ma.get("regression_rate"), "regressed_tasks": ma.get("regressed_tasks", []),
                   "verified_at": time.time(),
                   # spec v3 §3 Stage 8 / §9: the regression gate across the same tasks
                   "gate": "regressions_detected" if regressed else ("safe_to_release" if common else "not_comparable"),
                   "same_dataset": before.dataset_version_id == after.dataset_version_id,
                   "fixed_tasks": fixed, "newly_regressed_tasks": regressed, "persistent_failures": persistent,
                   "stage_delta": stage_delta,
                   # a verification subset (task_ids) is compared on the tasks both runs share, never 54 tasks vs 8
                   "same_tasks": {"tasks": len(common),
                                  "success_before": round(sum(b[t] for t in common) / len(common), 4) if common else None,
                                  "success_after": round(sum(a[t] for t in common) / len(common), 4) if common else None,
                                  "subset": len(common) < max(len(b), len(a))}}
    rec.status, rec.decided_by = "verified", who
    s.flush()
    return rec


def agreement(s: Session) -> dict:
    """AI vs human on the same runs, per judge version (spec v2 §4.5). The human review is the reference.

    Only each run's latest review counts; rejected samples have no verdict to compare; reviews written by the
    seed script are not human judgement. A review of a run the AI could not judge (verdict needs_review, or a judge
    that did not run) has nothing to agree with: it is counted apart. Mock runs are shown separately and never
    decide anything."""
    latest: dict[str, HumanReview] = {}
    for hr in s.scalars(select(HumanReview).order_by(HumanReview.created_at)):
        if not hr.reviewer.startswith("seed-"):
            latest[hr.execution_id] = hr
    groups: dict[tuple, list] = {}
    no_verdict: dict[tuple, int] = {}
    stage_hits: dict[str, int] = {}
    for eid, hr in latest.items():
        ann, exe = s.get(Annotation, hr.annotation_id), s.get(Execution, eid)
        if hr.decision == "reject_sample" or not ann or not exe:
            continue
        # spec v5.2 E52-1: which workflow stages people overrode (each review counts a stage once)
        stage_of = {r["code"]: str(r.get("verification") or "").split(":", 1)[-1] for r in ann.results or []
                    if str(r.get("verification") or "").startswith(("wf:", "stage:"))}
        hit = {o.get("stage") or stage_of.get(o.get("code")) for o in hr.overrides or [] if o.get("from") != o.get("to")}
        for st in hit - {None, ""}:
            stage_hits[st] = stage_hits.get(st, 0) + 1
        # spec v3: live workflow, imported and full live runs are real evidence; only the simulator is not
        key = (ann.judge_version, "mock" if exe.mode == "mock" or exe.origin == "mock" else "real")
        groups.setdefault(key, [])
        if ann.verdict == "needs_review" or not annotation.reusable(ann):
            no_verdict[key] = no_verdict.get(key, 0) + 1
            continue
        changed = {o["code"]: o["to"] for o in hr.overrides or []}
        diffs = []
        for r in ann.results or []:
            if r.get("score") is None:
                continue
            human = changed.get(r["code"], r["score"])
            if human is not None:
                diffs.append((r.get("dimension") or r["code"], abs(human - r["score"])))
        groups[key].append((ann.success == hr.final_success, diffs, bool(ann.success), bool(hr.final_success)))
    rows = []
    for (judge_version, origin), items in sorted(groups.items()):
        n = len(items)
        by_dim: dict[str, list] = {}
        for _, diffs, _ai, _human in items:
            for dim, d in diffs:
                by_dim.setdefault(dim, []).append(d)
        rate = sum(it[0] for it in items) / n if n else None
        # spec v5.2 E52-1: the confusion counts behind the agreement (positive = the run passes)
        conf = {"tp": sum(1 for it in items if it[2] and it[3]), "tn": sum(1 for it in items if not it[2] and not it[3]),
                "fp": sum(1 for it in items if it[2] and not it[3]), "fn": sum(1 for it in items if not it[2] and it[3])}
        conclusive = origin == "real" and n >= config.AGREEMENT_MIN_SAMPLES
        parts = str(judge_version).split("+", 1)
        rows.append({"judge_version": judge_version, "origin": origin, "n": n,
                     "rules_version": parts[0] if str(judge_version).startswith("wf-rules") else "",
                     "text_judge_version": parts[1] if str(judge_version).startswith("wf-rules") and len(parts) > 1 else "",
                     "kind": "workflow" if str(judge_version).startswith("wf-rules") else
                             ("domain" if "@" in str(judge_version) else "film"),
                     "agreement": round(rate, 4) if n else None, "no_verdict": no_verdict.get((judge_version, origin), 0),
                     "score_diff": {k: round(sum(v) / len(v), 4) for k, v in sorted(by_dim.items())},
                     "conclusive": conclusive, "meets_target": rate >= config.AGREEMENT_TARGET if conclusive else None,
                     **conf})
    real = [r for r in rows if r["origin"] == "real"]
    real_n = sum(r["n"] for r in real)
    real_rate = (sum(r["tp"] + r["tn"] for r in real) / real_n) if real_n else None
    conclusive = real_n >= config.AGREEMENT_MIN_SAMPLES
    summary = {"real_n": real_n, "real_agreement": round(real_rate, 4) if real_rate is not None else None,
               "real_tp": sum(r["tp"] for r in real), "real_tn": sum(r["tn"] for r in real),
               "real_fp": sum(r["fp"] for r in real), "real_fn": sum(r["fn"] for r in real),
               "real_no_verdict": sum(r["no_verdict"] for r in real),
               "conclusive": conclusive, "meets_target": (real_rate >= config.AGREEMENT_TARGET) if conclusive else None}
    stages = [{"stage": k, "count": v} for k, v in sorted(stage_hits.items(), key=lambda kv: (-kv[1], kv[0]))][:5]
    return {"target": config.AGREEMENT_TARGET, "min_samples": config.AGREEMENT_MIN_SAMPLES, "rows": rows,
            "stage_disagreements": stages, "summary": summary}
