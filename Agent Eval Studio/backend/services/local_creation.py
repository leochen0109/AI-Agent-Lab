"""2026-12-08 local creation: projects made directly in the Video Agent web page (data/projects/<id>/project.json)
become Studio executions, so their problems reach the same closed loop as benchmark runs.

Rules that keep Core-14 clean:
  * every record is tagged execution_source = "local_creation", context = "local", its own agent version and its own
    one-off Task (status "local", never in a dataset or a benchmark run), so no benchmark, trend or baseline reads it;
  * the overview headline leaves it out; failure analysis, the stage labeling queue and the shot spot queue include it;
  * importing is idempotent: one execution per project id; a changed project is refreshed in place (same execution),
    an unchanged one is skipped.
Everything here is $0: it reads files, runs the delivery rules, never calls a model."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import config
from ..core.ids import new_id, sha
from ..domains.base import llm_usage
from ..evaluation import scoring, workflow_rules
from ..models import Agent, AgentVersion, Artifact, Execution, LabelQueue, Task

SOURCE = "local_creation"
CONTEXT = "local"
PARENT = "本地创作"
AV_KEY = "wanjing-local-creation@live"
QUEUE_NAME = "本地创作 · 问题阶段"
PID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]{3,80}$")
CNY_PER_USD = 7.2


# ------------------------------------------------------------------ reading projects
def projects_dir() -> Path:
    return config.VIDEO_AGENT_DIR / "data" / "projects"


def load_project(pid: str) -> dict:
    if not PID_RE.match(pid or ""):
        raise ValueError("not a project id")
    path = (projects_dir() / pid / "project.json").resolve()
    if projects_dir().resolve() not in path.parents or not path.exists():
        raise FileNotFoundError(f"no project {pid} under {projects_dir()}")
    return json.loads(path.read_text(encoding="utf-8"))


def digest_of(p: dict) -> str:
    keep = {k: p.get(k) for k in ("script", "anchors", "shots", "output", "checks", "llm_usage", "settings", "skill", "brief")}
    keep["chat_n"] = len(p.get("chat") or [])
    return sha(json.dumps(keep, sort_keys=True, ensure_ascii=False, default=str))[:20]


def has_content(p: dict) -> bool:
    return bool(p.get("shots")) or bool((p.get("script") or {}).get("scenes"))


def spent_cny(p: dict) -> float:
    return float((p.get("cost") or {}).get("spent_cny") or 0)


def is_real_media(p: dict) -> bool:
    """Real model media: real shots in the film, real money spent, or the project explicitly asks for real."""
    out = p.get("output") or {}
    if p.get("media_mode_override") == "mock":
        return False
    return p.get("media_mode_override") == "real" or int(out.get("real_shots") or 0) > 0 or spent_cny(p) > 0


def media_mode(p: dict) -> str:
    return "real" if is_real_media(p) else "mock"


def _chat_text(p: dict, roles=("user", "assistant")) -> str:
    return " ".join(str(m.get("text") or "") for m in p.get("chat") or [] if m.get("role") in roles)


def classify(p: dict) -> str:
    """What made this project: "manual" (a person in the Video Agent page, real or not-yet-mock), "studio_eval" (Studio's own
    evaluation started it: its harness note is in the chat, or it carries a per-project model override), "demo" (the offline
    --demo brain) or "mock" (mock media: batch runs such as WF-LIVE / Core-14, tests)."""
    if "评测任务" in _chat_text(p, ("user",)) or p.get("models_override"):
        return "studio_eval"
    if "演示模式" in _chat_text(p, ("assistant",)) or "演示成片" in _chat_text(p, ("assistant",)):
        return "demo"
    return "manual" if is_real_media(p) else "mock"


def wanted(p: dict, include_mock: bool = False) -> bool:
    k = classify(p)
    return k == "manual" or (include_mock and k in ("mock", "demo"))      # Studio's own evaluation runs are never re-imported


# ------------------------------------------------------------------ what is wrong with it (rules only, $0)
def flags_of(p: dict) -> list[dict]:
    """Delivery rules (voice files, honest counts, script beats), the agent's own QA warnings, prop conflicts and shots
    whose production failed. Each: {shot, kind, code, message, hard}."""
    from . import workflow
    snap = workflow.snapshot_from_project(p)
    flags = []
    for i in workflow_rules.check_delivery(snap) + [x for x in workflow_rules.check_storyboard(snap, {}) if x["code"] == "beat_not_in_shots"]:
        flags.append({"shot": i.get("where") or "", "kind": "rule", "code": i["code"], "message": i["message"], "hard": bool(i.get("hard"))})
    for stage, items in (p.get("checks") or {}).items():
        for c in items or []:
            if isinstance(c, dict) and c.get("code"):
                flags.append({"shot": c.get("where") or "", "kind": "qa", "stage": stage, "code": c["code"], "message": str(c.get("message") or "")[:300],
                              "hard": not str(c["code"]).startswith("review_")})
    for s in p.get("shots") or []:
        for c in s.get("conflicts") or []:
            flags.append({"shot": s.get("id") or "", "kind": "prop", "code": "prop_conflict", "hard": False,
                          "message": (c if isinstance(c, str) else json.dumps(c, ensure_ascii=False))[:300]})
        bad = [k for k, v in (s.get("status") or {}).items() if str(v) in ("failed", "error")]
        if bad:
            flags.append({"shot": s.get("id") or "", "kind": "production", "code": "shot_stage_failed", "hard": True,
                          "message": f"镜头的 {'/'.join(bad)} 生成失败"})
    seen, out = set(), []
    for f in flags:
        k = (f["shot"], f["code"], f["message"])
        if k not in seen:
            seen.add(k)
            out.append(f)
    return out


def seconds_of(p: dict) -> float | None:
    """Measured working time: the run windows the agent recorded, else the sum of its own tool calls. None when the project
    recorded neither: never a difference of file times (a project edited on another day would read as many hours)."""
    runs = (p.get("cost") or {}).get("runs") or []
    secs = sum(max(0.0, float(r.get("ended_at") or 0) - float(r.get("started_at") or 0)) for r in runs if r.get("ended_at") and r.get("started_at"))
    if secs <= 0:
        for m in p.get("chat") or []:
            if m.get("role") == "tool" and m.get("started") and m.get("ts"):
                d = float(m["ts"]) - float(m["started"])
                if 0 < d < 6 * 3600:
                    secs += d
    return round(secs, 1) if secs > 0 else None


def cost_of(p: dict) -> tuple[float, str]:
    """(CNY, basis): what the agent really spent; else the provider calls' own estimates; else an estimate from the
    measured tokens at the benchmark's reference text model. (0.0, "none") when there is nothing to go on."""
    spent = spent_cny(p)
    if spent > 0:
        return round(spent, 4), "measured"
    calls = sum(float(c.get("est_cost_cny") or 0) for c in p.get("api_calls") or [] if isinstance(c, dict))
    if calls > 0:
        return round(calls, 4), "estimated"
    u = llm_usage(p.get("llm_usage"))
    if u:
        from . import benchmark, model_eval
        usd = model_eval._usd(benchmark.COST_PRICE_MODEL, float(u.get("input_tokens") or 0), float(u.get("output_tokens") or 0))
        if usd:
            return round(usd * CNY_PER_USD, 4), "tokens"
    return 0.0, "none"


def summary_of(p: dict, flags: list[dict]) -> dict:
    out = p.get("output") or {}
    vs = workflow_rules.voice_stats(p.get("shots") or []) or {}
    cost_cny, cost_basis = cost_of(p)
    secs = seconds_of(p)
    return {"title": p.get("title") or "", "skill": p.get("skill") or "", "shots": len(p.get("shots") or []),
            "anchors": len(p.get("anchors") or []), "film": bool(out.get("video")), "duration_s": out.get("duration"),
            "voice": {"dialogue_shots": vs.get("dialogue_shots", 0), "voiced": vs.get("voiced", 0), "missing": vs.get("missing", []),
                      "text": f"{vs.get('voiced', 0)}/{vs.get('dialogue_shots', 0)}"},
            "qa_warnings": sum(len(v or []) for v in (p.get("checks") or {}).values()),
            "hard_flags": sum(1 for f in flags if f["hard"]), "flags": len(flags), "media_mode": media_mode(p),
            "tokens": llm_usage(p.get("llm_usage")), "cost_cny": cost_cny, "cost_basis": cost_basis,
            "seconds": secs, "kind": classify(p)}


# ------------------------------------------------------------------ the records
def ensure_agent_version(s: Session) -> AgentVersion:
    from . import workflow
    workflow.ensure_agent(s)
    av = s.scalar(select(AgentVersion).where(AgentVersion.key == AV_KEY))
    if av is None:
        av = AgentVersion(id=new_id("av"), agent_id="agt_wanjing", key=AV_KEY, label="本地创作", version="live", kind="real",
                          profile={"eval_mode": "local_creation", "url": config.VIDEO_AGENT_URL},
                          description="Projects made directly in the Video Agent web page. Never part of a benchmark run.")
        s.add(av)
        s.flush()
    return av


def ensure_queue(s: Session) -> LabelQueue:
    q = s.scalar(select(LabelQueue).where(LabelQueue.name == QUEUE_NAME))
    if q is None:
        q = LabelQueue(id=new_id("lq"), name=QUEUE_NAME, target_type="stage", created_by="system", builtin=True,
                       filter={"context": CONTEXT, "only_flagged": True, "stages": ["script", "anchors", "storyboard", "prompts"]})
        s.add(q)
        s.flush()
    return q


def _task_for(s: Session, p: dict, spec: dict) -> Task:
    from . import decomposition, requirement as reqsvc, rubric
    fp = reqsvc.fingerprint(f"local|{p['id']}")
    t = s.scalar(select(Task).where(Task.fingerprint == fp))
    if t is not None:
        t.input_requirements = {"workflow": spec, "parsed": {}}
        t.title = f"[本地创作] {p.get('title') or p['id']}"[:200]
        return t
    req = reqsvc.create_requirement(s, spec["prompt"], source="real", use_llm=False, status="local",
                                    provenance={"local_project": p["id"]})
    st = spec["settings"]
    t = Task(id=new_id("task"), requirement_id=req.id, title=f"[本地创作] {p.get('title') or p['id']}"[:200], prompt=spec["prompt"],
             parent_category=PARENT, subcategory=spec["skill"] or "unspecified", taxonomy_version="wf", scenario="request",
             difficulty="hard" if len(spec["prompt"]) > 200 else "medium",
             input_requirements={"workflow": spec, "parsed": {}}, expected_deliverables={"type": "workflow"},
             constraints={k: v for k, v in (("duration_s", st.get("target_duration")), ("aspect_ratio", st.get("aspect"))) if v},
             source="local_creation", origin="local_creation", generation_method="local", fingerprint=fp,
             group_key=sha(f"local|{p['id']}")[:32], domain_id="video_agent", task_kind="single_turn", status="local")
    s.add(t)
    s.flush()
    decomposition.decompose(s, t)
    rubric.generate(s, t)
    return t


def ingest(s: Session, p: dict, trigger: str = "manual", include_mock: bool = False) -> dict:
    """One project -> one execution (created, refreshed or skipped). Returns {"project_id", "action", "execution_id", ...}."""
    from . import annotation, execution, workflow
    pid = p["id"]
    if not wanted(p, include_mock):
        return {"project_id": pid, "action": "excluded", "kind": classify(p),
                "reason": {"studio_eval": "started by Studio's own evaluation", "demo": "offline --demo project",
                           "mock": "mock media (batch runs and tests); tick include mock to import"}.get(classify(p), "not a manual project")}
    if not has_content(p):
        return {"project_id": pid, "action": "skipped", "reason": "empty project (no script or shots yet)"}
    digest = digest_of(p)
    exe = next((e for e in s.scalars(select(Execution).where(Execution.context == CONTEXT)) if (e.config or {}).get("project_id") == pid), None)
    if exe is not None and (exe.config or {}).get("digest") == digest:
        return {"project_id": pid, "action": "unchanged", "execution_id": exe.id}
    av = ensure_agent_version(s)
    spec = {"kind": "request", "fixture_id": f"local-{pid}", "prompt": p.get("brief") or p.get("title") or pid,
            "skill": p.get("skill") or "", "settings": {k: v for k, v in (p.get("settings") or {}).items()
                                                        if k in ("aspect", "target_duration", "narrative_mode")},
            "expect": {}, "turns": [], "local_project": pid}
    task = _task_for(s, p, spec)
    flags = flags_of(p)
    summ = summary_of(p, flags)
    snap = workflow.snapshot_from_project(p)
    started = float(p.get("created_at") or time.time())
    ended = float((p.get("output") or {}).get("made_at") or p.get("updated_at") or started)
    err = {} if summ["film"] else {"type": "not_delivered", "message": "没有成片：项目停在合成之前（或被质检拦截）"}
    local = {"project_id": pid, "kind": classify(p), "title": summ["title"], "summary": summ, "flags": flags, "trigger": trigger, "synced_at": time.time(),
             "files": {k: f"data/projects/{pid}/{(p.get('output') or {}).get(k)}" for k in ("video", "cover", "srt") if (p.get("output") or {}).get(k)},
             "keyframes": [{"shot": x.get("id"), "path": f"data/projects/{pid}/{x['keyframe']}"} for x in p.get("shots") or [] if x.get("keyframe")]}
    cfg = {"local_creation": True, "project_id": pid, "digest": digest, "text": "real", "media": media_mode(p), "cost_known": True}
    fields = dict(task_id=task.id, agent_version_id=av.id, mode="real", origin="workflow", status="failed" if err else "succeeded",
                  input=execution.task_payload(s, task), config=cfg, config_hash="local", cache_key=sha(f"local|{pid}")[:32],
                  started_at=started, ended_at=ended, latency_s=summ["seconds"] or 0.0,          # 0.0 = not recorded (the column is not nullable; latency stats skip zeros)
                  error=err, output={"workflow": snap, "project_id": pid, "local": local}, context=CONTEXT)
    if exe is None:
        exe = Execution(id=new_id("exe"), **fields)
        s.add(exe)
        action = "created"
    else:
        for k, v in fields.items():
            setattr(exe, k, v)
        action = "refreshed"
    usage = llm_usage(p.get("llm_usage"))
    exe.token_usage = usage or {}
    exe.est_cost_usd = round(summ["cost_cny"] / CNY_PER_USD, 4)
    execution.stamp_provenance(exe)
    exe.execution_source, exe.media_mode = SOURCE, summ["media_mode"]
    exe.cost_status = {"measured": "measured", "estimated": "estimated", "tokens": "estimated"}.get(summ["cost_basis"], "unknown")
    s.flush()
    if action == "created":
        for i, tc in enumerate(snap.get("tools") or [], 1):
            execution.tool_call(s, exe, i, {"name": tc["name"], "args": tc.get("args") or {}, "status": tc.get("status") or "",
                                            "result": {"error": tc["error"]} if tc.get("error") else {}}, task.domain_id)
    if not s.scalar(select(Artifact.id).where(Artifact.execution_id == exe.id).limit(1)):
        root = projects_dir() / pid
        for label, kind, rel in (("Final film", "video", (p.get("output") or {}).get("video")), ("Cover", "image", (p.get("output") or {}).get("cover"))):
            if rel and (root / rel).exists():
                try:
                    execution.register_artifact(s, exe, {"kind": kind, "label": label, "path": str(root / rel)})
                except Exception:        # noqa: BLE001  (an unreadable file must not block the record)
                    pass
    s.flush()
    ann = annotation.evaluate(s, exe, rubric_id=None)
    # rules and score are good but the text judge has not run (it costs money): "high quality, awaiting spot check", not a failure
    if ann.verdict == "needs_review" and ann.hard_pass and (ann.weighted_score or 0) >= scoring.SUCCESS_THRESHOLD:
        ann.success = True
        ann.review_reasons = list(ann.review_reasons or []) + ["待抽检：规则全部通过，文本评审未运行"]
    ensure_queue(s)
    s.flush()
    return {"project_id": pid, "action": action, "execution_id": exe.id, "hard_flags": summ["hard_flags"], "flags": len(flags)}


def purge(s: Session, include_mock: bool = False) -> dict:
    """Removes local-creation records that should not be there (mock / demo / Studio-evaluation leftovers imported earlier).
    Only records of this source are touched; the project folders on disk are never changed."""
    from ..models import (Annotation, ExecutionEvent, HumanReview, Label, Requirement, ReviewItem, Rubric, RubricCriterion, ShotReview,
                          Subtask, ToolCall)
    gone, kept = 0, 0
    for e in list(s.scalars(select(Execution).where(Execution.context == CONTEXT))):
        pid = (e.config or {}).get("project_id") or ""
        try:
            p = load_project(pid)
        except (FileNotFoundError, ValueError):
            kept += 1
            continue
        if wanted(p, include_mock):
            kept += 1
            continue
        for M in (ExecutionEvent, ToolCall, Artifact, Annotation, ReviewItem, HumanReview, ShotReview):
            for row in list(s.scalars(select(M).where(M.execution_id == e.id))):
                s.delete(row)
            s.flush()
        for row in s.scalars(select(Label).where(Label.target_id == e.id)):
            s.delete(row)
        s.flush()
        tid, task = e.task_id, s.get(Task, e.task_id)
        s.delete(e)
        s.flush()
        if task is not None and task.status == "local":
            for rb in list(s.scalars(select(Rubric).where(Rubric.task_id == tid))):
                for c in list(s.scalars(select(RubricCriterion).where(RubricCriterion.rubric_id == rb.id))):
                    s.delete(c)
                s.flush()
                s.delete(rb)
                s.flush()
            for st in list(s.scalars(select(Subtask).where(Subtask.task_id == tid))):
                s.delete(st)
            s.flush()
            rid = task.requirement_id
            s.delete(task)
            s.flush()
            req = s.get(Requirement, rid)
            if req is not None and req.status == "local":
                s.delete(req)
        s.flush()
        gone += 1
    return {"removed": gone, "kept": kept, "include_mock": include_mock}


def sync(s: Session, ids: list[str] | None = None, trigger: str = "manual", include_mock: bool = False, clean: bool = False) -> dict:
    results = []
    root = projects_dir()
    names = ids or sorted((d.name for d in root.iterdir() if (d / "project.json").exists()), reverse=True) if root.exists() else []
    for pid in names:
        try:
            results.append(ingest(s, load_project(pid), trigger, include_mock))
        except Exception as e:       # noqa: BLE001  (one broken project never stops the rest)
            results.append({"project_id": pid, "action": "error", "reason": f"{type(e).__name__}: {str(e)[:200]}"})
    n = {k: sum(1 for r in results if r["action"] == k) for k in ("created", "refreshed", "unchanged", "skipped", "excluded", "error")}
    out = {"dir": str(root), "total": len(results), **n, "include_mock": include_mock, "results": results}
    if clean:
        out["purged"] = purge(s, include_mock)
    return out


def listing(s: Session, include_mock: bool = False) -> dict:
    root = projects_dir()
    hidden: dict = {}
    synced = {(e.config or {}).get("project_id"): e for e in s.scalars(select(Execution).where(Execution.context == CONTEXT))}
    rows = []
    for d in sorted((x for x in root.iterdir() if (x / "project.json").exists()), key=lambda x: (x / "project.json").stat().st_mtime, reverse=True) if root.exists() else []:
        try:
            p = json.loads((d / "project.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not wanted(p, include_mock):
            hidden[classify(p)] = hidden.get(classify(p), 0) + 1
            continue
        e = synced.get(p.get("id") or d.name)
        flags = flags_of(p) if has_content(p) else []
        summ = summary_of(p, flags)
        state = "empty" if not has_content(p) else "new" if e is None else "synced" if (e.config or {}).get("digest") == digest_of(p) else "changed"
        rows.append({"id": p.get("id") or d.name, "state": state, "execution_id": e.id if e else None, "updated_at": p.get("updated_at"), **summ,
                     "synced_at": ((e.output or {}).get("local") or {}).get("synced_at") if e else None})
    stale = sum(1 for pid, e in synced.items() if pid and (projects_dir() / pid / "project.json").exists()
                and not wanted(load_project(pid), include_mock))
    return {"dir": str(root), "exists": root.exists(), "include_mock": include_mock, "hidden": hidden, "stale_records": stale, "projects": rows, "to_sync": sum(1 for r in rows if r["state"] in ("new", "changed"))}


def queue(s: Session) -> list[dict]:
    """Flagged shots of local creations, hard ones first: the shot spot-check list for what was made by hand."""
    out = []
    for e in s.scalars(select(Execution).where(Execution.context == CONTEXT).order_by(Execution.created_at.desc())):
        loc = (e.output or {}).get("local") or {}
        for f in loc.get("flags") or []:
            kf = next((k["path"] for k in loc.get("keyframes") or [] if k["shot"] == f.get("shot")), "")
            out.append({**f, "execution_id": e.id, "project_id": loc.get("project_id"), "title": loc.get("title"), "keyframe": kf})
    return sorted(out, key=lambda f: (not f["hard"], f.get("project_id") or "", f.get("shot") or ""))
