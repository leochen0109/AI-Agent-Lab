"""Task-grouped planning demonstrations and separately exported real rollouts."""
import hashlib
import json
from collections import defaultdict, Counter
from sqlalchemy import select
from . import v6line as line, visibility
from ..core.ids import new_id
from ..models import Execution, ExecutionEvent, Task, Rubric, Annotation, HumanReview, PosttrainRecord

SCHEMA = "rl-rollouts-v1"
from pathlib import Path

# Optional archived planning exercise. It is never a source for the Studio catalog.
_archive = json.loads((Path(__file__).parents[1]/"data_seed/legacy_plans.json").read_text("utf8"))
CASES, BEATS, CHECKS = (_archive[k] for k in ("CASES","BEATS","CHECKS"))


def rank(rows, expected, threshold=0.05):
    for r in rows:
        r["reward"] = round(r["raw_score"]/100, 6) if r["hard_pass"] else 0.0
    rows.sort(key=lambda r: (-r["reward"], r["rollout_index"]))
    gap = round(rows[0]["reward"]-rows[1]["reward"], 6) if len(rows)>1 else None
    reasons = []
    if len(rows) != expected or gap is None:
        reasons.append("轨迹未齐")
    if gap is not None and (gap == 0 or gap < threshold):
        reasons.append("分差不足")
    if any(r["pending"] for r in rows):
        reasons.append("待复核或缺标注")
    if not rows or not rows[0]["hard_pass"]:
        reasons.append("无合格轨迹")
    for i, r in enumerate(rows, 1):
        r.update(rank=i, best=i==1 and not reasons)
    return dict(rollouts=rows, gap=gap, threshold=threshold, review_reasons=reasons,
                best_id=None if reasons else rows[0]["id"])


def score_plan(case,steps,aspect,rubric,rid,index):
    """Re-evaluate a copy of a plan; no changes to stored runs or annotations."""
    _, _, item, _, place, reveal, _, answer = CASES[case]
    ending=BEATS[case][3]
    tests = [
        (aspect=="16:9" and steps[-1]["end_s"]==45 and sum(bool(x["dialogue"]) for x in steps)>=3, f"{aspect} · {steps[-1]['end_s']}s · "+str(sum(bool(x["dialogue"]) for x in steps))+" 段对白"),
        ("第七天" in steps[2]["action"] and "跟随" in steps[2]["action"] and reveal in steps[3]["action"], steps[2]["action"]+steps[3]["action"]),
        (all(item in x["action"] for x in steps[:3]), steps[2]["action"]),
        (place not in steps[0]["dialogue"], steps[0]["dialogue"]),
        (answer==steps[-1]["dialogue"] and ending in steps[-1]["action"], steps[-1]["action"]+steps[-1]["dialogue"]),
    ]
    results = [dict(code=r["code"],verdict="pass" if ok else "fail",evidence=[ev],score=int(ok))
               for r,(ok,ev) in zip(rubric,tests)]
    return dict(id=rid,rollout_index=index,steps=steps,aspect=aspect,results=results,
                     raw_score=sum(r["weight"]*x["score"] for r,x in zip(rubric,results)),
                     hard_pass=all(x["score"] for r,x in zip(rubric,results) if r["type"]=="hard"),
                     reviewed=False,pending=False,judge="demo-plan-rules-v1")


def plan_reference(s):
    for e in s.scalars(select(Execution).where(Execution.context==line.CONTEXT).order_by(Execution.created_at)):
        if line._v6(e).get("demo"):
            continue
        task = s.get(Task,e.task_id)
        if task and line.display_title(task)==CASES[0][0]:
            return task,e
    return None,None


def demo(s):
    seed,e = plan_reference(s)
    if seed and (seed.id in visibility.hidden_task_ids(s) or line._v6(e).get("excluded")):
        return []
    groups = []
    for j, (title, person, item, hour, place, reveal, ask, answer) in enumerate(CASES):
        tid = f"night-{j:02d}"
        prompt = seed.prompt if seed and not j else (
            f"45 秒横屏短片，雨夜便利店。{person}连续七天每天{hour}买{item}。店员第七天跟到{place}，发现对方{reveal}。对白为主。")
        rubric = [dict(code=c, type=k, weight=w, description=d) for c,k,w,d in CHECKS]
        rubric[1]["description"] += " · " + reveal
        rubric[2]["description"] += " · " + item
        opening,repeat,discovery,ending,spoiler,miss=BEATS[j]
        rows = []
        for i in range(3):
            # A complete plan, an early spoiler and an incomplete alternative. Evaluate actual fields.
            variant = (i+j)%3
            steps = [
                dict(start_s=0,end_s=9,action=f"雨打店窗，{hour}，{person}把{item}放上收银台。{opening}",dialogue="还是老样子？"),
                dict(start_s=9,end_s=21,action=f"同机位匹配剪辑，连续六晚，店员看着{person}收起{item}。{repeat}",dialogue=ask),
                dict(start_s=21,end_s=33,action=f"第七天，店员跟随{person}走到{place}，手中仍是{item}。{discovery}",dialogue="慢点，地滑。"),
                dict(start_s=33,end_s=45,action=f"{person}{reveal}。{ending}",dialogue=answer),
            ]
            if variant == 1:
                steps[0]["dialogue"] = spoiler
                steps[-1].update(dialogue="",action=person+reveal+"。")
            if variant == 2:
                steps[2].update(action="第七天，店员留在柜台盘点。")
                steps[3].update(action=miss,dialogue="明天见。")
            aspect = "16:9"
            rows.append(score_plan(j,steps,aspect,rubric,f"{tid}-{i+1}",i+1))
        groups.append(dict(schema=SCHEMA,kind="synthetic_plan",rollout_group_id=tid,task_id=tid,title=title,
                           prompt=prompt,category={"main_sub":(line.task_category(seed) if seed else line.tx.classify(prompt)).get("main_sub"),"form":"plot"},
                           source=dict(task_id=seed.id if seed else None,execution_id=e.id if e else None,reference_rubric=line._v6(e).get("rubric_id") if e else None,
                                       gold_status="candidate" if seed else "synthetic",derived=bool(j)),
                           environment=dict(id="offline-plan",version="1"),rubric_version="plan-v1",rubric=rubric,
                           **rank(rows,3)))
    return reviewed(s,groups)


def real(s):
    hidden = visibility.hidden_task_ids(s)
    groups = defaultdict(list)
    result = []
    for e in s.scalars(select(Execution).where(Execution.context==line.CONTEXT)):
        v = line._v6(e)
        if v.get("rollout_group_id") and v.get("project_id") not in line.excluded_map() and not v.get("demo") and e.task_id not in hidden and not v.get("excluded"):
            groups[(v["rollout_group_id"],e.task_id,v["rubric_id"],v["environment_version"])].append(e)
    for (gid,tid,rid,version), entries in groups.items():
        task = s.get(Task,tid)
        rubric = line.rubric_rows(s,s.get(Rubric,rid))
        rows = []
        for e in entries:
            v = line._v6(e)
            a = s.get(Annotation,v["annotation_id"]) if v.get("annotation_id") else None
            results = a.results if a and a.rubric_id==rid else []
            h = s.get(HumanReview,v["review_id"]) if v.get("review_id") else None
            if h and isinstance(h.overrides,dict):
                changes = {x["code"]:x["to"] for x in h.changes if x.get("to") in ("pass","fail","uncertain")}
                results = [dict(x,verdict=changes[x["code"]],score={"pass":1,"fail":0,"uncertain":.5}[changes[x["code"]]]) if x["code"] in changes else x for x in results]
            verdicts = {x["code"]:x["verdict"] for x in results}
            offline = any(x.get("source")=="offline" for x in results) or bool(h and isinstance(h.overrides,dict) and h.overrides.get("source")=="offline")
            passed = all(verdicts.get(c["code"])=="pass" for c in rubric if c["type"]=="hard")
            steps = [dict(seq=x.seq,stage=x.stage,action=x.message,prompt=(x.data or {}).get("prompt","")[:1500]) for x in s.scalars(
                select(ExecutionEvent).where(ExecutionEvent.execution_id==e.id).order_by(ExecutionEvent.seq))]
            rows.append(dict(id=e.id,rollout_index=v["rollout_index"],steps=steps,results=results,
                             raw_score=float(v.get("score") or 0),hard_pass=bool(results and passed),
                             pending=offline or v.get("label_status")!="reviewed" or not line.model_labelled(s,e)
                             or any(verdicts.get(c["code"]) not in ("pass","fail") for c in rubric),
                             reviewed=bool(h),cost_cny=v.get("cost_cny"),resolution=v.get("resolution")))
        result.append(dict(schema=SCHEMA,kind="real",task_id=tid,title=line.display_title(task),prompt=task.prompt,
                           category=line.task_category(task),rollout_group_id=gid,rubric_version=rid,rubric=rubric,
                           environment=dict(id="video_agent",version=version),**rank(rows,v["rollouts"])))
    return reviewed(s,result)


def export(groups):
    return "".join(json.dumps(g,ensure_ascii=False,allow_nan=False)+"\n" for g in groups)


def overview(s):
    ex = [e for e in s.scalars(select(Execution).where(Execution.context==line.CONTEXT)) if not line._v6(e).get("demo")]
    costs = [float(line._v6(e)["cost_cny"]) for e in ex if line._v6(e).get("cost_cny") is not None]
    rb = list(s.scalars(select(Rubric).join(Task,Task.id==Rubric.task_id).where(Task.domain_id=="video_agent")))
    tasks = [t for t in line.video_tasks(s,("published",)) if not line.tx.is_edit(t.prompt) and line.tx.is_leaf(line.task_category(t).get("main_sub") or "")]
    checks=list(s.scalars(select(PosttrainRecord).where(PosttrainRecord.kind=="pdsa_check")))
    sampled={x.ref for x in checks if x.data.get("type")=="rubric"}
    similarity=[((t.constraints or {}).get("derivation") or {}).get("max_similarity") for t in line.video_tasks(s)]
    similarity=[x for x in similarity if isinstance(x,(int,float))]
    rejected=line.video_tasks(s,("rejected",))
    accepted=sum(t.generation_method==line.DERIVE_METHOD for t in tasks)
    return dict(similarity_n=len(similarity),near=sum(x>=line.tx.DUP_JACCARD for x in similarity),
                rejects=Counter((t.constraints or {}).get("reject_reason") or "未填" for t in rejected),
                decisions=accepted+len(rejected),
                durations=Counter(str((t.expected_deliverables or {}).get("film",{}).get("duration_s") or "未指定") for t in tasks),
                aspects=Counter((t.expected_deliverables or {}).get("film",{}).get("aspect") or "未指定" for t in tasks),
                forms=Counter(line.tx.form_name(line.task_category(t)["form"]) if line.task_category(t).get("form") else "未分类" for t in tasks),
                rejected=len(rejected),
                requests=line.corpus(s)["create"],tasks=len({e.task_id for e in ex}),
                annotated=sum(bool(line._v6(e).get("annotation_id")) for e in ex),
                rubrics=len(rb),generators=sorted(set(x.generator for x in rb)),
                reviewed=len(sampled),
                avg_cost=round(sum(costs)/len(costs),2) if costs else None)


def digest(g):
    return hashlib.sha256(json.dumps(g,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def reviewed(s,groups):
    decisions={x.ref:x.data for x in s.scalars(select(PosttrainRecord).where(
        PosttrainRecord.kind=="pdsa_review").order_by(PosttrainRecord.created_at))}
    for g in groups:
        signature=digest(g)
        d=decisions.get(g["rollout_group_id"])
        g["signature"]=signature
        if not d or d.get("signature")!=signature:
            continue
        g["human_review"]=d
        g["best_id"]=d["chosen"]
        for r in g["rollouts"]:
            r["best"]=r["id"]==d["chosen"]
            if r["best"]:
                r["reviewed"]=True
    return groups


def choose(s,groups,body):
    g=next((x for x in groups if x["rollout_group_id"]==body.get("group_id")),None)
    who=str(body.get("reviewer") or "").strip()
    note=str(body.get("note") or "").strip()
    if not g or body.get("signature")!=g["signature"] or not who or not note:
        raise ValueError("请刷新数据并填写复核人及依据")
    chosen=next((r for r in g["rollouts"] if r["id"]==body.get("chosen")),None)
    if not chosen or not chosen["hard_pass"] or any(r["pending"] for r in g["rollouts"]) or "轨迹未齐" in g["review_reasons"]:
        raise ValueError("仅可确认标注完整且通过硬性项的轨迹")
    d=dict(chosen=chosen["id"],reviewer=who[:64],note=note[:500],signature=g["signature"],
           auto_id=next((r["id"] for r in g["rollouts"] if r["rank"]==1),None))
    s.add(PosttrainRecord(id=new_id("pdr"),kind="pdsa_review",ref=g["rollout_group_id"],data=d))
    return d


def freeze(s,groups,kind):
    items=[]
    for g in groups:
        if not g.get("human_review"):
            continue
        best=[r for r in g["rollouts"] if r["best"] and r["reviewed"] and r["hard_pass"]]
        if best:
            items.append({**g,"rollouts":best})
    if not items:
        raise ValueError("先人工确认至少一组最佳轨迹")
    version=new_id("train")
    for item in items:
        item.update(training_version=version,selection="human_confirmed_hard_pass",schema="selected-trajectories-v1")
    s.add(PosttrainRecord(id=version,kind="pdsa_train",ref=kind,data={"items":items}))
    return version


def releases(s,kind):
    return list(s.scalars(select(PosttrainRecord).where(PosttrainRecord.kind=="pdsa_train",
        PosttrainRecord.ref==kind).order_by(PosttrainRecord.created_at.desc())))
