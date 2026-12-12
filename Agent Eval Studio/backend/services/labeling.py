"""Data labeling workspace (2026-12-08): structured labels on tasks, gold references and stage outputs.

AI pre-labels are read from data that already exists (the task's category and difficulty, the requirement parser's
ambiguities, the reference execution's verdict, each annotation's stage verdicts and evidence), so pre-labeling costs
nothing. A person confirms or corrects; every label is a new row (append-only), the latest human row wins.

Platform rules kept: hidden test tasks never enter a labeling queue (they are reviewed only through hidden review,
with an access log); a frozen or published dataset version is never changed - labels flow back only by creating a
new draft version (apply_to_new_version). Rendered-film quality is advisory and never part of the workflow score."""
from __future__ import annotations

import csv
import io
import time
from collections import Counter, defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.ids import new_id
from ..models import (Annotation, BenchmarkRun, Dataset, DatasetSample, DatasetVersion, EvaluationResult, Execution,
                      Label, LabelQueue, Requirement, Task)
from . import annotation, subsets, visibility

TARGETS = ("task", "reference", "stage")
STAGES = ("script", "anchors", "storyboard", "prompts")
FIELDS = {
    "task": [("difficulty", "choice:easy,medium,hard"), ("keep", "choice:yes,no"),
             ("ambiguous", "choice:no,yes")],
    "reference": [("gold_ok", "choice:pass,fail")],
    "stage": [("verdict", "choice:pass,fail,na"), ("score", "choice:1,2,3,4,5")],
}
RELEASE = subsets.SUBSETS[subsets.CORE]["dataset_version_id"]


# ------------------------------------------------------------------ queues
def ensure_default_queues(s: Session) -> None:
    from ..models import Dataset
    from .v6line import DATASET_NAME
    latest = s.scalar(select(DatasetVersion).join(Dataset, Dataset.id == DatasetVersion.dataset_id)
                      .where(Dataset.name == DATASET_NAME, DatasetVersion.status == "published")
                      .order_by(DatasetVersion.version.desc()).limit(1))
    if latest:
        for kind in ("task","reference"):
            key = f"v6-{kind}-{latest.id}"
            if not s.get(LabelQueue, key):
                s.add(LabelQueue(id=key, name=f"{DATASET_NAME} · v{latest.version}", target_type=kind,
                                 filter={"dataset_version_id": latest.id}, created_by="system", builtin=True))
        s.flush()
    if s.scalar(select(LabelQueue.id).where(LabelQueue.builtin.is_(True), ~LabelQueue.id.like("v6-%")).limit(1)):
        return
    has_release = s.get(DatasetVersion, RELEASE) is not None
    core_run = _latest_core_run(s)
    defs = []
    if has_release:
        defs += [("Core-14 tasks", "task", {"dataset_version_id": RELEASE, "subset": subsets.CORE}),
                 ("Release v1 tasks (dev + val)", "task", {"dataset_version_id": RELEASE}),
                 ("Release v1 gold references", "reference", {"dataset_version_id": RELEASE})]
    if core_run:
        defs.append(("Stage quality · latest Core-14 run", "stage", {"run_id": core_run, "stages": list(STAGES)}))
    for name, tt, flt in defs:
        s.add(LabelQueue(id=new_id("lq"), name=name, target_type=tt, filter=flt, created_by="system", builtin=True))
    s.flush()


def annotation_final(s: Session, eid: str):
    from . import annotation
    return annotation.final_verdict(s, eid)


def _latest_core_run(s: Session) -> str | None:
    runs = [r for r in s.scalars(select(BenchmarkRun).where(BenchmarkRun.status == "done").order_by(BenchmarkRun.created_at))
            if (r.config or {}).get("subset") == subsets.CORE and not (r.config or {}).get("derived_from")
            and "mock" not in ((r.execution_source_summary or {}).get("sources") or {})]
    return runs[-1].id if runs else None


def queues(s: Session) -> list[dict]:
    ensure_default_queues(s)
    out = []
    for q in s.scalars(select(LabelQueue).order_by(LabelQueue.builtin.desc(), LabelQueue.created_at)):
        its = items(s, q.id)
        st = Counter(i["state"] for i in its)
        out.append({**q.to_dict(), "total": len(its), "pending": st["pending"], "done": st["done"], "disputed": st["disputed"], "seeded": st["seeded"],
                    "fields": FIELDS[q.target_type]})
    return out


def create_queue(s: Session, name: str, target_type: str, flt: dict, who: str) -> LabelQueue:
    if target_type not in TARGETS:
        raise ValueError(f"target_type must be one of {', '.join(TARGETS)}")
    q = LabelQueue(id=new_id("lq"), name=name or target_type, target_type=target_type, filter=flt or {}, created_by=who)
    s.add(q)
    s.flush()
    return q


# ------------------------------------------------------------------ items
def _samples(s: Session, flt: dict) -> list[DatasetSample]:
    vid = flt.get("dataset_version_id") or RELEASE
    rows = list(s.scalars(select(DatasetSample).where(DatasetSample.version_id == vid)))
    if flt.get("subset") in subsets.SUBSETS:
        keep = set(subsets.SUBSETS[flt["subset"]]["task_ids"])
        rows = [x for x in rows if x.task_id in keep]
    hidden = visibility.hidden_task_ids(s)
    return [x for x in rows if x.split != "hidden" and x.task_id not in hidden]


def _latest_ann(s: Session, eid: str) -> Annotation | None:
    anns = annotation.annotations(s, eid)
    return anns[-1] if anns else None


def _ai_task(s: Session, t: Task) -> tuple[dict, str]:
    req = s.get(Requirement, t.requirement_id) if t.requirement_id else None
    amb = bool(req and req.ambiguities)
    why = "difficulty is taken from the task itself"
    if amb:
        why += "; the requirement parser found ambiguities: " + "; ".join(map(str, req.ambiguities))[:160]
    return {"category": t.subcategory, "difficulty": t.difficulty, "keep": "yes", "ambiguous": "yes" if amb else "no"}, why


def reference_execution(s: Session, smp: DatasetSample) -> str | None:
    """The sample's reference run, or (visible samples have none yet) the best real candidate: a passing real run of
    the task first, newest first. Labeling it gold_ok=pass is a person accepting it as the reference."""
    if smp.reference_execution_id:
        return smp.reference_execution_id
    best = None
    for e in s.scalars(select(Execution).where(Execution.task_id == smp.task_id, Execution.mode == "real").order_by(Execution.created_at.desc())):
        fin = annotation.final_verdict(s, e.id)
        if not fin:
            continue
        if fin.get("success"):
            return e.id
        best = best or e.id
    return best


def _ai_reference(s: Session, smp: DatasetSample) -> tuple[dict, str]:
    eid = reference_execution(s, smp)
    if not eid:
        return {}, "no real run of this task yet"
    fin = annotation.final_verdict(s, eid) or {}
    a = _latest_ann(s, eid)
    why = (a.failure_reason if a and a.failure_reason else "every hard rule and the text judge passed") if a else "not evaluated"
    kind = "reference run" if smp.reference_execution_id else "candidate run (no reference yet)"
    return {"gold_ok": "pass" if fin.get("success") else "fail"}, f"{kind}: {why}"


def _ai_stage(s: Session, eid: str, stage: str) -> tuple[dict, str]:
    a = _latest_ann(s, eid)
    if not a:
        return {}, "not evaluated"
    sv = (a.stage_verdicts or {}).get(stage) or {}
    status = sv.get("status") or "na"
    status = status if status in ("pass", "fail") else "na"
    notes = [str(c.get("evidence") or "") for c in (a.results or [])
             if c.get("stage_id") == stage and c.get("passed") is False and c.get("evidence")]
    if stage == "storyboard":                                   # the text judge's semantic notes are about the shots
        notes += [str(c.get("evidence") or "") for c in (a.results or []) if c.get("stage_id") == "semantic" and c.get("passed") is False]
    score = {"pass": "4", "fail": "2"}.get(status, "")
    why = "; ".join(n for n in notes if n)[:240] or ("rules passed" if status == "pass" else "no rule applies" if status == "na" else "failed")
    return {"verdict": status, **({"score": score} if score else {})}, why


def _stage_context(e: Execution, stage: str) -> list[dict]:
    wf = (e.output or {}).get("workflow") or {}
    out = []
    if stage == "script":
        for sc in (wf.get("script") or {}).get("scenes") or []:
            text = "\n".join(f"{(l.get('speaker') + '：') if l.get('speaker') else ''}{l.get('text', '')}" for l in sc.get("lines") or [])
            out.append({"title": sc.get("heading") or sc.get("location") or sc.get("id", ""), "text": text[:600]})
    elif stage == "anchors":
        for a in wf.get("anchors") or []:
            out.append({"title": f"{a.get('name', '')} · {a.get('type', '')}", "text": str(a.get("description") or a.get("visual_prompt") or "")[:300]})
    elif stage in ("storyboard", "prompts"):
        for sh in wf.get("shots") or []:
            if stage == "storyboard":
                line = sh.get("dialogue") or sh.get("narration") or ""
                out.append({"title": f"{sh.get('id', '')} · {sh.get('duration', '')}s", "text": f"{sh.get('action', '')}" + (f"\n「{line}」" if line else "")})
            else:
                out.append({"title": sh.get("id", ""), "text": f"首帧：{sh.get('image_prompt', '')}\n视频：{sh.get('video_prompt', '')}"[:500]})
    return out


def _human(s: Session, target_type: str, target_id: str, stage: str = "") -> list[Label]:
    return list(s.scalars(select(Label).where(Label.target_type == target_type, Label.target_id == target_id,
                                               Label.stage == stage, Label.source == "human").order_by(Label.created_at)))


def _state(ai: dict, human: list[Label]) -> tuple[str, dict, dict]:
    """pending (no person yet), done (the latest person agrees with the AI, or people agree), disputed (the latest
    person changed the AI label, or two people disagree on a field)."""
    if not human:
        return "pending", {}, {}
    latest: dict = {}
    who: dict = {}
    by_labeler: dict = defaultdict(dict)
    for h in human:
        latest[h.field] = (h.value or {}).get("v")
        who[h.field] = h.labeler
        by_labeler[h.labeler][h.field] = (h.value or {}).get("v")
    people_disagree = any(len({v.get(f) for v in by_labeler.values() if f in v}) > 1 for f in latest)
    changed = any(f in ai and str(ai[f]) != str(v) for f, v in latest.items())
    return ("disputed" if people_disagree or changed else "done"), latest, who


SEED = "demo-seed"
SEED_LABELER = "AI 预标（demo-seed）"


def _seeded(s: Session) -> dict:
    """(target_type, target_id, stage) -> {field: value} for demo-seed labels: the AI pre-label adopted automatically."""
    out: dict = defaultdict(dict)
    for r in s.scalars(select(Label).where(Label.source == SEED).order_by(Label.created_at)):
        out[(r.target_type, r.target_id, r.stage)][r.field] = (r.value or {}).get("v")
    return out


def seed_demo(s: Session, n_task: int = 10, n_stage: int = 30) -> dict:
    """Demo data (2026-12-08): the AI pre-label of about n_task Core-14 tasks and n_stage stage-quality items is adopted
    automatically and stored with source "demo-seed". Not a human label: the agreement figures never count it, the UI says
    so, and no disagreement is invented. Idempotent."""
    if s.scalar(select(Label.id).where(Label.source == SEED).limit(1)):
        return {"seeded": 0, "already": True}
    ensure_default_queues(s)
    made = {"task": 0, "stage": 0}
    plan = (("task", n_task, "Core-14 tasks"), ("stage", n_stage, None))
    for tt, limit, qname in plan:
        q = s.scalar(select(LabelQueue).where(LabelQueue.builtin.is_(True), LabelQueue.target_type == tt,
                                              *([LabelQueue.name == qname] if qname else [])).order_by(LabelQueue.created_at))
        if q is None:
            continue
        for it in items(s, q.id, "pending")[:limit]:
            for f, v in (it["ai"] or {}).items():
                if v in (None, ""):
                    continue
                s.add(Label(id=new_id("lab"), target_type=tt, target_id=it["target_id"], stage=it["stage"], field=f, value={"v": str(v)},
                            source=SEED, labeler=SEED_LABELER, reason="AI 预标自动采纳，非人工标注", ai_value={"v": v}, queue_id=q.id))
            made[tt] += 1
    s.flush()
    return {"seeded": made["task"] + made["stage"], **made}


def items(s: Session, queue_id: str, state: str | None = None) -> list[dict]:
    q = s.get(LabelQueue, queue_id)
    if q is None:
        raise ValueError("unknown queue")
    seeds = _seeded(s)
    flt = q.filter or {}
    out = []
    from .v6line import category_view
    if q.target_type in ("task", "reference"):
        for smp in _samples(s, flt):
            t = s.get(Task, smp.task_id)
            ref = None
            if q.target_type == "task":
                ai, why = _ai_task(s, t)
                hum = _human(s, "task", t.id)
                tid = t.id
            else:
                ref = reference_execution(s, smp)
                if not ref:
                    continue
                ai, why = _ai_reference(s, smp)
                hum = _human(s, "reference", smp.id)
                tid = smp.id
            st, human, who = _state(ai, hum)
            vcat = category_view(t) if q.target_type == "task" else None   # V6.3: tax-video-v1, the taxonomy the line uses
            if st == "done" and vcat and vcat["human"] and not all((vcat["agree"] or {}).values()):
                st = "disputed"                                   # a person changed the model's category
            out.append({"key": f"{q.target_type}:{tid}", "target_type": q.target_type, "target_id": tid, "stage": "", "vcat": vcat,
                        "task_id": t.id, "title": t.title, "split": smp.split, "category": t.subcategory,
                        "difficulty": t.difficulty, "ai": ai, "ai_reason": why, "human": human, "labelers": who,
                        "state": st, "execution_id": ref if q.target_type == "reference" else None})
    elif flt.get("context") == "local":                       # hand-made projects: only the ones with something wrong
        for e in s.scalars(select(Execution).where(Execution.context == "local").order_by(Execution.created_at.desc())):
            loc = (e.output or {}).get("local") or {}
            fin = annotation_final(s, e.id)
            if flt.get("only_flagged") and not (loc.get("flags") or (fin and not fin.get("success"))):
                continue
            t = s.get(Task, e.task_id)
            for stg in flt.get("stages") or STAGES:
                ai, why = _ai_stage(s, e.id, stg)
                st, human, who = _state(ai, _human(s, "stage", e.id, stg))
                out.append({"key": f"stage:{e.id}:{stg}", "target_type": "stage", "target_id": e.id, "stage": stg, "task_id": t.id,
                            "title": t.title, "split": "local", "category": t.subcategory, "difficulty": t.difficulty, "ai": ai,
                            "ai_reason": why, "human": human, "labelers": who, "state": st, "execution_id": e.id})
    else:
        run_id = flt.get("run_id") or _latest_core_run(s)
        hidden = visibility.hidden_task_ids(s)
        for er in s.scalars(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == run_id)) if run_id else []:
            if er.task_id in hidden:
                continue
            t = s.get(Task, er.task_id)
            for stg in flt.get("stages") or STAGES:
                ai, why = _ai_stage(s, er.execution_id, stg)
                st, human, who = _state(ai, _human(s, "stage", er.execution_id, stg))
                out.append({"key": f"stage:{er.execution_id}:{stg}", "target_type": "stage", "target_id": er.execution_id,
                            "stage": stg, "task_id": t.id, "title": t.title, "split": er.split, "category": t.subcategory,
                            "difficulty": t.difficulty, "ai": ai, "ai_reason": why, "human": human, "labelers": who,
                            "state": st, "execution_id": er.execution_id})
    for i in out:       # a pending item whose AI pre-label was adopted automatically (demo-seed) is "seeded", not "done"
        if i["state"] == "pending" and (i["target_type"], i["target_id"], i["stage"]) in seeds:
            i["state"], i["human"], i["seeded"] = "seeded", dict(seeds[(i["target_type"], i["target_id"], i["stage"])]), True
    return [i for i in out if not state or i["state"] == state]


_CONSTRAINT_NAMES = {"duration_s": "目标时长", "aspect_ratio": "画幅", "aspect": "画幅", "resolution": "分辨率", "language": "语言",
                     "style": "风格", "constraints": "原文约束"}
_SKIP = {"video_category_ai", "v6_category", "skill", "taxonomy_version"}      # shown elsewhere or superseded


def readable_constraints(c: dict) -> str:
    """One line per constraint in words, instead of raw dicts (V6.3). The category is written as main leaf · form · others."""
    from .v6line import _cat_view
    lines = []
    for k, v in c.items():
        if k in _SKIP or v in (None, "", [], {}):
            continue
        if k == "video_category" and isinstance(v, dict):
            x = _cat_view(v)
            main = f"{x['main_dim_zh']}·{x['main_sub_zh']}" if x["main_sub"] else "信息不足"
            other = "、".join(y["name"] for y in x["secondary"]) or "无"
            who = f"人工（{v.get('reviewer')}）" if v.get("source") == "human" else ("模型" if v.get("source") == "model" else "规则")
            lines.append(f"分类（{x['taxonomy_version']}）：主分类 {main} · 形态 {x['form_zh'] or '未定'} · 其他 {other} · 来源 {who}")
            continue
        name = _CONSTRAINT_NAMES.get(k, k)
        if k == "duration_s":
            v = f"{v} 秒"
        elif isinstance(v, (list, tuple)):
            v = "；".join(str(i) if not isinstance(i, dict) else "，".join(f"{a}={b}" for a, b in i.items()) for i in v)
        elif isinstance(v, dict):
            v = "，".join(f"{a}={b}" for a, b in v.items())
        lines.append(f"{name}：{v}")
    return "\n".join(lines) or "无"


def item_context(s: Session, target_type: str, target_id: str, stage: str = "") -> dict:
    """What the labeler looks at. Hidden tasks are refused here as everywhere else outside hidden review."""
    hidden = visibility.hidden_task_ids(s)
    if target_type == "task":
        t = s.get(Task, target_id)
        if t is None or t.id in hidden:
            raise PermissionError("hidden or unknown task")
        req = s.get(Requirement, t.requirement_id) if t.requirement_id else None
        return {"blocks": [{"title": "Prompt", "text": t.prompt},
                           {"title": "Constraints", "text": readable_constraints(t.constraints or {})},
                           *([{"title": "Ambiguities found by the parser", "text": "\n".join(map(str, req.ambiguities))}] if req and req.ambiguities else [])]}
    if target_type == "reference":
        smp = s.get(DatasetSample, target_id)
        if smp is None or smp.task_id in hidden:
            raise PermissionError("hidden or unknown sample")
        t = s.get(Task, smp.task_id)
        eid = reference_execution(s, smp)
        e = s.get(Execution, eid) if eid else None
        return {"blocks": [{"title": "Prompt", "text": t.prompt}] + (_stage_context(e, "storyboard") if e else [])}
    e = s.get(Execution, target_id)
    if e is None or e.task_id in hidden:
        raise PermissionError("hidden or unknown execution")
    t = s.get(Task, e.task_id)
    return {"blocks": [{"title": "Prompt", "text": t.prompt}] + _stage_context(e, stage)}


# ------------------------------------------------------------------ labeling
def add_labels(s: Session, target_type: str, target_id: str, values: dict, labeler: str, stage: str = "",
               reason: str = "", queue_id: str = "") -> list[Label]:
    labeler = (labeler or "").strip()
    if not labeler:
        raise ValueError("a label needs the labeler's name")
    if target_type not in TARGETS:
        raise ValueError("unknown target type")
    allowed = {f: kind for f, kind in FIELDS[target_type]}
    if target_type == "stage" and stage not in STAGES:
        raise ValueError(f"stage must be one of {', '.join(STAGES)}")
    item_context(s, target_type, target_id, stage)              # refuses hidden content
    ai = {}
    if target_type == "task":
        ai = _ai_task(s, s.get(Task, target_id))[0]
    elif target_type == "reference":
        ai = _ai_reference(s, s.get(DatasetSample, target_id))[0]
    else:
        ai = _ai_stage(s, target_id, stage)[0]
    out = []
    for f, v in (values or {}).items():
        if f not in allowed:
            raise ValueError(f"unknown field {f!r} for {target_type}")
        kind = allowed[f]
        if kind.startswith("choice:") and str(v) not in kind[7:].split(","):
            raise ValueError(f"{f} must be one of {kind[7:]}")
        lab = Label(id=new_id("lab"), target_type=target_type, target_id=target_id, stage=stage, field=f, value={"v": str(v)},
                    source="human", labeler=labeler, reason=str(reason or "")[:500], ai_value={"v": ai.get(f)}, queue_id=queue_id)
        s.add(lab)
        out.append(lab)
    s.flush()
    return out


def agreement(s: Session) -> dict:
    """AI vs human per field (latest human label per object and field), and person-to-person agreement where two
    people labeled the same field (Cohen's kappa over the shared items)."""
    rows = list(s.scalars(select(Label).where(Label.source == "human").order_by(Label.created_at)))
    latest: dict = {}
    per_person: dict = defaultdict(dict)
    for r in rows:
        k = (r.target_type, r.target_id, r.stage, r.field)
        latest[k] = r
        per_person[r.labeler][k] = (r.value or {}).get("v")
    fields: dict = defaultdict(lambda: {"n": 0, "agree": 0})
    for (tt, _, _, f), r in latest.items():
        ai = (r.ai_value or {}).get("v")
        if ai in (None, ""):
            continue
        fields[f"{tt}.{f}"]["n"] += 1
        fields[f"{tt}.{f}"]["agree"] += int(str(ai) == str((r.value or {}).get("v")))
    people = sorted(per_person)
    pairs = []
    for i, a in enumerate(people):
        for b in people[i + 1:]:
            shared = [k for k in per_person[a] if k in per_person[b]]
            if len(shared) >= 2:
                pairs.append({"a": a, "b": b, "n": len(shared), "kappa": _kappa([per_person[a][k] for k in shared], [per_person[b][k] for k in shared])})
    n = sum(v["n"] for v in fields.values())
    from ..models import HumanReview
    hr = list(s.scalars(select(HumanReview)))
    seeded = len({(r.target_type, r.target_id, r.stage) for r in s.scalars(select(Label).where(Label.source == SEED))})
    return {"seeded": seeded, "hidden_review": {"n": len(hr), "confirmed": sum(h.decision == "confirm" for h in hr),
                                                 "rate": round(sum(h.decision == "confirm" for h in hr) / len(hr), 4) if hr else None},
            **_agreement_human(fields, n, latest, pairs)}


def _agreement_human(fields, n, latest, pairs) -> dict:
    return {"ai_vs_human": {k: {**v, "rate": round(v["agree"] / v["n"], 4) if v["n"] else None} for k, v in sorted(fields.items())},
            "overall": round(sum(v["agree"] for v in fields.values()) / n, 4) if n else None, "labeled": n,
            "by_labeler": dict(Counter(r.labeler for r in latest.values())), "pairs": pairs}


def _kappa(a: list, b: list) -> float | None:
    n = len(a)
    if not n:
        return None
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb.get(k, 0) for k in ca) / (n * n)
    return round((po - pe) / (1 - pe), 4) if pe < 1 else 1.0


def export(s: Session, queue_id: str, fmt: str = "json"):
    its = items(s, queue_id)
    rows = [{"target_type": i["target_type"], "target_id": i["target_id"], "stage": i["stage"], "task_id": i["task_id"],
             "split": i["split"], "state": i["state"], **{f"ai_{k}": v for k, v in i["ai"].items()},
             **{f"human_{k}": v for k, v in i["human"].items()},
             "labelers": ";".join(sorted(set(i["labelers"].values())))} for i in its]
    if fmt == "csv":
        buf = io.StringIO()
        keys = sorted({k for r in rows for k in r})
        w = csv.DictWriter(buf, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
        return buf.getvalue()
    return rows


def apply_to_new_version(s: Session, queue_id: str, name: str, who: str, only_agreed: bool = True) -> DatasetVersion:
    """Labeled task samples flow back as a NEW draft dataset version (frozen versions never change): tasks a person
    marked keep=yes (and, with only_agreed, whose labels the person confirmed), each sample carrying its final labels
    and keeping its Release v1 split. A person publishes it on the Datasets page."""
    from . import dataset as dssvc
    q = s.get(LabelQueue, queue_id)
    if q is None or q.target_type != "task":
        raise ValueError("only a task queue can become a dataset version")
    picked = [i for i in items(s, queue_id) if i["human"].get("keep", i["ai"].get("keep")) == "yes"
              and i["state"] != "pending" and (i["state"] == "done" or not only_agreed)]
    if not picked:
        raise ValueError("no labeled task to add: label some tasks first (keep = yes)")
    ds = dssvc.create_dataset(s, name or f"Labeled set · {q.name}", f"Built from labeling queue {q.name} by {who}", tier="regression")
    v = dssvc.create_version(s, ds, [i["task_id"] for i in picked], f"from labeling queue {q.name} ({len(picked)} tasks)")
    splits = {x.task_id: x.split for x in s.scalars(select(DatasetSample).where(DatasetSample.version_id == (q.filter or {}).get("dataset_version_id", RELEASE)))}
    final = {i["task_id"]: {**i["ai"], **i["human"]} for i in picked}
    for smp in s.scalars(select(DatasetSample).where(DatasetSample.version_id == v.id)):
        smp.split = splits.get(smp.task_id, smp.split)
        smp.labels = final.get(smp.task_id, {})
    s.flush()
    v.checks = dssvc.checks(s, v)
    s.flush()
    return v


__all__ = ["queues", "create_queue", "items", "item_context", "add_labels", "agreement", "export", "apply_to_new_version",
           "FIELDS", "STAGES", "TARGETS"]
