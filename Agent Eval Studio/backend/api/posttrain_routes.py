"""V6 post-training loop API (../../V6_Spec.md §3). Mounted under /api/v6."""
from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException
from sqlalchemy import select

from ..adapters import wanjing
from ..core.db import session
from ..models import Task
from ..services import posttrain, visibility

v6 = APIRouter(prefix="/api/v6")


@v6.get("/leaves")
def leaves():
    return {"leaves": posttrain.leaves(), "axes": posttrain.AXES, "generator": posttrain.TASKGEN_VERSION}


@v6.post("/taskgen")
def taskgen(body: dict = Body(...)):
    code = body.get("leaf") or ""
    try:
        with session() as s:
            return posttrain.generate_tasks(s, code, int(body.get("n") or 4), bool(body.get("use_llm", True)))
    except ValueError as e:
        raise HTTPException(400, str(e))


@v6.get("/taskgen")
def taskgen_history(leaf: str = ""):
    with session() as s:
        return {"batches": posttrain.records(s, "taskgen", leaf, 20)}


@v6.get("/tasks")
def tasks():
    with session() as s:
        return {"tasks": posttrain.task_list(s)}


@v6.get("/rubric/{task_id}")
def rubric(task_id: str):
    with session() as s:
        if task_id in visibility.hidden_task_ids(s):
            raise HTTPException(403, "hidden test sample")
        rv = posttrain.rubric_view(s, task_id)
        if not rv:
            t = s.get(Task, task_id)
            if not t:
                raise HTTPException(404, "unknown task")
            posttrain.build_rubric(s, t)
            rv = posttrain.rubric_view(s, task_id)
        return rv


@v6.post("/rubric/{task_id}/regenerate")
def rubric_regen(task_id: str):
    with session() as s:
        t = s.get(Task, task_id)
        if not t:
            raise HTTPException(404, "unknown task")
        posttrain.build_rubric(s, t)
        return posttrain.rubric_view(s, task_id)


@v6.post("/loop/{task_id}")
def loop(task_id: str, body: dict = Body(default={})):
    media = body.get("media") or "mock"
    if media == "real" and not body.get("confirm_cost"):
        raise HTTPException(400, "real media costs money: send confirm_cost=true after showing the estimate")
    h = wanjing.health()
    if not h.get("ok"):
        raise HTTPException(409, f"Video Agent 不在线（{h.get('url')}）：先启动 Video agent 的 start.bat")
    try:
        with session() as s:
            return posttrain.run_loop(s, task_id, media)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(409, str(e))


@v6.post("/loop/{task_id}/import")
def loop_import(task_id: str, body: dict = Body(...)):
    """Score an existing Video Agent project (by id) for this task, e.g. a real-media run Leo made by hand."""
    pid = body.get("project_id") or ""
    if not pid:
        raise HTTPException(400, "project_id is required")
    try:
        p, tr = posttrain.fetch_project(pid)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(409, f"读取 Video Agent 项目失败：{e}")
    with session() as s:
        t = s.get(Task, task_id)
        if not t:
            raise HTTPException(404, "unknown task")
        media = "real" if any(g.get("real") for g in p.get("segments") or []) else "mock"
        return posttrain.score_project(s, t, p, tr, media=media)


@v6.get("/loop")
def loops(task_id: str = ""):
    with session() as s:
        return {"runs": posttrain.records(s, "loop", task_id, 50)}


@v6.get("/attribution")
def attribution(limit: int = 3):
    with session() as s:
        return posttrain.attribution(s, limit)


@v6.get("/validity")
def validity():
    with session() as s:
        return posttrain.validity(s)


@v6.get("/export/harbor.json")
def harbor(task_ids: str = ""):
    with session() as s:
        return posttrain.harbor_export(s, [x for x in task_ids.split(",") if x] or None)
