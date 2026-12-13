"""Local video adapter. A run may not change the global Agent configuration."""
import os
import threading
from sqlalchemy import select
from ..models import Environment,Execution,PosttrainRecord
from . import posttrain

LIMIT = threading.BoundedSemaphore(max(1,int(os.getenv("PDSA_CONCURRENCY","1"))))


def register(s):
    local=s.get(Environment,"video_agent")
    if local:
        local.name="万镜 Agent · 本地复刻"
    else:
        s.add(Environment(id="video_agent",name="万镜 Agent · 本地复刻",kind="video_agent",
                          capabilities={"aspect":["16:9","9:16"],"resolutions":["720P","1080P"],
                                        "endpoint_setting":"VIDEO_AGENT_URL","cost_model":"happywan-per-second"}))
    if not s.get(Environment,"offline-plan"):
        s.add(Environment(id="offline-plan",name="离线规划 · Demo",kind="synthetic_plan",
                          capabilities={"version":"1","media":False,"cost_cny":0}))
    s.flush()


def inventory(s):
    from . import v6line as l,pdsa
    groups=pdsa.demo(s)
    entries=[e for e in s.scalars(select(Execution).where(Execution.context==l.CONTEXT)) if not l._v6(e).get("demo")]
    rows=[]
    for env in s.scalars(select(Environment).order_by(Environment.id)):
        offline=env.kind=="synthetic_plan"
        rows.append(dict(id=env.id,name=env.name,capabilities=env.capabilities,
                         tasks=len(groups) if offline else len({e.task_id for e in entries}),
                         runs=sum(len(g["rollouts"]) for g in groups) if offline else len(entries),
                         cost_cny=0 if offline else round(sum(float(l._v6(e).get("cost_cny") or 0) for e in entries),2)))
    return rows


class VideoAgent:
    @staticmethod
    def estimate(target,resolution,count):
        from . import v6line
        return v6line.rollout_estimate(target,resolution,count)

    @staticmethod
    def start(task, resolution, target, version):
        return posttrain.drive_agent(task,media="real",timeout_s=3600,resolution=resolution,
                                     target_s=target,environment_version=version)

    @staticmethod
    def status(run_id):
        from . import v6line
        return v6line.run_status(run_id)

    @staticmethod
    def collect(s,pid,task_id):
        from . import v6line
        return v6line.import_project(s,pid,task_id=task_id,origin="v6-real-run")


def control(s,run_id,action):
    rec=s.get(PosttrainRecord,run_id)
    if not rec or rec.kind!="v6_real_run" or rec.data["status"] not in ("running","paused"):
        raise ValueError("运行已结束或不存在")
    if action not in ("pause","resume","cancel"):
        raise ValueError("不支持的操作")
    rec.data={**rec.data,"status":{"pause":"paused","resume":"running","cancel":"cancelled"}[action]}
    return rec.data
