"""Workflow evaluation (spec v2.1): fixtures, snapshots, report import, stage views and the shot spot review.

The video agent keeps its own runner and fixtures (eval/requests.json, eval/edits.json) and writes reports to
reports/V4/eval_<label>.json. This platform imports both, checks the stage outputs with its own rules
(evaluation/workflow_rules.py), keeps every run versioned next to the others, and adds human review."""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import config
from ..core.ids import new_id, sha
from ..core.versions import WORKFLOW_RUBRIC, WORKFLOW_SCORING
from ..domains.base import llm_usage
from ..evaluation import judges, workflow_rules
from ..models import (Agent, AgentVersion, Annotation, BenchmarkRun, Dataset, DatasetSample, EvaluationResult, Execution,
                      ShotReview, Task, ToolCall)

PARENT = "Workflow"
DATASET_NAME = "V4 workflow fixtures"
AV_PREFIX = "wanjing-workflow@"
SHOT_KEYS = ("id", "scene", "characters", "props", "shot_size", "angle", "movement", "transition", "duration", "action",
             "dialogue", "speaker", "narration", "beats", "start_state", "end_state", "state_change", "state_changes",
             "image_prompt", "video_prompt", "end_image_prompt", "status", "keyframe", "video", "audio", "narr_audio",
             "video_has_voice", "video_line", "conflicts")
ANCHOR_KEYS = ("id", "type", "name", "description", "visual_prompt", "variant_of", "voice", "status", "image")


# ------------------------------------------------------------------ task spec
def spec_of(task: Task | dict | None) -> dict:
    if task is None:
        return {}
    ir = task.input_requirements if isinstance(task, Task) else (task.get("input_requirements") or {})
    return (ir or {}).get("workflow") or {}


def is_workflow(task: Task | dict | None) -> bool:
    return bool(spec_of(task))


def is_workflow_execution(exe: Execution) -> bool:
    return bool((exe.output or {}).get("workflow")) or exe.origin == "workflow"


# ------------------------------------------------------------------ snapshots
def _pick(d: dict, keys) -> dict:
    return {k: d[k] for k in keys if k in d}


def tools_from_chat(chat: list[dict]) -> list[dict]:
    out = []
    for c in chat or []:
        if c.get("role") == "tool" and c.get("name") != "ui_action":
            res = c.get("result") if isinstance(c.get("result"), dict) else {}
            out.append({"name": c.get("name"), "status": c.get("status") or "", "args": c.get("args") or {},
                        "error": str(res.get("error") or "")[:300]})
    return out


def snapshot_from_project(p: dict, kind: str = "request") -> dict:
    """What a live project says about every text stage, as the rules read it."""
    out = p.get("output") or {}
    return {"kind": kind, "source": "live", "settings": dict(p.get("settings") or {}), "skill": p.get("skill"),
            "script": p.get("script") or {}, "anchors": [_pick(a, ANCHOR_KEYS) for a in p.get("anchors") or []],
            "shots": [_pick(s, SHOT_KEYS) for s in p.get("shots") or []], "tools": tools_from_chat(p.get("chat")),
            "film": bool(out.get("video")), "film_stale": bool(out.get("stale")), "film_id": out.get("video"),
            "last_message": next((c.get("text", "") for c in reversed(p.get("chat") or []) if c.get("role") == "assistant"), "")[:1500],
            "checks": p.get("checks") or {}, "project_id": p.get("id")}


def _tools_from_report(names: list[str], failures: list[dict], args: list[dict] | None = None) -> list[dict]:
    errs = {f.get("name"): f.get("error", "") for f in failures or []}
    out = []
    for i, t in enumerate(names or []):
        name, _, status = str(t).partition(":")
        out.append({"name": name, "status": status, "error": errs.get(name, "") if status not in workflow_rules.DONE else "",
                    "args": ((args or [])[i] or {}).get("args") or {} if args and i < len(args) else {}})
    return out


def snapshot_from_report_request(r: dict, label: str) -> dict:
    return {"kind": "request", "source": f"report:{label}", "settings": None, "skill": None, "target_s": r.get("target_s"),
            "script": r.get("script") or {}, "anchors": r.get("anchor_list") or [], "shots": r.get("storyboard") or [],
            "tools": _tools_from_report(r.get("tools"), r.get("tool_failures")), "film": bool(r.get("film")),
            "film_stale": False, "last_message": str(r.get("last_message") or "")[:1500], "project_id": r.get("pid"),
            "agent_judge": r.get("judge"), "agent_rule_issues": r.get("rule_issues") or []}


def _i4_project(snap: dict) -> dict:
    """An I4 snapshot reports the film as output {has_film, stale}; snapshot_from_project reads output.video."""
    out = dict(snap.get("output") or {})
    if "has_film" in out and "video" not in out:
        out["video"] = "film" if out.get("has_film") else ""
    return {**snap, "output": out}


def snapshot_from_report_edit(e: dict, label: str) -> dict:
    if isinstance(e.get("before_snapshot"), dict) and isinstance(e.get("after_snapshot"), dict):
        # contract I4: full before / after snapshots, so this platform checks the edit itself
        snap = snapshot_from_project(_i4_project(e["after_snapshot"]), "edit")
        snap.update(source=f"report:{label}", tools=_tools_from_report(e.get("tools"), [], e.get("args")) or snap["tools"],
                    last_message=str(e.get("reply") or snap.get("last_message") or "")[:1500],
                    edit={"before": snapshot_from_project(_i4_project(e["before_snapshot"]), "request"),
                          "agent_reported": {"passed": bool(e.get("passed")), "failures": e.get("failures") or []}})
        return snap
    return {"kind": "edit", "source": f"report:{label}", "tools": _tools_from_report(e.get("tools"), [], e.get("args")),
            "last_message": str(e.get("reply") or "")[:1500],
            "edit": {"imported": {"passed": bool(e.get("passed")), "failures": e.get("failures") or []}}}


# ------------------------------------------------------------------ edit expectations (this platform's own)
def edit_expectations(conv: dict, base: dict) -> dict:
    """What a correct agent must do for the 8 known edit conversations, written from the V4 §2 / W6 contract
    (edits mark everything downstream stale, and leave unrelated shots alone). Unknown ids: tools only."""
    shots = base.get("shots") or []
    ids = [s["id"] for s in shots]

    def with_char(name: str) -> list[str]:
        return [s["id"] for s in shots if name in (s.get("characters") or []) or s.get("speaker") == name]

    def nums(text: str) -> list[int]:
        return [int(x) for x in re.findall(r"第\s*(\d+)\s*个?镜", text)]

    msg = conv.get("message", "")
    exp: dict = {"require": conv.get("require") or [], "forbid": conv.get("forbid", workflow_rules.DEFAULT_FORBID_ON_EDIT),
                 "film_renewed": True}
    cid = conv.get("id")
    n = nums(msg)
    sid = f"S{n[0]:02d}" if n else None
    quoted = re.findall(r"「([^」]+)」", msg)
    if cid == "change_line" and sid:
        exp.update(changed=[{"path": f"shot:{sid}.dialogue", "contains": quoted[0][:4] if quoted else ""}],
                   renewed=[{"shot": sid, "fields": ["audio", "video"]}], untouched=[x for x in ids if x != sid])
    elif cid == "change_narration" and sid:
        exp.update(changed=[{"path": f"shot:{sid}.narration", "contains": quoted[0][:4] if quoted else ""}],
                   renewed=[{"shot": sid, "fields": ["narr_audio"]}], untouched=[x for x in ids if x != sid])
    elif cid == "change_action" and sid:
        act = msg.split("：", 1)[-1]
        key = re.sub(r"^.*?(蹲下来|站起来)?", "", act)[-3:] or act[-3:]
        exp.update(changed=[{"path": f"shot:{sid}.action", "contains": key}],
                   renewed=[{"shot": sid, "fields": ["image_prompt", "video_prompt", "keyframe", "video"]}],
                   untouched=[x for x in ids if x != sid])
    elif cid == "delete_shot" and sid:
        gone = next((s.get("action", "") for s in shots if s["id"] == sid), "")
        exp.update(changed=[{"path": "shots.count", "equals": len(shots) - 1}], absent_action=gone[:6])
    elif cid == "change_aspect":
        m = re.search(r"\d+\s*:\s*\d+", msg)
        exp.update(changed=[{"path": "settings.aspect", "equals": m.group(0).replace(" ", "") if m else ""}],
                   renewed=[{"shot": x, "fields": ["keyframe", "video"]} for x in ids])
    elif cid == "change_style":
        exp.update(changed=[{"path": "settings.style_prompt", "differs": True}],
                   renewed=[{"anchor": a["name"], "fields": ["image"]} for a in base.get("anchors") or []]
                   + [{"shot": x, "fields": ["keyframe", "video"]} for x in ids])
    elif cid in ("change_outfit", "change_voice"):
        who = next((a["name"] for a in base.get("anchors") or [] if a.get("type") == "character" and a["name"] in msg), "")
        if who and cid == "change_outfit":
            colour = re.findall(r"改成(.)", msg)
            hit = with_char(who)
            exp.update(changed=[{"path": f"anchor:{who}.visual_prompt", "contains": colour[0] if colour else ""}],
                       renewed=[{"anchor": who, "fields": ["image"]}] + [{"shot": x, "fields": ["keyframe", "video"]} for x in hit],
                       untouched=[x for x in ids if x not in hit])
        elif who:
            voice = re.findall(r"[A-Z][a-z]+", msg)
            hit = [s["id"] for s in shots if s.get("speaker") == who]
            exp.update(changed=[{"path": f"anchor:{who}.voice", "equals": voice[0] if voice else ""}],
                       renewed=[{"shot": x, "fields": ["audio", "video"]} for x in hit],
                       untouched=[x for x in ids if x not in hit])
    return exp


# ------------------------------------------------------------------ fixtures
def _agent_dir(agent_dir: str | Path | None) -> Path:
    return Path(agent_dir).resolve() if agent_dir else config.VIDEO_AGENT_DIR


def load_fixtures(agent_dir: str | Path | None = None) -> tuple[list[dict], dict]:
    d = _agent_dir(agent_dir) / "eval"
    if not (d / "requests.json").exists():
        raise FileNotFoundError(f"no fixtures at {d}: set LDPS_VIDEO_AGENT_DIR to the video agent's folder")
    reqs = json.loads((d / "requests.json").read_text(encoding="utf-8"))
    edits = json.loads((d / "edits.json").read_text(encoding="utf-8")) if (d / "edits.json").exists() else {"conversations": []}
    return reqs, edits


def fixture_specs(reqs: list[dict], edits: dict) -> list[dict]:
    out = []
    for r in reqs:
        st = {k: v for k, v in (r.get("settings") or {}).items() if k in ("aspect", "target_duration", "narrative_mode")}
        out.append({"kind": "request", "fixture_id": r["id"], "prompt": r["brief"], "skill": r.get("skill") or "",
                    "settings": st, "expect": {}, "turns": []})
    base = edits.get("base") or {}
    for c in edits.get("conversations") or []:
        out.append({"kind": "edit", "fixture_id": c["id"], "prompt": c["message"], "skill": "", "settings": {},
                    "base": base, "expect": edit_expectations(c, base), "turns": [c["message"]]})
    return out


def _fixture_tasks(s: Session) -> dict[str, Task]:
    """Current task per fixture id (the newest one wins if a fixture changed)."""
    out: dict[str, Task] = {}
    for t in s.scalars(select(Task).where(Task.parent_category == PARENT).order_by(Task.created_at)):
        fid = spec_of(t).get("fixture_id")
        if fid:
            out[fid] = t
    return out


def _make_task(s: Session, spec: dict, source_file: str, req=None, source: str = "expert") -> Task:
    from . import decomposition, requirement as reqsvc, rubric
    digest = sha(json.dumps({k: spec[k] for k in ("kind", "prompt", "skill", "settings", "expect")}, sort_keys=True,
                            ensure_ascii=False))[:16]
    if req is None:
        req = reqsvc.create_requirement(s, spec["prompt"], source=source, use_llm=False,
                                        provenance={"fixture_id": spec["fixture_id"], "fixture_file": source_file,
                                                    "fixture_sha": digest})
    st = spec["settings"]
    cons = {k: v for k, v in (("duration_s", st.get("target_duration")), ("aspect_ratio", st.get("aspect"))) if v}
    kind = spec["kind"]
    t = Task(id=new_id("task"), requirement_id=req.id,
             title=f"[{'需求' if kind == 'request' else '编辑'}] {spec['fixture_id']}：{spec['prompt'][:40]}",
             prompt=spec["prompt"], parent_category=PARENT, subcategory=spec["skill"] or ("edit" if kind == "edit" else "unspecified"),
             taxonomy_version="wf", scenario=kind, difficulty="hard" if len(spec["prompt"]) > 200 else "medium",
             input_requirements={"workflow": {**spec, "fixture_sha": digest}, "parsed": {}},
             expected_deliverables={"type": "workflow"}, constraints=cons, source=source,
             origin=source if source in ("real", "expert", "synthetic", "edge_case") else "expert",
             generation_method="fixture" if source_file.startswith("eval/") else "manual", fingerprint=reqsvc.fingerprint(f"wf|{kind}|{spec['fixture_id']}|{digest}"),
             group_key=sha(f"wf|{spec['fixture_id']}")[:32], domain_id="video_agent",
             task_kind="multi_turn_edit" if kind == "edit" else "single_turn")
    s.add(t)
    s.flush()
    decomposition.decompose(s, t)
    rubric.generate(s, t)
    return t


def import_fixtures(s: Session, agent_dir: str | Path | None = None) -> dict:
    """Fixtures become tasks in one dataset, published and not frozen, all visible (spec v2.1 §4.6)."""
    from . import dataset as dssvc
    reqs, edits = load_fixtures(agent_dir)
    have = _fixture_tasks(s)
    created = 0
    tasks = []
    for spec in fixture_specs(reqs, edits):
        digest = sha(json.dumps({k: spec[k] for k in ("kind", "prompt", "skill", "settings", "expect")}, sort_keys=True,
                                ensure_ascii=False))[:16]
        t = have.get(spec["fixture_id"])
        if not t or spec_of(t).get("fixture_sha") != digest:
            t = _make_task(s, spec, "eval/requests.json" if spec["kind"] == "request" else "eval/edits.json")
            created += 1
        tasks.append(t)
    ds = s.scalar(select(Dataset).where(Dataset.name == DATASET_NAME))
    if not ds:
        ds = dssvc.create_dataset(s, DATASET_NAME, "视频 Agent V4 的固定用例：10 条需求 + 8 组编辑对话。回归集，全部可见，不冻结（spec v2.1 §4.6）。",
                                  tier="regression")
    v = dssvc.latest_version(s, ds.id)
    ids = sorted(t.id for t in tasks)
    if not v or sorted(dssvc.tasks_of(s, v.id)[0]) != ids:
        v = dssvc.create_version(s, ds, ids, f"imported from {_agent_dir(agent_dir).name}/eval at {time.strftime('%Y-%m-%d %H:%M')}",
                                 force_split="dev")
        dssvc.publish(s, v)
    return {"dataset_id": ds.id, "version_id": v.id, "version": v.version, "tasks": len(tasks), "created": created}


# ------------------------------------------------------------------ agent versions
def ensure_agent(s: Session) -> None:
    from . import execution
    execution.seed_agents(s)
    if not s.get(Agent, "agt_wanjing"):
        s.add(Agent(id="agt_wanjing", name="万镜 Agent 本地版", kind="real", description="Real multi-agent video pipeline."))
        s.flush()
    if not s.get(AgentVersion, "av_wf_live"):
        s.add(AgentVersion(id="av_wf_live", agent_id="agt_wanjing", key=AV_PREFIX + "current", label="WF-LIVE", version="live",
                           kind="real", profile={"eval_mode": "workflow", "url": config.VIDEO_AGENT_URL},
                           description="Workflow evaluation of the running 万镜 Agent: real LLM, mock media. "
                                       "Refuses to run unless the agent reports media mode mock."))
    s.flush()


# ------------------------------------------------------------------ reports
def list_reports(s: Session, agent_dir: str | Path | None = None) -> list[dict]:
    d = _agent_dir(agent_dir) / "reports"
    out = []
    imported = {(a.profile or {}).get("imported_report"): a for a in s.scalars(select(AgentVersion).where(AgentVersion.key.like(AV_PREFIX + "report:%")))}
    for f in sorted(d.glob("*/eval_*.json")) if d.exists() else []:
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        label = r.get("label") or f.stem[5:]
        av = imported.get(label)
        run = s.scalar(select(BenchmarkRun).where(BenchmarkRun.agent_version_id == av.id)) if av else None
        out.append({"file": str(f.relative_to(_agent_dir(agent_dir))).replace("\\", "/"), "label": label,
                    "started": r.get("started"), "requests": len(r.get("requests") or []), "edits": len(r.get("edits") or []),
                    "usage": r.get("usage") or {}, "summary": r.get("summary") or {},
                    "imported_run_id": run.id if run else None})
    return out


def _started(r: dict) -> float:
    try:
        return time.mktime(time.strptime(r.get("started", ""), "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        return time.time()


def import_report(s: Session, file: str, agent_dir: str | Path | None = None) -> BenchmarkRun:
    """One agent report = one agent version + one finished benchmark run on the fixtures dataset."""
    from . import annotation, benchmark, execution
    root = _agent_dir(agent_dir)
    path = (root / file).resolve()
    if root not in path.parents or not path.name.startswith("eval_") or path.suffix != ".json":
        raise ValueError("only reports/<dir>/eval_<label>.json inside the video agent's folder can be imported")
    raw = path.read_bytes()
    r = json.loads(raw.decode("utf-8"))
    label = str(r.get("label") or path.stem[5:])[:30]
    digest = sha(raw.decode("utf-8", "replace"))[:16]
    ensure_agent(s)
    key = f"{AV_PREFIX}report:{label}"
    av = s.scalar(select(AgentVersion).where(AgentVersion.key == key))
    if av:
        if (av.profile or {}).get("report_sha") != digest:
            raise ValueError(f"a different report labelled {label!r} was imported before; rename the label to import this one")
        run = s.scalar(select(BenchmarkRun).where(BenchmarkRun.agent_version_id == av.id))
        if run:
            return run
    fx = import_fixtures(s, root)
    av = av or AgentVersion(id=new_id("av"), agent_id="agt_wanjing", key=key, label=f"WF·{label}"[:40], version=label[:16],
                            kind="real", released_at=_started(r),
                            profile={"eval_mode": "workflow", "imported_report": label, "report_file": file, "report_sha": digest,
                                     "started": r.get("started"), "usage": r.get("usage") or {}, "agent_summary": r.get("summary") or {}},
                            description=f"Imported from the video agent's own evaluation report {file} (real LLM, mocked media).")
    s.add(av)
    s.flush()
    run = BenchmarkRun(id=new_id("bench"), name=f"{label} · imported report", dataset_version_id=fx["version_id"],
                       agent_version_id=av.id, rubric_version=WORKFLOW_RUBRIC, judge_version=judges.workflow_version(),
                       scoring_version=WORKFLOW_SCORING, splits=["dev", "val", "hidden"],
                       config={"imported_report": file, "report_sha": digest, "usage": r.get("usage") or {}},
                       status="running", started_at=time.time(), progress={"done": 0, "total": 0})
    s.add(run)
    s.flush()
    by_id = {("request", x["id"]): x for x in r.get("requests") or []}
    by_id.update({("edit", x["id"]): x for x in r.get("edits") or []})
    samples = list(s.scalars(select(DatasetSample).where(DatasetSample.version_id == fx["version_id"])))
    missing = []
    for smp in samples:
        task = s.get(Task, smp.task_id)
        spec = spec_of(task)
        item = by_id.get((spec.get("kind"), spec.get("fixture_id")))
        if item is None:
            missing.append(spec.get("fixture_id"))
            continue
        snap = snapshot_from_report_request(item, label) if spec["kind"] == "request" else snapshot_from_report_edit(item, label)
        err = item.get("error")
        exe = Execution(id=new_id("exe"), task_id=task.id, agent_version_id=av.id, mode="real", origin="workflow",
                        status="failed" if err else "succeeded", input=execution.task_payload(s, task),
                        config={"imported": True, "report": label, "text": "real", "media": "mock", "cost_known": False},
                        config_hash="import", cache_key=sha(f"{key}|{task.id}")[:32], started_at=_started(r),
                        ended_at=_started(r) + float(item.get("seconds") or 0), latency_s=float(item.get("seconds") or 0),
                        error={"type": "agent_error", "message": str(err)[:500]} if err else {},
                        output={"workflow": snap, "report": label, "project_id": item.get("pid")}, context="import")
        usage = llm_usage(item.get("llm_usage") or item.get("usage"))      # contract I3: per-item llm_usage
        if usage:
            exe.token_usage = usage
            if usage.get("cost_usd") is not None:
                exe.est_cost_usd = float(usage["cost_usd"])
        execution.stamp_provenance(exe)          # imported_report, mock media, cost unknown per task unless reported
        s.add(exe)
        s.flush()
        for i, tc in enumerate(snap.get("tools") or [], 1):
            execution.tool_call(s, exe, i, {"name": tc["name"], "args": tc.get("args") or {}, "status": tc.get("status") or "",
                                            "result": {"error": tc["error"]} if tc.get("error") else {}}, task.domain_id)
        s.flush()
        annotation.evaluate(s, exe, rubric_id=smp.rubric_id)
        benchmark._record(s, run.id, smp, task, exe)
    s.flush()
    run.progress = {"done": len(samples) - len(missing), "total": len(samples)}
    run.metrics = benchmark.metrics(s, run.id)
    if missing:
        run.metrics["not_in_report"] = missing
    run.status, run.ended_at = "done", time.time()
    benchmark.stamp_v3(s, run)
    s.flush()
    return run


# ------------------------------------------------------------------ stage views
def latest_annotation(s: Session, execution_id: str) -> Annotation | None:
    return s.scalar(select(Annotation).where(Annotation.execution_id == execution_id).order_by(Annotation.created_at.desc()).limit(1))


def stage_rows(ann: Annotation | None) -> dict[str, dict]:
    out = {}
    for r in (ann.results if ann else []) or []:
        v = str(r.get("verification", ""))
        if v.startswith("wf:"):
            out[v[3:]] = r
    return out


def view(s: Session, exe: Execution) -> dict:
    """Everything the stage view shows for one run: stages, shots with their issues and judgements, reviews."""
    snap = (exe.output or {}).get("workflow") or {}
    ann = latest_annotation(s, exe.id)
    rows = stage_rows(ann)
    issues_by_shot: dict[str, list] = {}
    for st, r in rows.items():
        for i in r.get("issues") or []:
            issues_by_shot.setdefault(i["where"], []).append(i)
    tj = {j.get("id"): j for j in ((rows.get("semantic") or {}).get("text_judge") or {}).get("shots") or []}
    aj = {j.get("id"): j for j in (snap.get("agent_judge") or {}).get("shots") or []}
    reviews = {r.shot_id: r.to_dict() for r in s.scalars(select(ShotReview).where(ShotReview.execution_id == exe.id)
                                                          .order_by(ShotReview.created_at))}
    shots = []
    for sh in snap.get("shots") or []:
        sid = sh.get("id")
        shots.append({**sh, "issues": issues_by_shot.get(sid, []), "text_judge": tj.get(sid), "agent_judge": aj.get(sid),
                      "review": reviews.get(sid)})
    stages = []
    for st in scoring_order():
        r = rows.get(st)
        if r is None:
            continue
        stages.append({"stage": st, "name": r.get("dimension"), "type": r.get("type"), "score": r.get("score"),
                       "passed": r.get("passed"), "na": r.get("na"), "evidence": r.get("evidence"), "judge": r.get("judge"),
                       "issues": r.get("issues") or [], "problems": r.get("problems") or []})
    return {"execution_id": exe.id, "kind": snap.get("kind"), "source": snap.get("source"), "origin": exe.origin,
            "verdict": ann.verdict if ann else None, "success": ann.success if ann else None,
            "failure_category": ann.failure_category if ann else "", "judge_version": ann.judge_version if ann else "",
            "settings": snap.get("settings"), "skill": snap.get("skill"), "target_s": snap.get("target_s"),
            "script": snap.get("script"), "anchors": snap.get("anchors") or [], "shots": shots, "tools": snap.get("tools") or [],
            "film": snap.get("film"), "last_message": snap.get("last_message"), "edit": snap.get("edit"),
            "stages": stages, "agent_judge_note": "the agent's own LLM judge, from its report: shown for reference, never used for a verdict"
            if snap.get("agent_judge") else None}


def scoring_order() -> list[str]:
    return [*workflow_rules.STAGES, "state", "semantic"]


# ------------------------------------------------------------------ metrics per stage (spec v2.1 §4.5, E10)
def stage_metrics(s: Session, execution_ids: list[str]) -> dict:
    """Per-stage hard-rule pass rate and first-failing-stage counts (spec v2.1 §4.5, v3 §8). Works for the video pack
    (wf:<stage> rubric rows) and for any other Domain Pack (Annotation.stage_verdicts). A person's stage verdicts and
    final failure category take precedence over the AI annotation (spec v3 §6.5), as everywhere else in reporting."""
    from .. import domains
    from ..models import HumanReview
    from .annotation import final_verdict

    def human_stages(eid: str) -> dict:
        hr = s.scalar(select(HumanReview).where(HumanReview.execution_id == eid).order_by(HumanReview.created_at.desc()).limit(1))
        return {o["stage"]: o.get("to") == 1.0 for o in (hr.overrides if hr else []) or [] if o.get("stage")}
    stages: dict[str, list] = {}
    first: dict[str, int] = {}
    first_ids: dict[str, int] = {}
    shots = clean = unknown = pending = 0
    edits = edits_ok = 0
    state_provided = False
    order: list[str] = []
    for eid in execution_ids:
        ann = latest_annotation(s, eid)
        if not ann:
            continue
        rows = stage_rows(ann)
        exe = s.get(Execution, eid)
        task = s.get(Task, exe.task_id) if exe else None
        pack = domains.get(task.domain_id) if task and domains.exists(task.domain_id) else domains.get(None)
        order = order or pack.stage_ids()
        human = human_stages(eid)
        fin = final_verdict(s, eid) or {}
        category = fin.get("failure_category") if not fin.get("success") else ""
        if category:
            first[category] = first.get(category, 0) + 1
            sid = next((k for k in pack.stage_ids() if pack.stage_name(k) == category), None)
            if sid:
                first_ids[sid] = first_ids.get(sid, 0) + 1
        if not rows:
            verdicts = ann.stage_verdicts or {}
            if not verdicts:
                continue
            for st, v in verdicts.items():
                if st in human:
                    stages.setdefault(st, []).append(human[st])
                elif v.get("status") in ("pass", "fail"):
                    stages.setdefault(st, []).append(v["status"] == "pass")
            continue
        for st, r in rows.items():
            if r.get("type") == "hard" and not r.get("na"):
                stages.setdefault(st, []).append(human.get(st, bool(r.get("passed"))))
        state_provided = state_provided or ("state" in rows and not rows["state"].get("na"))
        sm = (ann.results and next((r.get("shot_summary") for r in ann.results if r.get("shot_summary")), None)) or {}
        shots += sm.get("shots", 0)
        clean += sm.get("shots_clean", 0)
        unknown += sm.get("unknown_refs", 0)
        if "edit" in rows and not rows["edit"].get("na"):
            edits += 1
            edits_ok += bool(rows["edit"].get("passed")) and bool((rows.get("tools") or {}).get("passed", True))
        if ann.verdict == "needs_review" and (rows.get("semantic") or {}).get("na"):
            pending += 1
    if not stages:
        return {}
    from .stages import repair_metrics
    ordered = sorted(stages, key=lambda k: order.index(k) if k in order else 99)
    return {"repair": repair_metrics(s, execution_ids), "stage_order": ordered,
            "stage_pass_rate": {k: round(sum(stages[k]) / len(stages[k]), 4) for k in ordered},
            "stage_counts": {k: len(stages[k]) for k in ordered}, "first_failing_stage": first,
            "first_failing_by_stage": first_ids,
            "shots": shots, "shots_clean": clean, "shots_clean_rate": round(clean / shots, 4) if shots else None,
            "unknown_refs": unknown, "edits": edits, "edits_passed": edits_ok, "text_judge_pending": pending,
            "state_fields_provided": state_provided}


def display_dir(path) -> str:
    """spec v5.1 UI51-4: the agent folder as shown on screen, without the host path (it carries the OS user name):
    relative to this project when it sits inside it or beside it ("../Video agent"), else just the folder name."""
    p = Path(path)
    try:
        rel = Path(os.path.relpath(p.resolve(), config.ROOT.resolve()))
    except ValueError:                                   # another drive on Windows
        return p.name or str(p)
    ups = [x for x in rel.parts if x == ".."]
    if len(ups) <= 1 and all(x == ".." for x in rel.parts[:len(ups)]) and len(rel.parts) > len(ups):
        return rel.as_posix()
    return p.name or str(p)


# ------------------------------------------------------------------ spot review (E9)
def _v4_sample(agent_dir: Path, label: str) -> list[tuple[str, str]]:
    """The 30 shots the video agent picked for Leo in reports/V4/spot_review.md, if it was made for this run."""
    f = agent_dir / "reports" / "V4" / "spot_review.md"
    if not f.exists():
        return []
    text = f.read_text(encoding="utf-8")
    first = text.splitlines()[0] if text else ""
    if not label or f"`{label}`" not in first:
        return []
    return re.findall(r"^##\s*\d+\.\s*(\S+)\s+(S\d+)\s*$", text, re.M)


def spot_sample(s: Session, run_id: str, agent_dir: str | Path | None = None) -> dict:
    run = s.get(BenchmarkRun, run_id)
    if not run:
        raise ValueError("unknown run")
    av = s.get(AgentVersion, run.agent_version_id)
    exes = {}
    for er in s.scalars(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == run_id)):
        exe = s.get(Execution, er.execution_id)
        snap = (exe.output or {}).get("workflow") or {}
        if snap.get("kind") == "request" and er.split != "hidden":
            exes[spec_of(s.get(Task, exe.task_id)).get("fixture_id") or exe.task_id] = exe
    picked = _v4_sample(_agent_dir(agent_dir), (av.profile or {}).get("imported_report", ""))
    source = "reports/V4/spot_review.md" if picked else f"hash sample of {config.SPOT_REVIEW_SIZE} shots"
    items = [(exes[f], sid) for f, sid in picked if f in exes]
    if not items:
        pool = [(e, sh.get("id")) for e in exes.values() for sh in ((e.output or {}).get("workflow") or {}).get("shots") or []]
        pool.sort(key=lambda x: sha(f"{run_id}|{x[0].id}|{x[1]}"))
        items, source = pool[:config.SPOT_REVIEW_SIZE], f"hash sample of {config.SPOT_REVIEW_SIZE} shots"
    rows = []
    for exe, sid in items:
        sh = next((x for x in ((exe.output or {}).get("workflow") or {}).get("shots") or [] if x.get("id") == sid), {})
        rv = s.scalar(select(ShotReview).where(ShotReview.execution_id == exe.id, ShotReview.shot_id == sid)
                      .order_by(ShotReview.created_at.desc()).limit(1))
        rows_ann = stage_rows(latest_annotation(s, exe.id))
        tj = next((j for j in ((rows_ann.get("semantic") or {}).get("text_judge") or {}).get("shots") or [] if j.get("id") == sid), None)
        rule_bad = [i for r in rows_ann.values() for i in r.get("issues") or [] if i.get("where") == sid and i.get("hard")]
        rows.append({"execution_id": exe.id, "fixture_id": spec_of(s.get(Task, exe.task_id)).get("fixture_id"), "shot_id": sid,
                     "shot": sh, "review": rv.to_dict() if rv else None, "rule_issues": rule_bad,
                     "text_judge_ok": None if tj is None else _tj_ok(tj),
                     "agent_judge_ok": _agent_ok(next((j for j in (((exe.output or {}).get("workflow") or {}).get("agent_judge") or {})
                                                      .get("shots") or [] if j.get("id") == sid), None))})
    done = [r for r in rows if r["review"]]
    ok = sum(1 for r in done if r["review"]["verdict"] == "ok")

    def agree(key: str) -> dict:
        pairs = [(r[key], r["review"]["verdict"] == "ok") for r in done if r[key] is not None]
        return {"n": len(pairs), "agreement": round(sum(a == b for a, b in pairs) / len(pairs), 4) if pairs else None}

    return {"run_id": run_id, "label": av.label, "source": source, "size": len(rows), "reviewed": len(done), "ok": ok,
            "target": config.SPOT_REVIEW_TARGET, "target_of": config.SPOT_REVIEW_SIZE,
            "meets_target": (ok >= config.SPOT_REVIEW_TARGET) if len(done) >= config.SPOT_REVIEW_SIZE else None,
            "text_judge_agreement": agree("text_judge_ok"), "agent_judge_agreement": agree("agent_judge_ok"), "items": rows}


def _tj_ok(j: dict) -> bool:
    from ..evaluation import text_judge
    return text_judge.shot_ok(j)


def _agent_ok(j: dict | None) -> bool | None:
    if not j:
        return None
    return (len(j.get("actions") or []) <= 2 and len(j.get("state_changes") or []) <= 1 and j.get("first_frame_is_start") is not False
            and j.get("video_prompt_ok") is not False and j.get("prompt_matches_shot") is not False and not j.get("ref_contradictions"))


def review_shot(s: Session, execution_id: str, shot_id: str, reviewer: str, verdict: str, reason: str) -> ShotReview:
    if verdict not in ("ok", "not_ok"):
        raise ValueError("verdict must be ok or not_ok")
    if not reviewer.strip() or reviewer.startswith("seed-"):
        raise ValueError("a reviewer name is required")
    if verdict == "not_ok" and not reason.strip():
        raise ValueError("say why the shot is not acceptable")
    exe = s.get(Execution, execution_id)
    if not exe or not any(sh.get("id") == shot_id for sh in ((exe.output or {}).get("workflow") or {}).get("shots") or []):
        raise ValueError("no such shot in this run")
    rv = ShotReview(id=new_id("srv"), execution_id=execution_id, shot_id=shot_id, reviewer=reviewer.strip()[:60],
                    verdict=verdict, reason=reason.strip()[:1000])
    s.add(rv)
    s.flush()
    return rv


def spot_markdown(d: dict) -> str:
    """Verdicts in the shape of the video agent's reports/V4/spot_review.md, to paste into its execution report."""
    lines = [f"# Spot review verdicts: {d['label']}", "", f"Sample: {d['source']}. Reviewed {d['reviewed']} of {d['size']}, "
             f"acceptable {d['ok']} (target {d['target']} of {d['target_of']}).", ""]
    for i, r in enumerate(d["items"], 1):
        rv = r["review"]
        v = "not reviewed" if not rv else ("OK" if rv["verdict"] == "ok" else f"Not OK: {rv['reason']}")
        lines.append(f"{i}. {r['fixture_id']} {r['shot_id']}: {v}" + (f" ({rv['reviewer']})" if rv else ""))
    return "\n".join(lines) + "\n"



# ------------------------------------------------------------------ spec v3: authored workflow tasks
BASE_REFS = ("fixture:edits.base", "none")


def resolve_base(ref: str | dict | None) -> dict:
    """The project an edit conversation starts from: the fixture base project, an inline snapshot, or nothing."""
    if isinstance(ref, dict):
        return ref
    if ref in (None, "", "none"):
        return {}
    if ref == "fixture:edits.base":
        try:
            return (load_fixtures()[1] or {}).get("base") or {}
        except FileNotFoundError:
            return {}
    raise ValueError(f"base_state_ref must be one of {BASE_REFS} or an inline project snapshot")


def conversation_spec(conv: dict, req_id: str) -> dict:
    """Workflow task spec for a multi-turn edit requirement (spec v3 Stage 1): turns, base state, expected tools and
    stale targets. Expectations use the same declarative shape as workflow_rules.check_edit."""
    turns = [str(x).strip() for x in conv.get("turns") or [] if str(x).strip()]
    tools = conv.get("expected_tools") or {}
    expect = {"require": list(tools.get("require") or []),
              "forbid": list(tools["forbid"]) if "forbid" in tools else list(workflow_rules.DEFAULT_FORBID_ON_EDIT),
              "renewed": list(conv.get("expected_stale") or []), "untouched": list(conv.get("untouched") or []),
              "changed": list(conv.get("changed") or []), "film_renewed": bool(conv.get("film_renewed", True))}
    return {"kind": "edit", "fixture_id": f"conv:{req_id}", "prompt": turns[-1], "skill": "", "settings": {},
            "base": resolve_base(conv.get("base_state_ref", "fixture:edits.base")), "expect": expect, "turns": turns,
            "base_state_ref": conv.get("base_state_ref", "fixture:edits.base") if not isinstance(conv.get("base_state_ref"), dict) else "inline",
            "should_ask_clarification": bool(conv.get("should_ask_clarification", False))}


def request_spec(text: str, parsed: dict) -> dict:
    """Workflow task spec for a single-turn request typed into the Playground (workflow mode)."""
    st = {}
    if parsed.get("duration_s"):
        st["target_duration"] = int(round(float(parsed["duration_s"])))
    if parsed.get("aspect_ratio") in ("16:9", "9:16", "1:1"):
        st["aspect"] = parsed["aspect_ratio"]
    return {"kind": "request", "fixture_id": f"pg:{sha(text)[:10]}", "prompt": text, "skill": "", "settings": st,
            "expect": {}, "turns": []}
