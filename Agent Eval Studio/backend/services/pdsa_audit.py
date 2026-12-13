"""Append-only human checks. Original scores and released rubrics are immutable."""
import os
from collections import defaultdict
from hashlib import sha256
from sqlalchemy import select
from ..models import PosttrainRecord,Annotation,RubricCriterion,Task,Rubric,Execution
from ..core.ids import new_id
from . import v6line as line,visibility


def sample(key):
    return int(sha256(key.encode()).hexdigest()[:8],16)%100 < int(os.getenv("PDSA_SAMPLE_PERCENT","20"))


def metrics(s):
    hidden=visibility.hidden_task_ids(s)
    checks=list(s.scalars(select(PosttrainRecord).where(PosttrainRecord.kind=="pdsa_check").order_by(PosttrainRecord.created_at)))
    current={(c.ref,c.data["code"]):c.data for c in checks if c.data["task_id"] not in hidden}
    agreements=defaultdict(list)
    for d in current.values():
        if d["type"]=="label":
            agreements[(d["model"],d["code"])].append(d["decision"]==d["before"])
    rb_done={ref for ref,c in current if current[ref,c]["type"]=="rubric"}
    rubrics=[]
    for t in line.video_tasks(s,("published",)):
        if t.id in hidden:
            continue
        rb=s.scalar(select(Rubric).where(Rubric.task_id==t.id,Rubric.generator.in_(line.GENERATORS)).order_by(Rubric.version.desc()))
        if rb and rb.id not in rb_done and sample(rb.id):
            rubrics.append(dict(id=rb.id,title=line.display_title(t),prompt=t.prompt,rows=line.rubric_rows(s,rb)))
    labels=[]
    compared=base=extra=0
    for e in s.scalars(select(Execution).where(Execution.context==line.CONTEXT)):
        v=line._v6(e)
        if v.get("demo") or e.task_id in hidden or not v.get("annotation_id"):
            continue
        ann=s.get(Annotation,v["annotation_id"])
        if not ann or not ann.results:
            continue
        compared+=1
        for r in ann.results:
            if r["verdict"]=="fail":
                if (r.get("group") or "").startswith(("主类别","主体重点","辅类别","显式约束")):
                    extra+=1
                else:
                    base+=1
        if sample(ann.id) and v.get("label_status")=="reviewed":
            rows=[x for x in ann.results if x.get("layer")==2 and (ann.id,x["code"]) not in current]
            if rows:
                labels.append(dict(id=ann.id,execution=e.id,has_film=bool(line.film_path(e)),title=v.get("title"),rows=rows))
    return dict(rubrics=rubrics,labels=labels,reviewed=len(rb_done),compared=compared,base=base,extra=extra,
                agreement=[dict(model=k[0],code=k[1],n=len(values),rate=round(sum(values)/len(values),3))
                           for k,values in agreements.items()])


def submit(s,b):
    data=metrics(s)
    kind=b.get("type")
    group="labels" if kind=="label" else "rubrics"
    target=next((x for x in data[group] if x["id"]==b.get("id")),None)
    who=str(b.get("who") or "").strip()
    if not target or not who:
        raise ValueError("请填写审核人并刷新队列")
    row=next((x for x in target["rows"] if x["code"]==b.get("code")),None)
    decision=b.get("decision")
    if not row:
        raise ValueError("检查项不存在")
    record=dict(type=kind,who=who[:80],code=row["code"],decision=decision,note=str(b.get("note") or "").strip()[:500])
    if kind=="label" and decision in ("pass","fail","uncertain"):
        e=s.get(Execution,target["execution"])
        record.update(task_id=e.task_id,before=row["verdict"],model=row.get("source","unknown"))
    elif kind=="rubric" and decision in ("approve","edit","return"):
        rb=s.get(Rubric,target["id"])
        record.update(task_id=rb.task_id,before=row["description"])
        if decision!="approve":
            if not record["note"]:
                raise ValueError("需填写新描述或退回原因")
            t=s.get(Task,rb.task_id)
            new=line.build_rubric(s,t,"人工复核 · "+decision)
            if decision=="edit":
                old={x.code:x for x in s.scalars(select(RubricCriterion).where(RubricCriterion.rubric_id==rb.id))}
                criteria=list(s.scalars(select(RubricCriterion).where(RubricCriterion.rubric_id==new.id)))
                if {x.code for x in criteria}!=set(old):
                    raise ValueError("评分模板已变，请先重新生成")
                for item in criteria:
                    item.description=record["note"] if item.code==row["code"] else old[item.code].description
            record.update(new_id=new.id)
    else:
        raise ValueError("无效决定")
    s.add(PosttrainRecord(id=new_id("audit"),kind="pdsa_check",ref=target["id"],data=record))
    return record
