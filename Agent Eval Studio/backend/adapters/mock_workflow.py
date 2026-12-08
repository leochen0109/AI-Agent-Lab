"""Mock workflow outputs for Mock V1 / V2 / V3 (spec v2.1 E12): script, anchors, storyboard, prompts and tool calls
with deliberate, deterministic faults, so the workflow checks can be demonstrated and tested offline.
Everything here is labelled MOCK; it says nothing about the real agent."""
from __future__ import annotations

import random

from ..core.ids import sha
from .base import ExecutionResult

FAULTS = {   # probability per shot (or per run for the run-level ones)
    "V1": {"unknown_ref": 0.30, "bad_enum": 0.25, "prompt_copy": 0.20, "line_long": 0.20, "crowded": 0.40,
           "total_off": 0.6, "ignore_settings": 1.0, "stale_miss": 0.6, "forbidden_tool": 0.5, "tool_fail": 0.08, "states": False},
    "V2": {"unknown_ref": 0.04, "bad_enum": 0.04, "prompt_copy": 0.03, "line_long": 0.10, "crowded": 0.20,
           "total_off": 0.2, "ignore_settings": 0.0, "stale_miss": 0.1, "forbidden_tool": 0.05, "tool_fail": 0.03, "states": False},
    "V3": {"unknown_ref": 0.02, "bad_enum": 0.02, "prompt_copy": 0.02, "line_long": 0.05, "crowded": 0.10,
           "total_off": 0.1, "ignore_settings": 0.0, "stale_miss": 0.5, "forbidden_tool": 0.05, "tool_fail": 0.02, "states": True},
}
SKILL_SECONDS = {"news": 45, "product": 20, "app_promo": 20, "showcase": 15, "mv": 30, "creative": 20}
LINES = ["你也在等雨停吗？", "这本书我找了很久。", "原来你还记得。", "我们走吧。", "灯还亮着。", "明天见。"]


def _req(rng: random.Random, f: dict, spec: dict, task: dict) -> dict:
    settings = dict(spec.get("settings") or {})
    target = float(settings.get("target_duration") or SKILL_SECONDS.get(spec.get("skill") or "", 30))
    if rng.random() < f["ignore_settings"]:
        settings, target = {}, 30.0
    n = max(3, round(target / 5))
    dur = max(2, min(15, round(target / n)))
    names, scene = ["林夏", "阿远"], "旧书店"
    anchors = [{"type": "character", "name": names[0], "visual_prompt": "二十多岁的女生，短发，米色风衣"},
               {"type": "character", "name": names[1], "visual_prompt": "二十多岁的男生，黑框眼镜，灰色毛衣"},
               {"type": "scene", "name": scene, "visual_prompt": "雨天傍晚的旧书店，暖黄台灯，木质书架"}]
    lines, shots, sem = [], [], []
    for i in range(n):
        sid = f"S{i + 1:02d}"
        who = names[i % 2]
        line = LINES[i % len(LINES)]
        if rng.random() < f["line_long"]:
            line = line * 4
        chars = [who] + (["路人甲"] if rng.random() < f["unknown_ref"] else [])
        action = f"{who}抬头看向窗外" if i % 2 == 0 else f"{who}合上书"
        crowded = rng.random() < f["crowded"]
        if crowded:
            action += "，起身，推门，跑进雨里"
        img = f"中景，【{who}】在【{scene}】里，{'低头看书' if i % 2 == 0 else '手里拿着书'}，暖色灯光"
        vid = f"【{who}】{'慢慢抬头' if i % 2 == 0 else '轻轻合上书'}，镜头固定"
        if "路人甲" in chars:
            img += "，背景里有【路人甲】"
        if rng.random() < f["prompt_copy"]:
            img = vid = action
        shot = {"id": sid, "scene": scene, "characters": chars, "props": [], "duration": dur, "action": action,
                "shot_size": "超特写" if rng.random() < f["bad_enum"] else "中景", "angle": "平视", "movement": "固定",
                "dialogue": line, "speaker": who, "narration": "", "image_prompt": img, "video_prompt": vid,
                "status": {"prompts": "done"}}
        if f["states"]:
            shot.update(start_state=f"{who}静止", end_state=f"{who}完成动作", beats=[action.split("，")[0]], state_change=False)
        shots.append(shot)
        lines.append({"type": "dialogue", "speaker": who, "text": line})
        sem.append({"id": sid, "actions": action.split("，"), "state_changes": ["门打开"] if crowded else [],
                    "first_frame_ok": img != action, "video_prompt_ok": True, "matches_shot": True, "reference_conflicts": []})
    if rng.random() < f["total_off"]:
        for s in shots:
            s["duration"] = min(15, round(s["duration"] * 1.6))
    tools = [{"name": n_, "status": "done", "args": {}, "error": ""} for n_ in ("write_script", "design_anchors", "plan_storyboard", "write_prompts", "run_production")]
    if rng.random() < f["tool_fail"]:
        tools[-1].update(status="failed", error="mock: render queue rejected the request")
    return {"kind": "request", "source": "mock", "settings": {**settings, **({"target_duration": target} if not settings else {})},
            "skill": spec.get("skill") if not f["ignore_settings"] else "", "script": {"title": task.get("title", "")[:20],
            "scenes": [{"id": "sc1", "location": scene, "lines": lines}]}, "anchors": anchors, "shots": shots, "tools": tools,
            "film": tools[-1]["status"] == "done", "film_stale": False, "last_message": "已完成（模拟）"}, sem


def _media(snap: dict) -> dict:
    for s in snap["shots"]:
        s.update(keyframe=f"kf_{s['id']}.png", video=f"v_{s['id']}.mp4", status={})
        if s.get("dialogue"):
            s["audio"] = f"a_{s['id']}.wav"
        if s.get("narration"):
            s["narr_audio"] = f"n_{s['id']}.wav"
    for a in snap["anchors"]:
        a.update(image=f"anchor_{a['name']}.png", status={})
    snap.update(film=True, film_stale=False, film_id="film_1.mp4")
    return snap


def _set(snap: dict, path: str, value) -> None:
    if path == "shots.count":
        return
    if path.startswith("shot:"):
        sid, f = path[5:].split(".", 1)
        for s in snap["shots"]:
            if s["id"] == sid:
                s[f] = value
    elif path.startswith("anchor:"):
        name, f = path[7:].split(".", 1)
        for a in snap["anchors"]:
            if a["name"] == name:
                a[f] = value
    else:
        obj = snap
        keys = path.split(".")
        for k in keys[:-1]:
            obj = obj.setdefault(k, {})
        obj[keys[-1]] = value


def _edit(rng: random.Random, f: dict, spec: dict) -> dict:
    import copy
    base = spec.get("base") or {}
    before = _media({"kind": "request", "settings": dict(base.get("settings") or {}), "script": copy.deepcopy(base.get("script") or {}),
                     "anchors": copy.deepcopy(base.get("anchors") or []), "shots": copy.deepcopy(base.get("shots") or []),
                     "tools": []})
    after = copy.deepcopy(before)
    exp = spec.get("expect") or {}
    for c in exp.get("changed") or []:
        if c["path"] == "shots.count":
            gone = exp.get("absent_action") or ""
            idx = next((i for i, s in enumerate(after["shots"]) if gone and gone in s.get("action", "")), len(after["shots"]) - 1)
            after["shots"].pop(idx)
            for i, s in enumerate(after["shots"], 1):
                s["id"] = f"S{i:02d}"
            continue
        val = c.get("equals", None)
        if val is None:
            from ..evaluation.workflow_rules import _get
            val = f"{_get(before, c['path']) or ''}{c.get('contains', '')}（已修改）"
        _set(after, c["path"], val)
    for r in exp.get("renewed") or []:
        for fld in r["fields"]:
            if rng.random() < f["stale_miss"] * 0.5:
                continue                                   # the fault: left as if still current
            key = {"image_prompt": "prompts", "video_prompt": "prompts"}.get(fld, fld)
            target = [s for s in after["shots"] if s["id"] == r.get("shot")] if "shot" in r else \
                [a for a in after["anchors"] if a["name"] == r.get("anchor")]
            for x in target:
                x.setdefault("status", {})[key] = "stale"
    after["film_stale"] = rng.random() >= f["stale_miss"] * 0.3
    used = list(exp.get("require") or [])
    if rng.random() < f["forbidden_tool"]:
        used.append("plan_storyboard")
    after["tools"] = [{"name": n, "status": "done", "args": {}, "error": ""} for n in used]
    if rng.random() < f["tool_fail"] and after["tools"]:
        after["tools"][0].update(status="failed", error="mock: tool rejected its arguments")
    after.update(kind="edit", source="mock", edit={"before": before}, last_message="已修改（模拟）")
    return after


def run(key: str, label: str, task: dict, cfg: dict, emit, disabled: list[str] | tuple = (), local: dict | None = None) -> ExecutionResult:
    """disabled: faults an auto-improvement candidate (spec v5.3 E53-1) has patched out. The random draws stay the same
    (the key is the base version's), so the candidate differs from its base only where the patch says."""
    spec = task["workflow"]
    # local: a model-evaluation simulation (2026-12-08): the model's name seeds the draws, its preset scales every fault
    # probability, and latency / tokens follow the preset. Everything stays MOCK; it says nothing about the real model.
    salt = f"|{local['model']}" if local else ""
    rng = random.Random(int(sha(f"wf|{key}{salt}|{task['fingerprint']}|{cfg.get('config_hash', '')}"), 16))
    f = dict(FAULTS.get(label, FAULTS["V2"]))
    if local:
        f = {k: (round(v * float(local["fault_scale"]), 4) if isinstance(v, float) else v) for k, v in f.items()}
    for k in disabled or ():
        if k in f and k != "states":
            f[k] = 0.0
    res = ExecutionResult(status="succeeded")
    if spec.get("kind") == "edit":
        snap, sem = _edit(rng, f, spec), None
    else:
        snap, sem = _req(rng, f, spec, task)
    for t in snap["tools"]:
        emit(t["name"], "step" if t["status"] == "done" else "error", f"{t['name']} {t['status']} (mock)", {})
        res.tool_calls.append({"name": t["name"], "args": t.get("args") or {}, "result": {"error": t["error"]} if t["error"] else {"ok": True},
                               "status": "ok" if t["status"] == "done" else "error", "latency_s": round(rng.uniform(0.5, 3), 1)})
    res.output = {"workflow": snap, "manifest": {"mock": True, "agent": key, "label": label,
                                                 **({"semantic": {"shots": sem, "covers_script": True, "follows_skill": True}} if sem else {})}}
    res.latency_s = round(rng.uniform(20, 60), 1)
    res.est_cost_usd = 0.0
    if local:
        lo, hi = local["latency_s"]
        res.latency_s = round(rng.uniform(lo, hi), 1)
        res.token_usage = {"calls": int(local["calls"] * rng.uniform(.85, 1.2)), "simulated": True,
                           "input_tokens": int(local["tokens_in"] * rng.uniform(.85, 1.2)),
                           "output_tokens": int(local["tokens_out"] * rng.uniform(.8, 1.25))}
        res.output["manifest"]["simulated_model"] = local["model"]
    return res
