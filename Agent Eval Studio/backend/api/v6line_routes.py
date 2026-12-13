"""V6 post-training data line API (产品优化方案 B1-B4). Mounted under /api/line."""
from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import FileResponse, Response
from sqlalchemy import select

from .. import skills
from ..core.db import session
from ..models import Execution
from ..services import v6harbor, v6line

line = APIRouter(prefix="/api/line")


def _exe(s, exe_id: str) -> Execution:
    e = s.get(Execution, exe_id)
    if e is None or e.context != v6line.CONTEXT:
        raise HTTPException(404, "找不到这次执行")
    return e


@line.get("/overview")
def overview():
    with session() as s:
        return v6line.overview(s)


@line.get("/demo-evidence")
def demo_evidence():
    with session() as s:
        return v6line.demo_evidence(s)


@line.get("/skills")
def skill_list():
    return {"skills": skills.info()}


@line.get("/skills/{name}")
def skill_text(name: str):
    if name not in skills.NAMES:
        raise HTTPException(404)
    from pathlib import Path
    p = Path(skills.__file__).resolve().parent / name / "SKILL.md"
    return {"name": name, "text": p.read_text(encoding="utf-8")}


# ---------------------------------------------------------------- B1
@line.get("/b1/corpus")
def b1_corpus():
    with session() as s:
        return v6line.corpus(s)


@line.get("/b1/induce")
def b1_induce():
    with session() as s:
        return v6line.induce(s)


@line.get("/b1/tags")
def b1_tags():
    """Read only: the stored tags (V6.2 T4)."""
    with session() as s:
        return v6line.stored_tags(s)


@line.get("/tasks")
def task_list():
    with session() as s:
        return v6line.task_list(s)


@line.get("/tasks/runnable")
def runnable():
    with session() as s:
        return {"tasks": v6line.runnable(s), "recent": v6line.recent_runs(s)}


@line.get("/tasks/{task_id}")
def task_detail(task_id: str):
    with session() as s:
        try:
            return v6line.task_detail(s, task_id)
        except KeyError:
            raise HTTPException(404, "找不到这个任务")


@line.post("/b1/tag")
def b1_tag():
    with session() as s:
        return v6line.tag_all(s)


@line.get("/taxonomy/tree")
def taxonomy_tree():
    with session() as s:
        return v6line.taxonomy_tree(s)


@line.get("/b1/coverage")
def b1_coverage():
    with session() as s:
        return v6line.coverage(s)


@line.post("/b1/derive")
def b1_derive(body: dict = Body(...)):
    with session() as s:
        try:
            return v6line.derive(s, body["sub"], int(body.get("n") or 3), body.get("mode") or "auto")
        except StopIteration:
            raise HTTPException(400, "未知的子类")


@line.get("/b1/drafts")
def b1_drafts():
    with session() as s:
        return {"drafts": v6line.drafts(s)}


@line.post("/b1/confirm")
def b1_confirm(body: dict = Body(...)):
    with session() as s:
        return v6line.confirm_drafts(s, list(body.get("ids") or []))


@line.get("/category/options")
def category_options():
    """tax-video-v1 domains, leaves and content forms for the manual labeling card (V6.3)."""
    return v6line.category_options()


@line.get("/category/agreement")
def category_agreement():
    with session() as s:
        return v6line.category_agreement(s)


@line.put("/tasks/{task_id}/category")
def task_category_put(task_id: str, body: dict = Body(...)):
    """A person confirms or corrects a task's tax-video-v1 category; the model's first answer is kept for audit."""
    from ..services import visibility
    with session() as s:
        if task_id in visibility.hidden_task_ids(s):
            raise HTTPException(403, "隐藏测试任务不能在这里标注")
        try:
            return v6line.human_category(s, task_id, body.get("main_sub") or "", list(body.get("secondary") or []),
                                         body.get("form") or "", body.get("reviewer") or "", body.get("note") or "")
        except KeyError:
            raise HTTPException(404, "找不到这个任务")
        except ValueError as e:
            raise HTTPException(400, str(e))


# ---------------------------------------------------------------- B2
@line.get("/b2/examples")
def b2_examples():
    with session() as s:
        return {"tasks": v6line.rubric_examples(s)}


@line.get("/b2/rubric/{task_id}")
def b2_rubric(task_id: str):
    with session() as s:
        try:
            return v6line.rubric_view(s, task_id)
        except KeyError:
            raise HTTPException(404)


@line.post("/b2/rubric/{task_id}/regenerate")
def b2_regen(task_id: str):
    with session() as s:
        try:
            return v6line.rubric_view(s, task_id, rebuild=True)
        except KeyError:
            raise HTTPException(404)


@line.get("/b2/compare")
def b2_compare(a: str, b: str):
    with session() as s:
        return v6line.rubric_compare(s, a, b)


# ---------------------------------------------------------------- B3 runs
@line.get("/runs")
def runs():
    with session() as s:
        return {"runs": v6line.executions(s), "online": v6line.models_on()}


@line.get("/runs/candidates")
def candidates():
    with session() as s:
        return {"candidates": v6line.candidates(s)}


@line.get("/runs/{exe_id}")
def run_detail(exe_id: str):
    with session() as s:
        try:
            return v6line.execution_detail(s, exe_id)
        except KeyError:
            raise HTTPException(404)


@line.get("/estimate/{task_id}")
def estimate(task_id: str, resolution: str = "720P", rollouts: int = 1):
    from ..models import Task
    with session() as s:
        t = s.get(Task, task_id)
        if t is None:
            raise HTTPException(404)
        target = float(((t.expected_deliverables or {}).get("film") or {}).get("duration_s") or v6line._duration_of(t.prompt) or 60)
        try:
            return {"task_id": task_id, "target_s": target, **v6line.rollout_estimate(target, resolution,rollouts)}
        except ValueError as e:
            raise HTTPException(400,str(e))


@line.post("/runs/real")
def run_real(body: dict = Body(...)):
    with session() as s:
        try:
            return v6line.start_real_run(s, body["task_id"], confirm_cost=bool(body.get("confirm_cost")),
                                         rollouts=body.get("rollouts",1), resolution=body.get("resolution") or "720P")
        except ValueError as e:
            raise HTTPException(400, str(e))


@line.get("/runs/real/{run_id}")
def run_real_status(run_id: str):
    return v6line.run_status(run_id)


@line.post("/runs/import")
def run_import(body: dict = Body(...)):
    with session() as s:
        try:
            pid = body["project_id"].strip()
            if not any(c["id"] == pid for c in v6line.candidates(s)):
                if not any(v6line._v6(e).get("project_id") == pid for e in s.scalars(
                        select(Execution).where(Execution.context == v6line.CONTEXT))):
                    raise HTTPException(404, "没有可导入的真实成片，或项目已排除")
            task_id = body.get("task_id") or ""
            if task_id and not any(t["id"] == task_id for t in v6line.runnable(s)):
                raise HTTPException(400, "任务不可执行")
            run=v6line.import_project(s,pid,task_id=task_id)
            if body.get("auto_label") is True and not run.get("existing"):
                if v6line.models_on() and body.get("confirm_cost") is not True:
                    raise HTTPException(400,"在线标注需要先确认费用")
                run["label"]=v6line.label(s,_exe(s,run["execution_id"]),"auto")
            return run
        except FileNotFoundError:
            raise HTTPException(404, "视频 Agent 里找不到这个项目")


@line.get("/film/{exe_id}")
def film(exe_id: str):
    with session() as s:
        p = v6line.film_path(_exe(s, exe_id))
    if p is None:
        raise HTTPException(404, "没有真实成片")
    return FileResponse(p, media_type="video/mp4")


# ---------------------------------------------------------------- B3 annotation
@line.post("/runs/{exe_id}/label")
def run_label(exe_id: str, body: dict = Body(default={})):
    with session() as s:
        return v6line.label(s, _exe(s, exe_id), body.get("mode") or "auto")


@line.post("/label/all")
def label_all(body: dict = Body(default={})):
    out = []
    with session() as s:
        ids = [e.id for e in s.scalars(select(Execution).where(Execution.context == v6line.CONTEXT))
               if v6line._v6(e).get("label_status") in (None, "pending") or body.get("redo")]
    for i in ids:
        with session() as s:
            r = v6line.label(s, s.get(Execution, i), body.get("mode") or "auto")
            out.append({"execution_id": i, "verdict": (r["review"] or {}).get("final_verdict") or r["annotation"]["verdict"],
                        "reward": (r["review"] or r["annotation"])["reward"],
                        "score": (r["review"] or r["annotation"])["score"], "reviewed": bool(r["review"])})
    reason = ""
    if not out:
        with session() as s:
            count = len(v6line.candidates(s))
        reason = "没有待标注样本" + (f"；有 {count} 条新成片尚未导入" if count else "")
    return {"labelled": out, "skipped_reason": reason}


@line.get("/attribution")
def attribution():
    with session() as s:
        return v6line.attribution(s)


# ---------------------------------------------------------------- B3 dataset + B4 Harbor
@line.get("/datasets")
def datasets():
    with session() as s:
        hidden = v6line.visibility.hidden_task_ids(s)
        rows = [r for r in v6line.executions(s) if r["task_id"] not in hidden]
        gates = {r["id"]: v6line.gate(s, s.get(Execution, r["id"])) for r in rows}
        return {"versions": v6line.versions(s), "candidates": [{**r, "gate": gates[r["id"]]} for r in rows]}


@line.post("/datasets/build")
def dataset_build(body: dict = Body(default={})):
    with session() as s:
        return v6line.build_version(s, body.get("note") or "")


@line.get("/harbor/steps")
def harbor_steps(version_id: str = ""):
    with session() as s:
        try:
            return v6harbor.four_steps(s, version_id)
        except ValueError as e:
            raise HTTPException(400, str(e))


@line.get("/harbor/export.zip")
def harbor_zip(version_id: str = ""):
    with session() as s:
        try:
            data, meta = v6harbor.export_zip(s, version_id)
        except ValueError as e:
            raise HTTPException(400, str(e))
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="harbor_v{meta.get("version")}.zip"'})


@line.get("/pdsa/groups")
@line.get("/pdsa/export.jsonl")
def pdsa_groups(request: Request, kind: str = "demo"):
    from ..services import pdsa
    if kind not in ("real","demo"):
        raise HTTPException(400,"未知数据类型")
    with session() as s:
        groups = pdsa.demo(s) if kind=="demo" else pdsa.real(s)
        if request.url.path.endswith(".jsonl"):
            return Response(pdsa.export(groups),media_type="application/x-ndjson",
                            headers={"Content-Disposition": f'attachment; filename="rl-rollouts-v1-{kind}.jsonl"'})
        return {"groups":groups,"releases":[x.id for x in pdsa.releases(s,kind)]}


@line.post("/pdsa/derive")
def batch_derive(body: dict = Body(...)):
    n,limit=body.get("n",1),body.get("limit",12)
    if type(n)!=int or type(limit)!=int or not 1<=n<=5 or not 1<=limit<=100:
        raise HTTPException(400,"每叶 1–5 条，单批最多 100 条")
    with session() as s:
        rows=[]
        for gap in v6line.coverage(s)["gaps"]:
            count=min(n,limit-len(rows),gap["gap"]-gap["draft"])
            if count>0:
                rows.extend(v6line.derive(s,gap["id"],count,"off")["drafts"])
            if len(rows)>=limit:
                break
        return dict(drafts=rows,method="离线批量",rule="按叶子缺口扣除已有草稿，费用 ¥0")


@line.post("/pdsa/reject")
def reject_drafts(body:dict=Body(...)):
    reason=str(body.get("reason") or "").strip()
    if not reason:
        raise HTTPException(400,"请填驳回原因")
    with session() as s:
        ids=set(body.get("ids") or []) & {x["id"] for x in v6line.drafts(s)}
        for tid in ids:
            t=s.get(v6line.Task,tid)
            t.status="rejected"
            t.constraints={**t.constraints,"reject_reason":reason[:300]}
        return {"rejected":sorted(ids)}


@line.post("/pdsa/review")
@line.post("/pdsa/freeze")
def pdsa_review(request:Request,body:dict=Body(...)):
    from ..services import pdsa
    kind=body.get("kind")
    if kind not in ("demo","real"):
        raise HTTPException(400,"数据类型无效")
    with session() as s:
        groups=pdsa.demo(s) if kind=="demo" else pdsa.real(s)
        try:
            if request.url.path.endswith("/freeze"):
                return {"version":pdsa.freeze(s,groups,kind)}
            return pdsa.choose(s,groups,body)
        except ValueError as err:
            raise HTTPException(400,str(err))


@line.get("/pdsa/release/{version}")
def pdsa_release(version:str):
    from ..services import pdsa,visibility
    with session() as s:
        rec=s.get(v6line.PosttrainRecord,version)
        if not rec or rec.kind!="pdsa_train":
            raise HTTPException(404,"版本不存在")
        hidden=visibility.hidden_task_ids(s)
        items=[x for x in rec.data["items"] if x["task_id"] not in hidden
               and x.get("source",{}).get("task_id") not in hidden]
        return Response(pdsa.export(items),media_type="application/x-ndjson",
                        headers={"Content-Disposition":f'attachment; filename="{rec.id}.jsonl"'})


@line.get("/pdsa/audit")
def audit_view():
    from ..services import pdsa_audit
    with session() as s:
        return pdsa_audit.metrics(s)


@line.post("/pdsa/audit")
def audit_submit(body:dict=Body(...)):
    from ..services import pdsa_audit
    with session() as s:
        try:
            return pdsa_audit.submit(s,body)
        except ValueError as err:
            raise HTTPException(400,str(err))


@line.get("/pdsa/environments")
def environments():
    from ..services.pdsa_env import inventory
    with session() as s:
        return inventory(s)


@line.post("/pdsa/control/{run_id}")
def control_run(run_id:str,body:dict=Body(...)):
    from ..services.pdsa_env import control
    with session() as s:
        try:
            return control(s,run_id,body.get("action"))
        except ValueError as err:
            raise HTTPException(400,str(err))

# Studio keeps the production session read-only, even during demo publication.
@line.get("/studio/state")
def studio_state():
    from ..services import studio
    with session() as s:
        return studio.state(s)


@line.post("/studio/{operation}")
def studio_operation(operation: str, body: dict = Body(...)):
    from ..services import studio
    try:
        if operation == "preview-rubric":
            return studio.preview(body.get("prompt"), body.get("category"))
        with session() as s:
            if operation == "review":
                return studio.review(s, body)
            if operation == "decision":
                return studio.decide(s, body)
            with studio.events() as db:
                tasks = studio.catalog(s, db)
            if operation == "analyze-query":
                return studio.analyze(body.get("prompt"), tasks, body.get("target"))
            if operation == "derive":
                return {"rows": studio.derive(body, tasks)}
            if operation == "scale":
                return studio.scale(body.get("prompt"), tasks)
            raise HTTPException(404, "未知工作台操作")
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(400, str(exc)) from exc

