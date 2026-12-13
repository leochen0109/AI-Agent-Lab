"""V6 post-training data line (产品优化方案 B1-B4, S6-S10; ../../V6_Spec.md section 4).

One module so the five-step flow reads top to bottom:
  B1  corpus -> dimensions and sub-classes -> main / secondary category -> coverage and gaps -> derived draft tasks
  B2  rubric-cat-v6: the task's categories decide what is checked, with a reason for every item and weight
  B3  real-film runs (explicit mode with an estimate and a cap) and imports, the three-layer annotation funnel,
      AI review (review_arbiter), the dataset gate and one formal dataset version
  B4  Harbor task packages and trajectories, a format and mock-run validation, the four-step delivery demo

Existing tables are reused (Requirement, RequirementTag, TaxonomyNode, Task, Rubric, RubricCriterion, Execution,
ExecutionEvent, ToolCall, Annotation, ReviewItem, HumanReview, Dataset, DatasetVersion, DatasetSample). Everything this
module writes carries `v6` markers: taxonomy_version "tax-v6", rubric generator "rubric-cat-v6", Execution.context "v6",
and Execution.output["v6"] with the label status and whether the record is real or demo data (Spec rule 7).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import requests
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import skills
from ..core import config, media
from ..core.ids import new_id
from ..core.versions import SCORING_V6
from ..models import (Annotation, Dataset, DatasetSample, DatasetVersion, Execution, ExecutionEvent, HumanReview, Requirement,
                      RequirementTag, ReviewItem, Rubric, RubricCriterion, Task, TaxonomyNode, ToolCall)
from . import llm, visibility, ref_compare
from ..models import PosttrainRecord

tx = skills.video_taxonomy          # V6.1: our video taxonomy (3DCodeFactory structure, 10 domains / 56 leaves)
tx6 = skills.taxonomy               # tax-v6, kept for the records and rubrics made with it
rbk = skills.rubric
ank = skills.annotation
arb = skills.review_arbiter

CONTEXT = "v6"
DEMO = "演示数据"
REAL = "真实数据"
DATASET_NAME = "V6 后训练数据集（正式）"
FUNNEL_JUDGE = "v6-funnel"
FUNNEL_VERSION = "funnel-v6.3"
COST_CAP_CNY = float(os.getenv("LDPS_V6_COST_CAP_CNY", "100"))
HAPPYWAN_CNY_PER_S = {"480P": 0.36, "720P": 0.72, "1080P": 1.44}
IMAGE_CNY = 0.2
CNY_PER_USD = 7.2
OMNI_MODEL = os.getenv("LDPS_OMNI_MODEL", "qwen3.8-omni-flash")
TEXT_MODEL = os.getenv("LDPS_V6_TEXT_MODEL", "qwen4-max")


def va_projects_dir() -> Path:
    env = os.getenv("LDPS_VA_PROJECTS_DIR")
    return Path(env) if env else config.VIDEO_AGENT_DIR / "data" / "projects"


def _v6(e: Execution) -> dict:
    v=dict((e.output or {}).get("v6") or {})
    if v and not v.get("demo"):
        v.setdefault("environment_id","video_agent")
        v.setdefault("environment_version","legacy-unrecorded")
    return v


def _set_v6(e: Execution, **kw) -> None:
    out = dict(e.output or {})
    out["v6"] = {**(out.get("v6") or {}), **kw}
    e.output = out


def _fp(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def models_on(mode: str = "auto") -> bool:
    """Model calls happen only with a key and outside offline mode; 'off' forces the offline path."""
    if mode == "off":
        return False
    return llm.available() and not config.OFFLINE


# ====================================================================== B1 taxonomy and tasks
def ensure_taxonomy(s: Session) -> None:
    have = {n.id for n in s.scalars(select(TaxonomyNode).where(TaxonomyNode.taxonomy_version == tx.TAXONOMY_VERSION))}
    for dim, meta in tx.dims().items():
        nid = _node(dim)
        if nid not in have:
            s.add(TaxonomyNode(id=nid, parent_id=None, name=meta["name"], level=1, description=meta["description"],
                               keywords=[], taxonomy_version=tx.TAXONOMY_VERSION, domain_id="video_agent"))
    for sb in tx.subs():
        nid = _node(sb["id"])
        if nid not in have:
            s.add(TaxonomyNode(id=nid, parent_id=_node(sb["dim"]), name=sb["name"], level=2, description=sb["description"],
                               keywords=list(sb["cues"]), taxonomy_version=tx.TAXONOMY_VERSION, domain_id="video_agent"))
    s.flush()


def _node(xid: str) -> str:
    return f"tv_{xid}" if xid else ""


# ---- tagging: rules offline, qwen4-max in batches of 20 when the models are on; model answers are cached by text
TAG_BATCH = 10
TAG_CACHE = "video_taxonomy_tags.json"


def _tag_cache() -> dict:
    try:
        d = json.loads((config.DATA_DIR / TAG_CACHE).read_text(encoding="utf-8"))
        return d if d.get("version") == tx.TAXONOMY_VERSION else {"version": tx.TAXONOMY_VERSION, "items": {}}
    except (OSError, ValueError):
        return {"version": tx.TAXONOMY_VERSION, "items": {}}


def _items(data) -> list[dict]:
    import logging
    rows = (data.get("items") or data.get("results")) if isinstance(data, dict) else data
    valid = [x for x in rows if isinstance(x, dict)] if isinstance(rows, list) else []
    if not valid:
        logging.getLogger(__name__).warning("模型未返回有效条目 (%s)", type(data).__name__)
    return valid


def _tag_rows(data) -> dict[int, dict]:
    """The model's answer by item number; qwen4-max sometimes returns the list itself instead of {"items": [...]}."""
    rows = _items(data)
    got = {}
    for pos, x in enumerate(rows, 1):
        if isinstance(x, dict):
            try:
                got[int(x.get("i") or pos)] = x
            except (TypeError, ValueError):
                got[pos] = x
    return got


def classify_many(texts: list[str], mode: str = "off") -> list[dict]:
    """One category per text: a cached model answer, a new model answer (batches of TAG_BATCH), or the rule path."""
    cache = _tag_cache()
    out: list[dict | None] = [None] * len(texts)
    todo = []
    for i, text in enumerate(texts):
        if tx.is_edit(text):
            out[i] = tx.classify(text)
        elif _fp(text) in cache["items"]:
            out[i] = cache["items"][_fp(text)]
        else:
            todo.append(i)
    if todo and models_on(mode):
        for k in range(0, len(todo), TAG_BATCH):
            part = todo[k:k + TAG_BATCH]
            t0 = time.time()
            try:
                system, user = tx.tag_messages([texts[i] for i in part])
                data = llm.chat_json(system, user, model=TEXT_MODEL, max_tokens=8000)
                got = _tag_rows(data)
                for n, i in enumerate(part, 1):
                    if n in got:
                        cat = tx.from_model(got[n], texts[i])
                        out[i] = cat
                        if cat.get("source") == "model":
                            cache["items"][_fp(texts[i])] = cat
                print(f"[video taxonomy] batch {k // TAG_BATCH + 1}: {len(got)}/{len(part)} tagged by the model in {time.time() - t0:.0f}s", flush=True)
            except Exception as err:  # noqa: BLE001  (the rule path below covers the batch)
                print(f"[video taxonomy] batch {k // TAG_BATCH + 1} failed after {time.time() - t0:.0f}s: {str(err)[:200]}", flush=True)
            (config.DATA_DIR / TAG_CACHE).write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    for i, text in enumerate(texts):
        if out[i] is None:
            out[i] = tx.classify(text)
    return out  # type: ignore[return-value]


SOURCE_ZH = {"real": "真实需求", "expert": "专家编写", "synthetic": "派生", "edge_case": "边界用例"}


def corpus(s: Session) -> dict:
    """Step 1: the request corpus. Real requests are marked; edit commands are listed but excluded from classification."""
    rows = list(s.scalars(select(Requirement).where(Requirement.domain_id == "video_agent").order_by(Requirement.created_at)))
    items, seen, dup = [], set(), 0
    for r in rows:
        if r.origin == "derived":
            continue
        key = re.sub(r"\s+", "", r.text or "")
        if key in seen:                      # V6.2 T8: the same request imported twice is listed once
            dup += 1
            continue
        seen.add(key)
        kind = "edit" if tx.is_edit(r.text) else "create"
        items.append({"id": r.id, "text": r.text, "source": r.source, "source_zh": SOURCE_ZH.get(r.source, r.source),
                      "kind": kind, "language": r.language})
    return {"items": items, "total": len(items), "real": sum(1 for i in items if i["source"] == "real"),
            "create": sum(1 for i in items if i["kind"] == "create"), "edit": sum(1 for i in items if i["kind"] == "edit"),
            "duplicates": dup, "data_kind": REAL,
            "note": "需求语料是真实输入：真实需求来自用户，其余为专家编写；编辑指令不参与分类" + (f"；重复导入的 {dup} 条只列一次" if dup else "")}


def stored_tags(s: Session) -> dict:
    """Step 3 (read only, V6.2 T4): the stored tax-video-v1 tags of every creation request; a request without a stored tag gets the
    rules plus any cached model answer, without writing anything."""
    c = corpus(s)
    items = [i for i in c["items"] if i["kind"] == "create"]
    rows = {t.requirement_id: t for t in s.scalars(select(RequirementTag).where(RequirementTag.taxonomy_version == tx.TAXONOMY_VERSION))}
    missing = [i for i in items if i["id"] not in rows or not rows[i["id"]].primary_node_id]
    fresh = dict(zip([i["id"] for i in missing], classify_many([i["text"] for i in missing]))) if missing else {}
    out = []
    for i in items:
        r = rows.get(i["id"])
        if r is not None and r.primary_node_id:
            k = {"main_sub": _leaf(r.primary_node_id), "secondary": [_leaf(x) for x in r.secondary_node_ids or []],
                 "form": (r.scores or {}).get("form") or "", "confidence": r.confidence, "status": r.status, "reason": r.reason,
                 "source": r.source}
        else:
            k = fresh[i["id"]]
        out.append({**i, **_cat_view(k)})
    return {"items": out, "skill": tx.SKILL_VERSION, "needs_review": sum(1 for x in out if x["status"] == "needs_review"),
            "by_model": sum(1 for x in out if x["source"] == "model"), "stored": len(items) - len(missing)}


def _leaf(node_id: str) -> str:
    return (node_id or "").replace("tv_", "", 1)


def induce(s: Session) -> dict:
    """Step 2 (V6.2 T5): domains and leaves summed from the step-3 tags, so steps 2-4 read one source."""
    tg = stored_tags(s)
    per = {x["id"]: {"main": 0, "tagged": 0, "examples": []} for x in tx.subs()}
    for i in tg["items"]:
        if i["main_sub"]:
            per[i["main_sub"]]["main"] += 1
        for lid in {i["main_sub"], *[x["id"] for x in i["secondary"]]} - {""}:
            per[lid]["tagged"] += 1
            if len(per[lid]["examples"]) < 2 and (lid == i["main_sub"] or not per[lid]["examples"]):
                per[lid]["examples"].append(i["text"][:48])
    dims = []
    for d, m in tx.dims().items():
        leaves = [{"id": x["id"], "name": x["name"], "description": x["description"], **per[x["id"]]} for x in tx.subs() if x["dim"] == d]
        dims.append({"dim": d, "name": m["name"], "description": m["description"], "leaves": leaves,
                     "main": sum(x["main"] for x in leaves), "tagged": sum(1 for i in tg["items"]
                     if any(tx.is_leaf(y) and tx.sub(y)["dim"] == d for y in [i["main_sub"], *[x["id"] for x in i["secondary"]]])),
                     "empty": sum(1 for x in leaves if not x["tagged"])})
    return {"dimensions": dims, "requests_used": len(tg["items"]), "by_model": tg["by_model"], "skill": tx.SKILL_VERSION,
            "taxonomy_version": tx.TAXONOMY_VERSION, "source": tx.load()["source"],
            "method": f"汇总第 3 步的打标结果：{len(tg['items'])} 条创作需求，其中 {tg['by_model']} 条由 qwen4-max 打标；"
                      "主叶子 = 以这个叶子为主叶子的需求数，带标签 = 主叶子或其他叶子里有这个叶子的需求数"}


def tag_all(s: Session, mode: str = "off") -> dict:
    """Step 3: main leaf, other leaves and content form for every creation request, stored as tax-video-v1 RequirementTag rows.
    The page uses the rules plus any cached model answers; scripts/v6_line.py --retag --models asks qwen4-max for the rest."""
    ensure_taxonomy(s)
    c = corpus(s)
    existing = {t.requirement_id: t for t in s.scalars(select(RequirementTag).where(RequirementTag.taxonomy_version == tx.TAXONOMY_VERSION))}
    out = []
    items = [i for i in c["items"] if i["kind"] == "create"]
    cats = classify_many([i["text"] for i in items], mode)
    for i, k in zip(items, cats):
        row = existing.get(i["id"])
        if row is None:
            row = RequirementTag(id=new_id("rtg"), requirement_id=i["id"], taxonomy_version=tx.TAXONOMY_VERSION)
            s.add(row)
        if row.source != "human":
            row.primary_node_id = _node(k["main_sub"])
            row.secondary_node_ids = [_node(x) for x in k["secondary"]]
            row.scores = {**(k.get("scores") or {}), "form": k.get("form") or ""}
            row.confidence = k["confidence"]
            row.status = k["status"]
            row.rule_version = tx.SKILL_VERSION
            row.source = "model" if k.get("source") == "model" else "rule"
            row.reason = k["reason"]
        out.append({**i, **_cat_view(k)})
    s.flush()
    return {"items": out, "skill": tx.SKILL_VERSION, "needs_review": sum(1 for x in out if x["status"] == "needs_review"),
            "by_model": sum(1 for k in cats if k.get("source") == "model")}


def _cat_view(k: dict) -> dict:
    main = k.get("main_sub") if tx.is_leaf(k.get("main_sub") or "") else ""
    return {"main_dim": tx.sub(main)["dim"] if main else "", "main_dim_zh": tx.dim_name(tx.sub(main)["dim"]) if main else "信息不足",
            "main_sub": main, "main_sub_zh": tx.sub(main)["name"] if main else "",
            "secondary": [{"id": x, "name": tx.leaf_label(x)} for x in k.get("secondary") or [] if tx.is_leaf(x)],
            "form": k.get("form") or "", "form_zh": tx.form_name(k["form"]) if k.get("form") else "",
            "confidence": k.get("confidence", 0), "status": k.get("status", "auto"), "reason": k.get("reason", ""),
            "source": k.get("source", "rule"), "taxonomy_version": tx.TAXONOMY_VERSION}


def task_category(t: Task) -> dict:
    """The task's tax-video-v1 category: stored on the task, else a cached model answer, else the rules."""
    c = (t.constraints or {}).get("video_category")
    if c and tx.is_leaf(c.get("main_sub") or ""):
        return c
    k = classify_many([t.prompt])[0]
    return {**_slim(k), "skill": tx.SKILL_VERSION}


def _slim(k: dict) -> dict:
    return {x: k.get(x) for x in ("main_dim", "main_sub", "secondary", "form", "confidence", "reason", "source")}


def set_task_category(t: Task, k: dict) -> None:
    cat = {**_slim(k), "skill": tx.SKILL_VERSION, "taxonomy_version": tx.TAXONOMY_VERSION}
    t.constraints = {**(t.constraints or {}), "video_category": cat}
    main = cat.get("main_sub") if tx.is_leaf(cat.get("main_sub") or "") else ""
    t.taxonomy_node_id = _node(main) or None
    t.parent_category = tx.dim_name(tx.sub(main)["dim"]) if main else ""
    t.subcategory = tx.sub(main)["name"] if main else ""
    t.taxonomy_version = tx.TAXONOMY_VERSION


LOW_CONF = 0.7                      # below this the model's category goes first in the labeling queue
MAX_SECONDARY = tx.MAX_LEAVES - 1      # other leaves a person may add next to the main one


def _cat_pick(c: dict) -> dict:
    main = c.get("main_sub") if tx.is_leaf(c.get("main_sub") or "") else ""
    return {"main_sub": main, "secondary": sorted(x for x in c.get("secondary") or [] if tx.is_leaf(x) and x != main),
            "form": c.get("form") or ""}


def category_view(t: Task) -> dict:
    """The task's tax-video-v1 category for the labeling card (V6.3): the model's answer, the current value, and whether
    a person set it. The model's original stays under constraints.video_category_ai once a person changes it."""
    cur = task_category(t)
    ai = (t.constraints or {}).get("video_category_ai") or cur
    human = cur.get("source") == "human"
    a, c = _cat_pick(ai), _cat_pick(cur)
    agree = {"main": a["main_sub"] == c["main_sub"], "secondary": a["secondary"] == c["secondary"], "form": a["form"] == c["form"]}
    return {"task_id": t.id, "taxonomy_version": tx.TAXONOMY_VERSION, "ai": _cat_view(ai), "current": _cat_view(cur),
            "human": human, "reviewer": cur.get("reviewer", "") if human else "", "note": cur.get("note", "") if human else "",
            "needs_review": not human and (float(ai.get("confidence") or 0) < LOW_CONF or not a["main_sub"]),
            "agree": agree if human else None}


def human_category(s: Session, task_id: str, main_sub: str, secondary: list[str], form: str, who: str, note: str = "") -> dict:
    """A person confirms or corrects the task's tax-video-v1 category. The model's first answer is kept for audit."""
    t = s.get(Task, task_id)
    if t is None:
        raise KeyError(task_id)
    if not tx.is_leaf(main_sub or ""):
        raise ValueError("主分类必须是 tax-video-v1 的一个叶子")
    if form and form not in tx.forms():
        raise ValueError("内容形态不在 tax-video-v1 里")
    if not (who or "").strip():
        raise ValueError("请先填写标注人")
    sec = [x for x in dict.fromkeys(secondary or []) if tx.is_leaf(x) and x != main_sub][:MAX_SECONDARY]
    cur = task_category(t)
    keep = (t.constraints or {}).get("video_category_ai") or (cur if cur.get("source") != "human" else None)
    set_task_category(t, {"main_sub": main_sub, "main_dim": tx.sub(main_sub)["dim"], "secondary": sec,
                          "form": form or cur.get("form") or "plot", "confidence": 1.0, "source": "human",
                          "reason": note or "人工标注确认"})
    t.constraints = {**t.constraints, "video_category": {**t.constraints["video_category"], "reviewer": who.strip(), "note": note,
                                                         "at": time.strftime("%Y-%m-%d %H:%M")},
                     **({"video_category_ai": keep} if keep else {})}
    s.flush()
    return category_view(t)


def category_agreement(s: Session) -> dict:
    """Human vs model on tax-video-v1: main leaf, other leaves and content form, over tasks a person has labeled."""
    n = 0
    hit = {"main": 0, "secondary": 0, "form": 0}
    for t in video_tasks(s):
        v = category_view(t)
        if not v["human"]:
            continue
        n += 1
        for k in hit:
            hit[k] += bool(v["agree"][k])
    rate = {k: (hit[k] / n if n else None) for k in hit}
    return {"taxonomy_version": tx.TAXONOMY_VERSION, "labeled": n, "agree": hit, "rate": rate, "overall": rate["main"]}


def category_options() -> dict:
    """Domains with their leaves, and the content forms, for the labeling editor."""
    return {"taxonomy_version": tx.TAXONOMY_VERSION,
            "domains": [{"id": d, "name": v["name"], "leaves": [{"id": x["id"], "name": x["name"]} for x in tx.subs() if x["dim"] == d]}
                        for d, v in tx.dims().items()],
            "forms": [{"id": k, "name": v["name"]} for k, v in tx.forms().items()], "max_secondary": MAX_SECONDARY}


def video_tasks(s: Session, statuses=("published", "draft")) -> list[Task]:
    return list(s.scalars(select(Task).where(Task.domain_id == "video_agent", Task.status.in_(statuses)).order_by(Task.created_at)))


def coverage(s: Session) -> dict:
    """Step 4: tasks per sub-class (published / draft), real runs and demo runs, and the gaps."""
    per = {sb["id"]: {"published": 0, "draft": 0, "real_runs": 0, "demo_runs": 0, "tagged": 0, "tasks": []} for sb in tx.subs()}
    by_task, tags_of = {}, {}
    for t in video_tasks(s):
        if tx.is_edit(t.prompt):
            continue
        c = task_category(t)
        if not tx.is_leaf(c.get("main_sub") or ""):
            continue
        by_task[t.id] = c["main_sub"]
        tags_of[t.id] = [c["main_sub"]] + [x for x in c.get("secondary") or [] if tx.is_leaf(x)]
        if t.status == "published":
            for x in set(tags_of[t.id]):
                per[x]["tagged"] += 1
        r = per[c["main_sub"]]
        r["published" if t.status == "published" else "draft"] += 1
        if len(r["tasks"]) < 4:
            r["tasks"].append({"id": t.id, "prompt": t.prompt[:50], "status": t.status})
    for e in s.scalars(select(Execution).where(Execution.context == CONTEXT)):
        sid = by_task.get(e.task_id)
        if sid:
            per[sid]["demo_runs" if _v6(e).get("demo") else "real_runs"] += 1
    rows, gaps = [], []
    for sb in tx.subs():
        r = per[sb["id"]]
        gap = max(0, tx.TARGET_PER_SUB - r["published"])
        row = {"id": sb["id"], "name": sb["name"], "dim": sb["dim"], "dim_zh": tx.dim_name(sb["dim"]), **r, "gap": gap}
        rows.append(row)
        if gap:
            gaps.append(row)
    gaps.sort(key=lambda x: (x["published"], -x["gap"], x["draft"]))
    published = [t for t in video_tasks(s, ("published",)) if t.id in tags_of]
    dims = []
    for d, m in tx.dims().items():
        with_tag = [t for t in published if any(tx.sub(x)["dim"] == d for x in tags_of[t.id])]
        dims.append({"dim": d, "name": m["name"], "leaves": sum(1 for r in rows if r["dim"] == d),
                     "published": sum(r["published"] for r in rows if r["dim"] == d), "tasks_tagged": len(with_tag),
                     "coverage": round(len(with_tag) * 100 / len(published), 1) if published else 0.0,
                     "real_runs": sum(r["real_runs"] for r in rows if r["dim"] == d),
                     "empty_leaves": sum(1 for r in rows if r["dim"] == d and not r["tagged"] and not r["published"])})
    return {"rows": rows, "gaps": gaps, "target_per_sub": tx.TARGET_PER_SUB, "dims": dims, "tasks_total": len(published),
            "tags_per_task": round(sum(len(set(tags_of[t.id])) for t in published) / len(published), 2) if published else 0.0,
            "taxonomy_version": tx.TAXONOMY_VERSION}


def _requirement(s: Session, text: str, source: str, origin: str, **kw) -> Requirement:
    r = Requirement(id=new_id("req"), text=text, language="zh", source=source, origin=origin, status="published",
                    domain_id="video_agent", parser="rule", parser_version=tx.SKILL_VERSION, **kw)
    s.add(r)
    s.flush()
    return r


def _task(s: Session, req: Requirement, prompt: str, *, status: str, method: str, source: str, cat: dict, extra: dict | None = None,
          title: str = "") -> Task:
    target = _duration_of(prompt)
    main = cat.get("main_sub") if tx.is_leaf(cat.get("main_sub") or "") else ""
    t = Task(id=new_id("task"), requirement_id=req.id, title=title or prompt[:40], prompt=prompt,
             taxonomy_node_id=_node(main) or None,
             parent_category=tx.dim_name(tx.sub(main)["dim"]) if main else "",
             subcategory=tx.sub(main)["name"] if main else "",
             taxonomy_version=tx.TAXONOMY_VERSION, source=source, origin=source, generation_method=method,
             fingerprint=_fp(prompt), group_key=_fp(prompt)[:16], status=status, domain_id="video_agent",
             input_requirements={"brief": prompt}, expected_deliverables={"film": {"duration_s": target, "aspect": _aspect_of(prompt)}},
             constraints={"video_category": {**cat, "skill": tx.SKILL_VERSION, "taxonomy_version": tx.TAXONOMY_VERSION}, **(extra or {})})
    s.add(t)
    s.flush()
    return t


def derive(s: Session, sid: str, n: int = 3, mode: str = "auto") -> dict:
    """Step 5: new draft tasks for one gap leaf, never close to an existing task (video taxonomy Skill section 3)."""
    tx.sub(sid)
    existing = [t.prompt for t in video_tasks(s)]
    drafts, source = [], "template"
    if models_on(mode):
        try:
            system, user = tx.llm_prompt(sid, n, existing)
            data = llm.chat_json(system, user, model=TEXT_MODEL)
            pool = list(existing)
            for it in (data if isinstance(data, list) else data.get("tasks") or []):
                text = str(it.get("prompt") or "").strip()
                dup, sim = tx.too_close(text, pool)
                if text and not dup:
                    drafts.append({"prompt": text, "why": it.get("why", ""), "max_similarity": sim, "source": "llm"})
                    pool.append(text)
            source = "llm"
        except Exception as e:  # noqa: BLE001
            drafts, source = [], f"template（模型调用失败：{str(e)[:60]}）"
    if len(drafts) < n:
        drafts += tx.template_drafts(sid, n - len(drafts), existing + [d["prompt"] for d in drafts], salt=len(existing))
    out = []
    for d in drafts[:n]:
        k = tx.classify(d["prompt"])
        cat = {"main_dim": tx.sub(sid)["dim"], "main_sub": sid, "form": k.get("form") or "plot",
               "secondary": [x for x in ([k["main_sub"]] if k["main_sub"] and k["main_sub"] != sid else []) + k["secondary"] if x != sid][:5],
               "confidence": k["confidence"], "reason": f"为补缺口叶子「{tx.leaf_label(sid)}」派生；" + k["reason"]}
        req = _requirement(s, d["prompt"], "synthetic", "derived", intent=f"gap:{sid}")
        t = _task(s, req, d["prompt"], status="draft", method=DERIVE_METHOD, source="synthetic", cat=cat,
                  extra={"derived_for_gap": sid, "derivation": {"source": d.get("source"), "max_similarity": d.get("max_similarity"),
                                                                "axes": d.get("axes"), "why": d.get("why", "")}})
        out.append({**_cat_view({**cat, "status": "auto"}), "id": t.id, "prompt": t.prompt, "status": t.status,
                    "source": d.get("source"), "max_similarity": d.get("max_similarity")})
    return {"sub": sid, "sub_zh": tx.leaf_label(sid), "drafts": out, "method": source, "skill": tx.SKILL_VERSION,
            "rule": f"与已有任务的字符二元组 Jaccard ≥ {tx.DUP_JACCARD} 视为雷同，丢弃重写"}


def confirm_drafts(s: Session, ids: list[str]) -> dict:
    done = []
    for t in s.scalars(select(Task).where(Task.id.in_(ids), Task.status == "draft")):
        t.status = "published"
        done.append(t.id)
    return {"published": done}


def drafts(s: Session) -> list[dict]:
    return [{"id": t.id, "prompt": t.prompt, "created_at": t.created_at, **_cat_view({**task_category(t), "status": "auto"})}
            for t in s.scalars(select(Task).where(Task.status == "draft", Task.generation_method.in_((DERIVE_METHOD, "taxonomy-skill-v6"))))]


DERIVE_METHOD = "video-taxonomy-v1"


# ---- V6.1: switch every task to the video taxonomy, then compare rubrics (SKILL.md section 4)
def retag_all(s: Session, mode: str = "off") -> dict:
    """Tag the request corpus and every video task with tax-video-v1 (qwen4-max when mode allows), refresh film titles."""
    req = tag_all(s, mode)
    tasks = [t for t in video_tasks(s) if not tx.is_edit(t.prompt) and task_category(t).get("source") != "human"]   # people win
    cats = classify_many([t.prompt for t in tasks], mode)
    for t, k in zip(tasks, cats):
        set_task_category(t, k)
    titles = refresh_titles(s)
    s.flush()
    return {"requests": len(req["items"]), "requests_by_model": req["by_model"], "tasks": len(tasks),
            "tasks_by_model": sum(1 for k in cats if k.get("source") == "model"),
            "needs_review": req["needs_review"] + sum(1 for k in cats if k.get("status") == "needs_review"), "titles": titles}


def refresh_titles(s: Session) -> int:
    """Imported films are named by the screenwriter's title instead of the first words of the brief."""
    n = 0
    for e in s.scalars(select(Execution).where(Execution.context == CONTEXT)):
        pid = _v6(e).get("project_id")
        if not pid:
            continue
        try:
            _d, p = load_va_project(pid)
        except (OSError, ValueError):
            continue
        name = film_title(p)
        if name and name != _v6(e).get("title"):
            _set_v6(e, title=name)
            n += 1
        t = s.get(Task, e.task_id)
        if t is not None and t.generation_method == "real-import" and name and t.title != name:
            t.title = name
    return n


def reconcile(s: Session) -> dict:
    """Rubrics that conflict with the new category, or have no counterpart, are generated again from the video taxonomy
    (rubric-video-v1); films that used them go back to 'pending' so they are labelled again with the new rubric."""
    kept, rebuilt = [], []
    runs: dict[str, list[Execution]] = {}
    for e in s.scalars(select(Execution).where(Execution.context == CONTEXT)):
        runs.setdefault(e.task_id, []).append(e)
    for t in video_tasks(s, ("published",)):
        if tx.is_edit(t.prompt) or not s.scalar(select(Rubric.id).where(Rubric.task_id == t.id).limit(1)):
            continue
        c = compare_rubric(s, t)
        if c["keep"]:
            kept.append({"task_id": t.id, "reason": c["reason"]})
            continue
        rb = build_rubric(s, t, why=f"{c['kind']}：{c['reason']}")
        relabel = []
        for e in runs.get(t.id, []):
            _set_v6(e, rubric_id=rb.id, label_status="pending", relabel_reason=f"{c['kind']}：{c['reason']}")
            relabel.append({"execution_id": e.id, "title": _v6(e).get("title"), "demo": bool(_v6(e).get("demo"))})
        rebuilt.append({"task_id": t.id, "task": t.title or t.prompt[:40], "kind": c["kind"], "reason": c["reason"],
                        "old_rubric": c["rubric"].id, "new_rubric": rb.id, "relabel": relabel})
    s.flush()
    return {"kept": len(kept), "rebuilt": rebuilt, "relabel": sum(len(x["relabel"]) for x in rebuilt), "rule": "video_taxonomy SKILL.md 第 4 节"}


def taxonomy_tree(s: Session) -> dict:
    """The 能力分类 page: domains and leaves with the 3DCodeFactory Table S1 numbers plus our real films and formal samples."""
    cov = coverage(s)
    vers = versions(s)
    in_set = {x["task_id"] for x in (vers[0]["samples"] if vers else [])}
    film_tasks = {e.task_id for e in s.scalars(select(Execution).where(Execution.context == CONTEXT))
                  if not _v6(e).get("demo") and film_path(e)}
    tasks = []
    leaf_samples: dict[str, int] = {}
    leaf_films: dict[str, int] = {}
    for t in video_tasks(s, ("published",)):
        if tx.is_edit(t.prompt):
            continue
        c = task_category(t)
        if not tx.is_leaf(c.get("main_sub") or ""):
            continue
        leaves = [c["main_sub"]] + [x for x in c.get("secondary") or [] if tx.is_leaf(x) and x != c["main_sub"]]
        for x in set(leaves):
            leaf_samples[x] = leaf_samples.get(x, 0) + (t.id in in_set)
            leaf_films[x] = leaf_films.get(x, 0) + (t.id in film_tasks)
        tasks.append({"id": t.id, "title": display_title(t), "prompt": t.prompt[:90], "source": t.source, "main": c["main_sub"],
                      "leaves": leaves, "form_zh": tx.form_name(c.get("form") or "plot"), "has_film": t.id in film_tasks,
                      "in_dataset": t.id in in_set, "tag_source": c.get("source") or "rule"})
    rows = {r["id"]: r for r in cov["rows"]}
    domains = []
    for d in cov["dims"]:
        leaves = [{"id": x["id"], "name": x["name"], "description": x["description"], "main": rows[x["id"]]["published"],
                   "tagged": rows[x["id"]]["tagged"], "films": leaf_films.get(x["id"], 0), "samples": leaf_samples.get(x["id"], 0)}
                  for x in tx.subs() if x["dim"] == d["dim"]]
        domains.append({"id": d["dim"], "name": d["name"], "description": tx.dims()[d["dim"]]["description"], "leaves": leaves,
                        "tasks": d["tasks_tagged"], "coverage": d["coverage"], "films": sum(1 for t in tasks if t["has_film"]
                        and any(tx.sub(x)["dim"] == d["dim"] for x in t["leaves"])),
                        "samples": sum(1 for t in tasks if t["in_dataset"] and any(tx.sub(x)["dim"] == d["dim"] for x in t["leaves"])),
                        "empty": sum(1 for x in leaves if not x["tagged"])})
    return {"version": tx.TAXONOMY_VERSION, "skill": tx.SKILL_VERSION, "source": tx.load()["source"], "root": "视频 Taxonomy",
            "domains": domains, "tasks": tasks,
            "totals": {"domains": len(domains), "leaves": sum(len(d["leaves"]) for d in domains), "tasks": len(tasks),
                       "tags_per_task": cov["tags_per_task"], "empty_leaves": sum(d["empty"] for d in domains),
                       "films": sum(1 for t in tasks if t["has_film"]), "samples": sum(1 for t in tasks if t["in_dataset"]),
                       "dataset_version": vers[0]["version"] if vers else None}}


STATUS_ZH = {"published": "已发布", "draft": "草稿"}


def display_title(t: Task) -> str:
    """V6.2: a readable task name. '[需求] key：' prefixes and the '· real request' suffix go; a 《name》 (closed or cut off by the
    Video Agent) is kept; a name that is only the brief's first words or only the format ('60秒横屏短片') becomes the brief's first
    sentence after the format label."""
    name = re.sub(r"^\[需求\]\s*\S*?：\s*", "", (t.title or "").strip())
    name = re.sub(r"\s*·\s*real request$", "", name).strip()
    brief = (t.prompt or "").strip()
    m = re.search(r"《([^》]{1,24})(》?)", name)
    if m:
        return m.group(1) + ("" if m.group(2) else "…")
    if not name or brief.startswith(name) or re.match(r"^\d+\s*秒", name):
        m = re.search(r"《([^》]{1,24})》", brief)
        if m:
            return m.group(1)
        head = re.match(r"^[^：]{0,16}秒[^：]{0,12}：", brief)
        body = brief[head.end():] if head else brief
        name = re.split(r"[。！？；!?;]|\.\s", body)[0].strip()
    return (name[:22] + "…") if len(name) > 23 else name


def _task_runs(s: Session) -> dict[str, list[Execution]]:
    out: dict[str, list[Execution]] = {}
    for e in s.scalars(select(Execution).where(Execution.context == CONTEXT).order_by(Execution.created_at)):
        out.setdefault(e.task_id, []).append(e)
    return out


def _cat_full(c: dict) -> dict:
    main = c.get("main_sub") if tx.is_leaf(c.get("main_sub") or "") else ""
    sec = [x for x in c.get("secondary") or [] if tx.is_leaf(x) and x != main]
    return {"main": main, "main_zh": tx.leaf_label(main) if main else "信息不足", "main_dim": tx.sub(main)["dim"] if main else "",
            "main_dim_zh": tx.dim_name(tx.sub(main)["dim"]) if main else "", "leaves": ([main] if main else []) + sec,
            "secondary": [{"id": x, "name": tx.leaf_label(x)} for x in sec], "form": c.get("form") or "",
            "form_zh": tx.form_name(c["form"]) if c.get("form") else "—", "confidence": c.get("confidence"),
            "reason": c.get("reason") or "", "tag_source": c.get("source") or "rule"}


def task_list(s: Session) -> dict:
    """V6.2 任务列表: every video task on tax-video-v1 (published and drafts; edit commands are not tasks of the taxonomy)."""
    vers = versions(s)
    split = {x["task_id"]: x["split"] for x in (vers[0]["samples"] if vers else [])}
    runs = _task_runs(s)
    exc = excluded_map()
    rows = []
    for t in video_tasks(s):
        if tx.is_edit(t.prompt):
            continue
        c = _cat_full(task_category(t))
        if not c["main"]:
            continue
        es = runs.get(t.id, [])
        real = [e for e in es if not _v6(e).get("demo")]
        last = real[-1] if real else None          # demo runs never give a task a verdict
        lv = _v6(last) if last else {}
        rows.append({"id": t.id, "title": display_title(t), "prompt": t.prompt, "status": t.status, "requirement_id": t.requirement_id,
                     "status_zh": STATUS_ZH.get(t.status, t.status), "source": t.source,
                     "source_zh": SOURCE_ZH.get(t.source, t.source), **c,
                     "runs": len(real), "demo_runs": len(es) - len(real),
                     "has_film": any(film_path(e) for e in real), "excluded": bool(last and exc.get(lv.get("project_id") or "")),
                     "verdict": lv.get("verdict"), "score": lv.get("score"), "label_status": lv.get("label_status"),
                     "in_dataset": t.id in split, "split": split.get(t.id) or "", "created_at": t.created_at})
    return {"tasks": rows, "dataset_version": vers[0]["version"] if vers else None, "taxonomy_version": tx.TAXONOMY_VERSION,
            "domains": [{"id": d, "name": m["name"], "leaves": [{"id": x["id"], "name": x["name"]} for x in tx.subs() if x["dim"] == d]}
                        for d, m in tx.dims().items()],
            "forms": sorted({r["form_zh"] for r in rows if r["form_zh"] != "—"}),
            "counts": {"published": sum(1 for r in rows if r["status"] == "published"), "draft": sum(1 for r in rows if r["status"] == "draft")}}


def readable_why(why: str) -> str:
    """Older notes said 'category (A, form) differs from (A, form)' when only the other-leaf domains changed."""
    m = re.search(r"分类（([^）]*)）与现在的分类（([^）]*)）不同", why)
    if m and m.group(1) == m.group(2):
        return f"分类更新：主叶子和内容形式没变（{m.group(1)}），其他叶子涉及的域有变化，按新分类重新生成"
    return why


def task_detail(s: Session, task_id: str) -> dict:
    """V6.2 the detail drawer: the request, the category and why, the rubric, the runs with their labels, the dataset sample."""
    t = s.get(Task, task_id)
    if t is None or t.domain_id != "video_agent":
        raise KeyError(task_id)
    c = _cat_full(task_category(t))
    req = s.get(Requirement, t.requirement_id) if t.requirement_id else None
    rb = s.scalar(select(Rubric).where(Rubric.task_id == t.id, Rubric.generator.in_(GENERATORS)).order_by(Rubric.version.desc()).limit(1))
    rubric = None
    if rb is not None:
        crit = list(s.scalars(select(RubricCriterion).where(RubricCriterion.rubric_id == rb.id)))
        n = rubric_note(rb)
        rubric = {"id": rb.id, "version": rb.version, "generator": rb.generator, "criteria": len(crit),
                  "hard": sum(1 for x in crit if x.type == "hard"), "soft": sum(1 for x in crit if x.type != "hard"),
                  "why": readable_why(n.get("why") or ""), "focus": rubric_focus(rb, task_category(t))}
    vers = versions(s)
    sample = next((x for x in (vers[0]["samples"] if vers else []) if x["task_id"] == t.id), None)
    return {"id": t.id, "title": display_title(t), "prompt": t.prompt, "status": t.status, "status_zh": STATUS_ZH.get(t.status, t.status),
            "source": t.source, "source_zh": SOURCE_ZH.get(t.source, t.source), "origin": t.origin,
            "parent_id": (t.constraints or {}).get("derived_for_gap"), "generation_method": t.generation_method, "created_at": t.created_at, **c,
            "requirement": None if req is None else {"id": req.id, "text": req.text, "source_zh": SOURCE_ZH.get(req.source, req.source)},
            "rubric": rubric, "runs": [_exec_row(s, e) for e in _task_runs(s).get(t.id, [])],
            "dataset": None if sample is None else {"version": vers[0]["version"], "split": sample["split"], "type": sample["type"],
                                                    "execution_id": sample["execution_id"], "labels": sample["labels"]}}


# ====================================================================== B2 rubric-cat-v6
def build_rubric(s: Session, t: Task, why: str = "") -> Rubric:
    """Create a fresh rubric using the current video generator."""
    cat = task_category(t)
    rows = rbk.build_video(t.prompt, cat, tx)
    version = (s.scalar(select(func.max(Rubric.version)).where(Rubric.task_id == t.id)) or 0) + 1
    rb = Rubric(id=new_id("rub"), task_id=t.id, version=version, status="approved", generator=rbk.GENERATOR_VIDEO,
                approved_by=rbk.SKILL_VERSION, total_weight=100.0,
                note=json.dumps({"skill": rbk.SKILL_VERSION, "taxonomy_version": tx.TAXONOMY_VERSION, "main_sub": cat.get("main_sub"),
                                 "secondary": cat.get("secondary"), "form": cat.get("form"), "focus_dim": tx.focus_dim(cat),
                                 "why": why}, ensure_ascii=False))
    s.add(rb)
    s.flush()
    for r in rows:
        s.add(RubricCriterion(id=new_id("crit"), rubric_id=rb.id, code=r["code"][:8], dimension=r["dimension"][:24],
                              description=r["description"], expected=r["group"], verification=r["verification"], weight=r["weight"],
                              threshold=1.0 if r["type"] == "hard" else 0.6, evidence_required="镜头号或时间戳", type=r["type"],
                              stage_id="", evaluation_scope=r["evaluation_scope"], rationale=r["rationale"],
                              weight_source=r["weight_source"]))
    s.flush()
    return rb


GENERATORS = ("rubric-video-v1", rbk.GENERATOR, rbk.GENERATOR_VIDEO)


def rubric_of(s: Session, t: Task, rebuild: bool = False) -> Rubric:
    """Keep existing rubric versions readable until explicitly rebuilt."""
    rb = s.scalar(select(Rubric).where(Rubric.task_id == t.id, Rubric.generator.in_(GENERATORS)).order_by(Rubric.version.desc()).limit(1))
    return build_rubric(s, t) if rebuild or rb is None else rb


def rubric_note(rb: Rubric) -> dict:
    try:
        return json.loads(rb.note or "{}")
    except ValueError:
        return {}


def rubric_focus(rb: Rubric, cat: dict) -> str:
    """The focus the annotation Skill reads: the rubric's own (old rubrics keep their tax-v6 dimension)."""
    n = rubric_note(rb)
    if rb.generator == rbk.GENERATOR:
        return n.get("main_dim") if n.get("main_dim") in rbk.FOCUS else "plot"
    return n.get("focus_dim") or tx.focus_dim(cat)


def _side_domains(main, secondary) -> tuple:
    """The (at most two) other-leaf domains a rubric-video-v1 rubric adds rows for, in order."""
    out = []
    md = tx.sub(main)["dim"] if main and tx.is_leaf(main) else ""
    for x in secondary or []:
        if tx.is_leaf(x):
            d = tx.sub(x)["dim"]
            if d != md and d not in out:
                out.append(d)
    return tuple(out[:2])


def compare_rubric(s: Session, t: Task) -> dict:
    """SKILL.md section 4: keep a rubric-cat-v6 rubric only when the new category still matches it."""
    rb = rubric_of(s, t)
    cat = task_category(t)
    if rb.generator != rbk.GENERATOR:
        n = rubric_note(rb)
        then = (n.get("main_sub") or "", n.get("form") or "plot", _side_domains(n.get("main_sub"), n.get("secondary")))
        now = (cat.get("main_sub") or "", cat.get("form") or "plot", _side_domains(cat.get("main_sub"), cat.get("secondary")))
        if then != now:
            def say(x):             # V6.2: name the other-leaf domains too, they are often the only difference
                side = "、".join(tx.dim_name(d) for d in x[2]) or "无"
                return f"{tx.leaf_label(x[0]) if tx.is_leaf(x[0]) else '无'}，{tx.form_name(x[1])}，其他叶子的域：{side}"
            return {"keep": False, "rubric": rb, "kind": "分类更新",
                    "reason": f"评分标准生成时的分类（{say(then)}）与现在的分类（{say(now)}）不同"}
        return {"keep": True, "reason": "已按新分类生成，分类没有变化", "rubric": rb}
    old = rubric_note(rb).get("main_dim") or "plot"
    new = tx.legacy_dim(cat)
    main = tx.leaf_label(cat["main_sub"]) if tx.is_leaf(cat.get("main_sub") or "") else "无"
    if new is None:
        return {"keep": False, "rubric": rb, "kind": "无法对照",
                "reason": f"主叶子「{main}」在 tax-v6 里没有对应，原评分标准查不到这个主体"}
    if new != old:
        return {"keep": False, "rubric": rb, "kind": "冲突",
                "reason": f"按新分类评分重点是「{tx6.dim_name(new)}」，原评分标准是「{tx6.dim_name(old)}」"}
    return {"keep": True, "rubric": rb, "reason": f"对照一致：评分重点都是「{tx6.dim_name(old)}」"}


def rubric_rows(s: Session, rb: Rubric) -> list[dict]:
    rows = []
    for c in s.scalars(select(RubricCriterion).where(RubricCriterion.rubric_id == rb.id).order_by(RubricCriterion.type, RubricCriterion.created_at)):
        rows.append({"aggregate": rbk.aggregate(c.code) if rb.generator == rbk.GENERATOR_VIDEO else "all", "code": c.code, "dimension": c.dimension, "description": c.description, "group": c.expected,
                     "verification": c.verification, "evaluation_scope": c.evaluation_scope, "weight": c.weight, "type": c.type,
                     "rationale": c.rationale, "weight_source": c.weight_source})
    order = {"交付硬性项": 0, "显式约束硬性项": 1}
    rows.sort(key=lambda r: (order.get(r["group"], 2 if r["group"].startswith("主类别") else 2.5 if r["group"].startswith("主体重点")
                                       else 3 if r["group"].startswith("辅类别") else 4)))
    return rows


def rubric_view(s: Session, task_id: str, rebuild: bool = False, rubric_id: str = "") -> dict:
    t = s.get(Task, task_id)
    if t is None:
        raise KeyError(task_id)
    rb = s.get(Rubric,rubric_id) if rubric_id else rubric_of(s, t, rebuild)
    cat = task_category(t)
    rows = rubric_rows(s, rb)
    focus = {}
    for r in rows:
        focus[r["group"]] = round(focus.get(r["group"], 0) + r["weight"], 1)
    main_ok = tx.is_leaf(cat.get("main_sub") or "")
    steps = [
        {"step": "读取类别", "detail": (f"主叶子「{tx.leaf_label(cat['main_sub'])}」，内容形式「{tx.form_name(cat.get('form') or 'plot')}」"
                                    if main_ok else "没有类别：按剧情类默认")
                                   + ("" if rb.generator == rbk.GENERATOR_VIDEO else f"；沿用 {rb.generator}"),
         "secondary": [tx.leaf_label(x) for x in cat.get("secondary") or [] if tx.is_leaf(x)]},
        {"step": "决定检查重点", "detail": "；".join(f"{g} {w:g} 分" for g, w in focus.items())},
        {"step": "生成评分项", "detail": f"硬性 {sum(1 for r in rows if r['type'] == 'hard')} 项、软性 {sum(1 for r in rows if r['type'] == 'soft')} 项，"
                                    f"成片项 {sum(1 for r in rows if r['evaluation_scope'] == 'film')} 项"},
        {"step": "权重与理由", "detail": f"合计 {sum(r['weight'] for r in rows):.1f} 分，每项写明为什么查、为什么是这个权重"},
    ]
    return {"task": {"id": t.id, "prompt": t.prompt, "status": t.status, "source": t.source}, "category": _cat_view({**cat, "status": "auto"}),
            "rubric": {"id": rb.id, "version": rb.version, "generator": rb.generator, "skill": rbk.SKILL_VERSION, "created_at": rb.created_at},
            "rows": rows, "focus": focus, "steps": steps, "total": round(sum(r["weight"] for r in rows), 1),
            "versions": [r.version for r in s.scalars(select(Rubric).where(Rubric.task_id == t.id, Rubric.generator.in_(GENERATORS)).order_by(Rubric.version))]}


def rubric_compare(s: Session, a: str, b: str) -> dict:
    va, vb = rubric_view(s, a), rubric_view(s, b)
    ca, cb = {r["code"]: r for r in va["rows"]}, {r["code"]: r for r in vb["rows"]}
    return {"a": va, "b": vb, "only_a": [ca[c] for c in ca if c not in cb], "only_b": [cb[c] for c in cb if c not in ca],
            "shared": sorted(set(ca) & set(cb))}


def rubric_examples(s: Session) -> list[dict]:
    """One task per domain, for the B2 page's picker (real-run tasks first)."""
    seen, out = set(), []
    runs = list(s.scalars(select(Execution).where(Execution.context == CONTEXT)))
    run_tasks = {e.task_id for e in runs}
    real_tasks = {e.task_id for e in runs if not _v6(e).get("demo")}
    tasks = sorted(video_tasks(s, ("published",)), key=lambda t: (t.id not in real_tasks, t.id not in run_tasks, t.source != "real", t.created_at))
    for t in tasks:
        if tx.is_edit(t.prompt):
            continue
        c = task_category(t)
        if tx.is_leaf(c.get("main_sub") or "") and tx.sub(c["main_sub"])["dim"] not in seen:
            seen.add(tx.sub(c["main_sub"])["dim"])
            out.append({"id": t.id, "prompt": t.prompt[:60], "main_dim_zh": tx.dim_name(tx.sub(c["main_sub"])["dim"]),
                        "main_sub_zh": tx.sub(c["main_sub"])["name"], "has_run": t.id in run_tasks, "source": t.source})
    return out


# ====================================================================== B3 runs: import a real film, start a real run
def _duration_of(text: str) -> float:
    m = re.search(r"(\d+(?:\.\d+)?)\s*秒", text or "")
    if m:
        return float(m.group(1))
    m = re.search(r"(\d+)\s*分钟", text or "")
    if m:
        return float(m.group(1)) * 60
    return 0.0


def _aspect_of(text: str) -> str:
    t = text or ""
    if "9:16" in t or "竖屏" in t:
        return "9:16"
    if "16:9" in t or "横屏" in t:
        return "16:9"
    return ""


def load_va_project(pid: str) -> tuple[Path, dict]:
    if not pid or Path(pid).name != pid or pid in (".",".."):
        raise FileNotFoundError(pid)
    d = va_projects_dir() / pid
    return d, json.loads((d / "project.json").read_text(encoding="utf-8"))


def _traces(d: Path) -> list[dict]:
    out = []
    for f in sorted((d / "traces").glob("*.json")) if (d / "traces").is_dir() else []:
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
            rec["_file"] = f.name
            out.append(rec)
        except Exception:  # noqa: BLE001
            continue
    out.sort(key=lambda r: r.get("ts") or 0)
    return out


def estimate_cost_cny(target_s: float, resolution: str = "720P", anchors: int = 6) -> dict:
    if resolution not in HAPPYWAN_CNY_PER_S:
        raise ValueError("无效分辨率")
    rate = HAPPYWAN_CNY_PER_S[resolution]
    video = round(max(target_s, 10) * rate * 1.15, 2)          # 15% for a re-rendered segment
    images = round(anchors * IMAGE_CNY, 2)
    return {"video_cny": video, "image_cny": images, "llm_cny": 1.0, "total_cny": round(video + images + 1.0, 2),
            "resolution": resolution, "rate_cny_per_s": rate, "cap_cny": COST_CAP_CNY}


def candidates(s):
    from .local_creation import media_mode
    excluded = set(excluded_map())
    hidden = visibility.hidden_task_ids(s)
    briefs = {t.prompt.strip() for t in video_tasks(s) if t.id in hidden}
    for e in s.scalars(select(Execution).where((Execution.context == CONTEXT) | Execution.task_id.in_(hidden))):
        excluded.update((_v6(e).get("project_id"), (e.input or {}).get("project_id"), (e.config or {}).get("project_id")))
    rows = []
    for path in va_projects_dir().glob("*/project.json"):
        pid = path.parent.name
        if pid in excluded:
            continue
        try:
            d, p = load_va_project(pid)
            out = p.get("output") or {}
            mode = p.get("media_mode_override") or p.get("media_mode") or media_mode(p)
            film = d / (out.get("video") or "")
            if (mode != "real" or p.get("hidden") or p.get("split") == "hidden" or p.get("task_id") in hidden
                    or (p.get("brief") or "").strip() in briefs or not film.is_file()
                    or not film.resolve().is_relative_to(d.resolve())):
                continue
            rows.append(dict(id=pid, title=film_title(p), duration_s=out.get("duration"), media_mode=mode,
                             cost_cny=(p.get("cost") or {}).get("spent_cny"), finished_at=film.stat().st_mtime))
        except (OSError, ValueError, AttributeError, TypeError):
            continue
    return sorted(rows, key=lambda r: -r["finished_at"])


def runnable(s):
    hidden = visibility.hidden_task_ids(s)
    gaps = {g["id"] for g in coverage(s)["gaps"]}
    runs = _task_runs(s)
    rows = []
    for t in video_tasks(s, ("published",)):
        if t.id in hidden or tx.is_edit(t.prompt):
            continue
        leaf = task_category(t).get("main_sub") or ""
        real = any(not _v6(e).get("demo") for e in runs.get(t.id, []))
        derived = t.generation_method == DERIVE_METHOD
        rows.append(dict(id=t.id, prompt=t.prompt, main_sub=leaf, main_dim_zh=tx.leaf_label(leaf) if tx.is_leaf(leaf) else "未分类",
                         source="派生" if derived else t.generation_method or t.source, has_real=real,
                         priority=0 if derived and not real else 1 if leaf in gaps else 2))
    return sorted(rows, key=lambda r: (r["priority"], r["has_real"]))


def import_project(s: Session, pid: str, *, task_id: str = "", data_kind: str = REAL, origin: str = "import") -> dict:
    """S6: bring a finished Video Agent project in as the real execution of a formal task (label status: pending).
    Never through the 'local creation' sync, which keeps its records out of every dataset (产品优化方案 S6 note)."""
    d, p = load_va_project(pid)
    dup = next((e for e in s.scalars(select(Execution).where(Execution.context == CONTEXT)) if _v6(e).get("project_id") == pid), None)
    if dup:
        return {"execution_id": dup.id, "task_id": dup.task_id, "existing": True}
    brief = (p.get("brief") or "").strip()
    if task_id:
        t = s.get(Task, task_id)
    else:
        ensure_taxonomy(s)
        cat = _slim(classify_many([brief], mode="auto")[0])
        req = _requirement(s, brief, "real", "real-run", intent=film_title(p))
        t = _task(s, req, brief, status="published", method="real-import", source="real", cat=cat, title=film_title(p) or brief[:30],
                  extra={"target_duration_s": (p.get("settings") or {}).get("target_duration"), "aspect": (p.get("settings") or {}).get("aspect")})
        t.expected_deliverables = {"film": {"duration_s": float((p.get("settings") or {}).get("target_duration") or 0) or _duration_of(brief),
                                            "aspect": (p.get("settings") or {}).get("aspect") or _aspect_of(brief)}}
    rb = rubric_of(s, t)
    if rb.generator != rbk.GENERATOR_VIDEO:
        rb = build_rubric(s, t, "新执行使用当前评分标准")
    from . import posttrain
    av = posttrain._agent_version(s)
    out = p.get("output") or {}
    cost = p.get("cost") or {}
    runs = cost.get("runs") or []
    started = min((r.get("started_at") or p.get("created_at") or 0) for r in runs) if runs else p.get("created_at")
    ended = max((r.get("ended_at") or 0) for r in runs) if runs else p.get("updated_at")
    e = Execution(id=new_id("exe"), task_id=t.id, agent_version_id=av.id, mode="real", origin=origin, status="completed",
                  input={"brief": brief, "project_id": pid}, config={"pipeline": (p.get("settings") or {}).get("pipeline"),
                                                                     "aspect": (p.get("settings") or {}).get("aspect")},
                  context=CONTEXT, execution_source="live_full", media_mode="real", cost_status="measured",
                  est_cost_usd=round(float(cost.get("spent_cny") or 0) / CNY_PER_USD, 2), started_at=started, ended_at=ended,
                  latency_s=round(sum((r.get("ended_at") or 0) - (r.get("started_at") or 0) for r in runs), 1) if runs else 0.0,
                  token_usage=p.get("llm_usage") or {},
                  output={"v6": {"project_id": pid, "title": film_title(p), "film": out.get("video") or "", "data_kind": data_kind,
                                 "demo": data_kind == DEMO, "label_status": "pending", "cost_cny": cost.get("spent_cny"),
                                 "segments": len(p.get("segments") or []), "shots": len(p.get("shots") or []),
                                 "duration_s": out.get("duration"), "resolution": out.get("resolution"), "rubric_id": rb.id,
                                 "imported_at": time.time()}})
    s.add(e)
    s.flush()
    _trajectory(s, e, d, p)
    return {"execution_id": e.id, "task_id": t.id, "rubric_id": rb.id, "existing": False}


def film_title(p: dict) -> str:
    """The film's name: the screenwriter's title, else the project title. When that is only the first words of the brief
    (the Video Agent's fallback), the 《name》 in the brief, else the first phrase after the colon."""
    name = str((p.get("script") or {}).get("title") or p.get("title") or "").strip()
    brief = str(p.get("brief") or "").strip()
    if brief and (not name or brief.startswith(name)):
        m = re.search(r"《([^》]{1,24})》", brief)
        name = m.group(1) if m else re.split(r"[。，,.!！？；;]", brief.split("：", 1)[-1])[0].strip()[:24] or name
    return name[:60]


def _trajectory(s: Session, e: Execution, d: Path, p: dict) -> None:
    names = {"script": "编剧 · 剧本", "anchors": "主体设计", "segments": "导演 · 片段分镜", "video_call": "摄影 · HappyWan 片段",
             "assembly": "剪辑 · 合成成片", "tool": "工具调用"}
    seq = tseq = 0
    for r in _traces(d):
        st = r.get("stage") or r.get("_file", "").split("_")[-1].replace(".json", "")
        if st == "tool":
            tseq += 1
            res = r.get("result")
            err = isinstance(res, dict) and bool(res.get("error"))
            s.add(ToolCall(id=new_id("tc"), execution_id=e.id, seq=tseq, name=str(r.get("name") or "tool")[:60],
                           args=r.get("arguments") if isinstance(r.get("arguments"), dict) else {},
                           result=_trim(res), status="error" if err else "ok", latency_s=float(r.get("elapsed") or 0),
                           stage_id=str(r.get("name") or "")[:32], validation_status="failed" if err else "valid"))
            continue
        seq += 1
        if st == "video_call":
            msg = (f"片段 {r.get('segment', '')} · {'真实' if r.get('real') else '模拟'} · {r.get('duration')}s · 参考图 {len(r.get('refs') or [])} 张"
                   + (f" · 有声音" if r.get("has_audio") else "") + (f" · 失败：{r.get('error')}" if r.get("error") else ""))
            data = {k: r.get(k) for k in ("segment", "model", "mode", "duration", "refs", "has_audio", "output_duration", "elapsed_s", "error", "real")}
            data["prompt"] = str(r.get("prompt") or "")[:4000]
        else:
            v = r.get("validation") or []
            msg = f"{names.get(st, st)} · 模型 {r.get('model', '—')} · 第 {r.get('attempt', 1)} 次 · 规则问题 {len(v) if isinstance(v, list) else 0}"
            data = {"model": r.get("model"), "attempt": r.get("attempt"), "validation": v if isinstance(v, list) else [],
                    "error": r.get("error")}
        s.add(ExecutionEvent(id=new_id("ev"), execution_id=e.id, seq=seq, ts=float(r.get("ts") or 0), stage=st[:40],
                             kind="error" if r.get("error") else "step", message=msg[:500], data=data))
    s.flush()


def _trim(v, n: int = 1500):
    t = json.dumps(v, ensure_ascii=False, default=str)
    return v if len(t) <= n else {"_truncated": t[:n]}


def recover_runs(s):
    for rec in s.scalars(select(PosttrainRecord).where(PosttrainRecord.kind == "v6_real_run")):
        if rec.data.get("status") in ("running","paused"):
            rec.data = {**rec.data, "status": "interrupted", "error": "Studio 已重启，出片后可从候选列表导入"}


def recent_runs(s):
    from .posttrain import records
    return records(s, "v6_real_run")


def rollout_estimate(target, resolution, rollouts):
    if type(rollouts) is not int or not 1 <= rollouts <= int(os.getenv("PDSA_MAX_ROLLOUTS", "8")):
        raise ValueError("轨迹数超出允许范围")
    est = estimate_cost_cny(target,resolution)
    return {**est, "rollouts":rollouts, "unit_cny":est["total_cny"], "total_cny":round(est["total_cny"]*rollouts,2)}


def start_real_run(s: Session, task_id: str, *, confirm_cost: bool = False, cap_cny: float | None = None,
                   resolution: str = "720P", rollouts: int = 1) -> dict:
    """Explicit real-film mode (B3): estimate first, refuse above the cap unless confirmed, then drive the agent in a thread."""
    t = s.get(Task, task_id)
    if t is None or t.status != "published" or tx.is_edit(t.prompt) or t.id in visibility.hidden_task_ids(s):
        raise ValueError("只有已发布的正式任务可以跑真实成片（草稿先在任务与分类页确认）")
    target = float(((t.expected_deliverables or {}).get("film") or {}).get("duration_s") or _duration_of(t.prompt) or 60)
    from .pdsa_env import VideoAgent, LIMIT
    est = VideoAgent.estimate(target, resolution, rollouts)
    cap = float(cap_cny or COST_CAP_CNY)
    if est["total_cny"] > cap and not confirm_cost:
        return {"started": False, "needs_confirm": True, "estimate": est,
                "reason": f"预计 ¥{est['total_cny']} 超过本组上限 ¥{cap:g}，需要确认后才会开始"}
    try:
        meta = requests.get(f"{config.VIDEO_AGENT_URL}/api/meta", timeout=3)
        meta.raise_for_status()
        info = meta.json()
        actual = info["settings"]["video_resolution"]
        version = info["version"]["app_version"]
        if actual != resolution:
            return dict(started=False,estimate=est,reason=f"视频 Agent 当前为 {actual}，请按该档重新估算")
    except Exception as e:  # noqa: BLE001
        return {"started": False, "estimate": est, "reason": f"连不上视频 Agent（{config.VIDEO_AGENT_URL}）：{str(e)[:80]}"}
    run_id = new_id("v6run")
    rb = rubric_of(s,t)
    if rb.generator != rbk.GENERATOR_VIDEO:
        rb = build_rubric(s,t,"多轨迹组固定版本")
    shared = dict(rollout_group_id=run_id,rollouts=rollouts,environment_id="video_agent",environment_version=version,rubric_id=rb.id)
    initial = dict(task_id=task_id, status="running", started_at=time.time(), estimate=est, cap_cny=cap, **shared)
    s.add(PosttrainRecord(id=run_id, kind="v6_real_run", ref=task_id, data=initial))
    s.commit()  # Make the run visible before the worker starts.

    def finish(**fields):
        from ..core.db import session
        with session() as db:
            rec=db.get(PosttrainRecord,run_id)
            if rec.data.get("status")=="cancelled" or (rec.data.get("status")=="paused" and fields.get("status")=="running"):
                fields["status"]=rec.data["status"]
            rec.data={**rec.data,**fields}

    def work():
        from . import posttrain
        from ..core.db import session as db
        completed = []
        total = 0
        try:
            for index in range(1,rollouts+1):
                if index>1 and total + est["unit_cny"] > max(cap,est["total_cny"]):
                    raise ValueError("已用费用加下一条预估超出本组预算，停止后续轨迹")
                while True:
                    with LIMIT:
                        state=VideoAgent.status(run_id)["status"]
                        if state=="running":
                            p, _tr, secs = VideoAgent.start(t,resolution,target,version)
                            break
                        if state!="paused":
                            return
                    time.sleep(1)
                spent = float((p.get("cost") or {}).get("spent_cny") or 0)
                total += spent
                if not (p.get("output") or {}).get("video"):
                    raise ValueError("未取得成片，停止后续轨迹")
                delta = round(spent/est["unit_cny"]-1,4)
                with db() as s2:
                    r = VideoAgent.collect(s2,p["id"],task_id)
                    if r["existing"]:
                        raise ValueError("重复项目，停止导入")
                    _set_v6(s2.get(Execution,r["execution_id"]), **shared, rollout_index=index,
                            estimated_cny=est["unit_cny"], requested_resolution=resolution,
                            cost_deviation=delta, cost_warning=abs(delta)>0.2)
                completed.append(dict(index=index,execution_id=r["execution_id"],project_id=p["id"],seconds=secs,
                                      cost_cny=spent, cost_deviation=delta, cost_warning=abs(delta)>0.2))
                finish(status="done" if index==rollouts else "running",execution_id=r["execution_id"],project_id=p["id"],
                       seconds=sum(x["seconds"] for x in completed),completed=completed,spent_cny=round(total,2))
        except Exception as e:
            finish(status="failed",error=str(e)[:300],completed=completed,spent_cny=round(total,2))

    threading.Thread(target=work, daemon=True).start()
    return {"started": True, "run_id": run_id, "estimate": est}


def run_status(run_id: str) -> dict:
    from ..core.db import session
    with session() as s:
        rec = s.get(PosttrainRecord, run_id)
        return rec.data if rec and rec.kind == "v6_real_run" else {"status": "unknown"}


# ====================================================================== B3 demo samples (labelled 演示数据)
DEMO_SAMPLES = [
    {"pick": "一款便携咖啡杯", "facts": {"duration_s": 31.0, "aspect": "9:16", "has_audio": True, "freeze": [],
                                    "avg_shot": 2.6, "static": [], "slop": []},
     "film_items": {"S-LOOK": ("fail", "00:12-00:16 杯盖从银色变成黑色，与参考不一致", "视频生成"),
                    "S-SELL": ("pass", "S03 旁白说出「保温12小时」，S05 单手按下杯盖", ""),
                    "S-CRAFT": ("pass", "S04 杯身磨砂质感特写，侧光扫过", ""), "H-NUM1": ("pass", "00:09-00:12 画面字卡与旁白都是 12 小时", "")}},
    {"pick": "用45秒讲清楚什么是大模型Agent", "facts": {"duration_s": 47.5, "aspect": "9:16", "has_audio": True, "freeze": [(21.0, 25.5)],
                                              "avg_shot": 3.9, "static": ["S07"], "slop": ["S02「科技感」"]},
     "film_items": {"S-VO": ("fail", "00:30-00:36 旁白被背景音乐盖住，听不清「调用工具」", "视频生成"),
                    "S-ANALOGY": ("pass", "S04 用厨师看菜谱、拿锅铲比喻规划和调用工具", "")},
     "text_items": {"S-FACT": ("pass", "旁白里的三个要点都没有需求外的数字", ""),
                    "S-STRUCT": ("fail", "S01 没有钩子，直接进入定义", "剧本")}},
    {"pick": "做一个15秒的暖心短片", "facts": {"duration_s": 15.2, "aspect": "16:9", "has_audio": True, "freeze": [],
                                         "avg_shot": 2.5, "static": [], "slop": []},
     "film_items": {"S-ANIMAL": ("pass", "S01-S04 橘猫花色一致，尾巴摆动自然", ""),
                    "S-LAND": ("uncertain", "S05 彩虹出现时旁白结束，落点是否成立不确定", "")}},
]


def create_demo_samples(s: Session) -> dict:
    """A few clearly labelled demo runs so the pages show category-specific annotation before more real films exist.
    They never enter a formal dataset version (gate) and every page marks them 演示数据."""
    from . import posttrain
    av = posttrain._agent_version(s)
    made = []
    have = {_v6(e).get("demo_key") for e in s.scalars(select(Execution).where(Execution.context == CONTEXT))}
    for i, spec in enumerate(DEMO_SAMPLES):
        key = f"demo{i + 1}"
        if key in have:
            continue
        t = next((x for x in video_tasks(s, ("published",)) if x.prompt.startswith(spec["pick"])), None)
        if t is None:
            continue
        rb = rubric_of(s, t)
        e = Execution(id=new_id("exe"), task_id=t.id, agent_version_id=av.id, mode="mock", origin="v6-demo", status="completed",
                      input={"brief": t.prompt}, context=CONTEXT, execution_source="mock", media_mode="mock", cost_status="unknown",
                      output={"v6": {"demo": True, "data_kind": DEMO, "demo_key": key, "label_status": "pending", "rubric_id": rb.id,
                                     "title": f"演示样本 {i + 1}", "duration_s": spec["facts"]["duration_s"], "film": ""}})
        s.add(e)
        made.append(e.id)
    s.flush()
    return {"created": made}


# ====================================================================== B3 annotation funnel
def _ffmpeg_detect(path: Path) -> tuple[list, list]:
    """Black frames >= 1 s and frozen frames >= 3 s, on a 320 px decode (cheap enough for a 1-2 min film)."""
    p = subprocess.run([media.ffmpeg(), "-hide_banner", "-i", str(path), "-vf",
                        "scale=320:-2,blackdetect=d=1:pix_th=0.10,freezedetect=n=0.003:d=3", "-an", "-f", "null", "-"],
                       capture_output=True, creationflags=media.NOWIN, timeout=600)
    txt = p.stderr.decode("utf-8", "ignore")
    black = [(float(a), float(b)) for a, b in re.findall(r"black_start:(\d+(?:\.\d+)?) black_end:(\d+(?:\.\d+)?)", txt)]
    fs = [float(x) for x in re.findall(r"freeze_start: (\d+(?:\.\d+)?)", txt)]
    fe = [float(x) for x in re.findall(r"freeze_end: (\d+(?:\.\d+)?)", txt)]
    return black, list(zip(fs, fe))


def film_path(e: Execution) -> Path | None:
    v = _v6(e)
    if not v.get("project_id") or not v.get("film"):
        return None
    p = va_projects_dir() / v["project_id"] / v["film"]
    return p if p.exists() else None


def facts(s: Session, e: Execution) -> dict:
    """Everything layer 1 and the offline annotator need, gathered once and cached on the execution."""
    v = _v6(e)
    t = s.get(Task, e.task_id)
    want = ((t.expected_deliverables or {}).get("film") or {}) if t else {}
    if v.get("demo"):
        spec = next(x for i, x in enumerate(DEMO_SAMPLES) if f"demo{i + 1}" == v.get("demo_key"))
        fx = spec["facts"]
        n = max(3, int(fx["duration_s"] / fx["avg_shot"]))
        shots = [{"id": f"S{i + 1:02d}", "duration": fx["avg_shot"], "action": "演示镜头", "dialogue": "", "narration": ""} for i in range(n)]
        for sid in fx["static"]:
            for sh in shots:
                if sh["id"] == sid:
                    sh["duration"] = 5
        w, h = (1080, 1920) if fx["aspect"] == "9:16" else (1920, 1080)
        return {"film": {"exists": True, "simulated": True, "decodable": True, "duration_s": fx["duration_s"], "width": w, "height": h,
                         "has_audio": fx["has_audio"], "black": [], "freeze": fx["freeze"]},
                "target_duration": want.get("duration_s") or _duration_of(t.prompt if t else "") or fx["duration_s"],
                "aspect": want.get("aspect") or fx["aspect"], "shots": shots,
                "prompts": [f"演示提示词 {x}" for x in fx["slop"]] if fx["slop"] else [], "tool_errors": [], "completed": True,
                "tool_calls": 12, "dialogue_shots": 0, "silent_dialogue_segments": [], "demo": True}
    pid = v.get("project_id")
    d, p = load_va_project(pid)
    fp = film_path(e)
    film = {"exists": bool(fp)}
    cached = v.get("film_facts")
    if fp and cached and cached.get("size") == fp.stat().st_size:
        film = cached
    elif fp:
        info = media.probe(fp)
        ok, why = media.decodable(fp)
        black, freeze = _ffmpeg_detect(fp) if ok else ([], [])
        film = {"exists": True, "decodable": ok, "decode_error": "" if ok else why, "duration_s": info["duration_s"] or 0,
                "width": info["width"], "height": info["height"], "has_audio": info["has_audio"], "black": black, "freeze": freeze,
                "size": fp.stat().st_size}
        _set_v6(e, film_facts=film)
    shots = p.get("shots") or []
    segs = p.get("segments") or []
    by = {x["id"]: x for x in shots}
    tr = _traces(d)
    calls = {}
    for r in tr:
        if r.get("stage") == "video_call" and r.get("segment"):
            calls[r["segment"]] = r                     # the last call of a segment is the one in the film
    silent = [g["id"] for g in segs if any(by.get(x, {}).get("dialogue") for x in g.get("shot_ids") or [])
              and g["id"] in calls and calls[g["id"]].get("has_audio") is False]
    tool_errs = [f"{r.get('name')}: {str((r.get('result') or {}).get('error'))[:80]}" for r in tr
                 if r.get("stage") == "tool" and isinstance(r.get("result"), dict) and r["result"].get("error")]
    brief_nums = set(re.findall(r"\d+(?:\.\d+)?", p.get("brief") or ""))
    said = " ".join((x.get("narration") or "") + (x.get("dialogue") or "") for x in shots)
    return {"film": film, "target_duration": float((p.get("settings") or {}).get("target_duration") or want.get("duration_s") or 0),
            "aspect": (p.get("settings") or {}).get("aspect") or want.get("aspect") or "",
            "shots": [{k: x.get(k) for k in ("id", "segment", "offset", "duration", "action", "dialogue", "speaker", "narration",
                                             "characters", "shot_size", "start_state", "end_state", "action_count") if k in x} for x in shots],
            "prompts": [g.get("prompt") or "" for g in segs], "tool_errors": tool_errs,
            "completed": bool((p.get("output") or {}).get("video")), "tool_calls": sum(1 for r in tr if r.get("stage") == "tool"),
            "dialogue_shots": sum(1 for x in shots if x.get("dialogue")), "silent_dialogue_segments": silent,
            "segment_first_sizes": [by.get((g.get("shot_ids") or [""])[0], {}).get("shot_size") for g in segs],
            "script_scenes": len((p.get("script") or {}).get("scenes") or []),
            "unsupported_numbers": sorted({n for n in re.findall(r"\d+(?:\.\d+)?", said) if n not in brief_nums})[:6],
            "script": p.get("script"), "segments": [{k: g.get(k) for k in ("id", "scene", "duration", "shot_ids")} for g in segs],
            "demo": False}


def _context_text(fx: dict) -> str:
    sc = fx.get("script") or {}
    lines = [f"剧本：{json.dumps({k: sc.get(k) for k in ('title', 'logline', 'scenes')}, ensure_ascii=False)[:5000]}"]
    lines.append("分镜：" + "\n".join(f"{x['id']}（{x.get('segment')} +{x.get('offset')}s，{x.get('duration')}s，{x.get('shot_size')}）"
                                     f"{x.get('action')}｜台词：{x.get('dialogue') or '—'}｜旁白：{x.get('narration') or '—'}"
                                     for x in fx.get("shots") or [])[:6000])
    if fx.get("prompts"):
        lines.append("第一个片段的提示词：" + fx["prompts"][0][:2500])
    return "\n\n".join(lines)


def _film_ctx(fx: dict, start: float, end: float) -> str:
    seg_start, t = {}, 0.0
    for g in fx.get("segments") or []:
        seg_start[g["id"]] = t
        t += float(g.get("duration") or 0)
    out = []
    for x in fx.get("shots") or []:
        at = seg_start.get(x.get("segment"), 0) + float(x.get("offset") or 0)
        if start - 3 <= at <= end:
            out.append(f"{x['id']} {ank.ts(at)} {x.get('action', '')[:40]}")
    return "\n".join(out)


def _omni_slice(path: Path, start: float, dur: float) -> bytes:
    tmp = Path(tempfile.mkdtemp(prefix="v6slice_")) / "s.mp4"
    media.run(["-ss", f"{start:.2f}", "-t", f"{dur:.2f}", "-i", path, "-vf", "scale=-2:480", "-c:v", "libx264", "-preset", "veryfast",
               "-crf", "32", "-c:a", "aac", "-b:a", "64k", tmp])
    data = tmp.read_bytes()
    shutil.rmtree(tmp.parent, ignore_errors=True)
    return data


def _omni_call(prompt: str, clip: bytes, timeout: float = 180, *, images=()) -> dict | list:
    body = {"model": OMNI_MODEL, "stream": True, "stream_options": {"include_usage": True}, "modalities": ["text"], "messages": [{"role": "user", "content": [
        {"type": "video_url", "video_url": {"url": "data:;base64," + base64.b64encode(clip).decode()}},
        *[{"type":"image_url","image_url":{"url":url}} for url in images],
        {"type": "text", "text": prompt}]}]}
    text = []
    with requests.post(f"{config.DASHSCOPE_BASE}/compatible-mode/v1/chat/completions", json=body, stream=True, timeout=timeout,
                       headers={"Authorization": f"Bearer {config.dashscope_key()}", "Content-Type": "application/json"}) as r:
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
        for line in r.iter_lines(decode_unicode=True):
            if not line or not line.startswith("data:"):
                continue
            pl = line[5:].strip()
            if pl == "[DONE]":
                break
            try:
                packet = json.loads(pl)
                if packet.get("usage"):
                    llm.report_usage(OMNI_MODEL, packet["usage"])
                for ch in packet.get("choices") or []:
                    if (ch.get("delta") or {}).get("content"):
                        text.append(ch["delta"]["content"])
            except ValueError:
                continue
    return llm.parse_json("".join(text))


def _norm_item(code: str, x: dict, source: str) -> dict:
    v = str(x.get("verdict") or "uncertain").lower()
    v = v if v in ("pass", "fail", "uncertain") else "uncertain"
    st = str(x.get("failure_stage") or "")
    st = st if st in ank.STAGES else ""
    return ank.res(code, v, str(x.get("reason") or "")[:300], stage=st, evidence=[str(e) for e in (x.get("evidence") or [])][:6],
                   conf=min(1.0, max(0.0, float(x.get("confidence") or 0.5))), source=source)


def attribute_refs(project, result):
    if result.get("verdict") != "fail":
        return
    evidence = " ".join(map(str, result.get("evidence") or []))
    times = [60 * int(m) + int(s) for m, s in re.findall(r"(\d+):(\d+)", evidence)]
    shots = {sh["id"]: sh for sh in project.get("shots", [])}
    start = 0
    for seg in project.get("segments", []):
        end = start + float(seg.get("duration") or 0)
        ids = seg.get("shot_ids") or []
        hit = any(start <= t < end for t in times) or seg["id"] in evidence
        start = end
        refs = seg.get("sent_refs", seg.get("refs"))
        if refs is None:
            continue
        for sid in ids:
            if not hit and sid not in evidence:
                continue
            sh = shots.get(sid, {})
            text = " ".join(str(sh.get(k) or "") for k in ("action","dialogue","narration","start_state","end_state","prop_states"))
            for a in project.get("anchors", []):
                name = a.get("name")
                if name and name in text and a["id"] not in refs and name in (result.get("reason","") + evidence):
                    result.update(failure_stage="片段提示词", failure_owner="agent",
                                  reason=f"{seg['id']} 提到{name}但没有附 @{name} 参考图。"+result["reason"])
                    return


def annotate(s: Session, e: Execution, mode: str = "auto", *, reuse: Annotation | None = None) -> dict:
    """Layers 1 and 2 of the funnel; writes one Annotation. Layer 3 (review) is arbitrate()."""
    v = _v6(e)
    rb = s.get(Rubric, v.get("rubric_id")) if v.get("rubric_id") else None
    t = s.get(Task, e.task_id)
    if rb is None:
        rb = rubric_of(s, t)
        _set_v6(e, rubric_id=rb.id)
    rows = rubric_rows(s, rb)
    fx = facts(s, e)
    cat = task_category(t)
    results: dict[str, dict] = {}
    # layer 1: deterministic rules
    for r in rows:
        x = ank.layer1(r, fx)
        if x:
            results[r["code"]] = x
    board = ank.board_fields(fx)
    use = models_on(mode) and not fx.get("demo")
    spec = next((x for i, x in enumerate(DEMO_SAMPLES) if f"demo{i + 1}" == v.get("demo_key")), None) if fx.get("demo") else None
    # layer 2: text items -> qwen4-max, film items -> qwen3.8-omni-flash, per modality
    text_rows = [r for r in rows if r["verification"] == "llm:text"]
    film_rows = [r for r in rows if r["verification"] == "omni:film"]
    calls = []
    saved_slices = []
    if reuse is not None:
        if not use or reuse.execution_id != e.id or reuse.rubric_id != rb.id:
            raise ValueError("切片复用要求相同的执行和评分标准")
        saved_slices = [c for c in reuse.stage_verdicts["calls"] if c["model"] == OMNI_MODEL]
        for row in reuse.results:
            if row.get("verification") == "llm:text" and row["source"] == TEXT_MODEL:
                results[row["code"]] = dict(row)
        if any(r["code"] not in results for r in text_rows):
            raise ValueError("文本项未完成，无法只补切片")
        calls.append({"model": TEXT_MODEL, "items": len(text_rows), "reused": reuse.id})
    if text_rows:
        if use and reuse is None:
            try:
                system, user = ank.text_messages(text_rows, rubric_focus(rb, cat), _context_text(fx))
                data = llm.chat_json(system, user, model=TEXT_MODEL)
                got = {str(i.get("code")): i for i in _items(data)}
                for r in text_rows:
                    if r["code"] not in got:
                        calls.append({"model": TEXT_MODEL, "error": "缺少评分项 " + r["code"]})
                        continue
                    results[r["code"]] = _norm_item(r["code"], got[r["code"]], TEXT_MODEL)
                calls.append({"model": TEXT_MODEL, "items": len(text_rows)})
            except Exception as err:  # noqa: BLE001
                calls.append({"model": TEXT_MODEL, "error": str(err)[:200]})
        for r in text_rows:
            if r["code"] not in results:
                if spec and r["code"] in (spec.get("text_items") or {}):
                    vv, why, st = spec["text_items"][r["code"]]
                    results[r["code"]] = ank.res(r["code"], vv, f"{DEMO}：{why}", stage=st, evidence=re.findall(r"S\d\d", why), conf=0.8, source="demo")
                else:
                    results[r["code"]] = ank.offline(r, fx)
    if film_rows:
        fp = film_path(e)
        if use and fp:
            dur = float(fx["film"].get("duration_s") or 0)
            n = max(1, int(-(-dur // ank.SLICE_S)))
            if reuse is not None and len(saved_slices) != n:
                raise ValueError("原标注的切片数量不一致")
            parts: dict[str, list] = {r["code"]: [] for r in film_rows}
            for k in range(n):
                st0 = k * dur / n
                try:
                    cached = saved_slices[k] if saved_slices else None
                    if cached and not cached.get("error"):
                        got = cached["items"]
                    else:
                        prompt = ank.film_prompt(film_rows, rubric_focus(rb, cat), st0, st0 + dur / n, _film_ctx(fx, st0, st0 + dur / n))
                        if cached:
                            prompt += "\n仅输出合法 JSON。字符串内引用对白使用中文引号，避免未转义的英文双引号。"
                        data = _omni_call(prompt, _omni_slice(fp, st0, dur / n))
                        got = {str(i.get("code")): i for i in _items(data)}
                    for r in film_rows:
                        if r["code"] in got:
                            parts[r["code"]].append(got[r["code"]])
                    calls.append({"model": OMNI_MODEL, "slice": f"{ank.ts(st0)}-{ank.ts(st0 + dur / n)}", "items": got})
                    if cached:
                        calls[-1]["retried" if cached.get("error") else "reused"] = reuse.id
                    if parts.keys() - got.keys():
                        calls[-1]["error"] = "缺少评分项 " + ",".join(sorted(parts.keys() - got.keys()))
                except Exception as err:  # noqa: BLE001
                    calls.append({"model": OMNI_MODEL, "slice": f"{ank.ts(st0)}", "error": str(err)[:200]})
            for r in film_rows:
                if parts[r["code"]]:
                    pieces = [_norm_item(r["code"], x, OMNI_MODEL) for x in parts[r["code"]]]
                    if len(pieces) < n:
                        pieces.append(ank.res(r["code"], "uncertain", "切片结果不完整", stage="", conf=0.3, source="offline"))
                    results[r["code"]] = ank.merge_slices(r["code"], pieces, r["aggregate"])
        for r in film_rows:
            if r["code"] not in results:
                if spec and r["code"] in spec["film_items"]:
                    vv, why, st = spec["film_items"][r["code"]]
                    results[r["code"]] = ank.res(r["code"], vv, f"{DEMO}：{why}", stage=st,
                                                 evidence=re.findall(r"S\d\d|\d\d:\d\d-\d\d:\d\d", why), conf=0.8 if vv != "uncertain" else 0.5,
                                                 source="demo")
                else:
                    results[r["code"]] = ank.offline(r, fx)
    if not fx.get("demo") and v.get("project_id"):
        project = load_va_project(v["project_id"])[1]
        for row in film_rows:
            key = row["code"]
            attribute_refs(project, results[key])
            if use and not reuse and os.getenv("PDSA_COMPARE_REFS")=="1" and ref_compare.eligible(results[key]):
                try:
                    results[key] = ref_compare.compare(load_va_project(v["project_id"])[0],project,results[key],
                                                       film_path(e),_omni_call,_omni_slice)
                except Exception as err:
                    results[key]["reference_warning"] = str(err)[:120]
    summary = ank.combine(rows, results)
    if board["ok"] is False:
        summary["review_reasons"].append(f"分镜字段：{board['reason']}")
        summary["needs_review"] = True
    _set_v6(e, review_id=None, review_kind=None)
    ann = Annotation(id=new_id("ann"), execution_id=e.id, rubric_id=rb.id, judge=FUNNEL_JUDGE,
                     judge_version=f"{FUNNEL_VERSION}+{ank.SKILL_VERSION}+{rbk.SKILL_VERSION}" + (f"+{TEXT_MODEL}+{OMNI_MODEL}" if use else "+offline"),
                     scoring_version=SCORING_V6, results=[{**results[r["code"]], "title": r["description"], "type": r["type"],
                                                                 "weight": r["weight"], "verification": r["verification"],
                                                                 "evaluation_scope": r["evaluation_scope"], "group": r["group"]}
                                                                for r in rows if r["code"] in results],
                     weighted_score=summary["reward"], hard_pass=summary["hard_pass"], success=summary["verdict"] == "pass",
                     verdict="needs_review" if summary["needs_review"] else summary["verdict"],
                     failure_category=summary["failure_stage"], failure_reason="；".join(results.get(c, {}).get("reason", f"{c} 缺少判定") for c in summary["hard_fail"])[:500],
                     confidence=summary["confidence"], review_reasons=summary["review_reasons"],
                     stage_verdicts={"layer1": {c: results[c]["verdict"] for c in results if results[c]["layer"] == 1}, "board": board,
                                     "calls": calls, "models": use, "data_kind": DEMO if fx.get("demo") else REAL,
                                     "film": {k: fx["film"].get(k) for k in ("duration_s", "width", "height", "has_audio", "black", "freeze", "simulated")}})
    s.add(ann)
    _set_v6(e, label_status="needs_review" if summary["needs_review"] else "annotated", annotation_id=ann.id,
            annotated_at=time.time(), reward=summary["reward"], score=summary["score"], verdict=summary["verdict"])
    s.flush()
    if summary["needs_review"]:
        s.add(ReviewItem(id=new_id("rvi"), execution_id=e.id, annotation_id=ann.id, reasons=summary["review_reasons"], priority=1,
                         status="open"))
        s.flush()
    return {"annotation_id": ann.id, **summary, "models": use}


def review_decision(data, rows=None, results=None):
    """Only accept an unambiguous whole-film decision, never infer a verdict from a single issue."""
    # A changes-only array is an item-level review. Apply the existing hard gate and weights.
    changes = data if isinstance(data, list) else data.get("changes") if isinstance(data, dict) and not data.get("decision") else None
    if rows and results and isinstance(changes, list) and changes and all(
            isinstance(x, dict) and isinstance(x.get("code"), str) and x["code"] in results
            and x.get("from") == results[x["code"]]["verdict"] and x.get("to") in ("pass","fail","uncertain")
            and isinstance(x.get("why"), str) and x["why"].strip() for x in changes):
        if len({x["code"] for x in changes}) != len(changes):
            raise ValueError("复核返回重复评分项")
        after = {c:dict(x) for c,x in results.items()}
        for x in changes:
            after[x["code"]].update(verdict=x["to"], score={"pass":1.0,"fail":0.0,"uncertain":0.5}[x["to"]])
        final = ank.combine(rows, after)
        return dict(decision="overturn" if any(x["from"]!=x["to"] for x in changes) else "accept",
                    changes=changes, final_verdict=final["verdict"],
                    reason=f"模型返回逐项复核清单，按原硬性门槛及权重重算为 {final['score']} 分。" +
                           "；".join(x["why"] for x in changes))
    options = _items(data) if isinstance(data, list) else []
    if isinstance(data, dict):
        options = [data, data.get("result"), data.get("summary"), data.get("final")]
        if data.get("items") or data.get("results"):
            options.extend(_items(data))
    finals = [x for x in options if isinstance(x, dict)
              and x.get("decision") in ("accept", "overturn") and x.get("final_verdict") in ("pass", "fail")]
    if len(finals) != 1:
        raise ValueError("仲裁缺少唯一有效的整片 decision 和 final_verdict")
    return finals[0]


def arbitrate(s: Session, e: Execution, mode: str = "auto", *, saved_reply=None) -> dict:
    """Layer 3: review_arbiter decides every open review item (labelled AI 复核). A human review later always wins."""
    v = _v6(e)
    ann = s.get(Annotation, v.get("annotation_id")) if v.get("annotation_id") else None
    if ann is None:
        raise ValueError("还没有标注")
    rows = rubric_rows(s, s.get(Rubric, ann.rubric_id))
    results = {x["code"]: x for x in ann.results}
    summary = ank.combine(rows, results)
    summary["review_reasons"] = list(ann.review_reasons or [])
    t = s.get(Task, e.task_id)
    out = None
    fallback = "离线模式或演示样本"
    if (saved_reply is not None or models_on(mode)) and not _v6(e).get("demo"):
        try:
            system, user = arb.messages(t.prompt, rows, results, summary)
            d = saved_reply if saved_reply is not None else llm.chat_json(system, user, model=TEXT_MODEL)
            d = review_decision(d, rows, results)
            fallback = ""
            out = {"decision": d["decision"], "final_verdict": d["final_verdict"],
                   "changes": [c for c in d.get("changes") or [] if isinstance(c, dict) and c.get("code") in results],
                   "reason": str(d.get("reason") or "")[:500], "confidence": float(d.get("confidence") or 0.7), "source": TEXT_MODEL}
        except Exception as err:  # noqa: BLE001
            out = None
            fallback = str(err)[:200] or type(err).__name__
            summary["review_reasons"].append(f"模型仲裁失败，改用离线仲裁：{str(err)[:80]}")
    if out is None:
        out = arb.offline(rows, results, summary)
        if fallback != "离线模式或演示样本":
            out["reason"] = out["reason"].replace("未调用模型", "模型仲裁失败")
    # A whole-film model label cannot override a missing or failed hard criterion.
    final = ank.reward_summary(rows, ank.reviewed_items(results, out["changes"]))
    out.update(final_verdict=final["verdict"], reward=final["reward"], score=final["score"])
    out.update(source="offline" if fallback else TEXT_MODEL, fallback_reason=fallback)
    hr = HumanReview(id=new_id("hr"), execution_id=e.id, annotation_id=ann.id, reviewer=arb.REVIEWER + f"（{arb.SKILL_VERSION}）",
                     decision="confirm" if out["decision"] == "accept" else "override", overrides={k: out[k] for k in ("changes", "source", "fallback_reason")},
                     final_success=out["final_verdict"] == "pass", final_score=out["reward"],
                     final_failure_category=ann.failure_category, notes=out["reason"])
    s.add(hr)
    for it in s.scalars(select(ReviewItem).where(ReviewItem.execution_id == e.id, ReviewItem.status == "open")):
        it.status = "closed"
    _set_v6(e, label_status="reviewed", review_id=hr.id, reviewed_at=time.time(), verdict=out["final_verdict"],
            score=out["score"], reward=out["reward"], review_kind="AI 复核")
    s.flush()
    return {"review_id": hr.id, **out}


def label(s: Session, e: Execution, mode: str = "auto") -> dict:
    """The whole funnel for one execution: annotate, then AI review when the funnel asks for it."""
    a = annotate(s, e, mode)
    r = arbitrate(s, e, mode) if a["needs_review"] else None
    if r is None:
        _set_v6(e, label_status="reviewed", review_kind="无需复核")
    return {"annotation": a, "review": r}


# ====================================================================== views for 任务执行 / 数据标注
def annotation_scores(s, ann, review=None):
    """Recompute from item evidence without mutating historical annotations."""
    rows = rubric_rows(s, s.get(Rubric, ann.rubric_id))
    items = {x["code"]: x for x in ann.results}
    before = ank.reward_summary(rows, items)
    if review:
        if review.annotation_id != ann.id or review.execution_id != ann.execution_id:
            raise ValueError("复核与原标注不匹配")
        items = ank.reviewed_items(items, review.changes)
    return before, ank.reward_summary(rows, items), items


def scored_run(s, e):
    v = _v6(e)
    ann = s.get(Annotation, v["annotation_id"]) if v.get("annotation_id") else None
    if ann and ann.results:
        hr = s.get(HumanReview, v["review_id"]) if v.get("review_id") else None
        _, final, _ = annotation_scores(s, ann, hr)
        v.update(final)
    return v


def _exec_row(s: Session, e: Execution) -> dict:
    v = scored_run(s,e)
    t = s.get(Task, e.task_id)
    c = task_category(t) if t else {}
    return {**{k:v.get(k) for k in ("cost_warning","estimated_cny","cost_deviation","rollout_index","rollout_group_id","resolution","environment_version")}, "id": e.id, "task_id": e.task_id, "task": t.prompt[:80] if t else "", "title": (v.get("title") or "") if (v.get("demo") or t is None) else display_title(t),   # V6.2: one readable name; demo samples keep theirs
            "data_kind": v.get("data_kind") or (DEMO if v.get("demo") else REAL), "demo": bool(v.get("demo")),
            "label_status": v.get("label_status"), "verdict": v.get("verdict"), "score": v.get("score"), "reward": v.get("reward"),
            "review_kind": v.get("review_kind"), "cost_cny": v.get("cost_cny"), "latency_s": e.latency_s,
            "duration_s": v.get("duration_s"), "segments": v.get("segments"), "shots": v.get("shots"),
            "project_id": v.get("project_id"), "has_film": bool(film_path(e)), "media_mode": e.media_mode,
            "excluded": v.get("excluded") or excluded_map().get(v.get("project_id") or "") or "",
            "main_dim_zh": tx.dim_name(tx.sub(c["main_sub"])["dim"]) if tx.is_leaf(c.get("main_sub") or "") else "",
            "main_sub_zh": tx.sub(c["main_sub"])["name"] if tx.is_leaf(c.get("main_sub") or "") else "",
            "form_zh": tx.form_name(c["form"]) if c.get("form") else "",
            "created_at": e.created_at}


def executions(s: Session) -> list[dict]:
    return [_exec_row(s, e) for e in s.scalars(select(Execution).where(Execution.context == CONTEXT).order_by(Execution.created_at))]


def execution_detail(s: Session, exe_id: str) -> dict:
    e = s.get(Execution, exe_id)
    if e is None or e.context != CONTEXT:
        raise KeyError(exe_id)
    v = _v6(e)
    ev = [{"seq": x.seq, "ts": x.ts, "stage": x.stage, "kind": x.kind, "message": x.message,
           "prompt": (x.data or {}).get("prompt", "")[:1500]} for x in s.scalars(select(ExecutionEvent).where(ExecutionEvent.execution_id == e.id).order_by(ExecutionEvent.seq))]
    tc = [{"seq": x.seq, "name": x.name, "status": x.status, "latency_s": x.latency_s} for x in
          s.scalars(select(ToolCall).where(ToolCall.execution_id == e.id).order_by(ToolCall.seq))]
    ann = s.get(Annotation, v["annotation_id"]) if v.get("annotation_id") else None
    hr = s.get(HumanReview, v["review_id"]) if v.get("review_id") else None
    checked = ref_compare.cached(v.get("project_id"),ann.results) if ann else []
    if ann:
        first, final, _ = annotation_scores(s, ann, hr)
    else:
        hr = None
    return {**_exec_row(s, e), "online": models_on(), "events": ev, "tool_calls": tc, "film_url": f"/api/line/film/{e.id}" if film_path(e) else "",
            "annotation": None if ann is None else {"id": ann.id, "results": checked, **first, "scoring_version": SCORING_V6,
                                                    "original_scoring_version": ann.scoring_version, "review_reasons": ann.review_reasons,
                                                    "failure_stage": next((x["failure_stage"] for x in checked if x.get("reference_check")),ann.failure_category), "confidence": ann.confidence,
                                                    "judge_version": ann.judge_version, "layer1": (ann.stage_verdicts or {}).get("layer1"),
                                                    "board": (ann.stage_verdicts or {}).get("board"), "calls": (ann.stage_verdicts or {}).get("calls"),
                                                    "film": (ann.stage_verdicts or {}).get("film"), "models": (ann.stage_verdicts or {}).get("models")},
            "review": None if hr is None else {"id": hr.id, "reviewer": hr.reviewer, "decision": hr.decision, **(hr.overrides if isinstance(hr.overrides, dict) else {"changes": hr.overrides}),
                                               "final_success": final["hard_pass"], "final_score": final["score"], "reward": final["reward"], "reason": hr.notes},
            "gate": gate(s, e)}


def attribution(s: Session) -> dict:
    """Failure attribution over all v6 annotations: by stage and by owner (Agent workflow vs base model), real and demo apart."""
    out = {REAL: {"stages": {}, "owners": {}, "items": []}, DEMO: {"stages": {}, "owners": {}, "items": []}}
    for e in s.scalars(select(Execution).where(Execution.context == CONTEXT)):
        v = _v6(e)
        ann = s.get(Annotation, v["annotation_id"]) if v.get("annotation_id") else None
        if not ann:
            continue
        bucket = out[DEMO if v.get("demo") else REAL]
        for x in ref_compare.cached(v.get("project_id"),ann.results):
            if x.get("verdict") == "fail" and x.get("failure_stage"):
                bucket["stages"][x["failure_stage"]] = bucket["stages"].get(x["failure_stage"], 0) + 1
                o = {"agent": "Agent 流程", "model": "底层模型"}.get(x.get("failure_owner"), "其他")
                bucket["owners"][o] = bucket["owners"].get(o, 0) + 1
                bucket["items"].append({"execution_id": e.id, "title": v.get("title"), "code": x["code"], "title_item": x.get("title"),
                                        "stage": x["failure_stage"], "owner": o, "reason": x["reason"], "evidence": x.get("evidence")})
    return out


# ====================================================================== gate and the formal dataset version
EXCLUDED_FILE = "v6_excluded.json"      # {video agent project id: reason}: films kept out of every new formal version


def excluded_map() -> dict:
    try:
        return json.loads((config.DATA_DIR / EXCLUDED_FILE).read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}


def exclude_project(s: Session, pid: str, reason: str) -> dict:
    """Keep a film out of new formal dataset versions (old versions stay as they are). The run stays visible, labelled 已排除."""
    m = excluded_map()
    m[pid] = reason
    (config.DATA_DIR / EXCLUDED_FILE).write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
    hit = [e for e in s.scalars(select(Execution).where(Execution.context == CONTEXT)) if _v6(e).get("project_id") == pid]
    for e in hit:
        _set_v6(e, excluded=reason)
    s.flush()
    return {"project_id": pid, "reason": reason, "executions": [e.id for e in hit]}


def model_labelled(s: Session, e: Execution) -> bool:
    """True when the run's current annotation came from the models (not the offline annotator)."""
    a = s.get(Annotation, _v6(e).get("annotation_id")) if _v6(e).get("annotation_id") else None
    return bool(a and (a.stage_verdicts or {}).get("models"))


def gate(s: Session, e: Execution) -> dict:
    v = _v6(e)
    if v.get("demo"):
        return {"ok": False, "reason": "演示数据不能进入正式数据集"}
    why = v.get("excluded") or excluded_map().get(v.get("project_id") or "")
    if why:
        return {"ok": False, "reason": f"已排除：{why}"}
    if e.media_mode != "real" or not film_path(e):
        return {"ok": False, "reason": "没有真实成片"}
    if not v.get("annotation_id"):
        return {"ok": False, "reason": "还没有完成标注"}
    if v.get("label_status") != "reviewed":
        return {"ok": False, "reason": "标注进入了复核队列，复核还没有完成"}
    v = scored_run(s, e)
    return {"ok": True, "reason": f"已标注、{v.get('review_kind') or '已复核'}，结论 {v.get('verdict')}"}


def build_version(s: Session, note: str = "", *, source_splits: dict | None = None) -> dict:
    """A new formal dataset version holding every v6 execution that passes the gate; the rest are listed with the reason."""
    ds = s.scalar(select(Dataset).where(Dataset.name == DATASET_NAME))
    if ds is None:
        ds = Dataset(id=new_id("ds"), name=DATASET_NAME, purpose="V6 真实成片 + 任务专属评分标准的后训练数据（产品优化方案 B3）",
                     domain_id="video_agent", dataset_tier="release")
        s.add(ds)
        s.flush()
    included, blocked = [], []
    for e in s.scalars(select(Execution).where(Execution.context == CONTEXT).order_by(Execution.created_at)):
        if source_splits is not None and e.id not in source_splits:
            continue
        g = gate(s, e)
        (included if g["ok"] else blocked).append((e, g))
    if source_splits is not None and len(included) != len(source_splits):
        raise ValueError("重标集未全部通过入集门禁")
    if not included:
        return {"created": False, "reason": "没有通过门禁的样本", "blocked": [{"execution_id": e.id, "reason": g["reason"]} for e, g in blocked]}
    n = (s.scalar(select(func.max(DatasetVersion.version)).where(DatasetVersion.dataset_id == ds.id)) or 0) + 1
    from .dataset import split_for
    ver = DatasetVersion(id=new_id("dv"), dataset_id=ds.id, version=n, status="published", split_policy="split-v2",
                         rubric_version=rubric_header(s, [_v6(e).get("rubric_id") for e, _ in included]), sample_count=len(included),
                         changelog=note or f"V6 正式版本 v{n}：{len(included)} 条真实成片样本（标注 {ank.SKILL_VERSION}、复核 {arb.SKILL_VERSION}）",
                         checks={"gate": "标注和复核完成、真实成片、非演示数据、未被排除", "blocked": len(blocked)})
    s.add(ver)
    s.flush()
    for e, _g in included:
        v = scored_run(s, e)
        t = s.get(Task, e.task_id)
        s.add(DatasetSample(id=new_id("dsm"), version_id=ver.id, task_id=e.task_id, split=source_splits[e.id] if source_splits is not None else split_for(t.group_key),
                            sample_type="reference" if v.get("verdict") == "pass" else "negative", reference_execution_id=e.id,
                            rubric_id=v.get("rubric_id"), labels={"verdict": v.get("verdict"), "score": v.get("score"),
                                                                 "review": v.get("review_kind"), "annotation_id": v.get("annotation_id"),
                                                                 "review_id": v.get("review_id"), "reward": v.get("reward"),
                                                                 "scoring_version": SCORING_V6}))
    s.flush()
    return {"created": True, "dataset_id": ds.id, "version_id": ver.id, "version": n, "included": [e.id for e, _ in included],
            "blocked": [{"execution_id": e.id, "title": _v6(e).get("title"), "reason": g["reason"]} for e, g in blocked]}


def rubric_header(s, ids):
    names = sorted(set(s.scalars(select(Rubric.generator).where(Rubric.id.in_(ids)))))
    return names[0] if len(names) == 1 else "混合" if names else "未知"


def versions(s: Session) -> list[dict]:
    ds = s.scalar(select(Dataset).where(Dataset.name == DATASET_NAME))
    if ds is None:
        return []
    out = []
    for v in s.scalars(select(DatasetVersion).where(DatasetVersion.dataset_id == ds.id).order_by(DatasetVersion.version.desc())):
        samples = list(s.scalars(select(DatasetSample).where(DatasetSample.version_id == v.id)))
        out.append({"id": v.id, "version": v.version, "status": v.status, "changelog": v.changelog, "created_at": v.created_at,
                    "rubric_version": rubric_header(s, [x.rubric_id for x in samples]), "checks": v.checks,
                    "samples": [{"id": "***" + x.id[-4:], "task_id": None, "split": "hidden"} if x.split == "hidden" else {"id": x.id, "task_id": x.task_id, "split": x.split, "type": x.sample_type,
                                 "execution_id": x.reference_execution_id, "rubric_id": x.rubric_id, "labels": x.labels,
                                 "task": (s.get(Task, x.task_id).prompt[:60] if s.get(Task, x.task_id) else "")} for x in samples]})
    return out


# ====================================================================== overview
def overview(s: Session) -> dict:
    ex = list(s.scalars(select(Execution).where(Execution.context == CONTEXT)))
    real = [e for e in ex if not _v6(e).get("demo")]
    demo = [e for e in ex if _v6(e).get("demo")]
    vers = versions(s)
    cov = coverage(s)
    from . import pdsa
    return {"pdsa":pdsa.overview(s),"tasks": {"published": sum(r["published"] for r in cov["rows"]), "draft": sum(r["draft"] for r in cov["rows"]),
                      "gaps": len(cov["gaps"]), "covered":sum(r["published"]>0 for r in cov["rows"]), "subclasses": len(cov["rows"])},
            "runs": {"real": len(real), "real_films": sum(1 for e in real if film_path(e)), "demo": len(demo),
                     "spent_cny": round(sum(float(_v6(e).get("cost_cny") or 0) for e in real), 2)},
            "labels": {"candidates": len(candidates(s)), "annotated": sum(1 for e in ex if _v6(e).get("annotation_id")),
                       "reviewed": sum(1 for e in ex if _v6(e).get("label_status") == "reviewed"),
                       "pending": sum(1 for e in ex if _v6(e).get("label_status") in ("pending", None)),
                       "needs_review": sum(1 for e in ex if _v6(e).get("label_status") == "needs_review")},
            "dataset": vers[0] if vers else None, "skills": skills.info(),
            "harbor": (_HARBOR_LAST or {}).get("summary"), "rule": "真实数据与演示数据分开统计；演示数据不进入正式数据集"}


_HARBOR_LAST: dict = {}


def demo_evidence(s: Session) -> dict:
    """Ids of real records for the guided demo (S11): every step opens an existing record, or null (the page's default)."""
    ex = list(s.scalars(select(Execution).where(Execution.context == CONTEXT).order_by(Execution.created_at)))
    real = [e for e in ex if not _v6(e).get("demo")]
    reviewed = next((e for e in real if _v6(e).get("review_kind") == "AI 复核"), None) or (real[0] if real else None)
    dims = {}
    for e in real:
        t = s.get(Task, e.task_id)
        c = task_category(t) if t else {}
        dims.setdefault(c.get("main_dim"), e.task_id)
    tasks = list(dims.values())
    vers = versions(s)
    cov = coverage(s)
    return {"real_execution_id": real[0].id if real else None, "reviewed_execution_id": reviewed.id if reviewed else None,
            "real_task_id": tasks[0] if tasks else None, "compare_task_id": tasks[1] if len(tasks) > 1 else None,
            "dataset_version_id": vers[0]["id"] if vers else None, "gap_sub": cov["gaps"][0]["id"] if cov["gaps"] else None,
            "real_runs": len(real), "demo_runs": len(ex) - len(real)}
