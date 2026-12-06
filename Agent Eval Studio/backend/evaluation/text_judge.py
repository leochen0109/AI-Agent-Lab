"""Text semantic judge for workflow runs (spec v2.1 §4.3). Reads only text (script, anchors, storyboard,
prompts), never pictures. It is a paid model call, so it runs only when a user asks for it (never on import
or on an ordinary run). Version = model + prompt hash, so any change gives a new version."""
from __future__ import annotations

import json
import re

from ..core import config
from ..core.ids import sha
from ..services import llm

PROMPT = """你在审查一个视频创作 Agent 产出的文字方案。只看文字（剧本、锚点外观、分镜、提示词），不评价画面好坏。
锚点外观会被做成参考图交给图像和视频模型，所以它与镜头要求冲突就是错误。
逐个镜头回答：
- actions：镜头里先后发生的独立动作（同时进行的细节不单独算）。
- state_changes：镜头里离散的状态变化，例如灯从灭到亮、门打开、换下外套、人倒下。
- first_frame_ok：image_prompt 描绘的是动作开始之前的画面（不是结果）。
- video_prompt_ok：video_prompt 只写这几秒里的变化，且与本镜头动作一致，没有引入别的内容。
- matches_shot：两段提示词与本镜头的动作、景别、出场角色一致。
- reference_conflicts：本镜头引用的锚点外观与镜头内容冲突之处，例如镜头是平静海面却引用暴风雨场景、角色已脱下雨衣却引用穿雨衣的外观、白天引用夜景。
整体回答：
- covers_script：分镜是否覆盖了剧本的主要情节。
- follows_skill：剧本是否符合给出的类型要求（没有给出时为 true）。
- missing_variants：外观或状态明显不同、本该单独有一个锚点变体的地方。
actions、state_changes、reference_conflicts 必须是 JSON 数组（例如 ["动作1"] 或 []），不能是字符串；没有时用 []。
只输出 JSON：
{"shots":[{"id":"S01","actions":["…"],"state_changes":[],"first_frame_ok":true,"video_prompt_ok":true,
"matches_shot":true,"reference_conflicts":[{"anchor":"名称","why":"原因"}]}],
"covers_script":true,"follows_skill":true,"missing_variants":["…"]}"""

MAX_ACTIONS, MAX_CHANGES = 2, 1


def model() -> str:
    return config.TEXT_JUDGE_MODEL


def version() -> str:
    return f"text:{model()}:p{sha(PROMPT)[:8]}"


def available() -> bool:
    return llm.available()


# ------------------------------------------------------------------ defensive parsing of the judge's reply
# Models (qwen-max seen live) sometimes return list fields as strings: "actions": "暴雨倾盆的江南古镇全景…" or
# "reference_conflicts": "". len() of a string counts characters, which made every shot look crowded. Normalise first.
EMPTY = {"", "无", "没有", "暂无", "none", "null", "n/a", "na", "[]", "-"}
SPLIT = re.compile(r"[；;\n]+")
TRUE, FALSE = {"true", "yes", "是", "对"}, {"false", "no", "否", "不是", "错"}


def _empty(v) -> bool:
    return v is None or (isinstance(v, str) and v.strip().lower() in EMPTY)


def as_list(v) -> list:
    """A list field as a list of items: never a string, so len() counts items, not characters."""
    if _empty(v):
        return []
    if isinstance(v, str):
        parts = [x.strip() for x in SPLIT.split(v)]
        return [x for x in parts if x and x.lower() not in EMPTY] or [v.strip()]
    if isinstance(v, (list, tuple)):
        return [x for x in v if not _empty(x)]
    return [v]


def as_conflicts(v) -> list[dict]:
    """reference_conflicts as [{"anchor", "why"}]: a bare string becomes one conflict whose reason is that string."""
    out = []
    for x in as_list(v):
        if isinstance(x, dict):
            if not (_empty(x.get("anchor")) and _empty(x.get("why"))):
                out.append({**x, "anchor": x.get("anchor") or "?", "why": x.get("why") or ""})
        else:
            out.append({"anchor": "?", "why": str(x)})
    return out


def _flag(v):
    """True / False / None for the three yes-no fields; "false" or "否" as a string means False."""
    if isinstance(v, str):
        s = v.strip().lower()
        return True if s in TRUE else False if s in FALSE else None
    return v


def normalise(j: dict) -> dict:
    """One judged shot with every field in the shape the checks expect. Idempotent."""
    j = dict(j or {})
    j["actions"], j["state_changes"] = as_list(j.get("actions")), as_list(j.get("state_changes"))
    j["reference_conflicts"] = as_conflicts(j.get("reference_conflicts"))
    for k in ("first_frame_ok", "video_prompt_ok", "matches_shot"):
        if k in j:
            j[k] = _flag(j[k])
    return j


def shot_ok(j: dict) -> bool:
    j = normalise(j)
    return (len(j["actions"]) <= MAX_ACTIONS and len(j["state_changes"]) <= MAX_CHANGES
            and j.get("first_frame_ok") is not False and j.get("video_prompt_ok") is not False
            and j.get("matches_shot") is not False and not j["reference_conflicts"])


def problems(j: dict) -> list[tuple[str, str]]:
    """(stage, message) for one judged shot."""
    j = normalise(j)
    out = []
    if len(j.get("actions") or []) > MAX_ACTIONS or len(j.get("state_changes") or []) > MAX_CHANGES:
        out.append(("storyboard", f"动作 {len(j.get('actions') or [])} 个、状态变化 {len(j.get('state_changes') or [])} 处，过于拥挤"))
    if j.get("first_frame_ok") is False:
        out.append(("prompts", "首帧不是起始状态"))
    if j.get("video_prompt_ok") is False:
        out.append(("prompts", "视频提示词不只描述变化"))
    if j.get("matches_shot") is False:
        out.append(("prompts", "提示词与镜头不一致"))
    for c in j["reference_conflicts"]:
        out.append(("anchors", f"参考冲突：{c.get('anchor', '?')}，{c.get('why', '')}"))
    return out


def summarise(res: dict, n_shots: int) -> dict:
    res = {**res, "covers_script": _flag(res.get("covers_script")), "follows_skill": _flag(res.get("follows_skill"))}
    shots = [normalise(j) for j in (res.get("shots") or []) if isinstance(j, dict)]
    ok = sum(1 for j in shots if shot_ok(j))
    score = ok / max(n_shots, len(shots), 1)
    if res.get("covers_script") is False or res.get("follows_skill") is False:
        score *= 0.8
    return {"score": round(score, 4), "shots_ok": ok, "shots_judged": len(shots), "covers_script": res.get("covers_script"),
            "follows_skill": res.get("follows_skill"), "missing_variants": as_list(res.get("missing_variants")),
            "shots": shots}


def judge(snap: dict, skill: str = "") -> dict:
    """{"score": 0..1 | None, "evidence", "detail"}. Never raises."""
    shots = snap.get("shots") or []
    if not shots:
        return {"score": 0.0, "evidence": "没有分镜可评", "detail": {}, "confidence": 1.0}
    if not available():
        return {"score": None, "evidence": "text judge unavailable (no key or offline)", "detail": {}, "confidence": 0.0}
    keep = ("id", "scene", "characters", "props", "shot_size", "angle", "movement", "duration", "action", "dialogue",
            "speaker", "narration", "image_prompt", "video_prompt", "end_image_prompt")
    brief = {"类型": skill or "未指定", "剧本": snap.get("script") or {},
             "锚点": [{k: a.get(k) for k in ("type", "name", "visual_prompt", "variant_of") if a.get(k)} for a in snap.get("anchors") or []],
             "分镜": [{k: s.get(k) for k in keep if s.get(k)} for s in shots]}
    try:
        res = llm.chat_json(PROMPT, json.dumps(brief, ensure_ascii=False), model=model())
    except Exception as e:  # noqa: BLE001
        return {"score": None, "evidence": f"text judge error: {str(e)[:200]}", "detail": {}, "confidence": 0.0}
    d = summarise(res, len(shots))
    ev = f"{d['shots_ok']}/{len(shots)} 个镜头没有问题" + ("；分镜没有覆盖剧本" if d["covers_script"] is False else "") \
        + ("；剧本不符合类型要求" if d["follows_skill"] is False else "")
    return {"score": d["score"], "evidence": ev, "detail": d, "confidence": 0.8}
