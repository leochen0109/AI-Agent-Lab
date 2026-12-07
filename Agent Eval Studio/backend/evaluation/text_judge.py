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
# "no conflict" said in words (qwen-max answered "无冲突" on every shot of a live run, which read as one conflict each)
NONE_SAID = re.compile(r"^(无|没有|暂无|不存在)(任何)?(明显的?)?(的)?(参考)?(冲突|问题)?$|^(none|no conflicts?|n/?a|nil)$")
STRIP = " \t\r\n。.！!，,；;:：\"'“”‘’（）()[]【】"
SPLIT = re.compile(r"[；;\n]+")
TRUE, FALSE = {"true", "yes", "是", "对"}, {"false", "no", "否", "不是", "错"}


def _empty(v) -> bool:
    if v is None:
        return True
    if not isinstance(v, str):
        return False
    s = v.strip().lower()
    return s in EMPTY or bool(NONE_SAID.match(s.strip(STRIP)))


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


_CONFIRM = re.compile(r"符合|一致|匹配|准确|正常|正确|相符|吻合")
_CONTRA = re.compile(r"不符|不一致|不匹配|冲突|矛盾|错|缺|漏|但是|但|然而|却|反而|不同|相反|未|没有|没|并非|不是")


def _non_conflict(why: str) -> bool:
    """True when the judge wrote a positive confirmation note instead of an actual conflict."""
    if _empty(why):
        return True
    return bool(_CONFIRM.search(why)) and not bool(_CONTRA.search(why))


def as_conflicts(v) -> list[dict]:
    """reference_conflicts as [{"anchor", "why"}]: a bare string becomes one conflict whose reason is that string."""
    out = []
    for x in as_list(v):
        if isinstance(x, dict):
            why = x.get("why")
            if isinstance(why, str) and why.strip() and _non_conflict(why):
                continue                                   # {"anchor": "小禾", "why": "无冲突" / "符合描述"}: not a conflict
            if not (_empty(x.get("anchor")) and _empty(why)):
                out.append({**x, "anchor": x.get("anchor") or "?", "why": x.get("why") or ""})
        else:
            s = str(x)
            if not _non_conflict(s):
                out.append({"anchor": "?", "why": s})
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


def summarise(res: dict, n_shots: int, require_all: bool = False) -> dict:
    """Score = shots without problems / shots. With require_all (the live judge), a reply that judged fewer shots than
    the storyboard has is incomplete: score None ("text_judge_incomplete"), never a 0 for the shots it skipped."""
    res = {**res, "covers_script": _flag(res.get("covers_script")), "follows_skill": _flag(res.get("follows_skill"))}
    shots = [normalise(j) for j in (res.get("shots") or []) if isinstance(j, dict)]
    ok = sum(1 for j in shots if shot_ok(j))
    out = {"shots_ok": ok, "shots_judged": len(shots), "covers_script": res.get("covers_script"),
           "follows_skill": res.get("follows_skill"), "missing_variants": as_list(res.get("missing_variants")), "shots": shots}
    if require_all and len(shots) < n_shots:
        return {"score": None, "incomplete": True, "reason": "text_judge_incomplete", **out}
    score = ok / max(n_shots, len(shots), 1)
    if res.get("covers_script") is False or res.get("follows_skill") is False:
        score *= 0.8
    return {"score": round(score, 4), **out}


BATCH = 6          # shots per call: qwen-max truncated JSON on 9 to 14 shot storyboards judged in one call


def _all(vals: list):
    """Merge a yes-no field over batches: False if any batch said False, True if all said True, else None."""
    vals = [_flag(v) for v in vals]
    return False if False in vals else True if vals and all(v is True for v in vals) else None


def merge_batches(replies: list[dict], batches: list[list[str]]) -> dict:
    """One reply from per-batch replies. Each batch keeps only the shots it was asked about (matched by id, or by
    position when the model left the id out), so a shot is never counted twice or credited to the wrong batch."""
    shots, seen, missing = [], set(), []
    for res, ids in zip(replies, batches):
        got = [j for j in (res.get("shots") or []) if isinstance(j, dict)]
        for i, j in enumerate(got):
            sid = j.get("id") or (ids[i] if i < len(ids) else None)
            if sid in ids and sid not in seen:
                seen.add(sid)
                shots.append({**j, "id": sid})
        for m in as_list(res.get("missing_variants")):
            if m not in missing:
                missing.append(m)
    order = {sid: k for k, sid in enumerate(i for ids in batches for i in ids)}
    shots.sort(key=lambda j: order.get(j["id"], 1 << 30))
    return {"shots": shots, "covers_script": _all([r.get("covers_script") for r in replies]),
            "follows_skill": _all([r.get("follows_skill") for r in replies]), "missing_variants": missing}


def judge(snap: dict, skill: str = "") -> dict:
    """{"score": 0..1 | None, "evidence", "detail"}. Never raises."""
    shots = snap.get("shots") or []
    if not shots:
        return {"score": 0.0, "evidence": "没有分镜可评", "detail": {}, "confidence": 1.0}
    if not available():
        return {"score": None, "evidence": "text judge unavailable (no key or offline)", "detail": {}, "confidence": 0.0}
    keep = ("id", "scene", "characters", "props", "shot_size", "angle", "movement", "duration", "action", "dialogue",
            "speaker", "narration", "image_prompt", "video_prompt", "end_image_prompt")
    base = {"类型": skill or "未指定", "剧本": snap.get("script") or {},
            "锚点": [{k: a.get(k) for k in ("type", "name", "visual_prompt", "variant_of") if a.get(k)} for a in snap.get("anchors") or []]}
    rows = [{k: s.get(k) for k in keep if s.get(k)} for s in shots]
    ids = [str(s.get("id") or f"S{i + 1:02d}") for i, s in enumerate(shots)]
    for r, sid in zip(rows, ids):
        r["id"] = sid
    batches = [list(range(i, min(i + BATCH, len(rows)))) for i in range(0, len(rows), BATCH)]
    replies = []
    try:
        for b in batches:
            brief = {**base, "分镜": [rows[i] for i in b]}
            if len(batches) > 1:
                # coverage of the script is judged on the whole storyboard; only these shots are judged one by one
                brief["说明"] = (f"分镜较长，分 {len(batches)} 批评审，这是第 {batches.index(b) + 1} 批：只逐个评审「分镜」里的镜头；"
                               "「全部分镜概要」只用于判断 covers_script。")
                brief["全部分镜概要"] = [{"id": sid, "action": s.get("action") or s.get("scene") or ""} for sid, s in zip(ids, shots)]
            payload = json.dumps(brief, ensure_ascii=False)
            reply = None
            last_err: Exception | None = None
            for _attempt in range(2):
                try:
                    cand = llm.chat_json(PROMPT, payload, model=model())
                    got = [j for j in (cand.get("shots") or []) if isinstance(j, dict)]
                    reply = cand
                    last_err = None
                    if len(got) >= len(b):
                        break
                except (json.JSONDecodeError, ValueError) as e:
                    last_err = e
            if last_err is not None and reply is None:
                raise last_err
            replies.append(reply)
    except Exception as e:  # noqa: BLE001
        return {"score": None, "evidence": f"text judge error: {str(e)[:200]}", "detail": {}, "confidence": 0.0}
    res = merge_batches(replies, [[ids[i] for i in b] for b in batches]) if len(batches) > 1 else replies[0]
    d = summarise(res, len(shots), require_all=True)
    d["batches"] = len(batches)
    if d["score"] is None:
        return {"score": None, "confidence": 0.0, "detail": d,
                "evidence": f"text_judge_incomplete: the judge returned {d['shots_judged']}/{len(shots)} shots; not scored"}
    ev = f"{d['shots_ok']}/{len(shots)} 个镜头没有问题" + ("；分镜没有覆盖剧本" if d["covers_script"] is False else "") \
        + ("；剧本不符合类型要求" if d["follows_skill"] is False else "")
    return {"score": d["score"], "evidence": ev, "detail": d, "confidence": 0.8}
