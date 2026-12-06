"""Domain-agnostic stage view of one execution (spec v3 §5.2, §11.4 GET /api/executions/{eid}/stages) and the
stage-log ingestion hook for agents that expose per-stage outputs and self-repair attempts (Wanjing I1).

Stage logs are stored as append-only ExecutionEvent rows (kind "stage_log"): the raw execution is never rewritten."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import domains
from ..core.ids import new_id
from ..models import Annotation, Artifact, Execution, ExecutionEvent, HumanReview, Task, ToolCall
from . import annotation

NOT_PROVIDED = "not_provided_by_agent"


def _pack(task: Task | None) -> domains.DomainPack:
    did = task.domain_id if task else None
    return domains.get(did) if domains.exists(did) else domains.get(None)


def _latest(s: Session, eid: str) -> Annotation | None:
    return s.scalar(select(Annotation).where(Annotation.execution_id == eid).order_by(Annotation.created_at.desc()).limit(1))


def stage_logs(s: Session, eid: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for ev in s.scalars(select(ExecutionEvent).where(ExecutionEvent.execution_id == eid, ExecutionEvent.kind == "stage_log")
                        .order_by(ExecutionEvent.seq)):
        out.setdefault(ev.stage, []).append(ev.data or {})
    return out


def repair_summary(logs: list[dict] | None, verdict: str | None) -> dict:
    """passed_first_try vs passed_after_repair (spec v3 §5.2 item 3). Without logs from the agent: not provided."""
    if not logs:
        return {"status": NOT_PROVIDED}
    last = logs[-1]
    attempts = len(last.get("repair_attempts") or [])
    passed = verdict == "pass"
    return {"status": "provided", "repair_attempts": attempts, "runs": last.get("runs", 1),
            "initial_violations": len(last.get("initial_validation") or []),
            "final_violations": len(last.get("final_validation") or []),
            "passed_first_try": passed and attempts == 0, "passed_after_repair": passed and attempts > 0,
            "agent_reported_first_try_ok": last.get("passed_first_try")}


def view(s: Session, exe: Execution) -> dict:
    task = s.get(Task, exe.task_id)
    pack = _pack(task)
    ann = _latest(s, exe.id)
    verdicts = dict((ann.stage_verdicts if ann else None) or {})
    if ann and not verdicts and pack.id == "video_agent":
        from ..domains.video import stage_verdicts_from_rows
        verdicts = stage_verdicts_from_rows(ann.results)
    rows = {str(r.get("verification", "")).split(":", 1)[-1]: r for r in (ann.results if ann else []) or []}
    # a person's stage verdict wins over the rules (append-only: the annotation itself is unchanged)
    hr = s.scalar(select(HumanReview).where(HumanReview.execution_id == exe.id).order_by(HumanReview.created_at.desc()).limit(1))
    human = {}
    for o in (hr.overrides if hr else []) or []:
        if o.get("stage"):
            human[o["stage"]] = {"status": "pass" if o.get("to") == 1.0 else "fail", "reason": o.get("reason", ""),
                                 "reviewer": hr.reviewer}
    for st, h in human.items():
        verdicts[st] = {**(verdicts.get(st) or {}), "status": h["status"], "by": "human", "reviewer": h["reviewer"],
                        "reason": h["reason"]}
    tools: dict[str, list] = {}
    for tc in s.scalars(select(ToolCall).where(ToolCall.execution_id == exe.id).order_by(ToolCall.seq)):
        tools.setdefault(tc.stage_id or "unmapped", []).append(
            {"seq": tc.seq, "name": tc.name, "status": tc.status, "validation_status": tc.validation_status,
             "args": tc.args, "result": tc.result})
    logs = stage_logs(s, exe.id)
    stages = []
    for st in pack.stages:
        v = verdicts.get(st.id) or {}
        r = rows.get(st.id) or {}
        stages.append({**st.to_dict(), "status": v.get("status") or ("not_evaluated" if ann is None else "not_applicable"),
                       "by": v.get("by", "rules"), "human_reason": v.get("reason", ""),
                       "hard_issues": v.get("hard_issues", 0), "issues": r.get("issues") or [], "evidence": r.get("evidence"),
                       "judge": r.get("judge"), "tool_calls": tools.get(st.id, []),
                       "repair": repair_summary(logs.get(st.id), v.get("status"))})
    arts = [{"id": a.id, "kind": a.kind, "label": a.label, "evidence_role": a.evidence_role,
             "scored": a.evidence_role != "demo_media_non_scoring",
             "note": "Demonstration artifact: not scored" if a.evidence_role == "demo_media_non_scoring" else ""}
            for a in s.scalars(select(Artifact).where(Artifact.execution_id == exe.id))]
    first = pack.first_failing_stage(verdicts)
    return {"execution_id": exe.id, "domain_id": pack.id, "domain_version": pack.version, "task_kind": task.task_kind if task else "",
            "provenance": {"execution_source": exe.execution_source, "badge": domains.provenance_badge(exe.execution_source),
                           "media_mode": exe.media_mode, "cost_status": exe.cost_status, "token_usage": exe.token_usage or {},
                           "origin": exe.origin, "mode": exe.mode},
            "status": exe.status, "annotation_id": ann.id if ann else None,
            "judge_version": ann.judge_version if ann else "", "scoring_version": ann.scoring_version if ann else "",
            "first_failing_stage": first, "first_failing_stage_name": pack.stage_name(first) if first else "",
            "semantic": verdicts.get("semantic"), "final": annotation.final_verdict(s, exe.id), "human_stage_overrides": human,
            "stages": stages, "unmapped_tool_calls": tools.get("unmapped", []), "artifacts": arts,
            "stage_logs_provided": bool(logs)}


def import_stage_logs(s: Session, exe: Execution, payload: dict) -> dict:
    """Append the agent's per-stage records: {"stages": {stage_id: {"initial_output", "repair_attempts": [...],
    "final_output", "passed_first_try"}}, "source": "..."}. Unknown stage ids are refused."""
    pack = _pack(s.get(Task, exe.task_id))
    stages = (payload or {}).get("stages")
    if not isinstance(stages, dict) or not stages:
        raise ValueError("stages must be a non-empty object keyed by stage id")
    unknown = sorted(set(stages) - set(pack.stage_ids()))
    if unknown:
        raise ValueError(f"unknown stage ids for {pack.id}: {unknown}")
    seq = (s.scalar(select(func.max(ExecutionEvent.seq)).where(ExecutionEvent.execution_id == exe.id)) or 0)
    src = str((payload or {}).get("source") or "agent stage log")[:80]
    for sid, rec in stages.items():
        if not isinstance(rec, dict):
            raise ValueError(f"stage {sid}: expected an object")
        seq += 1
        attempts = rec.get("repair_attempts") or []
        s.add(ExecutionEvent(id=new_id("evt"), execution_id=exe.id, seq=seq, stage=sid, kind="stage_log",
                             message=f"{pack.stage_name(sid)}: {len(attempts)} repair attempt(s) ({src})",
                             data={"source": src, **{k: rec.get(k) for k in ("initial_output", "initial_validation", "final_output",
                                                                               "final_validation", "passed_first_try", "run", "runs")
                                                     if k in rec}, "repair_attempts": attempts}))
    s.flush()
    return {"execution_id": exe.id, "stages": sorted(stages), "events_added": len(stages)}


def repair_metrics(s: Session, execution_ids: list[str]) -> dict:
    """Across executions: stages that passed first try, after repair, or whose agent gave no logs."""
    out = {"passed_first_try": 0, "passed_after_repair": 0, "failed": 0, NOT_PROVIDED: 0}
    for eid in execution_ids:
        logs = stage_logs(s, eid)
        ann = _latest(s, eid)
        verdicts = (ann.stage_verdicts if ann else None) or {}
        if not logs:
            out[NOT_PROVIDED] += 1
            continue
        for sid, items in logs.items():
            r = repair_summary(items, (verdicts.get(sid) or {}).get("status"))
            key = "passed_first_try" if r.get("passed_first_try") else "passed_after_repair" if r.get("passed_after_repair") else "failed"
            out[key] += 1
    return out
