"""REST API (spec §5.10)."""
from __future__ import annotations

import threading
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse
from sqlalchemy import func, select

from .. import domains
from ..adapters import wanjing, wanjing_workflow
from ..core import config
from ..core.db import session
from ..core import versions
from ..evaluation import judges
from ..models import (AccessLog, AgentVersion, Artifact, BenchmarkRun, Dataset, DatasetVersion, Execution, ModelEval,
                      ImprovementRecord, PipelineRun, Requirement, ReviewItem, Rubric, Subtask, Task, TaxonomyNode)
from ..services import (analysis, annotation, benchmark, dataset as dssvc, execution, focus, llm, playground,
                        requirement as reqsvc, rubric as rubsvc, subsets, taxonomy, visibility, workflow)
from ..evaluation import text_judge


def _agent(s, key: str) -> AgentVersion:
    try:
        av = execution.resolve_agent(s, key or "")
    except execution.AgentUnavailable as e:
        raise HTTPException(409, str(e))
    if av is None:
        raise HTTPException(404, "unknown agent")
    return av

api = APIRouter(prefix="/api")


def _404(x, what="not found"):
    if x is None:
        raise HTTPException(404, what)
    return x


def _visible(s, task_id: str) -> None:
    """403 for anything that would show or change a hidden test sample."""
    if task_id in visibility.hidden_task_ids(s):
        raise HTTPException(403, "hidden test sample: only accessible through benchmarks and hidden review")


# ------------------------------------------------------------------ meta / overview
@api.get("/meta")
def meta():
    with session() as s:
        return {"platform_version": versions.PLATFORM_VERSION, "spec": versions.SPEC_DOC,
                "versions": {k: v for k, v in vars(versions).items() if k.isupper()},
                "domains": [{"id": p.id, "name": p.name, "version": p.version, "status": p.status} for p in domains.all_packs()],
                "provenance": domains.EXECUTION_SOURCES,
                "judge_versions": {"mock": judges.judge_version("mock"), "real": judges.judge_version("real")},
                "llm_available": llm.available(), "offline": config.OFFLINE,
                "limits": {"repeat_n": config.REPEAT_N, "real_cost_cap_usd": config.REAL_COST_CAP_USD}, "video_agent": wanjing.health(),
                "agents": [a.to_dict() for a in s.scalars(select(AgentVersion).order_by(AgentVersion.id))],
                "database": config.DATABASE_URL.split(":")[0]}


@api.get("/domains")
def domain_list():
    """spec v3 §11.4: the registered Domain Packs and how much data each one has."""
    with session() as s:
        out = []
        for p in domains.all_packs():
            if config.VISIBLE_DOMAINS and p.id not in config.VISIBLE_DOMAINS:
                continue          # V6: the defense shows one scenario; LDPS_VISIBLE_DOMAINS=all brings the others back
            d = p.describe()
            d["tasks"] = s.scalar(select(func.count()).select_from(Task).where(Task.domain_id == p.id))
            d["datasets"] = s.scalar(select(func.count()).select_from(Dataset).where(Dataset.domain_id == p.id))
            d["default"] = p.id == domains.DEFAULT_DOMAIN
            out.append(d)
        return out


@api.get("/domains/{domain_id}/stages")
def domain_stages(domain_id: str):
    if not domains.exists(domain_id):
        raise HTTPException(404, "unknown domain")
    p = domains.get(domain_id)
    return {"domain_id": p.id, "version": p.version, "rules_version": p.rules_version,
            "stages": [st.to_dict() for st in p.stages], "tool_stages": p.tool_stages}


@api.post("/domains/video_agent/release-dataset/import")
def release_import():
    """spec v4 R2: the release-tier Video Agent benchmark (54 requirements, split-v2, hidden gate met). Idempotent, $0."""
    from ..services import release
    with session() as s:
        return release.import_release(s)


@api.post("/domains/{domain_id}/fixtures/import")
def domain_fixtures(domain_id: str):
    """Offline fixture dataset of a domain: video_agent reads the video agent's eval/, coding_agent ships its own."""
    with session() as s:
        if domain_id == "coding_agent":
            from ..services import coding
            return coding.import_fixtures(s)
        if domain_id == "video_agent":
            workflow.ensure_agent(s)
            try:
                return workflow.import_fixtures(s)
            except FileNotFoundError as e:
                raise HTTPException(404, str(e))
        raise HTTPException(404 if not domains.exists(domain_id) else 409, "this domain has no fixtures yet (skeleton pack)")


@api.get("/overview")
def overview(domain_id: str | None = None, milestones_only: bool = False, scope: str = "all"):
    """scope=release (2026-12-08 cleanup): only the active frozen release and the builds evaluated on it; legacy V4
    runs, datasets and reviews are left out of every figure. The default stays "all" (unchanged)."""
    if scope not in ("all", "release"):
        raise HTTPException(400, "scope must be all or release")
    with session() as s:
        return analysis.overview(s, domain_id, milestones_only=milestones_only, release_only=scope == "release")


# ------------------------------------------------------------------ 2026-12-08 model evaluation
@api.get("/model-evals")
def me_list():
    from ..services import model_eval
    with session() as s:
        return model_eval.listing(s)


@api.get("/model-evals/options")
def me_options():
    """Everything the launch panel offers: kinds, modes, task sets, models, estimated prices, and whether a key is set."""
    from ..services import model_eval, omni_eval
    return {"subsets": [{"key": k, "label": v["label"], "tasks": len(v["task_ids"]), "rule": v.get("rule", "")}
                        for k, v in subsets.SUBSETS.items()],
            "models": [p["id"] for p in config.PRIMARY_MODELS] + [m for m in config.MODEL_PRESETS if m not in {p["id"] for p in config.PRIMARY_MODELS}],
            "prices": {k: list(v) for k, v in config.MODEL_PRICES.items()}, "judge_default": config.TEXT_JUDGE_MODEL,
            "core5": model_eval.CORE5, "has_key": omni_eval.has_key(),
            "omni": {"models": list(omni_eval.OMNI_MODELS), "subsets": [{"key": omni_eval.SUBSET, "label": "Omni-5", "tasks": len(omni_eval.ITEMS),
                                                                         "rule": "5 synthetic image / audio items with known answers"}],
                     "judge": omni_eval.JUDGE}}


def _need_key():
    from ..services import omni_eval
    if not omni_eval.has_key():
        raise HTTPException(400, {"code": "no_key", "settings_url": "/settings/",
                                  "message": "No DashScope (Bailian) API key is configured. Open Settings to add it, then start the live evaluation again. "
                                             "Local mode needs no key."})


@api.post("/model-evals")
def me_create(body: dict = Body(...)):
    """kind text | omni, mode local | real. Local costs nothing. Real: 400 no_key without a key, 400 with the estimate until
    confirm_real=true; then it runs in a background thread (progress on GET /model-evals/{id})."""
    from ..services import model_eval, omni_eval
    kind = body.get("kind") or "text"
    mode = body.get("mode") or "real"             # unspecified = the cautious path: estimate first, confirm before any spend
    models = body.get("models") or []
    if kind not in ("text", "omni") or mode not in ("local", "real"):
        raise HTTPException(400, "kind must be text or omni, mode local or real")
    if kind == "omni":
        subset = body.get("subset") or omni_eval.SUBSET
        try:
            est = omni_eval.estimate(models, subset)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if mode == "real":
            if not body.get("confirm_real"):          # the estimate is always shown first (it costs nothing)
                raise HTTPException(400, {"message": "a live Omni evaluation calls paid models; check the estimate and pass confirm_real=true",
                                          "estimate": est, "has_key": omni_eval.has_key()})
            _need_key()
        with session() as s:
            try:
                mid = omni_eval.create(s, models, mode, body.get("name", ""), body.get("created_by", "")).id
            except ValueError as e:
                raise HTTPException(400, str(e))
        if mode == "local":
            omni_eval.run_local(mid)
        else:
            omni_eval.start_real(mid)
        return {"id": mid, "kind": "omni", "mode": mode}
    subset = body.get("subset") or "core-5"
    if mode == "local":
        with session() as s:
            try:
                mid = model_eval.create_local(s, models, subset, body.get("name", ""), body.get("created_by", "")).id
            except ValueError as e:
                raise HTTPException(400, str(e))
        model_eval.run_local(mid)
        return {"id": mid, "kind": "text", "mode": "local"}
    judge = body.get("judge_model") or config.TEXT_JUDGE_MODEL
    with session() as s:
        try:
            est = model_eval.estimate(s, models, subset)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if not body.get("confirm_real"):
            raise HTTPException(400, {"message": "a model evaluation calls paid models (the agent's text model per run and the "
                                                 "text judge); check the estimate and pass confirm_real=true", "estimate": est,
                                      "has_key": omni_eval.has_key()})
        _need_key()
        try:
            me = model_eval.create(s, models, subset, judge, body.get("name", ""), body.get("created_by", ""))
        except execution.AgentUnavailable as e:
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))
        mid = me.id
    model_eval.start(mid)
    return {"id": mid, "kind": "text", "mode": "real"}


# ---------------------------------------------------------------- media spot check (2026-12-08)
@api.get("/media-spot/estimate")
def ms_estimate(n: int = 3):
    from ..services import media_spot
    try:
        return {**media_spot.estimate(media_spot.pick_tasks(n)), "has_key": media_spot.has_key()}
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.get("/media-spot")
def ms_list():
    from ..services import media_spot
    with session() as s:
        return media_spot.listing(s)


@api.post("/media-spot")
def ms_create(body: dict = Body(default={})):
    """Real TTS, image and video on 2 or 3 Core-14 tasks. 400 with the estimate until confirm_real=true and
    confirm_cny >= the estimate, 400 no_key without a DashScope key. It never starts on its own."""
    from ..services import media_spot
    ids = body.get("task_ids") or media_spot.pick_tasks(int(body.get("n") or 3))
    try:
        est = media_spot.estimate(ids)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not body.get("confirm_real") or float(body.get("confirm_cny") or 0) < est["cny"]:
        raise HTTPException(400, {"message": "a media spot check spends real money on TTS, images and video; check the estimate and pass "
                                             "confirm_real=true with confirm_cny at least the estimate", "estimate": est,
                                  "has_key": media_spot.has_key()})
    _need_key()
    with session() as s:
        mid = media_spot.create(s, ids, body.get("created_by", "")).id
    media_spot.start_real(mid)
    return {"id": mid, "estimate": est}


@api.get("/media-spot/{mid}")
def ms_detail(mid: str):
    from ..services import media_spot
    with session() as s:
        try:
            return media_spot.detail(s, mid)
        except ValueError as e:
            raise HTTPException(404, str(e))


@api.post("/media-spot/{mid}/cancel")
def ms_cancel(mid: str):
    from ..services import media_spot
    return {"status": media_spot.cancel(mid)}


@api.post("/media-spot/{mid}/retry")
def ms_retry(mid: str, body: dict = Body(default={})):
    """Only tasks that failed or never finished run again, and they need the same confirmation as a start."""
    from ..services import media_spot
    with session() as s:
        me = s.get(ModelEval, mid)
        if me is None or me.role != "media":
            raise HTTPException(404, "unknown media spot check")
        left = media_spot.remaining(me)
    est = media_spot.estimate(left) if left else None
    if not left:
        return {"id": mid, "retry": 0}
    if not body.get("confirm_real") or float(body.get("confirm_cny") or 0) < est["cny"]:
        raise HTTPException(400, {"message": f"retrying {len(left)} task(s) spends real money; pass confirm_real=true with confirm_cny", "estimate": est})
    _need_key()
    media_spot.start_real(mid)
    return {"id": mid, "retry": len(left)}


# ------------------------------------------------------------------ local creation (Video Agent web page -> Studio)
@api.get("/local-creations")
def lc_list(include_mock: bool = False):
    from ..services import local_creation
    with session() as s:
        return local_creation.listing(s, include_mock)


@api.post("/local-creations/sync")
def lc_sync(body: dict = Body(default={})):
    """Imports (or refreshes) projects from the Video Agent's data/projects folder. $0: files and rules only."""
    from ..services import local_creation
    ids = body.get("ids")
    with session() as s:
        return local_creation.sync(s, ids if isinstance(ids, list) and ids else None, trigger="manual",
                                   include_mock=bool(body.get("include_mock")), clean=bool(body.get("clean")))


@api.post("/local-creations/purge")
def lc_purge(body: dict = Body(default={})):
    """Removes earlier imports of mock / demo / Studio-evaluation projects. Project folders on disk are not touched."""
    from ..services import local_creation
    with session() as s:
        return local_creation.purge(s, bool(body.get("include_mock")))


@api.post("/local-creations/report")
def lc_report(body: dict = Body(...)):
    """The Video Agent tells Studio a project reached a milestone (film made, QA blocked, run failed). Studio reads the
    project from disk by id; nothing in the request body is trusted as project content."""
    from ..services import local_creation
    pid = str(body.get("project_id") or "")
    try:
        p = local_creation.load_project(pid)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    with session() as s:
        return local_creation.ingest(s, p, trigger=str(body.get("trigger") or "report")[:40], include_mock=bool(body.get("include_mock")))


@api.get("/local-creations/queue")
def lc_queue():
    from ..services import local_creation
    with session() as s:
        return {"items": local_creation.queue(s)}


@api.post("/model-evals/{mid}/cancel")
def me_cancel(mid: str):
    from ..services import model_eval, omni_eval
    with session() as s:
        me = s.get(ModelEval, mid)
        if me is None:
            raise HTTPException(404, "unknown model evaluation")
        role, runs = me.role, dict(me.run_ids or {})
    if role == "omni":
        return {"status": omni_eval.cancel(mid)}
    out = "cancelled"
    with session() as s:
        for rid in runs.values():
            run = s.get(BenchmarkRun, rid)
            if run and run.status in ("pending", "running"):
                try:
                    out = benchmark.request_cancel(s, run)
                except ValueError:
                    pass
        # the evaluation's own status must follow, whatever the child runs were (all failed after a restart, none left...)
        me = s.get(ModelEval, mid)
        if me is not None and model_eval.reconcile(s, me, force=True):
            out = "cancelled"
    return {"status": out}


@api.post("/model-evals/{mid}/retry")
def me_retry(mid: str, body: dict = Body(default={})):
    """Picks up only what is missing or failed. A live retry asks for the same confirmation as a live start."""
    from ..services import model_eval, omni_eval
    with session() as s:
        me = s.get(ModelEval, mid)
        if me is None:
            raise HTTPException(404, "unknown model evaluation")
        role, mode, models, subset, runs = me.role, (me.data or {}).get("mode") or (me.estimate or {}).get("mode"), list(me.models), me.subset, dict(me.run_ids or {})
        est_mode = (me.estimate or {}).get("mode")
        left = omni_eval.remaining(me) if role == "omni" else 0
    if role == "omni":
        if mode == "real":
            _need_key()
            if not body.get("confirm_real"):
                est = omni_eval.estimate(models, subset)
                est["usd_total"] = round(est["usd_total"] * left / max(1, len(models) * len(omni_eval.ITEMS)), 4)
                raise HTTPException(400, {"message": f"retrying {left} item(s) calls paid models; pass confirm_real=true", "estimate": est})
            omni_eval.start_real(mid)
        else:
            omni_eval.run_local(mid)
        return {"id": mid, "retry": left}
    if est_mode != "local":
        _need_key()
        if not body.get("confirm_real"):
            with session() as s:
                est = model_eval.estimate(s, models, subset)
            raise HTTPException(400, {"message": "retrying calls paid models; check the estimate and pass confirm_real=true", "estimate": est})
    with session() as s:
        for rid in runs.values():
            run = s.get(BenchmarkRun, rid)
            if run and run.status in ("cancelled", "failed"):
                benchmark.resume(s, rid)
    model_eval.start(mid)
    return {"id": mid}


@api.get("/model-evals/omni-media/{item_id}")
def me_omni_media(item_id: str):
    from fastapi.responses import Response
    from ..services import omni_eval
    if not any(i["id"] == item_id for i in omni_eval.ITEMS):
        raise HTTPException(404, "unknown item")
    raw, ctype = omni_eval.media_bytes(item_id)
    return Response(content=raw, media_type=ctype)


@api.post("/model-evals/probe/{model}")
def me_probe(model: str, body: dict = Body(default={})):
    """One tiny live call to check a model name with the current key. Estimate first, then confirm_real."""
    from ..services import omni_eval
    if model not in omni_eval.OMNI_MODELS:
        raise HTTPException(400, "probe is offered for the Omni models")
    _need_key()
    if not body.get("confirm_real"):
        raise HTTPException(400, {"message": "the probe makes one tiny live call (about 20 tokens, a fraction of a cent); pass confirm_real=true",
                                  "estimate": {"usd_total": 0.0001}})
    return omni_eval.probe(model)


@api.get("/model-evals/probes")
def me_probes():
    from ..services import model_eval, omni_eval
    return {**model_eval.probes(), "omni": omni_eval.probe_status()}


@api.get("/model-evals/{mid}")
def me_get(mid: str):
    from ..services import model_eval, omni_eval
    with session() as s:
        try:
            me = s.get(ModelEval, mid)
            return omni_eval.detail(s, mid) if me is not None and me.role == "omni" else model_eval.detail(s, mid)
        except ValueError as e:
            raise HTTPException(404, str(e))


@api.get("/model-evals/{mid}/tasks/{task_id}")
def me_task(mid: str, task_id: str):
    from ..services import model_eval, omni_eval
    with session() as s:
        try:
            me = s.get(ModelEval, mid)
            return omni_eval.side_by_side(s, mid, task_id) if me is not None and me.role == "omni" else model_eval.task_side_by_side(s, mid, task_id)
        except PermissionError as e:
            raise HTTPException(403, str(e))
        except ValueError as e:
            raise HTTPException(404, str(e))


# ------------------------------------------------------------------ 2026-12-08 data labeling
@api.get("/labeling/tax2/queues")
def label_tax2_queues():
    from ..services import taxonomy_v2
    with session() as s:
        taxonomy_v2.seed_v2(s)
        return taxonomy_v2.label_queues(s)


@api.get("/labeling/tax2/items")
def label_tax2_items(queue: str = "todo", q: str = "", limit: int = 500):
    from ..services import taxonomy_v2
    with session() as s:
        return taxonomy_v2.label_items(s, queue, q, max(1, min(limit, 1000)))


@api.get("/labeling/tax2/agreement")
def label_tax2_agreement():
    from ..services import taxonomy_v2
    with session() as s:
        return taxonomy_v2.label_agreement(s)


@api.get("/labeling/queues")
def lab_queues():
    from ..services import labeling
    with session() as s:
        return labeling.queues(s)


@api.post("/labeling/queues")
def lab_queue_create(body: dict = Body(...)):
    from ..services import labeling
    with session() as s:
        try:
            return labeling.create_queue(s, body.get("name", ""), body.get("target_type", ""), body.get("filter") or {},
                                         body.get("created_by", "")).to_dict()
        except ValueError as e:
            raise HTTPException(400, str(e))


@api.get("/labeling/items")
def lab_items(queue: str, state: str | None = None):
    from ..services import labeling
    with session() as s:
        try:
            return labeling.items(s, queue, state)
        except ValueError as e:
            raise HTTPException(404, str(e))


@api.get("/labeling/context")
def lab_context(target_type: str, target_id: str, stage: str = ""):
    from ..services import labeling
    with session() as s:
        try:
            return labeling.item_context(s, target_type, target_id, stage)
        except PermissionError as e:
            raise HTTPException(403, f"{e}: hidden samples are reviewed only through hidden review")


@api.post("/labels")
def lab_add(body: dict = Body(...)):
    """Confirm or correct one object's labels: {target_type, target_id, stage?, values: {field: value}, labeler, reason?}."""
    from ..services import labeling
    with session() as s:
        try:
            rows = labeling.add_labels(s, body.get("target_type", ""), body.get("target_id", ""), body.get("values") or {},
                                       body.get("labeler", ""), body.get("stage", ""), body.get("reason", ""), body.get("queue_id", ""))
        except PermissionError as e:
            raise HTTPException(403, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return [r.to_dict() for r in rows]


@api.get("/labeling/agreement")
def lab_agreement():
    from ..services import labeling
    with session() as s:
        return labeling.agreement(s)


@api.get("/labels/export")
def lab_export(queue: str, format: str = "json"):
    import json as _json
    from fastapi.responses import Response
    from ..services import labeling
    with session() as s:
        try:
            data = labeling.export(s, queue, format)
        except ValueError as e:
            raise HTTPException(404, str(e))
    body = data if format == "csv" else _json.dumps(data, ensure_ascii=False, indent=1)
    media = "text/csv; charset=utf-8" if format == "csv" else "application/json"
    return Response(body, media_type=media, headers={"Content-Disposition": f'attachment; filename="labels_{queue}.{"csv" if format == "csv" else "json"}"'})


# ------------------------------------------------------------------ standard Rollout / task package export (2026-12-08)
def _flag(v) -> bool:
    return str(v).lower() in ("1", "true", "yes", "on")


@api.get("/rollouts/export")
def rollouts_export(dataset_version_id: str = "", run_id: str = "", subset: str = "", only_real: str = "", passed_only: str = "",
                    source: str = "", task_ids: str = "", limit: int = 5000):
    """One JSONL line per execution: task, trajectory, reward, metadata. Hidden test samples and secrets never leave."""
    from fastapi.responses import Response
    from ..services import rollout_export
    ids = [x for x in task_ids.split(",") if x.strip()]
    with session() as s:
        try:
            body, info = rollout_export.rollouts_jsonl(s, dataset_version_id=dataset_version_id, run_id=run_id, subset=subset,
                                                       only_real=_flag(only_real), passed_only=_flag(passed_only), source=source,
                                                       task_ids=ids, limit=max(1, min(limit, 20000)))
        except ValueError as e:
            raise HTTPException(400, str(e))
    return Response(body, media_type="application/x-ndjson; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="rollouts.jsonl"', "X-Rollout-Count": str(info["count"]),
                             "X-Hidden-Excluded": str(info["hidden_excluded"]), "Access-Control-Expose-Headers": "X-Rollout-Count, X-Hidden-Excluded"})


@api.get("/task-packages/export")
def task_packages_export(task_ids: str = "", subset: str = "", dataset_version_id: str = "", limit: int = 500):
    """A ZIP with one task_xxx folder per task (task.toml 1.4, instruction.md, environment/data, tools.json, tests/)."""
    from fastapi.responses import Response
    from ..services import rollout_export
    ids = [x for x in task_ids.split(",") if x.strip()]
    if not (ids or subset or dataset_version_id):
        raise HTTPException(400, "pick tasks, a subset (core-14 / core-5) or a dataset version")
    with session() as s:
        try:
            data, info = rollout_export.task_package_zip(s, task_ids=ids, subset=subset, dataset_version_id=dataset_version_id,
                                                         limit=max(1, min(limit, 2000)))
        except ValueError as e:
            raise HTTPException(400, str(e))
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="task_packages.zip"', "X-Task-Count": str(info["count"]),
                             "X-Hidden-Excluded": str(info["hidden_excluded"]), "Access-Control-Expose-Headers": "X-Task-Count, X-Hidden-Excluded"})


@api.post("/labels/apply")
def lab_apply(body: dict = Body(...)):
    """Labeled tasks flow back as a new DRAFT dataset version (frozen versions are never changed)."""
    from ..services import labeling
    with session() as s:
        try:
            v = labeling.apply_to_new_version(s, body.get("queue", ""), body.get("name", ""), body.get("created_by", ""),
                                              bool(body.get("only_agreed", True)))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"version_id": v.id, "dataset_id": v.dataset_id, "samples": v.sample_count, "status": v.status}


@api.get("/focus")
def focus_info():
    """What the UI opens on (the active frozen release), a readable name per agent version (the exact label and
    version stay in "subtitle") and what is legacy. Display only: no record is changed."""
    with session() as s:
        return focus.info(s)


@api.get("/agents")
def agents():
    with session() as s:
        workflow.ensure_agent(s)              # WF-LIVE is listed even before the Workflow page was opened
        out = []
        real = wanjing.health()
        current = f"{wanjing.PREFIX}{real.get('version_tag')}" if real["ok"] else ""
        for a in s.scalars(select(AgentVersion).order_by(AgentVersion.released_at)):
            d = a.to_dict()
            d["health"] = real if a.kind == "real" else {"ok": True}
            # to run something, pick a mock version or the "REAL" entry (= whatever build is running now)
            # spec v4 R1: WF-LIVE is offered whenever media will be mock (globally or per project, contract I2)
            wf_live = a.id == "av_wf_live"
            d["selectable"] = a.kind == "mock" or a.key == wanjing.KEY or (wf_live and wanjing_workflow.live_runnable(real))
            if wf_live:
                d["media_scope"] = wanjing_workflow.media_scope(real)
            d["current"] = a.key == current
            d["executions"] = s.scalar(select(func.count()).select_from(Execution).where(Execution.agent_version_id == a.id))
            out.append(d)
        return out


# ------------------------------------------------------------------ playground
@api.post("/playground/runs")
def pg_start(body: dict = Body(...)):
    text = (body.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "requirement text is empty")
    mode, dom = body.get("mode") or "film", body.get("domain_id") or domains.DEFAULT_DOMAIN
    try:
        playground.check_mode(dom, mode)
    except ValueError as e:
        raise HTTPException(400, str(e))
    keys = body.get("agents") or playground.DEFAULT_AGENTS[(dom, mode)]
    with session() as s:
        if dom == "coding_agent":
            from ..services import coding
            coding.ensure_agents(s)
        valid = {a.key: a for a in s.scalars(select(AgentVersion))}
        bad = [k for k in keys if k not in valid]
        if bad:
            raise HTTPException(400, f"unknown agents {bad}")
        avs = [_agent(s, k) for k in keys]
        wrong = [a.label for a in avs if (a.domain_id or domains.DEFAULT_DOMAIN) != dom]
        if wrong:
            raise HTTPException(400, f"{wrong} do not belong to the {dom} domain")
        if mode == "workflow" and dom == "video_agent":
            film = [a.label for a in avs if a.kind == "real" and not execution.is_workflow_agent(a)]
            if film:
                raise HTTPException(400, f"workflow mode runs mock agents or WF-LIVE, not the film agent {film}")
        keys = list(dict.fromkeys(a.key for a in avs))
        run = playground.start(s, text, keys, use_llm=bool(body.get("use_llm", True)), mode=mode, domain_id=dom)
        return {"id": run.id}


@api.get("/playground/runs")
def pg_list():
    with session() as s:
        hidden = visibility.hidden_task_ids(s)
        rows = s.scalars(select(PipelineRun).order_by(PipelineRun.created_at.desc()).limit(20))
        return [visibility.mask_pipeline_run(r.to_dict()) if r.task_id in hidden else r.to_dict() for r in rows]


@api.get("/playground/runs/{rid}")
def pg_get(rid: str):
    with session() as s:
        d = _404(s.get(PipelineRun, rid)).to_dict()
        if d["task_id"] in visibility.hidden_task_ids(s):
            return visibility.mask_pipeline_run(d)
    live = playground.LIVE.get(rid)
    if live and d["status"] == "running":
        d["stages"][4] = {**d["stages"][4], "output": live}
    return d


@api.post("/playground/runs/{rid}/add-to-dataset")
def pg_add(rid: str, body: dict = Body(default={})):
    with session() as s:
        run = _404(s.get(PipelineRun, rid))
        if run.status != "done":
            raise HTTPException(409, "run not finished")
        return playground.add_to_dataset(s, rid, body.get("dataset") or "Playground additions")


# ------------------------------------------------------------------ requirements & tasks
@api.get("/requirements")
def req_list():
    with session() as s:
        out = []
        hidden = visibility.hidden_requirement_ids(s)
        from ..services import taxonomy_v2
        tags = taxonomy_v2.brief_tags(s)
        for r in s.scalars(select(Requirement).order_by(Requirement.created_at.desc())):
            d = visibility.mask_requirement(r.to_dict()) if r.id in hidden else r.to_dict()
            d["tag"] = tags.get(r.id)
            d["task_count"] = s.scalar(select(func.count()).select_from(Task).where(Task.requirement_id == r.id))
            out.append(d)
        return out


@api.post("/requirements/parse")
def req_parse(body: dict = Body(...)):
    p = reqsvc.parse(body.get("text", ""), use_llm=bool(body.get("use_llm", True)))
    with session() as s:
        similar = reqsvc.similar_tasks(s, body.get("text", "")) if (body.get("text") or "").strip() else []
    return {"parsed": {k: v for k, v in p.items() if not k.startswith("_")}, "missing_info": p["_missing"],
            "ambiguities": p["_ambiguities"], "parser": p["_parser_version"], "scenario": reqsvc.scenario(p),
            "similar": similar}


@api.post("/requirements")
def req_create(body: dict = Body(...)):
    text = (body.get("text") or "").strip()
    draft = bool(body.get("draft"))
    if body.get("conversation") is not None:
        with session() as s:
            try:
                r = reqsvc.create_conversation(s, text, body["conversation"], source=body.get("source", "expert"), draft=draft)
                tasks = [reqsvc.conversation_task(s, r)] if not draft else []
            except ValueError as e:
                raise HTTPException(400, str(e))
            return {"requirement": r.to_dict(), "tasks": [t.to_dict() for t in tasks], "similar": []}
    if not text:
        raise HTTPException(400, "requirement text is empty")
    with session() as s:
        r = reqsvc.create_requirement(s, text, source=body.get("source", "real"), use_llm=bool(body.get("use_llm", True)),
                                      provenance={"entered_in": "requirements page"}, status="draft" if draft else "published")
        tasks = reqsvc.generate_tasks(s, r, variants=bool(body.get("variants", True)), edge_cases=bool(body.get("edge_cases", False))) \
            if not draft and body.get("generate_tasks", True) else []
        return {"requirement": r.to_dict(), "tasks": [t.to_dict() for t in tasks],
                "similar": reqsvc.similar_tasks(s, text, exclude_requirement_id=r.id)}


def _requirement(s, rid: str) -> Requirement:
    r = _404(s.get(Requirement, rid))
    if r.id in visibility.hidden_requirement_ids(s):
        raise HTTPException(403, "this requirement is part of the hidden test set")
    return r


@api.patch("/requirements/{rid}")
def req_patch(rid: str, body: dict = Body(...)):
    with session() as s:
        r = _requirement(s, rid)
        try:
            if body.get("conversation") is not None:
                return reqsvc.edit_conversation(s, r, body["conversation"], body.get("text")).to_dict()
            return reqsvc.edit_requirement(s, r, body).to_dict()
        except dssvc.StateError as e:
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))


@api.post("/requirements/{rid}/confirm")
def req_confirm(rid: str, body: dict = Body(default={})):
    with session() as s:
        r = _requirement(s, rid)
        try:
            tasks = reqsvc.confirm(s, r, bool(body.get("variants", True)), bool(body.get("edge_cases", False)))
        except dssvc.StateError as e:
            raise HTTPException(409, str(e))
        return {"requirement": r.to_dict(), "tasks": [t.to_dict() for t in tasks],
                "similar": reqsvc.similar_tasks(s, r.text, exclude_requirement_id=r.id)}


@api.post("/requirements/{rid}/publish")
def req_publish(rid: str):
    with session() as s:
        r = _requirement(s, rid)
        try:
            return reqsvc.publish(s, r).to_dict()
        except dssvc.StateError as e:
            raise HTTPException(409, str(e))


@api.post("/requirements/{rid}/generate-tasks")
def req_gen(rid: str, body: dict = Body(default={})):
    with session() as s:
        r = _requirement(s, rid)
        if r.status == "draft":
            raise HTTPException(409, "confirm the requirement before generating tasks")
        if body.get("method") == "llm":
            tasks, used, note = reqsvc.generate_tasks_llm(s, r, max(1, min(8, int(body.get("n") or 4))))
            return {"tasks": [t.to_dict() for t in tasks], "method_used": used, "note": note}
        return [t.to_dict() for t in reqsvc.generate_tasks(s, r, bool(body.get("variants", True)), bool(body.get("edge_cases", True)))]


# ------------------------------------------------------------------ tasks
@api.get("/tasks")
def task_list(category: str | None = None, difficulty: str | None = None, source: str | None = None, origin: str | None = None,
              q: str | None = None, requirement_id: str | None = None, domain_id: str | None = None,
              task_kind: str | None = None):
    with session() as s:
        hidden = visibility.hidden_task_ids(s)
        rows = []
        for t in s.scalars(select(Task).order_by(Task.created_at.desc())):
            if category and category not in (t.subcategory, t.parent_category):
                continue
            if difficulty and t.difficulty != difficulty or source and t.source != source or origin and t.origin != origin:
                continue
            if q and (t.id in hidden or q.lower() not in (t.title + t.prompt).lower()):
                continue
            if requirement_id and t.requirement_id != requirement_id:
                continue
            if domain_id and t.domain_id != domain_id or task_kind and t.task_kind != task_kind:
                continue
            d = {k: getattr(t, k) for k in ("id", "title", "prompt", "parent_category", "subcategory", "difficulty", "source", "origin",
                                            "generation_method", "constraints", "scenario", "created_at", "requirement_id", "status",
                                            "domain_id", "task_kind")}
            d["hidden"] = t.id in hidden
            if d["hidden"]:
                d.update(title=visibility.MASK, prompt="", constraints={}, scenario="")
            d["executions"] = s.scalar(select(func.count()).select_from(Execution).where(Execution.task_id == t.id))
            rows.append(d)
        return rows


@api.get("/tasks/{tid}")
def task_get(tid: str):
    with session() as s:
        t = _404(s.get(Task, tid))
        _visible(s, t.id)
        d = t.to_dict()
        d["requirement"] = s.get(Requirement, t.requirement_id).to_dict()
        d["subtasks"] = [x.to_dict() for x in s.scalars(select(Subtask).where(Subtask.task_id == tid).order_by(Subtask.order))]
        rb = rubsvc.latest(s, tid)
        d["rubric"] = rubsvc.as_dict(s, rb) if rb else None
        d["executions"] = []
        for e in s.scalars(select(Execution).where(Execution.task_id == tid).order_by(Execution.created_at.desc())):
            fin = annotation.final_verdict(s, e.id)
            d["executions"].append({"id": e.id, "agent": s.get(AgentVersion, e.agent_version_id).label, "status": e.status,
                                    "mode": e.mode, "context": e.context, "created_at": e.created_at, "final": fin})
        return d


@api.patch("/tasks/{tid}")
def task_patch(tid: str, body: dict = Body(...)):
    with session() as s:
        t = _404(s.get(Task, tid))
        _visible(s, t.id)
        if "status" in body and body["status"] not in ("draft", "published", "rejected"):
            raise HTTPException(400, "status must be draft, published or rejected")
        for k in ("title", "difficulty", "status", "scenario"):
            if k in body:
                setattr(t, k, body[k])
        return t.to_dict()


# ------------------------------------------------------------------ taxonomy
@api.get("/taxonomy")
def tax(domain_id: str | None = None):
    with session() as s:
        return taxonomy.coverage(s, domain_id)


@api.post("/taxonomy/nodes")
def tax_add(body: dict = Body(...)):
    with session() as s:
        parent = _404(s.get(TaxonomyNode, body["parent_id"]), "parent not found")
        n = s.scalar(select(func.count()).select_from(TaxonomyNode).where(TaxonomyNode.parent_id == parent.id)) + 1
        node = TaxonomyNode(id=f"{parent.id}_{n}", parent_id=parent.id, name=body["name"], level=2,
                            capabilities=body.get("capabilities", []), keywords=body.get("keywords", []),
                            description=body.get("description", ""), taxonomy_version=parent.taxonomy_version)
        s.add(node)
        return node.to_dict()


@api.patch("/taxonomy/nodes/{nid}")
def tax_patch(nid: str, body: dict = Body(...)):
    with session() as s:
        n = _404(s.get(TaxonomyNode, nid))
        for k in ("name", "capabilities", "keywords", "description"):
            if k in body:
                setattr(n, k, body[k])
        return n.to_dict()


@api.get("/taxonomy/v2")
def tax_v2():
    """tax-v2: level-3 tree with definitions, boundary rules, examples, the multi-label rule and counts from the tags."""
    from ..services import taxonomy_v2
    with session() as s:
        taxonomy_v2.seed_v2(s)
        return taxonomy_v2.tree(s)


@api.get("/taxonomy/cases")
def tax_cases(node: str = "", trait: str = "", status: str = "", q: str = "", origin: str = "", limit: int = 300):
    """Real cases by sub-class: requirement text, tags, derived tasks, Rubric summary and the latest verdict. Hidden samples stay masked."""
    from ..services import taxonomy_v2
    with session() as s:
        return taxonomy_v2.cases(s, node=node, trait=trait, status=status, q=q, origin=origin, limit=max(1, min(limit, 1000)))


@api.get("/taxonomy/cases/{rid}")
def tax_case(rid: str):
    """One case end to end: requirement -> tags (with the rule's reason) -> tasks -> Rubric criteria -> latest verdict basis."""
    from ..services import taxonomy_v2
    with session() as s:
        return _404(taxonomy_v2.case_detail(s, rid))


@api.post("/taxonomy/v2/tag")
def tax_v2_tag(body: dict = Body(default={})):
    """Tags every video requirement that has no tax-v2 tag (force: refresh the rule's own tags; a person's tags are kept)."""
    from ..services import taxonomy_v2
    with session() as s:
        return taxonomy_v2.tag_all(s, force=bool(body.get("force")))


@api.put("/taxonomy/cases/{rid}/tag")
def tax_case_tag(rid: str, body: dict = Body(...)):
    """A person corrects the tags of one requirement. The rule's own result is kept in `auto` for the audit trail."""
    from ..services import taxonomy_v2
    who = str(body.get("reviewer") or "").strip()
    if not who:
        raise HTTPException(400, "a reviewer name is required")
    with session() as s:
        try:
            taxonomy_v2.human_tag(s, rid, body.get("primary", ""), list(body.get("secondary") or []), body.get("traits"), who, str(body.get("note") or ""))
        except KeyError:
            raise HTTPException(404, "requirement not found")
        except ValueError as e:
            raise HTTPException(400, str(e))
    with session() as s:
        return _404(taxonomy_v2.case_detail(s, rid))


# ------------------------------------------------------------------ rubrics
@api.get("/rubrics/{rid}")
def rub_get(rid: str):
    with session() as s:
        rb = _404(s.get(Rubric, rid))
        _visible(s, rb.task_id)
        return rubsvc.as_dict(s, rb)


@api.get("/tasks/{tid}/rubric")
def rub_for_task(tid: str, version: int | None = None):
    with session() as s:
        _visible(s, tid)
        q = select(Rubric).where(Rubric.task_id == tid)
        rb = s.scalar(q.where(Rubric.version == version)) if version else rubsvc.latest(s, tid)
        return rubsvc.as_dict(s, _404(rb))


@api.post("/tasks/{tid}/rubric")
def rub_generate(tid: str):
    with session() as s:
        t = _404(s.get(Task, tid))
        _visible(s, t.id)
        return rubsvc.as_dict(s, rubsvc.generate(s, t, note="regenerated from template"))


@api.put("/rubrics/{rid}")
def rub_save(rid: str, body: dict = Body(...)):
    with session() as s:
        rb = _404(s.get(Rubric, rid))
        _visible(s, rb.task_id)
        try:
            new = rubsvc.save_new_version(s, rb, body["criteria"], body.get("editor", "editor"), body.get("note", ""))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return rubsvc.as_dict(s, new)


@api.post("/rubrics/{rid}/approve")
def rub_approve(rid: str, body: dict = Body(default={})):
    with session() as s:
        rb = _404(s.get(Rubric, rid))
        _visible(s, rb.task_id)
        return rubsvc.as_dict(s, rubsvc.approve(s, rb, body.get("approver", "reviewer")))


# ------------------------------------------------------------------ executions
def _run_in_background(execution_id: str) -> None:
    def work():
        with session() as s:
            exe = execution.run(s, s.get(Execution, execution_id))
            if annotation.should_evaluate(exe):
                annotation.evaluate(s, exe)
    threading.Thread(target=work, daemon=True).start()


@api.post("/tasks/{tid}/execute")
def exe_run(tid: str, body: dict = Body(...)):
    with session() as s:
        t = _404(s.get(Task, tid))
        _visible(s, t.id)
        av = _agent(s, body.get("agent"))
        if av.kind == "real":
            eid = execution.prepare(s, t, av, context="manual").id
            _run_in_background(eid)
            return {"execution_id": eid, "started": True, "async": True}
        e = execution.execute(s, t, av, context="manual")
        annotation.evaluate(s, e)
        return {"execution_id": e.id}


@api.post("/executions/{eid}/cancel")
def exe_cancel(eid: str):
    with session() as s:
        try:
            return {"status": execution.request_cancel(s, _404(s.get(Execution, eid)))}
        except ValueError as e:
            raise HTTPException(409, str(e))


@api.post("/executions/{eid}/rescore")
def exe_rescore(eid: str, body: dict = Body(default={})):
    n = int(body.get("n") or config.REPEAT_N)
    if not 2 <= n <= 10:
        raise HTTPException(400, "n must be between 2 and 10")
    with session() as s:
        e = _404(s.get(Execution, eid))
        if e.mode != "real":
            raise HTTPException(409, "repeat scoring is for real executions: mock scoring is deterministic")
        if not workflow.is_workflow_execution(e):
            raise HTTPException(409, "repeat scoring measures the text judge on workflow runs (spec v3 §6.4); rendered "
                                     "media is not scored, so there is no visual score to repeat")
        if not text_judge.available():
            raise HTTPException(409, "the text judge is not available (no key or offline mode): there is nothing to repeat")
        if not body.get("confirm_paid"):
            raise HTTPException(400, f"this calls the paid text judge ({text_judge.model()}) {n} times; pass confirm_paid=true")
        try:
            out = annotation.rescore(s, e, n)
        except ValueError as err:
            raise HTTPException(409, str(err))
        sync = benchmark.refresh_for_execution(s, e.id)
        out["refreshed_runs"], out["skipped_runs"] = sync["refreshed"], sync["skipped"]
        return out


@api.get("/executions")
def exe_list(agent: str | None = None, status: str | None = None, mode: str | None = None, task_id: str | None = None,
             failure: str | None = None, limit: int = 200, domain_id: str | None = None):
    with session() as s:
        hidden = visibility.hidden_task_ids(s)
        avs = {a.id: a for a in s.scalars(select(AgentVersion))}
        rows = []
        q = select(Execution).order_by(Execution.created_at.desc())
        for e in s.scalars(q):
            av = avs[e.agent_version_id]
            if agent and not analysis.same_agent(av.label, agent) or status and e.status != status or mode and e.mode != mode or task_id and e.task_id != task_id:
                continue
            fin = annotation.final_verdict(s, e.id)
            if failure and (not fin or (fin.get("failure_category") or "Unclassified") != failure or fin.get("success")):
                continue
            t = s.get(Task, e.task_id)
            if domain_id and (t.domain_id if t else "") != domain_id:
                continue
            rows.append({"domain_id": t.domain_id if t else "", "id": e.id, "agent": av.label, "agent_key": av.key, "mode": e.mode, "origin": e.origin, "status": e.status,
                         "execution_source": e.execution_source, "media_mode": e.media_mode, "cost_status": e.cost_status,
                         "context": e.context, "task_id": e.task_id,
                         "title": visibility.MASK if e.task_id in hidden else (t.title if t else ""),
                         "subcategory": t.subcategory if t else "", "latency_s": e.latency_s, "cost": e.est_cost_usd,
                         "created_at": e.created_at, "final": fin})
            if len(rows) >= limit:
                break
        return rows


@api.get("/executions/{eid}")
def exe_get(eid: str):
    with session() as s:
        e = _404(s.get(Execution, eid))
        d = execution.detail(s, e)
        # hidden test samples: scores and the shape of the run stay visible, the content does not
        return visibility.mask_execution(d) if e.task_id in visibility.hidden_task_ids(s) else d


# ------------------------------------------------------------------ hidden review: the only way to see hidden content
@api.get("/hidden-review/{eid}")
def hidden_open(eid: str, reviewer: str = ""):
    who = reviewer.strip()
    if not who:
        raise HTTPException(400, "a reviewer name is required to open a hidden test sample")
    with session() as s:
        e = _404(s.get(Execution, eid))
        if e.task_id not in visibility.hidden_task_ids(s):
            raise HTTPException(409, "not a hidden test sample")
        visibility.log_access(s, who, "hidden_open", eid, e.task_id)
        d = execution.detail(s, e)
        d["hidden"], d["opened_by"] = True, who
        # the stage verdicts of the unlocked sample come with this logged open (/executions/{eid}/stages stays masked)
        from ..services import stages
        d["stages"] = stages.view(s, e)
        d["workflow"] = workflow.view(s, e) if workflow.is_workflow_execution(e) else None   # the output preview
        for a in d["artifacts"]:
            a["access_token"] = visibility.artifact_token(a["id"])
        return d


@api.get("/access-logs")
def access_logs(limit: int = 200):
    with session() as s:
        return [r.to_dict() for r in s.scalars(select(AccessLog).order_by(AccessLog.created_at.desc()).limit(limit))]


@api.post("/executions/import-wanjing")
def exe_import(body: dict = Body(default={})):
    path = body.get("path")
    if not path:
        cands = sorted((config.VIDEO_AGENT_DIR / "data" / "projects").glob("*/project.json"))
        cands = [c for c in cands if '"video"' in c.read_text(encoding="utf-8", errors="ignore")]
        if not cands:
            raise HTTPException(404, "no finished 万镜 project found next to this folder")
        path = str(cands[-1].parent)
    with session() as s:
        e = execution.import_wanjing(s, path, copy_media=bool(body.get("copy_media", False)))
        return {"execution_id": e.id}


@api.post("/executions/{eid}/evaluate")
def exe_eval(eid: str, body: dict = Body(default={})):
    with session() as s:
        e = _404(s.get(Execution, eid))
        try:
            ann = annotation.evaluate(s, e, rubric_id=body.get("rubric_id"), use_vlm_on_mock=bool(body.get("use_vlm", False)))
        except ValueError as err:
            raise HTTPException(409, str(err))
        d = ann.to_dict()
        return visibility.mask_annotation(d) if e.task_id in visibility.hidden_task_ids(s) else d


@api.get("/artifacts/{aid}/file")
def art_file(aid: str, token: str = ""):
    with session() as s:
        a = _404(s.get(Artifact, aid))
        e = s.get(Execution, a.execution_id)
        if e.task_id in visibility.hidden_task_ids(s) and not visibility.check_token(aid, token):
            raise HTTPException(403, "hidden test sample: open it through hidden review")
        p = Path(a.path)
        if not p.exists():
            raise HTTPException(404, "artifact file missing on disk")
        return FileResponse(p)


# ------------------------------------------------------------------ reviews
@api.get("/reviews")
def rev_list(status: str = "open"):
    with session() as s:
        avs = {a.id: a for a in s.scalars(select(AgentVersion))}
        out = []
        hidden = visibility.hidden_task_ids(s)
        sc = focus.scope(s)
        for it in s.scalars(select(ReviewItem).where(ReviewItem.status == status).order_by(ReviewItem.priority, ReviewItem.created_at.desc())):
            e = s.get(Execution, it.execution_id)
            t = s.get(Task, e.task_id)
            out.append({**it.to_dict(), "agent": avs[e.agent_version_id].label, "mode": e.mode,
                        "agent_display": focus.display_label(avs[e.agent_version_id]), "legacy": sc.execution_legacy(e),
                        "hidden": t.id in hidden, "title": visibility.MASK if t.id in hidden else t.title,
                        "subcategory": t.subcategory, "final": annotation.final_verdict(s, e.id)})
        return out


@api.post("/reviews/{eid}")
def rev_submit(eid: str, body: dict = Body(...)):
    with session() as s:
        e = _404(s.get(Execution, eid))
        hidden = e.task_id in visibility.hidden_task_ids(s)
        who = (body.get("reviewer") or "").strip()
        if hidden:
            if not who or not visibility.has_opened(s, who, eid):
                raise HTTPException(403, "open this hidden sample through hidden review (with your name) before reviewing it")
            visibility.log_access(s, who, "hidden_review", eid, e.task_id)
        if not annotation.annotations(s, eid):
            raise HTTPException(409, "this execution has not been evaluated yet")
        try:
            hr = annotation.submit_review(s, eid, who or "reviewer", body.get("decision", "confirm"),
                                          body.get("overrides", []), body.get("notes", ""), body.get("failure_category"),
                                          stage_overrides=body.get("stage_overrides"))
        except ValueError as err:
            raise HTTPException(400, str(err))
        dssvc.relabel_for(s, eid)
        # spec v5.0 S5-3: finished benchmarks that scored this execution take the human verdict now (annotations untouched)
        sync = benchmark.refresh_for_execution(s, eid)
        out = visibility.mask_review(hr.to_dict()) if hidden else hr.to_dict()
        return {**out, "refreshed_runs": sync["refreshed"], "skipped_runs": sync["skipped"]}


# ------------------------------------------------------------------ datasets
def _dataset_row(s, d: Dataset) -> dict:
    vs = list(s.scalars(select(DatasetVersion).where(DatasetVersion.dataset_id == d.id).order_by(DatasetVersion.version)))
    # spec v5.2 E52-1: freeze readiness is counts only, so it is safe on this unmasked listing
    return {**d.to_dict(), "versions": [{**v.to_dict(), "hidden_gate": dssvc.hidden_gate(s, v),
                                         "freeze_readiness": dssvc.freeze_readiness(s, v)} for v in vs]}


@api.get("/datasets")
def ds_list(domain_id: str | None = None):
    """domain_id (optional) keeps one Domain Pack's datasets, so domains never bleed into each other's views."""
    with session() as s:
        legacy = focus.scope(s).legacy_dataset_ids
        return [{**_dataset_row(s, d), "legacy": d.id in legacy} for d in s.scalars(select(Dataset).order_by(Dataset.created_at))
                if not domain_id or (d.domain_id or domains.DEFAULT_DOMAIN) == domain_id]


@api.get("/datasets/{did}")
def ds_get(did: str):
    with session() as s:
        return _dataset_row(s, _404(s.get(Dataset, did)))


@api.post("/datasets")
def ds_create(body: dict = Body(...)):
    with session() as s:
        try:
            ds = dssvc.create_dataset(s, body["name"], body.get("purpose", ""), tier=body.get("dataset_tier") or "release",
                                      domain_id=body.get("domain_id") or domains.DEFAULT_DOMAIN)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if body.get("task_ids"):
            try:
                dssvc.create_version(s, ds, body["task_ids"], body.get("changelog", "initial version"))
            except dssvc.StateError as e:
                raise HTTPException(409, str(e))
        return ds.to_dict()


@api.post("/datasets/{did}/versions")
def ds_version(did: str, body: dict = Body(...)):
    with session() as s:
        ds = _404(s.get(Dataset, did))
        ids, labels = list(body.get("task_ids") or []), {}
        if body.get("base_version_id"):
            base = _404(s.get(DatasetVersion, body["base_version_id"]))
            if base.dataset_id != ds.id:
                raise HTTPException(400, "the base version belongs to another dataset")
            kept, labels = dssvc.tasks_of(s, base.id, tuple(body.get("remove_sample_ids") or []))
            ids = list(dict.fromkeys(kept + list(body.get("add_task_ids") or [])))
        if not ids:
            raise HTTPException(400, "a version needs at least one task")
        try:
            return dssvc.create_version(s, ds, ids, body.get("changelog", ""), labels).to_dict()
        except dssvc.StateError as e:
            raise HTTPException(409, str(e))


@api.get("/dataset-versions/{vid}")
def dsv_get(vid: str):
    with session() as s:
        return dssvc.version_detail(s, _404(s.get(DatasetVersion, vid)))


@api.post("/dataset-versions/{vid}/publish")
def dsv_publish(vid: str):
    with session() as s:
        try:
            return dssvc.publish(s, _404(s.get(DatasetVersion, vid))).to_dict()
        except ValueError as e:
            raise HTTPException(409, str(e))


@api.post("/dataset-versions/{vid}/hidden-review/prepare")
def dsv_prepare_hidden(vid: str):
    with session() as s:
        try:
            return {"samples": dssvc.prepare_hidden_review(s, _404(s.get(DatasetVersion, vid)))}
        except ValueError as e:
            raise HTTPException(409, str(e))


@api.post("/dataset-versions/{vid}/freeze")
def dsv_freeze(vid: str, body: dict = Body(...)):
    with session() as s:
        v = _404(s.get(DatasetVersion, vid))
        try:
            return dssvc.freeze(s, v, (body.get("approver") or "").strip(), unfreeze=bool(body.get("unfreeze"))).to_dict()
        except dssvc.FreezeBlocked as e:
            raise HTTPException(409, {"message": str(e), "problems": e.problems, "gate": e.gate})
        except dssvc.StateError as e:
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))


# ------------------------------------------------------------------ benchmarks
@api.post("/benchmarks")
def bench_create(body: dict = Body(...)):
    with session() as s:
        av = _agent(s, body["agent"])
        if not execution.version_known(av):
            raise HTTPException(409, "the video agent does not report its version, so results could not be told apart "
                                     "later; restart it with the current code")
        cfg = {"text_judge": True} if body.get("text_judge") else {}
        if body.get("task_ids"):                     # a verification subset of this dataset version (ids must belong to it)
            have = {x.task_id for x in benchmark.samples_of(s, body["dataset_version_id"], body.get("splits"))}
            bad = [t for t in body["task_ids"] if t not in have]
            if bad:
                raise HTTPException(400, f"task_ids not in this dataset version / splits: {bad[:5]}")
            cfg["task_ids"] = list(dict.fromkeys(body["task_ids"]))
            # a task list that is exactly a named subset (Core-14) is tagged with it, so trends group it by name
            named = next((k for k, v in subsets.SUBSETS.items() if v["dataset_version_id"] == body["dataset_version_id"]
                          and set(v["task_ids"]) == set(cfg["task_ids"])), None)
            if named:
                cfg["subset"] = named
        if (av.kind == "real" or cfg.get("text_judge")) and not body.get("confirm_real"):
            _404(s.get(DatasetVersion, body["dataset_version_id"]))
            est = benchmark.estimate(s, body["dataset_version_id"], av, body.get("splits"), cfg)
            raise HTTPException(400, {"message": "this benchmark calls paid APIs (the agent's language model, the text judge or "
                                                 "video generation); check the estimate and pass confirm_real=true",
                                      "estimate": est})
        try:
            run = benchmark.create(s, body["dataset_version_id"], av.id, body.get("splits"), body.get("baseline_run_id"),
                                   body.get("name", ""), config=cfg or None)
        except ValueError as e:
            raise HTTPException(409, str(e))
        rid = run.id
    benchmark.start(rid, background=True)
    return {"id": rid}


@api.get("/benchmarks")
def bench_list(domain_id: str | None = None):
    with session() as s:
        avs = {a.id: a for a in s.scalars(select(AgentVersion))}
        dvs = {v.id: v for v in s.scalars(select(DatasetVersion))}
        names = {d.id: d.name for d in s.scalars(select(Dataset))}

        def dataset(vid):                            # "<name> v<n>", never "… v1 v1" (same label as the Overview trend)
            v = dvs.get(vid)
            return analysis.dataset_label(names.get(v.dataset_id, "?"), v.version) if v else ""
        sc = focus.scope(s)
        return [{**r.to_dict(), "label": avs[r.agent_version_id].label, "agent_key": avs[r.agent_version_id].key,
                 "display_label": focus.display_label(avs[r.agent_version_id]), "legacy": sc.run_legacy(r),
                 "group": subsets.group_key(r, dvs.get(r.dataset_version_id)),
                 "display_name": focus.run_display_name(r, avs[r.agent_version_id], names.get(dvs[r.dataset_version_id].dataset_id, "") if r.dataset_version_id in dvs else "",
                                                        subsets.subset_label(subsets.subset_of(r, dvs.get(r.dataset_version_id)))),
                 "subset_label": subsets.subset_label(subsets.subset_of(r, dvs.get(r.dataset_version_id))),
                 "released_at": avs[r.agent_version_id].released_at, "dataset": dataset(r.dataset_version_id)}
                for r in s.scalars(select(BenchmarkRun).order_by(BenchmarkRun.created_at.desc()))
                if not domain_id or (r.domain_id or domains.DEFAULT_DOMAIN) == domain_id]


@api.get("/benchmarks/compare")
def bench_compare(ids: str = Query(...)):
    with session() as s:
        return benchmark.compare(s, [i for i in ids.split(",") if i])


@api.get("/benchmarks/report")
def bench_report(ids: str = "", format: str = "md", lang: str = "en"):
    """spec v5.2 E52-3: the comparison as a downloadable Markdown or HTML report (aggregates only, no task content)."""
    from fastapi.responses import Response
    from ..services import report
    with session() as s:
        try:
            body, media, fname = report.render(s, [i for i in ids.split(",") if i], format, lang)
        except ValueError as e:
            raise HTTPException(400, str(e))
    return Response(body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@api.get("/benchmarks/estimate")
def bench_estimate(dataset_version_id: str, agent: str, splits: str = ""):
    with session() as s:
        _404(s.get(DatasetVersion, dataset_version_id))
        return benchmark.estimate(s, dataset_version_id, _agent(s, agent), [x for x in splits.split(",") if x] or None)


@api.post("/benchmarks/{bid}/regressions")
def bench_regressions(bid: str, body: dict = Body(default={})):
    with session() as s:
        run = _404(s.get(BenchmarkRun, bid))
        try:
            return dssvc.add_regressions(s, run, body.get("dataset_id"), body.get("task_ids"))
        except dssvc.StateError as e:
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))


@api.get("/judge-agreement")
def judge_agreement():
    with session() as s:
        return analysis.agreement(s)


@api.post("/benchmarks/{bid}/pin")
def bench_pin(bid: str, body: dict = Body(default={})):
    """spec v5.0 S5-2: mark a run as a milestone for the Overview trend. Toggles, or sets {"pinned": true|false}.
    Only the view changes: the run, its results and its metrics are untouched."""
    with session() as s:
        run = _404(s.get(BenchmarkRun, bid))
        return {"run_id": run.id, "pinned": benchmark.set_pinned(s, run, body.get("pinned"))}


@api.post("/benchmarks/{bid}/resume")
def bench_resume(bid: str):
    """spec v5.2 E52-2: continue a cancelled or failed run; only samples without a result are executed."""
    with session() as s:
        _404(s.get(BenchmarkRun, bid))
        try:
            out = benchmark.resume(s, bid)
        except ValueError as e:
            raise HTTPException(409, str(e))
    benchmark.start(bid)
    return out


@api.post("/benchmarks/{bid}/cancel")
def bench_cancel(bid: str):
    with session() as s:
        try:
            return {"status": benchmark.request_cancel(s, _404(s.get(BenchmarkRun, bid)))}
        except ValueError as e:
            raise HTTPException(409, str(e))


@api.get("/benchmarks/{bid}")
def bench_get(bid: str, category: str | None = None, difficulty: str | None = None, split: str | None = None,
              origin: str | None = None, failure_category: str | None = None):
    with session() as s:
        return benchmark.detail(s, _404(s.get(BenchmarkRun, bid)), {"category": category, "difficulty": difficulty,
                                                                     "split": split, "origin": origin,
                                                                     "failure_category": failure_category})


# ------------------------------------------------------------------ failures & improvements
@api.get("/failures")
def fail(agent: str | None = None, runs: str | None = None, domain_id: str | None = None, group_by: str | None = None,
         mode: str | None = None):
    """mode=real keeps real agent runs only (live, workflow, imported), mode=mock the simulator only; none means both."""
    with session() as s:
        return analysis.failures(s, agent, [r for r in (runs or "").split(",") if r] or None, domain_id, group_by, mode)


@api.get("/demo/evidence")
def demo_evidence():
    """Guided Demo: concrete ids of real records for each step. Read-only, no model call, $0."""
    from ..services import demo_evidence as de
    with session() as s:
        return de.evidence(s)


@api.get("/improvements")
def imp_list(domain_id: str | None = None):
    """domain_id (optional): records whose baseline run belongs to that domain (a record without a run is the default domain)."""
    with session() as s:
        dom = {r.id: (r.domain_id or domains.DEFAULT_DOMAIN) for r in s.scalars(select(BenchmarkRun))}
        return [i.to_dict() for i in s.scalars(select(ImprovementRecord).order_by(ImprovementRecord.created_at.desc()))
                if not domain_id or dom.get(i.before_run_id, domains.DEFAULT_DOMAIN) == domain_id]


# ------------------------------------------------------------------ spec v5.3 E53-1 closed loop
@api.post("/improvements/auto-cycle")
def imp_auto_cycle(body: dict = Body(...)):
    """Failure-driven improvement on dev failures only, with a promotion gate (dev up, no val regression)."""
    from ..services import improver
    rid = body.get("benchmark_run_id")
    if not rid:
        raise HTTPException(400, "benchmark_run_id is required")
    try:
        max_iters = int(body.get("max_iters", 2))
        cap = float(body.get("budget_cap_usd", 2.0))
    except (TypeError, ValueError):
        raise HTTPException(400, "max_iters must be an integer and budget_cap_usd a number")
    with session() as s:
        _404(s.get(BenchmarkRun, rid))
        try:
            return improver.run_cycle(s, rid, max_iters=max_iters, improver_model=body.get("improver_model") or None,
                                      budget_cap_usd=cap, lang=body.get("lang") or "en")
        except improver.CycleError as e:
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))


@api.get("/improvements/cycles")
def imp_cycles():
    from ..services import improver
    with session() as s:
        return improver.cycles(s)


# ------------------------------------------------------------------ spec v5.3 E53-2 explicit model selection
@api.get("/models")
def models_get():
    """Preset model names, the active choice per role and where it comes from (explicit selection or .env default)."""
    chosen = config.runtime_models()
    return {"roles": list(config.MODEL_ROLES), "presets": list(config.MODEL_PRESETS),
            "primary": [p["id"] for p in config.PRIMARY_MODELS],
            "active": {r: config.active_model(r) for r in config.MODEL_ROLES},
            "selected": chosen, "defaults": config.default_models(),
            "source": {r: "selected" if r in chosen else "default" for r in config.MODEL_ROLES},
            "sut_model": config.SUT_MODEL,
            "judge_is_sut": config.active_model("text_judge_model") == config.SUT_MODEL,
            "text_judge_version": text_judge.version()}


@api.get("/models/catalog")
def models_catalog(role: str | None = None):
    """Verified 2026-12-07 catalog by tier, merged with DashScope's live list when a key is set (the key never leaves).
    With ?role=<role> only the models that can serve that role are listed, each once (no vision duplicates, no
    embedding / speech / image models from the live list); without it the full catalog is returned as before."""
    from ..services import models_catalog as mc
    try:
        return mc.catalog(role)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/models/probe")
def models_probe(body: dict = Body(...)):
    """A 1-token call to check that one model answers: {ok, status, latency_ms, error}. Offline: no call is made."""
    from ..services import models_catalog as mc
    try:
        return mc.probe(body.get("model") or "")
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/models")
def models_set(body: dict = Body(...)):
    """Set or clear ({"role": null}) explicit choices. Only model names are stored, never a key."""
    try:
        config.set_runtime_models(body or {})
    except ValueError as e:
        raise HTTPException(400, str(e))
    return models_get()


@api.post("/improvements/suggest")
def imp_suggest(body: dict = Body(...)):
    with session() as s:
        _404(s.get(BenchmarkRun, body["benchmark_run_id"]))
        return [r.to_dict() for r in analysis.suggest(s, body["benchmark_run_id"])]


@api.post("/improvements")
def imp_create(body: dict = Body(...)):
    from ..core.ids import new_id
    with session() as s:
        r = ImprovementRecord(id=new_id("imp"), title=body["title"], problem=body.get("problem", ""), proposal=body.get("proposal", ""),
                              proposed_by="human", status="proposed", evidence=body.get("evidence", {}),
                              before_agent_version=body.get("before_agent_version", ""), before_run_id=body.get("before_run_id"))
        s.add(r)
        return r.to_dict()


@api.patch("/improvements/{iid}")
def imp_patch(iid: str, body: dict = Body(...)):
    with session() as s:
        r = _404(s.get(ImprovementRecord, iid))
        if body.get("after_run_id"):
            return analysis.verify(s, r, body["after_run_id"], body.get("decided_by", "reviewer")).to_dict()
        for k in ("status", "proposal", "title", "decided_by", "after_agent_version"):
            if k in body:
                setattr(r, k, body[k])
        return r.to_dict()


# ------------------------------------------------------------------ workflow evaluation (spec v2.1)
@api.get("/workflow/status")
def wf_status():
    with session() as s:
        workflow.ensure_agent(s)
        ds = s.scalar(select(Dataset).where(Dataset.name == workflow.DATASET_NAME))
        v = dssvc.latest_version(s, ds.id) if ds else None
        h = wanjing.health()
        return {"agent_dir": str(config.VIDEO_AGENT_DIR), "agent_dir_display": workflow.display_dir(config.VIDEO_AGENT_DIR),
                "fixtures_found": (config.VIDEO_AGENT_DIR / "eval" / "requests.json").exists(),
                "dataset": {"id": ds.id, "version_id": v.id if v else None, "version": v.version if v else None,
                            "samples": v.sample_count if v else 0, "status": v.status if v else None} if ds else None,
                "reports": workflow.list_reports(s),
                "live": {"ok": h["ok"], "media_mode": h.get("media_mode"), "version_tag": h.get("version_tag"),
                         "runnable": wanjing_workflow.live_runnable(h),
                         "supports_project_media_mode": bool(h.get("supports_project_media_mode")),
                         "media_scope": wanjing_workflow.media_scope(h)},
                "text_judge": {"model": text_judge.model(), "version": text_judge.version(), "available": text_judge.available()},
                "spot_review": {"size": config.SPOT_REVIEW_SIZE, "target": config.SPOT_REVIEW_TARGET}}


@api.post("/workflow/fixtures/import")
def wf_fixtures():
    with session() as s:
        try:
            return workflow.import_fixtures(s)
        except FileNotFoundError as e:
            raise HTTPException(404, str(e))


@api.post("/workflow/reports/import")
def wf_report_import(body: dict = Body(...)):
    with session() as s:
        try:
            run = workflow.import_report(s, str(body.get("file") or ""))
        except FileNotFoundError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(409, str(e))
        return {"run_id": run.id, "metrics": run.metrics}


def _visible_execution(s, eid: str) -> Execution:
    e = _404(s.get(Execution, eid))
    if e.task_id in visibility.hidden_task_ids(s):
        raise HTTPException(403, "hidden test sample: open it through hidden review")
    return e


@api.get("/executions/{eid}/workflow")
def wf_view(eid: str):
    with session() as s:
        e = _visible_execution(s, eid)
        if not workflow.is_workflow_execution(e):
            raise HTTPException(404, "not a workflow run")
        return workflow.view(s, e)


@api.get("/executions/{eid}/stages")
def exe_stages(eid: str):
    """spec v3 §11.4: per-stage verdicts, issues, tool calls, repair logs and artifact roles, for any domain."""
    from ..services import stages
    with session() as s:
        return stages.view(s, _visible_execution(s, eid))


@api.post("/executions/{eid}/import-stage-logs")
def exe_stage_logs(eid: str, body: dict = Body(...)):
    """spec v3 §5.2 / contract I1: an agent's per-stage outputs and self-repair attempts (append-only)."""
    from ..services import stages
    with session() as s:
        e = _visible_execution(s, eid)
        try:
            return stages.import_stage_logs(s, e, body)
        except ValueError as err:
            raise HTTPException(400, str(err))


def _judge_model(body: dict) -> str | None:
    """spec v5.3 E53-2: an explicit model for this request, checked; None keeps the selected text_judge_model."""
    m = body.get("model") or None
    if m is not None and not config.valid_model_name(m):
        raise HTTPException(400, f"{m!r} is not a model name")
    return m


@api.post("/benchmarks/{bid}/text-judge")
def bench_text_judge(bid: str, body: dict = Body(default={})):
    """Run the paid text judge on every workflow execution of a finished run, then refresh the run (spec v5.3)."""
    model = _judge_model(body)
    with session() as s:
        run = _404(s.get(BenchmarkRun, bid))
        if run.status not in ("done", "cancelled", "failed"):
            raise HTTPException(409, f"the run is still {run.status}")
        if not text_judge.available():
            raise HTTPException(409, "the text judge is not available (no DashScope key, or offline mode)")
        eids = [r.execution_id for r in benchmark.results(s, bid)]
        exes = [e for e in (s.get(Execution, i) for i in eids) if e and workflow.is_workflow_execution(e)]
        if not exes:
            raise HTTPException(409, "this run has no workflow executions to judge")
        with text_judge.using_model(model):
            name = text_judge.model()
            if not body.get("confirm_paid"):
                raise HTTPException(400, f"this calls the paid text judge ({name}) about {len(exes)} times; pass confirm_paid=true")
            done, refreshed, skipped = 0, set(), []
            for e in exes:
                try:
                    annotation.evaluate(s, e, use_text_judge=True)
                    done += 1
                except ValueError:
                    continue
                sync = benchmark.refresh_for_execution(s, e.id)
                refreshed |= set(sync["refreshed"])
                skipped += sync["skipped"]
        return {"run_id": bid, "model": name, "judged": done, "refreshed_runs": sorted(refreshed), "skipped_runs": skipped}


@api.post("/executions/{eid}/text-judge")
def wf_text_judge(eid: str, body: dict = Body(default={})):
    model = _judge_model(body)
    with session() as s:
        e = _visible_execution(s, eid)
        if not workflow.is_workflow_execution(e):
            raise HTTPException(404, "not a workflow run")
        if not text_judge.available():
            raise HTTPException(409, "the text judge is not available (no DashScope key, or offline mode)")
        with text_judge.using_model(model):
            if not body.get("confirm_paid"):
                raise HTTPException(400, f"this calls the paid text judge ({text_judge.model()}) once; pass confirm_paid=true")
            try:
                ann = annotation.evaluate(s, e, use_text_judge=True)
            except ValueError as err:
                raise HTTPException(409, str(err))
        sync = benchmark.refresh_for_execution(s, e.id)          # finished benchmarks that scored this run follow it
        return {"annotation_id": ann.id, "verdict": ann.verdict, "score": ann.weighted_score,
                "refreshed_runs": sync["refreshed"], "skipped_runs": sync["skipped"]}


@api.post("/executions/{eid}/shots/{sid}/review")
def wf_shot_review(eid: str, sid: str, body: dict = Body(...)):
    with session() as s:
        _visible_execution(s, eid)
        try:
            return workflow.review_shot(s, eid, sid, str(body.get("reviewer") or ""), str(body.get("verdict") or ""),
                                        str(body.get("reason") or "")).to_dict()
        except ValueError as e:
            raise HTTPException(400, str(e))


@api.get("/workflow/spot-review")
def wf_spot(run_id: str):
    with session() as s:
        try:
            return workflow.spot_sample(s, run_id)
        except ValueError as e:
            raise HTTPException(404, str(e))


@api.get("/workflow/spot-review/export", response_class=PlainTextResponse)
def wf_spot_export(run_id: str):
    with session() as s:
        try:
            return workflow.spot_markdown(workflow.spot_sample(s, run_id))
        except ValueError as e:
            raise HTTPException(404, str(e))
