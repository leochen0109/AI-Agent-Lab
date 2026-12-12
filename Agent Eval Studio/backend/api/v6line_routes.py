"""V6 post-training data line API (产品优化方案 B1-B4). Mounted under /api/line."""
from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException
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
def estimate(task_id: str, resolution: str = "720P"):
    from ..models import Task
    with session() as s:
        t = s.get(Task, task_id)
        if t is None:
            raise HTTPException(404)
        target = float(((t.expected_deliverables or {}).get("film") or {}).get("duration_s") or v6line._duration_of(t.prompt) or 60)
        return {"task_id": task_id, "target_s": target, **v6line.estimate_cost_cny(target, resolution)}


@line.post("/runs/real")
def run_real(body: dict = Body(...)):
    with session() as s:
        try:
            return v6line.start_real_run(s, body["task_id"], confirm_cost=bool(body.get("confirm_cost")),
                                         cap_cny=body.get("cap_cny"), resolution=body.get("resolution") or "720P")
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
            return v6line.import_project(s, pid, task_id=task_id)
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
                        "reviewed": bool(r["review"])})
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
