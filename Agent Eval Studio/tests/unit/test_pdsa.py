from types import SimpleNamespace as NS
import pytest
from backend.services import pdsa as p,posttrain,ref_compare
from backend.services import v6line as l


def test_reward_and_confirmation():
    def run(scores, pending=False):
        return p.rank([dict(id=str(i),raw_score=x,rollout_index=i,hard_pass=i!=2,pending=pending)
                       for i,x in enumerate(scores)],3)
    a=run([80,60,99])
    assert a["best_id"]=="0" and a["rollouts"][-1]["reward"]==0
    assert not run([88,90,95])["best_id"]
    assert not run([88,70,95],True)["best_id"]
    assert not run([88,88,95])["best_id"]


def test_demo_and_hidden(monkeypatch):
    db=NS()
    seed=NS(id="fixture",prompt="雨夜")
    monkeypatch.setattr(p,"plan_reference",lambda s:(seed,NS(id="fixture-run",task_id=seed.id,output={"v6":{}})))
    monkeypatch.setattr(l,"task_category",lambda t:{"main_sub":"x"})
    monkeypatch.setattr(p.visibility,"hidden_task_ids",lambda s:set())
    monkeypatch.setattr(p,"reviewed",lambda s,g:g)
    groups=p.demo(db)
    assert len(groups)==6 and all(len(g["rollouts"])==3 and g["best_id"] for g in groups)
    from copy import deepcopy
    for j,g in enumerate(groups):
        best=g["rollouts"][0]
        steps=deepcopy(best["steps"])
        steps[3]["action"]=steps[3]["action"].replace(p.CASES[j][5],"停在门口")
        changed=p.score_plan(j,steps,best["aspect"],g["rubric"],best["id"],1)
        assert changed["raw_score"]==75 and not changed["hard_pass"]
        assert p.rank([changed],1)["rollouts"][0]["reward"]==0
        assert best["reward"]==1 and best["raw_score"]==100
    monkeypatch.setattr(p.visibility,"hidden_task_ids",lambda s:{seed.id})
    assert not p.export(p.demo(db))


def test_resolution(monkeypatch):
    est=l.rollout_estimate(30,"720P",3)
    assert est["total_cny"]==round(est["unit_cny"]*3,2)
    with pytest.raises(ValueError):
        l.rollout_estimate(30,"720P",0)
    meta=dict(settings={"video_resolution":"720P"},version={"app_version":"6"})
    monkeypatch.setattr(posttrain.requests,"get",lambda *a,**k:NS(json=lambda:meta))
    payload=[]
    def post(*a,**k):
        payload.append(k["json"])
        raise RuntimeError("stop")
    monkeypatch.setattr(posttrain.requests,"post",post)
    with pytest.raises(ValueError):
        posttrain.drive_agent(NS(prompt="test"),resolution="1080P",environment_version="6")
    assert not payload
    with pytest.raises(RuntimeError):
        posttrain.drive_agent(NS(prompt="test"),resolution="720P",environment_version="6",target_s=30)
    assert payload[0]["video_resolution"]=="720P"


def test_sent_refs_only(tmp_path):
    (tmp_path/"a.png").write_bytes(b"demo")
    project=dict(anchors=[dict(name=x,id=x,image="a.png") for x in "ab"],
                 segments=[dict(id="G01",shot_ids=[],duration=3,sent_refs=["a"])])
    x=dict(code="S-ITEM",verdict="fail",reason="错位",evidence=["00:01"],failure_stage="视频生成")
    def call(prompt,clip,images):
        assert len(images)==1
        return dict(conflict=True,reason="参考图冲突")
    assert ref_compare.compare(tmp_path,project,x,True,call,lambda *a:b"")["failure_stage"]=="主体设计"
    x["failure_stage"]="片段提示词"
    assert ref_compare.compare(tmp_path,project,x,True,None,None)==x


def test_batch_group_and_review(monkeypatch):
    from backend.core.db import session
    from backend.models import Execution
    from sqlalchemy import select
    from uuid import uuid4
    key=uuid4().hex[:8]
    info=dict(settings={"video_resolution":"720P"},version={"app_version":"6.4"})
    monkeypatch.setattr(l.requests,"get",lambda *a,**k:NS(raise_for_status=lambda:None,json=lambda:info))
    monkeypatch.setattr(l.threading,"Thread",lambda target,daemon:NS(start=target))
    calls=[]
    def drive(task,**kw):
        calls.append(kw)
        return dict(id=key+str(len(calls)),output={"video":"film.mp4"},cost={"spent_cny":10}),{},3
    monkeypatch.setattr(posttrain,"drive_agent",drive)
    def fake_import(s,pid,task_id,origin):
        s.add(Execution(id=pid,task_id=task_id,mode="mock",origin=origin,agent_version_id=posttrain._agent_version(s).id,
                        context=l.CONTEXT,output={"v6":{"project_id":pid}}))
        s.flush()
        return dict(execution_id=pid,existing=False)
    monkeypatch.setattr(l,"import_project",fake_import)
    with session() as s:
        text="30 秒面馆广告"+key
        t=l._task(s,l._requirement(s,text,"synthetic","derived"),text,status="published",method="test",
                  source="synthetic",cat=l.tx.classify(text))
        r=l.start_real_run(s,t.id,rollouts=3,confirm_cost=True)
        status=l.run_status(r["run_id"])
        assert status["status"]=="done",status.get("error")
        assert len(calls)==3
        group=next(x for x in p.real(s) if x["task_id"]==t.id)
        assert len(group["rollouts"])==3 and not group["best_id"]
        assert all(kw["resolution"]=="720P" for kw in calls)
        with pytest.raises(ValueError):
            p.choose(s,[group],dict(group_id=r["run_id"],signature=group["signature"],chosen=key+"1",reviewer="tester",note="test"))
        for x in s.scalars(select(Execution).where(Execution.task_id==t.id)):
            s.delete(x)
        t.status="rejected"
