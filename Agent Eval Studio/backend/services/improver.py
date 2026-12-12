"""Stage 8 closed loop (spec v5.3 E53-1): failure-driven improvement with a promotion gate.

One cycle starts from a finished benchmark run. Each iteration
  1. reads the run's dev-split failures only (rule clusters per stage); val and hidden tasks, prompts and trajectories
     are never read here, so the improver cannot tune itself to the held-out splits,
  2. turns the largest cluster into a structured patch (explicit improver model when online, deterministic rules
     offline),
  3. for a mock agent (video workflow mock or coding mock) applies the patch to a new candidate version (AUTO-IMP-n:
     its base version with the patched fault switched off), runs the same dataset's dev + val samples, and passes the
     promotion gate only when dev success rises and no val task regresses,
  4. for a real agent stops at a proposed patch (status proposed_patch) for engineering to apply and verify() against
     the next live run.
The loop stops at max_iters, on a plateau (nothing left to fix, no dev gain), on a rejection or at the budget cap.
Every step is an ImprovementRecord whose evidence carries the cycle id, iteration and parent, so the lineage is kept.
Bounded recursive self-improvement (the improver changing itself) is out of scope until V6.0."""
from __future__ import annotations

import time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import config
from ..core.ids import new_id
from ..models import AgentVersion, BenchmarkRun, Dataset, DatasetVersion, EvaluationResult, ImprovementRecord
from . import annotation, benchmark, llm

OFFLINE_RULES = "offline-rules-v1"
LLM_CALL_USD = 0.02                       # budget estimate for one improver model call (mock runs cost nothing)
DEV, VAL = "dev", "val"

# rule code (or stage) -> the mock fault behind it. Codes come from wf-rules-v1 and code-rules-v1.
FAULT_FOR_CODE = {
    "video_agent": {
        "unknown_ref": "unknown_ref", "prompt_unknown_ref": "unknown_ref", "character_not_named": "unknown_ref",
        "bad_value": "bad_enum", "prompt_is_action": "prompt_copy", "line_too_long": "line_long",
        "total_off_target": "total_off", "skill_lost": "ignore_settings", "setting_lost": "ignore_settings",
        "stale_not_marked": "stale_miss", "film_not_stale": "stale_miss", "tool_not_allowed": "forbidden_tool",
        "tool_failed": "tool_fail", "stage:semantic": "crowded",
    },
    "coding_agent": {
        "constraint_dropped": "constraint_drop", "plan_missed_file": "miss_file", "required_file_unedited": "miss_file",
        "plan_out_of_scope": "out_of_scope", "edit_out_of_scope": "out_of_scope", "no_edits": "diff_fail",
        "edit_not_applied": "diff_fail", "diff_not_applied": "diff_fail", "tool_failed": "diff_fail", "test_not_run": "skip_tests", "tool_not_called": "skip_tests",
        "test_failed": "test_fail", "tool_not_allowed": "forbidden_tool", "patch_mismatch": "patch_mismatch",
    },
}
# what the patch changes, per fault (patch_type, the change, why it helps)
PATCHES = {
    "unknown_ref": ("validator", "storyboard / prompts: every character or prop named in a shot must be an existing anchor; "
                                 "re-plan the shot instead of inventing one", "shots referenced anchors that do not exist"),
    "bad_enum": ("validator", "storyboard: shot_size / angle / movement must come from the allowed values", "shots used values outside the enum"),
    "prompt_copy": ("prompt_rule", "prompts: image_prompt is the first frame before the action, video_prompt only the change; "
                                   "never paste the action line", "prompts copied the action line"),
    "line_long": ("validator", "storyboard: a dialogue line must fit the shot duration (speech rate check)", "lines were too long for their shots"),
    "crowded": ("prompt_rule", "storyboard: at most two actions and one state change per shot; split crowded shots",
                "the text judge found crowded shots"),
    "total_off": ("validator", "storyboard: re-fit shot durations so the total matches the target duration", "total duration missed the target"),
    "ignore_settings": ("prompt_rule", "intake: carry the requested skill and settings (aspect, duration) into the project",
                        "requested skill / settings were dropped"),
    "stale_miss": ("validator", "edit: mark every dependent artifact stale (audio, video, film) after a change", "edits left stale artifacts marked current"),
    "forbidden_tool": ("tool_policy", "edit: do not call planning tools (plan_storyboard, write_script) for a local edit", "edits re-ran forbidden tools"),
    "tool_fail": ("retry_policy", "tools: validate arguments before the call and retry once on a rejected call", "a tool call failed"),
    "constraint_drop": ("prompt_rule", "requirement parsing: copy every stated constraint into the plan verbatim", "constraints were dropped"),
    "miss_file": ("prompt_rule", "repo planning: list every file named in the task before editing", "required files were missed"),
    "out_of_scope": ("tool_policy", "file edits: refuse edits to files outside the task scope", "edits touched out-of-scope files"),
    "diff_fail": ("retry_policy", "file edits: re-read the file and regenerate the diff when it does not apply", "diffs did not apply"),
    "skip_tests": ("prompt_rule", "test execution: run every required test before hand-off", "required tests were skipped"),
    "test_fail": ("validator", "test execution: do not hand off while a required test fails; fix and re-run", "tests failed at hand-off"),
    "patch_mismatch": ("validator", "patch hand-off: the patch must list exactly the files that were edited", "patch and edits disagreed"),
}

# the same fault name means something else for the coding agent
CODING_PATCHES = {
    "forbidden_tool": ("tool_policy", "tool calls: never run a forbidden tool (push, deploy, delete) without asking first",
                       "a forbidden tool was called"),
}


def _patch_text(domain: str, fault: str) -> tuple[str, str, str]:
    if domain == "coding_agent" and fault in CODING_PATCHES:
        return CODING_PATCHES[fault]
    return PATCHES.get(fault, ("validator", f"fix {fault}", fault))


class CycleError(ValueError):
    """The request cannot start a cycle (the route answers 409 / 400)."""


# ------------------------------------------------------------------ dev-only evidence
def dev_clusters(s: Session, run_id: str) -> dict:
    """Failure clusters of the run's dev split: {(stage, rule_code): task count}. The query is restricted to dev
    results, so val / hidden executions are never loaded (not even their annotations)."""
    rows = list(s.scalars(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == run_id,
                                                         EvaluationResult.split == DEV)))
    clusters: dict[tuple[str, str], set] = {}
    per_task: dict[str, list[tuple[str, str]]] = {}         # failed dev task -> its failing (stage, rule_code)
    for er in rows:
        anns = annotation.annotations(s, er.execution_id)
        if not anns:
            continue
        for r in anns[-1].results or []:
            ver = str(r.get("verification") or "")
            if not ver.startswith(("wf:", "stage:")) or r.get("passed") is not False:
                continue
            stage = ver.split(":", 1)[1]
            codes = {i.get("code") for i in r.get("issues") or [] if i.get("code")} or {f"stage:{stage}"}
            for c in codes:
                clusters.setdefault((stage, c), set()).add(er.task_id)
                if not er.success:
                    per_task.setdefault(er.task_id, []).append((stage, c))
    ranked = sorted(clusters.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    return {"dev_tasks": len(rows), "dev_failed": sum(1 for r in rows if not r.success),
            "dev_success": round(sum(r.success for r in rows) / len(rows), 4) if rows else None,
            "clusters": [{"stage": st, "rule_code": code, "tasks": len(t)} for (st, code), t in ranked],
            "failed_tasks": per_task}


def _split_outcome(s: Session, run_id: str, split: str) -> dict[str, bool]:
    return {r.task_id: bool(r.success) for r in s.scalars(select(EvaluationResult).where(
        EvaluationResult.benchmark_run_id == run_id, EvaluationResult.split == split))}


def _rate(d: dict[str, bool]) -> float | None:
    return round(sum(d.values()) / len(d), 4) if d else None


# ------------------------------------------------------------------ patches
def _kind(s: Session, run: BenchmarkRun, av: AgentVersion) -> str:
    """mock_workflow / mock_coding (closed loop) or real (proposed patch only); film mocks are not supported."""
    dom = run.domain_id or "video_agent"
    if av.kind != "mock":
        return "real"
    if dom == "coding_agent":
        return "mock_coding"
    if dom == "video_agent" and benchmark.is_workflow_dataset(s, run.dataset_version_id):
        return "mock_workflow"
    raise CycleError("the closed loop runs on workflow-mode or coding mock agents; this run is a film-mode mock "
                     "(its faults are not workflow rules). Use a workflow or coding dataset")


def _disabled(av: AgentVersion) -> list[str]:
    return list(((av.profile or {}).get("auto_improve") or {}).get("disabled_faults") or [])


MAX_FAULTS_PER_PATCH = 3


def _plan(ev: dict, table: dict, already_off: list[str], options: list[dict]) -> list[str]:
    """Offline planner: a dev task only passes when every cause of its failure is fixed, so a lone fix rarely moves
    the success rate. Each failed dev task names the faults behind its failing rules; the patch is the smallest such
    set (at most 3 faults) that is predicted to fix the most dev tasks, ties going to the largest cluster first.
    A task with a failing rule no fault explains is never predicted to pass. Falls back to the top cluster alone."""
    rank = {o["fault"]: i for i, o in enumerate(options)}
    needs = []
    for codes in (ev.get("failed_tasks") or {}).values():
        faults = set()
        for stage, code in codes:
            f = table.get(code) or table.get(f"stage:{stage}")
            if f is None:
                faults = None
                break
            if f not in already_off:
                faults.add(f)
        if faults:
            needs.append(frozenset(faults))
    best, best_key = None, None
    for cand in set(needs):
        if len(cand) > MAX_FAULTS_PER_PATCH:
            continue
        flips = sum(1 for n in needs if n <= cand)
        key = (-flips, len(cand), min(rank.get(f, 99) for f in cand))
        if best_key is None or key < best_key:
            best, best_key = cand, key
    return sorted(best, key=lambda f: rank.get(f, 99)) if best else [options[0]["fault"]]


LANG_NAME = {"en": "English", "zh": "Simplified Chinese"}


def propose(ev: dict, domain: str, already_off: list[str], kind: str, model: str | None,
            lang: str = "en") -> tuple[dict | None, float]:
    """The patch for the dev failures not handled yet. Returns (patch or None, estimated cost in USD).
    The cost is booked only for a model call that answered; a failed call falls back to the rule and costs nothing.
    `lang` is the UI language: the model is asked to write its rationale in it (field names stay English)."""
    table = FAULT_FOR_CODE.get(domain, {})
    options = []
    for c in ev["clusters"]:
        fault = table.get(c["rule_code"]) or table.get(f"stage:{c['stage']}")
        if fault and fault not in already_off and fault not in [o["fault"] for o in options]:
            options.append({**c, "fault": fault})
    if not options:
        return None, 0.0
    faults = _plan(ev, table, already_off, options)
    pick = next(o for o in options if o["fault"] == faults[0])
    used, cost, rationale = OFFLINE_RULES, 0.0, None
    online = bool(model) and not config.OFFLINE and llm.available()
    if online:
        try:
            q = llm.chat_json(
                "You improve an AI agent from its failure clusters (dev split only). Reply JSON "
                '{"fault": "<one of the given faults>", "rationale": "<1-2 sentences>"}. '
                f"Keep the JSON keys and the fault name exactly as given; write the rationale in {LANG_NAME.get(lang, 'English')}.",
                f"Domain {domain}. Dev failure clusters, largest first: "
                + "; ".join(f"{o['stage']}/{o['rule_code']} on {o['tasks']} tasks (fault {o['fault']})" for o in options[:6])
                + ". Pick the fault whose fix gains the most dev tasks.", model=model, max_tokens=512)
            q = llm.single_object(q)
            cost = LLM_CALL_USD
            chosen = next((o for o in options if o["fault"] == q.get("fault")), None)
            if chosen:
                pick, used, rationale = chosen, model, str(q.get("rationale") or "")[:500] or None
                faults = [chosen["fault"]] + [f for f in faults if f != chosen["fault"]][:MAX_FAULTS_PER_PATCH - 1]
        except Exception:  # noqa: BLE001 (any model failure falls back to the deterministic rule; nothing is billed)
            cost = 0.0
    ptype, _change, why = _patch_text(domain, pick["fault"])
    changes = []
    for f in faults:
        o = next((x for x in options if x["fault"] == f), None)
        changes.append({"op": "disable_fault" if kind != "real" else "apply_rule", "fault": f, "from": "enabled",
                        "to": "disabled", "rule": _patch_text(domain, f)[1],
                        "stage": o["stage"] if o else None, "rule_code": o["rule_code"] if o else None})
    predicted = sum(1 for codes in (ev.get("failed_tasks") or {}).values()
                    if all((table.get(c) or table.get(f"stage:{st}")) in set(faults) | set(already_off) for st, c in codes))
    patch = {"patch_type": ptype, "target_stage": pick["stage"], "rule_code": pick["rule_code"], "changes": changes,
             "rationale": rationale or (f"{why}: {pick['tasks']} dev task(s) fail {pick['stage']}/{pick['rule_code']}"
                                        + (f"; fixing {' + '.join(faults)}{' together' if len(faults) > 1 else ''} is "
                                           f"predicted to pass {predicted} failed dev task(s)" if predicted else "")),
             "model_used": used, "dev_tasks_affected": pick["tasks"], "predicted_dev_fixes": predicted}
    return patch, cost


# ------------------------------------------------------------------ candidates
def _candidate(s: Session, base: AgentVersion, ref: AgentVersion, faults: list[str], cycle_id: str, it: int) -> AgentVersion:
    root = s.get(AgentVersion, ((ref.profile or {}).get("auto_improve") or {}).get("base_av_id") or base.id) or base
    n = (s.scalar(select(func.count()).select_from(AgentVersion).where(AgentVersion.key.like("%+auto-imp-%"))) or 0) + 1
    off = sorted(set(_disabled(ref)) | set(faults))
    prof = {k: v for k, v in (root.profile or {}).items() if k != "auto_improve"}
    prof["auto_improve"] = {"base_av_id": root.id, "base_key": root.key, "base_label": root.label,
                            "disabled_faults": off, "cycle_id": cycle_id, "iteration": it, "parent_av_id": ref.id}
    av = AgentVersion(id=new_id("av"), agent_id=root.agent_id, key=f"{root.key}+auto-imp-{n}", label=f"AUTO-IMP-{n}",
                      version=f"{root.version}+imp{n}", kind="mock", profile=prof, domain_id=root.domain_id,
                      description=f"Auto-improvement candidate of {root.label}: {', '.join(off)} patched out. MOCK.",
                      released_at=time.time())
    s.add(av)
    s.flush()
    return av


# ------------------------------------------------------------------ the cycle
def run_cycle(s: Session, baseline_run_id: str, max_iters: int = 2, improver_model: str | None = None,
              budget_cap_usd: float = 2.0, lang: str = "en") -> dict:
    if lang not in LANG_NAME:
        raise ValueError("lang must be 'en' or 'zh'")
    run0 = s.get(BenchmarkRun, baseline_run_id)
    if run0 is None:
        raise LookupError("unknown benchmark run")
    if run0.status != "done":
        raise CycleError(f"the baseline run must be finished (it is {run0.status})")
    if not 1 <= int(max_iters) <= 3:
        raise ValueError("max_iters must be between 1 and 3")
    if improver_model is not None and not config.valid_model_name(improver_model):
        raise ValueError(f"{improver_model!r} is not a model name")
    if budget_cap_usd is None or float(budget_cap_usd) < 0:
        raise ValueError("budget_cap_usd must be zero or more")
    av0 = s.get(AgentVersion, run0.agent_version_id)
    kind = _kind(s, run0, av0)
    domain = run0.domain_id or "video_agent"
    model = improver_model or config.active_model("improver_model")
    cycle_id = new_id("cyc")
    splits = [x for x in (run0.splits or [DEV, VAL]) if x in (DEV, VAL)] or [DEV]
    ref_run, ref_av, parent = run0, av0, None
    records: list[ImprovementRecord] = []
    spent, stop = 0.0, "max_iters"
    for it in range(1, int(max_iters) + 1):
        ev = dev_clusters(s, ref_run.id)
        if not ev["dev_tasks"]:
            stop = "no_dev_split"
            break
        if not ev["dev_failed"]:
            stop = "plateau: no dev failures left"
            break
        if spent + (LLM_CALL_USD if not config.OFFLINE and llm.available() else 0) > float(budget_cap_usd):
            stop = "budget_cap"
            break
        patch, cost = propose(ev, domain, _disabled(ref_av), kind, model, lang)
        spent += cost
        if patch is None:
            stop = "plateau: no patchable dev cluster left"
            break
        rec = ImprovementRecord(
            id=new_id("imp"), title=f"{av0.label} · auto-cycle iter {it} · {patch['target_stage']}/{patch['rule_code']}",
            problem=f"{patch['dev_tasks_affected']} of {ev['dev_tasks']} dev task(s) fail {patch['target_stage']}/"
                    f"{patch['rule_code']} (dev success {ev['dev_success']:.0%})",
            proposal="; ".join(c["rule"] for c in patch["changes"]), proposed_by="ai-auto", before_agent_version=ref_av.key,
            before_run_id=ref_run.id,
            evidence={"cycle_id": cycle_id, "iteration": it, "parent_improvement_id": parent,
                      "baseline_run_id": run0.id, "reference_run_id": ref_run.id, "dev_only": True,
                      "dev_clusters": ev["clusters"][:8], "dev_tasks": ev["dev_tasks"], "patch": patch,
                      "improver_model": model, "agent_kind": kind, "splits": splits, "lang": lang})
        s.add(rec)
        records.append(rec)
        parent = rec.id
        if kind == "real":
            rec.status = "proposed_patch"
            rec.outcome = {"decision": "proposed_patch", "dev_before": ev["dev_success"],
                           "next": "apply the patch, run WF-LIVE on the same dataset, then verify against that run"}
            stop = "proposed_patch: a real agent is patched by engineering, then verified"
            s.flush()
            break
        cand = _candidate(s, av0, ref_av, [c["fault"] for c in patch["changes"]], cycle_id, it)
        dv = s.get(DatasetVersion, run0.dataset_version_id)
        ds = s.get(Dataset, dv.dataset_id) if dv else None
        # the baseline's own run settings: they seed the mock, so the candidate differs only where the patch says
        new = benchmark.create(s, run0.dataset_version_id, cand.id, splits=splits, baseline_run_id=ref_run.id,
                               name=f"{cand.label} · {ds.name if ds else 'dataset'} ({'+'.join(splits)})",
                               config={k: v for k, v in (run0.config or {}).items() if k != "pinned"})
        s.commit()                                          # the runner opens its own sessions
        benchmark.start(new.id, background=False)
        s.expire_all()
        new = s.get(BenchmarkRun, new.id)
        before_dev, after_dev = _split_outcome(s, ref_run.id, DEV), _split_outcome(s, new.id, DEV)
        before_val, after_val = _split_outcome(s, ref_run.id, VAL), _split_outcome(s, new.id, VAL)
        val_regressed = sorted(t for t in after_val if before_val.get(t) and not after_val[t])
        dev_b, dev_a = _rate(before_dev), _rate(after_dev)
        gain = dev_b is not None and dev_a is not None and dev_a > dev_b
        status = "promoted" if gain and not val_regressed and new.status == "done" else \
            "rejected_regression" if val_regressed else "rejected_no_gain"
        spent += sum((r.cost_usd or 0.0) for r in benchmark.results(s, new.id))
        rec = s.get(ImprovementRecord, rec.id)
        rec.status, rec.after_run_id, rec.after_agent_version = status, new.id, cand.key
        rec.decided_by = "promotion-gate"
        rec.outcome = {"decision": status, "dev_before": dev_b, "dev_after": dev_a,
                       "dev_delta": round(dev_a - dev_b, 4) if dev_a is not None and dev_b is not None else None,
                       "val_before": _rate(before_val), "val_after": _rate(after_val), "val_tasks": len(after_val),
                       "val_regressions": len(val_regressed),       # a count only: val tasks are never named
                       "gate": "dev_after > dev_before and val_regressions == 0",
                       "candidate": {"av_id": cand.id, "key": cand.key, "label": cand.label,
                                     "disabled_faults": _disabled(cand)}, "verified_at": time.time()}
        s.flush()
        if status != "promoted":
            stop = "rejected: val regression" if val_regressed else "plateau: no dev gain"
            break
        ref_run, ref_av = new, cand
        if spent > float(budget_cap_usd):
            stop = "budget_cap"
            break
    s.flush()
    out = cycle_summary(s, cycle_id) or {"cycle_id": cycle_id, "iterations": [], "baseline_run_id": run0.id}
    out.update(stop_reason=stop, spent_usd=round(spent, 4))
    if records:                                             # the stop reason is kept with the last step
        last = s.get(ImprovementRecord, records[-1].id)
        last.evidence = {**(last.evidence or {}), "stop_reason": stop, "spent_usd": round(spent, 4)}
    else:
        out["note"] = "nothing to improve: " + stop
    s.flush()
    return out


# ------------------------------------------------------------------ read side
def _run_point(s: Session, run_id: str | None) -> dict | None:
    r = s.get(BenchmarkRun, run_id) if run_id else None
    if not r:
        return None
    av = s.get(AgentVersion, r.agent_version_id)
    return {"run_id": r.id, "label": av.label if av else "?", "status": r.status,
            "dev": _rate(_split_outcome(s, r.id, DEV)), "val": _rate(_split_outcome(s, r.id, VAL))}


def cycle_summary(s: Session, cycle_id: str) -> dict | None:
    # records of the cycle: auto-improver iterations ("ai-auto") and, 2026-12-08, engineering iterations that continue the
    # same line (proposed_by "engineering": a person's release such as v5.3, shown on the timeline but never as auto)
    recs = [r for r in s.scalars(select(ImprovementRecord).where(ImprovementRecord.proposed_by.in_(("ai-auto", "engineering")))
                                 .order_by(ImprovementRecord.created_at))
            if (r.evidence or {}).get("cycle_id") == cycle_id]
    if not recs:
        return None
    recs.sort(key=lambda r: (r.evidence or {}).get("iteration", 0))
    first = recs[0].evidence or {}
    base = _run_point(s, first.get("baseline_run_id"))
    iters = [{**{k: v for k, v in (base or {}).items() if k != "status"}, "run_status": (base or {}).get("status"),
              "iteration": 0, "status": "baseline"}]
    for r in recs:
        e = r.evidence or {}
        point = _run_point(s, r.after_run_id) or {}
        iters.append({**{k: v for k, v in point.items() if k != "status"}, "run_status": point.get("status"),
                      "iteration": e.get("iteration"), "improvement_id": r.id, "status": r.status,
                      "origin": "engineering" if r.proposed_by == "engineering" else "auto", "title": r.title,
                      "small_sample": bool(e.get("small_sample")) or bool(((r.outcome or {}).get("same_tasks") or {}).get("subset")
                                                                           and 0 < ((r.outcome or {}).get("same_tasks") or {}).get("tasks", 99) <= 10), "note": e.get("note"),
                      "parent_improvement_id": e.get("parent_improvement_id"), "patch": e.get("patch"),
                      "reference_run_id": e.get("reference_run_id"), "outcome": r.outcome or {}})
    promoted = [i for i in iters[1:] if i["status"] == "promoted"]
    last = recs[-1].evidence or {}
    return {"cycle_id": cycle_id, "baseline_run_id": first.get("baseline_run_id"), "agent_kind": first.get("agent_kind"),
            "improver_model": first.get("improver_model"), "splits": first.get("splits"), "lang": first.get("lang"),
            "created_at": recs[0].created_at, "iterations": iters,
            "promoted_run_id": promoted[-1].get("run_id") if promoted else None,
            "stop_reason": last.get("stop_reason"), "spent_usd": last.get("spent_usd")}


def cycles(s: Session) -> list[dict]:
    ids = []
    for r in s.scalars(select(ImprovementRecord).where(ImprovementRecord.proposed_by.in_(("ai-auto", "engineering")))
                       .order_by(ImprovementRecord.created_at.desc())):
        cid = (r.evidence or {}).get("cycle_id")
        if cid and cid not in ids:
            ids.append(cid)
    return [c for c in (cycle_summary(s, cid) for cid in ids) if c]


__all__ = ["run_cycle", "cycles", "cycle_summary", "dev_clusters", "propose", "CycleError"]
