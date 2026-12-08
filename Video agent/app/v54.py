"""V5.4 policy helpers (pure, offline-testable): which shots get reference-image video, when a planned end frame is worth
using, what a prop must never be drawn as, and which shots deserve a model spot check.

Every switch defaults to today's behaviour except prop constraints, which only add words to prompts."""
from __future__ import annotations

import re

R2V_POLICIES = ("off", "smart")                 # off: the project's video_mode decides (default)
KF2V_POLICIES = ("off", "smart", "always")      # always: every planned end frame is used (today's behaviour, default)
VIDEO_QA_MODES = ("off", "spot", "full")        # off: video_review / video_max_attempts as before (default)
R2V_MAX_REFS = 9
SPOT_MAX_ATTEMPTS = 2


# ---------------------------------------------------------------- B1 reference images
def shot_video_mode(shot: dict, base_mode: str, s: dict, ref_count: int, drives_lips: bool) -> str:
    """Per-shot video mode. Only an i2v project with r2v_policy=smart is routed; a lip-sync shot keeps i2v because the
    driving voice and a reference list are separate request shapes. A shot needs at least two references (two characters,
    or a character with a story prop) to be worth the loss of the exact keyframe."""
    if base_mode != "i2v" or (s.get("r2v_policy") or "off") != "smart":
        return base_mode
    if drives_lips or not 2 <= ref_count <= R2V_MAX_REFS:
        return base_mode
    chars = len(shot.get("characters") or [])
    props = len(shot.get("props") or [])
    return "r2v" if chars >= 2 or (chars >= 1 and props >= 1) else base_mode


def end_frame_wanted(shot: dict, s: dict) -> tuple[bool, str]:
    """Is the planned end frame worth using? 'smart' skips the cases where a forced last frame makes the motion stiff:
    several state changes in one shot, a very short shot, or a start and end state that barely differ."""
    pol = s.get("kf2v_policy") or "always"
    if pol == "always":
        return True, ""
    if pol == "off":
        return False, "尾帧策略为关闭，未使用尾帧"
    changes = shot.get("state_changes") or []
    try:
        dur = float(shot.get("duration") or 0)
    except (TypeError, ValueError):
        dur = 0.0
    a, b = re.sub(r"\W+", "", str(shot.get("start_state") or "")), re.sub(r"\W+", "", str(shot.get("end_state") or ""))
    if len(changes) != 1:
        return False, "本镜头状态变化不止一处，强行锁尾帧会让动作僵硬，只用首帧"
    if dur < 3:
        return False, "镜头不足 3 秒，尾帧插值会显得僵硬，只用首帧"
    if a and b and a == b:
        return False, "起止状态没有明显差别，不需要尾帧"
    return True, ""


# ---------------------------------------------------------------- B3 prop and keyframe guardrails
_HALF = re.compile(r"半(?:块|枚|只|个|片|月)?|一半|残(?:块|片)|断(?:成|开)")
_PHONE = re.compile(r"手机|电话|智能机")
_LAMP = re.compile(r"台灯|灯|电视|屏幕|电脑")


def constraints_for(anchor: dict) -> list[str]:
    """What this prop must (not) look like. An explicit `constraints` (list or text) wins; otherwise the usual
    continuity traps are derived from its name and description."""
    if anchor.get("type") != "prop":
        return []
    ex = anchor.get("constraints")
    if ex:
        return [str(x).strip() for x in ([ex] if isinstance(ex, str) else ex) if str(x).strip()]
    name, text = str(anchor.get("name") or ""), " ".join(str(anchor.get(k) or "") for k in ("name", "description", "visual_prompt"))
    out = []
    if _HALF.search(name) or re.search(r"仅一半|只有一半|半块|半枚|半月形|断口", text):
        out.append("只有残缺的一半，断口清晰可见；不得画成完整的一整块，也不得画成两半拼在一起")
    if _PHONE.search(name):
        out.append("朝向必须与镜头一致：正面只见屏幕与听筒，没有后置摄像头；背面才有摄像头模组，不得在屏幕一侧画出摄像头")
    if _LAMP.search(name) and re.search(r"(开着|亮着|熄灭|关着|关闭|点亮)", text):
        out.append("开关状态必须与剧本和上一镜一致，同一镜头里不得前后矛盾")
    return out


def shot_constraints(shot: dict, anchors: list[dict]) -> list[str]:
    """Constraint lines for the props that appear in this shot."""
    names = set(shot.get("props") or []) | {n for n in re.findall(r"【([^】]+)】", str(shot.get("image_prompt") or ""))}
    out = []
    for a in anchors:
        if a.get("name") in names:
            out += [f"【{a['name']}】{c}" for c in constraints_for(a)]
    return out


def constraint_negative(lines: list[str]) -> str:
    if not lines:
        return ""
    neg = []
    joined = "".join(lines)
    if "完整的一整块" in joined:
        neg.append("完整整块的道具，道具拼合成一体")
    if "后置摄像头" in joined:
        neg.append("屏幕一侧出现后置摄像头")
    if "开关状态" in joined:
        neg.append("灯光状态前后矛盾")
    return "，".join(neg)


_CONTRA = (("完整的一整块", re.compile(r"完整|拼合|合二为一|合成一|整块")), ("后置摄像头", re.compile(r"后置|摄像头")))


def prop_conflicts(shots: list[dict], anchors: list[dict]) -> list[dict]:
    """Pre-check ($0): a shot whose own prompt asks for what the prop's constraint forbids (a half pendant 'joined into a
    whole', a phone screen 'with its camera'). Returned as soft review findings, never blocking."""
    out = []
    for s in shots:
        lines = shot_constraints(s, anchors)
        if not lines:
            continue
        text = " ".join(str(s.get(k) or "") for k in ("action", "image_prompt", "video_prompt"))
        for needle, rx in _CONTRA:
            if any(needle in l for l in lines) and rx.search(text):
                hit = next(l for l in lines if needle in l)
                out.append({"code": "review_prop_conflict", "where": s.get("id") or "?",
                            "message": f"镜头提示词里的写法可能违背道具约束：{hit}"})
                break
    return out


# ---------------------------------------------------------------- B4 spot check
def qa_plan(shot: dict, anchors: list[dict], s: dict, base_review: bool, base_tries: int, real_run: bool) -> tuple[bool, int]:
    """(model review on, attempts) for one shot. off: exactly the existing settings. spot: only dialogue shots and shots
    with a constrained prop, at most SPOT_MAX_ATTEMPTS tries. full: every shot."""
    mode = s.get("video_qa_mode") or "off"
    if not real_run or mode == "off":
        return base_review, base_tries
    if mode == "full":
        return True, max(base_tries, 2)
    picked = bool((shot.get("dialogue") or "").strip()) or bool(shot_constraints(shot, anchors))
    return (True, min(SPOT_MAX_ATTEMPTS, max(base_tries, 2))) if picked else (base_review, base_tries)
