"""Module 5: AI annotation + review queue + human review. Annotations and reviews are append-only;
the final verdict is computed at read time (human review > latest annotation)."""
from __future__ import annotations

import statistics

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.ids import new_id
from ..core.versions import SCORING_VERSION
from ..evaluation import judges, scoring
from ..models import (Annotation, Artifact, DatasetSample, DatasetVersion, Execution, HumanReview, ReviewItem,
                      Rubric, RubricCriterion)
from . import rubric as rubsvc


def _split_of(s: Session, task_id: str) -> str | None:
    row = s.execute(select(DatasetSample.split).join(DatasetVersion, DatasetVersion.id == DatasetSample.version_id)
                    .where(DatasetSample.task_id == task_id).order_by(DatasetVersion.created_at.desc())).first()
    return row[0] if row else None


# evidence the VLM judge writes when it did not actually score a criterion
UNSCORED = ("VLM judge error:", "VLM judge unavailable", "judge returned no result",
            "text judge not run", "text judge unavailable", "text judge error:")


def reusable(ann: Annotation) -> bool:
    """A cached annotation may stand in for a new one only if every scoring judge really scored.
    Advisory evidence (VLM on rendered media, spec v3) is not a scoring judge, so its absence does not matter."""
    for row in ann.results or []:
        for e in [row, *[j for j in row.get("all_judges", []) if not j.get("advisory")]]:
            if str(e.get("evidence", "")).startswith(UNSCORED):
                return False
    return True


def ran_status(exe: Execution) -> str:
    """"needs_review" is a finished, successful run whose verdict is waiting for a human."""
    return "succeeded" if exe.status == "needs_review" else exe.status


def should_evaluate(exe: Execution) -> bool:
    """A run that a user cancelled says nothing about the agent. One stopped by the cost cap does."""
    if exe.status in ("pending", "running"):
        return False
    return exe.status != "cancelled" or (exe.error or {}).get("type") == "cost_cap"


def _workflow_results(s: Session, exe: Execution, crits: list[dict], status: str, use_text_judge: bool) -> tuple[list[dict], dict]:
    """One result per workflow criterion (spec v2.1 §4.2 to §4.4), plus extra detail kept on the rows."""
    from ..evaluation import text_judge, workflow_rules
    from ..models import Task
    from . import workflow
    task = s.get(Task, exe.task_id)
    spec = workflow.spec_of(task)
    snap = (exe.output or {}).get("workflow") or {}
    ver = judges.workflow_version()
    stages = workflow_rules.run(snap, spec) if snap else {}
    imported_edit = (snap.get("edit") or {}).get("imported") is not None
    out, extra = [], {}
    for c in crits:
        st = c["verification"].split(":", 1)[1] if c["verification"].startswith("wf:") else ""
        if st in workflow_rules.STAGES:
            info = stages.get(st)
            if not info or not info["applies"]:
                out.append({"code": c["code"], "score": None, "evidence": "不适用", "confidence": 1.0, "judge": "wf-rules",
                            "judge_version": ver})
                extra[c["code"]] = {"issues": (info or {}).get("issues", []), "applies": False}
                continue
            hard = [i for i in info["issues"] if i["hard"]]
            soft = [i for i in info["issues"] if not i["hard"]]
            ev = "通过" if not hard else "；".join(f"[{i['where']}] {i['message']}" for i in hard[:6]) + \
                (f"；另有 {len(hard) - 6} 处" if len(hard) > 6 else "")
            if soft:
                ev += f"（提示 {len(soft)} 处）"
            by_agent = st == "edit" and imported_edit
            out.append({"code": c["code"], "score": 0.0 if hard else 1.0, "evidence": ev,
                        "confidence": 0.8 if by_agent else 1.0, "judge": "imported-agent-check" if by_agent else "wf-rules",
                        "judge_version": ver})
            extra[c["code"]] = {"issues": info["issues"], "applies": True}
        elif st == "state":
            sf = workflow_rules.state_fields(snap)
            out.append({"code": c["code"], "score": round(sf["shots_ok"] / sf["shots"], 4) if sf["provided"] and sf["shots"] else None,
                        "evidence": "该版本不提供起止状态字段" if not sf["provided"] else f"{sf['shots_ok']}/{sf['shots']} 个镜头字段完整",
                        "confidence": 1.0, "judge": "wf-rules", "judge_version": ver})
            extra[c["code"]] = {"issues": sf["issues"], "provided": sf["provided"]}
        elif st == "semantic":
            if not (stages.get("storyboard") or {}).get("applies", True):
                out.append({"code": c["code"], "score": None, "evidence": "不适用", "confidence": 1.0,
                            "judge": "wf-rules", "judge_version": ver})
                extra[c["code"]] = {"text_judge": {}, "problems": []}
                continue
            if status != "succeeded":
                res = {"score": 0.0, "evidence": "no deliverable", "detail": {}, "confidence": 1.0}
            elif use_text_judge:
                res = text_judge.judge(snap, spec.get("skill", ""))
            elif exe.mode == "mock" and ((exe.output or {}).get("manifest") or {}).get("semantic"):
                # mock runs carry their own ground truth, read like the heuristic judge reads a mock film
                d = text_judge.summarise((exe.output or {})["manifest"]["semantic"], len(snap.get("shots") or []))
                res = {"score": d["score"], "evidence": f"模拟产物：{d['shots_ok']}/{len(snap.get('shots') or [])} 个镜头没有问题",
                       "detail": d, "confidence": 0.9}
            else:
                res = {"score": None, "evidence": "text judge not run (it is a paid call: run it from the stage view)",
                       "detail": {}, "confidence": 0.0}
            out.append({"code": c["code"], "score": res["score"], "evidence": res["evidence"], "confidence": res["confidence"],
                        "judge": "text" if use_text_judge or exe.mode != "mock" else "heuristic", "judge_version": ver})
            det = res.get("detail") or {}
            extra[c["code"]] = {"text_judge": det,
                                "problems": [p for j in det.get("shots") or []
                                             for p in text_judge.problems(j, text_judge.known_anchor_names(snap))]}
    shot_sum = workflow_rules.shot_summary(snap, stages) if snap else {}
    return out, {"extra": extra, "shot_summary": shot_sum}


def evaluate(s: Session, exe: Execution, rubric_id: str | None = None, use_vlm_on_mock: bool = False,
             use_text_judge: bool = False) -> Annotation:
    if not should_evaluate(exe):
        raise ValueError(f"nothing to score: this execution is {exe.status}")
    status = ran_status(exe)
    rb = s.get(Rubric, rubric_id) if rubric_id else rubsvc.latest_approved(s, exe.task_id)
    if rb is None or rb.task_id != exe.task_id:
        raise ValueError("no approved rubric for this task" if not rubric_id else "rubric does not belong to this task")
    if rb.status != "approved":
        raise ValueError(f"rubric v{rb.version} is a draft: approve it before scoring with it")
    crits = [c.to_dict() for c in s.scalars(select(RubricCriterion).where(RubricCriterion.rubric_id == rb.id).order_by(RubricCriterion.code))]
    arts = [a.to_dict() for a in s.scalars(select(Artifact).where(Artifact.execution_id == exe.id))]
    video = next((a["path"] for a in arts if a["kind"] == "video" and a["label"] in ("Final film",) ), None) \
        or next((a["path"] for a in arts if a["kind"] == "video"), None)
    manifest = (exe.output or {}).get("manifest")
    if any(c["verification"].startswith("wf:") for c in crits):
        return _evaluate_workflow(s, exe, rb, crits, status, use_text_judge)
    if any(c["verification"].startswith("stage:") for c in crits):
        return _evaluate_domain(s, exe, rb, crits, status)
    # a real agent that only made placeholder media is judged like a mock run: its frames say nothing (spec v2.1 G6)
    media_real = exe.mode == "real" and exe.origin == "real"
    judged = [judges.rule_judge(crits, video, arts, status)]
    names = ["rule"]
    if not media_real:
        judged.append(judges.heuristic_judge(crits, manifest, status))
        names.append("heuristic")
        if use_vlm_on_mock:
            judged.append(judges.advisory(judges.vlm_judge(crits, video, status)))
            names.append("vlm~advisory")
    else:
        # spec v3 §2.3: rendered frames are evidence only. The VLM still looks (its notes and any disagreement with
        # the rule judge route the run to a person), but it no longer sets a score.
        judged.append(judges.advisory(judges.vlm_judge(crits, video, status)))
        names.append("vlm~advisory")
    rows, conflicts = scoring.merge(crits, judged)
    v = scoring.score(rows, status)
    cat, reason = scoring.classify_failure(rows, status, exe.error or {}, manifest) if not v["success"] else ("", "")
    split = _split_of(s, exe.task_id) if exe.context != "benchmark" else None
    reasons = scoring.review_reasons(exe.id, rows, v, conflicts, cat, status, split)
    ann = Annotation(id=new_id("ann"), execution_id=exe.id, rubric_id=rb.id, judge="+".join(names),
                     judge_version=judges.judge_version("real" if media_real else "mock", use_vlm_on_mock),
                     scoring_version=SCORING_VERSION, results=rows,
                     weighted_score=v["weighted_score"], hard_pass=v["hard_pass"], success=v["success"], verdict=v["verdict"],
                     failure_category=cat, failure_reason=reason[:1000], confidence=v["confidence"],
                     review_reasons=reasons + ([f"conflict:{c['code']}" for c in conflicts]))
    s.add(ann)
    if status == "succeeded":          # the judges could not reach a verdict: the run waits for a human
        exe.status = "needs_review" if v["verdict"] == "needs_review" else "succeeded"
    s.flush()
    if reasons:
        open_item = s.scalar(select(ReviewItem).where(ReviewItem.execution_id == exe.id, ReviewItem.status == "open"))
        if open_item:
            open_item.reasons, open_item.annotation_id = reasons, ann.id
        else:
            pri = 1 if ("hidden_set_gate" in reasons or "judge_conflict" in reasons or "unknown_failure" in reasons) else 2
            s.add(ReviewItem(id=new_id("rev"), execution_id=exe.id, annotation_id=ann.id, reasons=reasons, priority=pri))
    s.flush()
    return ann


def _evaluate_workflow(s: Session, exe: Execution, rb: Rubric, crits: list[dict], status: str,
                       use_text_judge: bool) -> Annotation:
    from ..core.versions import WORKFLOW_SCORING
    from ..domains.video import stage_verdicts_from_rows
    results, more = _workflow_results(s, exe, crits, status, use_text_judge)
    rows, conflicts = scoring.merge(crits, [results])
    for r in rows:
        r.update(more["extra"].get(r["code"], {}))
        if r.get("verification") == "wf:storyboard":
            r["shot_summary"] = more["shot_summary"]
    v = scoring.score(rows, status)
    cat, reason = scoring.classify_failure(rows, status, exe.error or {}, None) if not v["success"] else ("", "")
    split = _split_of(s, exe.task_id) if exe.context != "benchmark" else None
    reasons = scoring.review_reasons(exe.id, rows, v, conflicts, cat, status, split)
    ann = Annotation(id=new_id("ann"), execution_id=exe.id, rubric_id=rb.id,
                     judge="wf-rules+text" if use_text_judge else "wf-rules", judge_version=judges.workflow_version(),
                     scoring_version=WORKFLOW_SCORING, results=rows, weighted_score=v["weighted_score"], hard_pass=v["hard_pass"],
                     success=v["success"], verdict=v["verdict"], failure_category=cat, failure_reason=reason[:1000],
                     confidence=v["confidence"], review_reasons=reasons, stage_verdicts=stage_verdicts_from_rows(rows))
    s.add(ann)
    if status == "succeeded":
        exe.status = "needs_review" if v["verdict"] == "needs_review" else "succeeded"
    s.flush()
    # waiting for the text judge is not a question for a person: only open an item for anything else
    # it stays on the annotation, but a review item only carries the reasons a person can act on
    queue = [r for r in reasons if r not in ("text_judge_pending",)]
    if queue:
        open_item = s.scalar(select(ReviewItem).where(ReviewItem.execution_id == exe.id, ReviewItem.status == "open"))
        if open_item:
            open_item.reasons, open_item.annotation_id = queue, ann.id
        else:
            pri = 1 if ("hidden_set_gate" in queue or "unknown_failure" in queue) else 2
            s.add(ReviewItem(id=new_id("rev"), execution_id=exe.id, annotation_id=ann.id, reasons=queue, priority=pri))
    s.flush()
    return ann


def domain_versions(pack) -> tuple[str, str]:
    """(judge_version, scoring_version) of a Domain Pack's deterministic stage rules."""
    from ..core.versions import STAGE_SCORING
    return f"{pack.rules_version}@{pack.version}", STAGE_SCORING


def _evaluate_domain(s: Session, exe: Execution, rb: Rubric, crits: list[dict], status: str) -> Annotation:
    """spec v3 §11.2: any Domain Pack other than video. Deterministic stage rules only, first failing stage attribution."""
    from .. import domains
    from ..models import Task
    task = s.get(Task, exe.task_id)
    pack = domains.get(task.domain_id)
    spec = next((v for k, v in (task.input_requirements or {}).items() if isinstance(v, dict) and "expect" in v), {})
    snap = (exe.output or {}).get("stage_snapshot") or {}
    res = pack.evaluate_rules(snap, spec) if status == "succeeded" else {}
    judge_version, scoring_version = domain_versions(pack)
    results, extra = [], {}
    for c in crits:
        sid = c["verification"].split(":", 1)[1]
        info = res.get(sid)
        if status != "succeeded":
            results.append({"code": c["code"], "score": 0.0, "evidence": f"no deliverable (execution {status})",
                            "confidence": 1.0, "judge": "domain-rules", "judge_version": judge_version})
            continue
        if not info or not info["applies"]:
            results.append({"code": c["code"], "score": None, "evidence": "not applicable", "confidence": 1.0,
                            "judge": "domain-rules", "judge_version": judge_version})
            extra[c["code"]] = {"issues": (info or {}).get("issues", []), "applies": False}
            continue
        hard = [i for i in info["issues"] if i["hard"]]
        ev = "pass" if not hard else "; ".join(f"[{i['where']}] {i['message']}" for i in hard[:6])
        results.append({"code": c["code"], "score": 0.0 if hard else 1.0, "evidence": ev, "confidence": 1.0,
                        "judge": "domain-rules", "judge_version": judge_version})
        extra[c["code"]] = {"issues": info["issues"], "applies": True}
    rows, conflicts = scoring.merge(crits, [results])
    for r in rows:
        r.update(extra.get(r["code"], {}))
    v = scoring.score(rows, status)
    cat, reason = scoring.classify_failure(rows, status, exe.error or {}, None) if not v["success"] else ("", "")
    split = _split_of(s, exe.task_id) if exe.context != "benchmark" else None
    reasons = scoring.review_reasons(exe.id, rows, v, conflicts, cat, status, split)
    ann = Annotation(id=new_id("ann"), execution_id=exe.id, rubric_id=rb.id, judge="domain-rules", judge_version=judge_version,
                     scoring_version=scoring_version, results=rows, weighted_score=v["weighted_score"], hard_pass=v["hard_pass"],
                     success=v["success"], verdict=v["verdict"], failure_category=cat, failure_reason=reason[:1000],
                     confidence=v["confidence"], review_reasons=reasons, stage_verdicts=pack.stage_verdicts(res) if res else {})
    s.add(ann)
    if status == "succeeded":
        exe.status = "needs_review" if v["verdict"] == "needs_review" else "succeeded"
    s.flush()
    if reasons:
        open_item = s.scalar(select(ReviewItem).where(ReviewItem.execution_id == exe.id, ReviewItem.status == "open"))
        if open_item:
            open_item.reasons, open_item.annotation_id = reasons, ann.id
        else:
            s.add(ReviewItem(id=new_id("rev"), execution_id=exe.id, annotation_id=ann.id, reasons=reasons,
                             priority=1 if ("hidden_set_gate" in reasons or "unknown_failure" in reasons) else 2))
    s.flush()
    return ann


def annotations(s: Session, execution_id: str) -> list[Annotation]:
    return list(s.scalars(select(Annotation).where(Annotation.execution_id == execution_id).order_by(Annotation.created_at)))


def reviews(s: Session, execution_id: str) -> list[HumanReview]:
    return list(s.scalars(select(HumanReview).where(HumanReview.execution_id == execution_id).order_by(HumanReview.created_at)))


def final_verdict(s: Session, execution_id: str) -> dict | None:
    hr = s.scalar(select(HumanReview).where(HumanReview.execution_id == execution_id).order_by(HumanReview.created_at.desc()).limit(1))
    ann = s.scalar(select(Annotation).where(Annotation.execution_id == execution_id).order_by(Annotation.created_at.desc()).limit(1))
    if hr:
        return {"source": "human_review", "origin": "human_verified", "success": hr.final_success, "weighted_score": hr.final_score,
                "failure_category": hr.final_failure_category, "review_id": hr.id, "annotation_id": hr.annotation_id,
                "reviewer": hr.reviewer, "decision": hr.decision}
    if ann:
        return {"source": "ai_annotation", "origin": "ai", "success": ann.success, "weighted_score": ann.weighted_score,
                "failure_category": ann.failure_category, "verdict": ann.verdict, "annotation_id": ann.id,
                "hard_pass": ann.hard_pass, "confidence": ann.confidence}
    return None


STAGE_VERDICTS = ("pass", "fail")


def stage_codes(rows: list[dict], stage: str) -> list[str]:
    """Rubric rows that score one workflow stage (video wf:<stage>, any pack stage:<stage>)."""
    return [r["code"] for r in rows if r.get("verification") in (f"wf:{stage}", f"stage:{stage}")]


def expand_stage_overrides(rows: list[dict], stage_overrides: list[dict] | None) -> list[dict]:
    """spec v3 §6.5: a reviewer can pass or fail a whole stage. Each becomes criterion overrides tagged with the stage."""
    out = []
    for o in stage_overrides or []:
        stage, verdict = str(o.get("stage") or ""), str(o.get("verdict") or o.get("status") or "")
        if verdict not in STAGE_VERDICTS:
            raise ValueError(f"stage {stage!r}: verdict must be pass or fail")
        codes = stage_codes(rows, stage)
        if not codes:
            raise ValueError(f"this rubric has no stage {stage!r}")
        if verdict == "fail" and not str(o.get("reason") or "").strip():
            raise ValueError(f"say why stage {stage!r} fails")
        out += [{"code": c, "score": 1.0 if verdict == "pass" else 0.0, "reason": str(o.get("reason") or ""), "stage": stage}
                for c in codes]
    return out


def submit_review(s: Session, execution_id: str, reviewer: str, decision: str, overrides: list[dict], notes: str,
                  failure_category: str | None = None, stage_overrides: list[dict] | None = None) -> HumanReview:
    exe = s.get(Execution, execution_id)
    ann = annotations(s, execution_id)[-1]
    rows = [dict(r) for r in ann.results]
    overrides = list(overrides or []) + expand_stage_overrides(rows, stage_overrides)
    applied = []
    for o in overrides or []:
        for r in rows:
            if r["code"] == o["code"]:
                applied.append({"code": r["code"], "from": r["score"], "to": o["score"], "reason": o.get("reason", ""),
                                **({"stage": o["stage"]} if o.get("stage") else {})})
                r["score"], r["na"] = o["score"], o["score"] is None
                r["passed"] = None if r["score"] is None else (r["score"] >= 1.0 if r["type"] == "hard" else r["score"] >= r["threshold"])
                r["judge"], r["confidence"] = "human", 1.0
    status = ran_status(exe)
    v = scoring.score(rows, status)
    success = v["success"] if decision != "reject_sample" else False
    cat = failure_category if failure_category is not None else (
        "" if success else scoring.classify_failure(rows, status, exe.error or {}, (exe.output or {}).get("manifest"))[0])
    hr = HumanReview(id=new_id("hr"), execution_id=execution_id, annotation_id=ann.id, reviewer=reviewer or "reviewer",
                     decision=decision, overrides=applied, final_success=success, final_score=v["weighted_score"],
                     final_failure_category=cat, notes=notes or "")
    s.add(hr)
    if exe.status == "needs_review":
        exe.status = "succeeded"
    for it in s.scalars(select(ReviewItem).where(ReviewItem.execution_id == execution_id, ReviewItem.status == "open")):
        it.status = "done"
    s.flush()
    return hr


def rescore(s: Session, exe: Execution, n: int) -> dict:
    """Score the same artifact n times with the same rubric and judges (spec v2 §4.3). Each pass is kept.
    Workflow runs are re-scored with the text judge (spec v2.1 §4.3)."""
    earlier = annotations(s, exe.id)
    rubric_id = earlier[-1].rubric_id if earlier else None
    wf = bool((exe.output or {}).get("workflow"))
    made = [evaluate(s, exe, rubric_id=rubric_id, use_text_judge=wf) for _ in range(n)]
    ok = [a for a in made if reusable(a)]
    verdicts = [a.verdict for a in ok]
    scores = [a.weighted_score for a in ok]
    agreement = max(verdicts.count(v) for v in set(verdicts)) / len(verdicts) if verdicts else None
    unstable = len(set(verdicts)) > 1
    if unstable:
        item = s.scalar(select(ReviewItem).where(ReviewItem.execution_id == exe.id, ReviewItem.status == "open"))
        if item:
            item.reasons, item.priority = [*[r for r in item.reasons if r != "unstable_verdict"], "unstable_verdict"], 1
        else:
            s.add(ReviewItem(id=new_id("rev"), execution_id=exe.id, annotation_id=made[-1].id,
                             reasons=["unstable_verdict"], priority=1))
        s.flush()
    return {"n": n, "scored": len(ok), "verdicts": verdicts, "scores": scores,
            "agreement": round(agreement, 4) if agreement is not None else None,
            "score_mean": round(statistics.fmean(scores), 4) if scores else None,
            "score_std": round(statistics.pstdev(scores), 4) if scores else None, "unstable": unstable,
            "judge_version": made[-1].judge_version if made else "", "annotation_ids": [a.id for a in made]}
