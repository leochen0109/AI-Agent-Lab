"""Media Spot Check (2026-12-08): a small, budgeted run of REAL media (TTS + images + video) on 2 or 3 Core-14 tasks, on top
of the mock-media Core-14. Nothing is spent until the estimate was shown and confirmed (the API enforces it), the agent must
report real media, and every task is cut off at the cap. After each task the platform checks what the agent delivered:

  1. delivery rules ($0): dialogue shots have voice files, the reply's counts are honest, script beats reached the storyboard
  2. Omni / VLM anchor and keyframe check: obvious continuity slips (a half pendant drawn whole, a phone screen with a rear
     camera, a lamp whose state contradicts the script) are asked about one picture at a time

Flagged shots are stored on the evaluation and listed in the shot spot review queue in Data labeling. Both seams (`runner`
for the agent, `asker` for the Omni call) are injectable so the whole path is tested offline."""
from __future__ import annotations

import base64
import json
import re
import threading
import time

import requests
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import config
from ..core.db import session
from ..core.ids import new_id, sha
from ..evaluation import workflow_rules
from ..models import ModelEval
from . import llm, omni_eval, subsets

MAX_TASKS = 3
DEFAULT_TASKS = 3
SHOTS_PER_TASK = 4
CNY_PER_SHOT = 3.7                 # measured on the 18-shot run of 2026-12-08: 66.24 CNY
CNY_PER_USD = 7.2
CAP_CNY = 60.0                     # per task: the agent's own run cap is set to this before a task starts
OMNI_MODEL = "qwen3.5-omni-plus"
OMNI_CALLS_PER_TASK = 6
OMNI_USD_PER_CALL = 0.004
ACTIVE: set[str] = set()
CANCEL: set[str] = set()


def has_key() -> bool:
    return bool(config.dashscope_key())


# ------------------------------------------------------------------ picking and pricing
def pick_tasks(n: int = DEFAULT_TASKS) -> list[str]:
    """A fixed, reproducible sample of Core-14 (sha of the task id), so two spot checks compare."""
    ids = list(subsets.SUBSETS[subsets.CORE]["task_ids"])
    return sorted(ids, key=lambda t: sha(f"media-spot|{t}"))[:max(1, min(MAX_TASKS, n))]


def estimate(task_ids: list[str] | None = None) -> dict:
    ids = list(dict.fromkeys(task_ids or pick_tasks()))
    if not 1 <= len(ids) <= MAX_TASKS:
        raise ValueError(f"a media spot check covers 1 to {MAX_TASKS} tasks")
    cny = round(len(ids) * SHOTS_PER_TASK * CNY_PER_SHOT, 2)
    omni_usd = round(len(ids) * OMNI_CALLS_PER_TASK * OMNI_USD_PER_CALL, 3)
    return {"task_ids": ids, "tasks": len(ids), "cny": cny, "usd": round(cny / CNY_PER_USD + omni_usd, 2), "omni_usd": omni_usd,
            "cap_cny_per_task": CAP_CNY, "minutes": len(ids) * 12,
            "basis": f"about {SHOTS_PER_TASK} shots per task x {CNY_PER_SHOT} CNY per shot (TTS + keyframe + video, measured on a real "
                     f"run) plus about {OMNI_CALLS_PER_TASK} Omni checks per task; each task is stopped at {CAP_CNY:g} CNY. "
                     "The provider's bill is the truth."}


# ------------------------------------------------------------------ the continuity questions (rule-derived, no model needed to choose)
_HALF = re.compile(r"半(?:块|枚|只|个|片|月)|一半|残(?:块|片)|断口")
_PHONE = re.compile(r"手机|电话")


def anchor_questions(anchor: dict) -> list[dict]:
    """Yes/no questions to ask about a prop's anchor image or keyframes; 'yes' is the expected answer."""
    if anchor.get("type") != "prop":
        return []
    name = str(anchor.get("name") or "")
    text = " ".join(str(anchor.get(k) or "") for k in ("name", "description", "visual_prompt"))
    out = []
    if _HALF.search(name) or _HALF.search(text):
        out.append({"code": "half_prop_whole", "q": f"图中的【{name}】是否只有残缺的一半、断口可见（而不是一整块完整的物件，也不是两半拼在一起）？"})
    if _PHONE.search(name):
        out.append({"code": "phone_face", "q": "如果图里能看到手机屏幕一侧，那一侧是否没有后置摄像头？（只看到背面时回答 yes）"})
    return out


def lamp_questions(shots: list[dict]) -> list[dict]:
    """A lamp or screen stated on in one shot and off in the next is a continuity slip; asked of the second shot's keyframe."""
    out, last = [], None
    for s in shots:
        text = " ".join(str(s.get(k) or "") for k in ("action", "start_state"))
        m = re.search(r"(台灯|灯|屏幕)[^，。；]{0,4}(亮着|点亮|开着|熄灭|关着|关闭)", text)
        if m:
            on = m.group(2) in ("亮着", "点亮", "开着")
            if last is not None and last[0] == m.group(1) and last[1] != on and not s.get("state_changes"):
                out.append({"shot": s.get("id"), "code": "lamp_state", "q": f"画面里的{m.group(1)}现在是{'亮着' if on else '关着'}的吗？",
                            "expect": "yes"})
            last = (m.group(1), on)
    return out


def parse_yes(text: str) -> bool | None:
    t = (text or "").strip().lower()
    if not t:
        return None
    if t.startswith(("yes", "是", "对", "true")) or t in ("y",):
        return True
    if t.startswith(("no", "否", "不", "false")) or t in ("n",):
        return False
    return None


def ask_omni(model: str, image: bytes, question: str, timeout: float = 90) -> dict:
    """One Omni / VLM question about one picture. Returns {"answer": "yes"|"no"|..., "reason"}."""
    b64 = base64.b64encode(image).decode()
    body = {"model": model, "stream": True, "modalities": ["text"],
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                {"type": "text", "text": question + '\n只输出 JSON：{"answer": "yes" 或 "no", "reason": "一句话依据"}'}]}]}
    text = []
    for attempt in range(llm.RATE_RETRIES + 1):                 # 429: back off and ask again (same model)
        text.clear()
        with requests.post(f"{config.DASHSCOPE_BASE}/compatible-mode/v1/chat/completions", json=body, stream=True, timeout=timeout,
                           headers={"Authorization": f"Bearer {config.dashscope_key()}", "Content-Type": "application/json"}) as r:
            if r.status_code == 429 and attempt < llm.RATE_RETRIES:
                llm._sleep(llm.retry_wait(type("E", (), {"retry_after": r.headers.get("Retry-After")})(), attempt))
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
            _read_sse(r, text)
            break
    ans, reason = omni_eval.parse_answer("".join(text))
    return {"answer": ans, "reason": reason}


def _read_sse(r, text: list) -> None:
    if True:
        for line in r.iter_lines(decode_unicode=True):
            if line and line.startswith("data:") and line[5:].strip() != "[DONE]":
                try:
                    for ch in json.loads(line[5:]).get("choices") or []:
                        if (ch.get("delta") or {}).get("content"):
                            text.append(ch["delta"]["content"])
                except ValueError:
                    continue


def fetch_image(project_id: str, rel: str) -> bytes:
    r = requests.get(f"{config.VIDEO_AGENT_URL}/files/{project_id}/{rel}", timeout=60)
    r.raise_for_status()
    return r.content


# ------------------------------------------------------------------ checks on one delivered project
def check_project(project: dict, asker=ask_omni, fetch=fetch_image, model: str = OMNI_MODEL, max_calls: int = OMNI_CALLS_PER_TASK) -> dict:
    """Rules first ($0), then at most `max_calls` Omni questions. Returns {"flags": [...], "omni_calls": n, "rule_issues": [...]}"""
    from . import workflow
    snap = workflow.snapshot_from_project(project)
    rule_issues = [i for i in workflow_rules.check_delivery(snap) + [x for x in workflow_rules.check_storyboard(snap, {})
                                                                      if x["code"] == "beat_not_in_shots"]]
    flags = [{"shot": i["where"], "kind": "rule", "code": i["code"], "message": i["message"], "hard": i["hard"]} for i in rule_issues]
    pid, calls = project.get("id"), 0
    anchors = {a.get("name"): a for a in project.get("anchors") or []}
    todo = []                                                    # (shot id or "anchor", image rel, question dict)
    for a in anchors.values():
        for q in anchor_questions(a):
            if a.get("image"):
                todo.append(("锚点·" + str(a.get("name")), a["image"], {**q, "expect": "yes"}))
            for s in project.get("shots") or []:
                if a.get("name") in (s.get("props") or []) and s.get("keyframe"):
                    todo.append((s.get("id"), s["keyframe"], {**q, "expect": "yes"}))
    for q in lamp_questions(project.get("shots") or []):
        kf = next((s.get("keyframe") for s in project.get("shots") or [] if s.get("id") == q["shot"]), "")
        if kf:
            todo.append((q["shot"], kf, q))
    for where, rel, q in todo[:max_calls]:
        calls += 1
        try:
            res = asker(model, fetch(pid, rel), q["q"])
        except Exception as e:                                                   # a failed check is shown, never silently passed
            flags.append({"shot": where, "kind": "omni", "code": q["code"], "message": f"Omni 检查没有完成：{str(e)[:120]}", "hard": False})
            continue
        yes = parse_yes(res.get("answer"))
        if yes is None or yes != (q.get("expect") == "yes"):
            flags.append({"shot": where, "kind": "omni", "code": q["code"], "hard": True,
                          "message": f"{q['q']} 模型回答「{res.get('answer')}」：{res.get('reason', '')}"})
    return {"flags": flags, "omni_calls": calls, "rule_issues": rule_issues, "skipped_omni": max(0, len(todo) - max_calls)}


# ------------------------------------------------------------------ the evaluation
def _save(me_id: str, fn) -> None:
    with session() as s:
        me = s.get(ModelEval, me_id)
        d = json.loads(json.dumps(me.data or {}))
        fn(d)
        me.data = d


def create(s: Session, task_ids: list[str] | None, who: str = "") -> ModelEval:
    est = estimate(task_ids)
    me = ModelEval(id=new_id("me"), name=f"Media spot check · {est['tasks']} tasks", role="media", models=[OMNI_MODEL],
                   dataset_version_id=subsets.SUBSETS[subsets.CORE]["dataset_version_id"], subset="media-spot", judge_model="rules + omni",
                   status="pending", estimate={"mode": "real", **est}, run_ids={}, created_by=who,
                   data={"mode": "real", "items": {t: {} for t in est["task_ids"]}, "cancel": False})
    s.add(me)
    s.flush()
    return me


def default_runner(task_id: str) -> dict:
    """Runs one task through the real film adapter and returns the finished project. Refuses unless the agent reports real media."""
    from ..adapters import wanjing
    from . import execution
    h = wanjing.health()
    if not h.get("ok"):
        raise RuntimeError(h.get("error") or "video agent not reachable")
    if h.get("media_mode") != "real":
        raise RuntimeError(f"the video agent reports media mode {h.get('media_mode')!r}: a media spot check needs real media")
    B = config.VIDEO_AGENT_URL
    old_cap = requests.get(f"{B}/api/settings", timeout=15).json().get("run_cap_cny")
    requests.post(f"{B}/api/settings", json={"run_cap_cny": CAP_CNY}, timeout=15)       # this task is cut off at the cap
    try:
        with session() as s:
            from ..models import AgentVersion, Task
            task, av = s.get(Task, task_id), s.get(AgentVersion, "av_real")
            exe = execution.execute(s, task, av, context="media_spot")
            pid = (exe.output or {}).get("project_id")
            cost = exe.est_cost_usd
            eid = exe.id
    finally:
        if old_cap is not None:
            requests.post(f"{B}/api/settings", json={"run_cap_cny": old_cap}, timeout=15)
    p = requests.get(f"{config.VIDEO_AGENT_URL}/api/projects/{pid}", timeout=60).json()
    return {"project": p, "execution_id": eid, "cost_usd": cost}


def run_real(me_id: str, runner=None, checker=None) -> None:
    runner, checker = runner or default_runner, checker or check_project
    ACTIVE.add(me_id)
    CANCEL.discard(me_id)
    try:
        with session() as s:
            me = s.get(ModelEval, me_id)
            me.status = "running"
            ids = list((me.data or {}).get("items") or {})
        for tid in ids:
            if me_id in CANCEL:
                raise InterruptedError
            with session() as s:
                cur = ((s.get(ModelEval, me_id).data or {}).get("items") or {}).get(tid) or {}
            if cur.get("status") == "done":
                continue
            try:
                out = runner(tid)
                chk = checker(out["project"])
                item = {"status": "done", "project_id": out["project"].get("id"), "execution_id": out.get("execution_id"),
                        "cost_usd": out.get("cost_usd"), "flags": chk["flags"], "omni_calls": chk["omni_calls"],
                        "hard_flags": sum(1 for f in chk["flags"] if f.get("hard")), "finished": time.time(),
                        "shots": [{"id": s.get("id"), "keyframe": s.get("keyframe"), "has_voice": bool(s.get("audio") or s.get("video_has_voice")),
                                   "dialogue": s.get("dialogue")} for s in out["project"].get("shots") or []]}
            except Exception as e:
                item = {"status": "failed", "error": str(e)[:300]}
            _save(me_id, lambda d, tid=tid, item=item: d["items"].__setitem__(tid, item))
        with session() as s:
            me = s.get(ModelEval, me_id)
            bad = [1 for v in (me.data or {}).get("items", {}).values() if v.get("status") == "failed"]
            me.status = "failed" if bad else "done"
    except InterruptedError:
        with session() as s:
            s.get(ModelEval, me_id).status = "cancelled"
    finally:
        ACTIVE.discard(me_id)
        CANCEL.discard(me_id)


def start_real(me_id: str) -> None:
    threading.Thread(target=run_real, args=(me_id,), daemon=True).start()


def cancel(me_id: str) -> str:
    if me_id in ACTIVE:
        CANCEL.add(me_id)
        return "cancel_requested"
    with session() as s:
        me = s.get(ModelEval, me_id)
        if me.status in ("pending", "running"):
            me.status = "cancelled"
    return "cancelled"


def remaining(me: ModelEval) -> list[str]:
    return [t for t, v in ((me.data or {}).get("items") or {}).items() if v.get("status") != "done"]


def detail(s: Session, me_id: str) -> dict:
    me = s.get(ModelEval, me_id)
    if me is None or me.role != "media":
        raise ValueError("unknown media spot check")
    items = (me.data or {}).get("items") or {}
    done = sum(1 for v in items.values() if v.get("status") == "done")
    flagged = [{"task_id": t, "project_id": v.get("project_id"), "execution_id": v.get("execution_id"), **f}
               for t, v in items.items() for f in v.get("flags") or []]
    return {"id": me.id, "name": me.name, "status": me.status, "estimate": me.estimate, "progress": {"done": done, "total": len(items)},
            "items": items, "queue": sorted(flagged, key=lambda f: (not f.get("hard"), str(f.get("shot")))),
            "hard_flags": sum(1 for f in flagged if f.get("hard")), "has_key": has_key()}


def listing(s: Session) -> list[dict]:
    return [{"id": m.id, "name": m.name, "status": m.status, "created_at": m.created_at,
             "estimate": m.estimate, "queue": sum(len(v.get("flags") or []) for v in ((m.data or {}).get("items") or {}).values())}
            for m in s.scalars(select(ModelEval).where(ModelEval.role == "media").order_by(ModelEval.created_at.desc()))]
