"""Text semantic judge for workflow runs (spec v2.1 §4.3). Reads only text (script, anchors, storyboard,
prompts), never pictures. It is a paid model call, so it runs only when a user asks for it (never on import
or on an ordinary run). Version = model + prompt hash, so any change gives a new version."""
from __future__ import annotations

import ast
import contextlib
import contextvars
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


_OVERRIDE: contextvars.ContextVar[str | None] = contextvars.ContextVar("text_judge_model", default=None)


def model() -> str:
    """spec v5.3 E53-2: a per-call override (using_model), else the explicitly selected text_judge_model, else .env.
    The version below names the model, so annotations from different judges are never mixed."""
    return _OVERRIDE.get() or config.active_model("text_judge_model")


@contextlib.contextmanager
def using_model(name: str | None):
    """Judge with this model inside the block (an explicit choice for one request); None keeps the selection."""
    token = _OVERRIDE.set(name or None)
    try:
        yield
    finally:
        _OVERRIDE.reset(token)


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
    # a stray bracket ("[", "]", "[\n]") is what is left of an array qwen-max wrote as broken JSON
    return s in EMPTY or s.strip(STRIP) == "" or bool(NONE_SAID.match(s.strip(STRIP)))


def _parse_array(s: str):
    """A list written as a string ('["a"]', "['a']", '[{"anchor": "A", "why": "B"}]'), else None."""
    t = s.strip()
    if not (t.startswith("[") and t.endswith("]")):
        return None
    for load in (json.loads, ast.literal_eval):
        try:
            got = load(t)
        except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
            continue
        return got if isinstance(got, list) else None
    return None


def as_list(v) -> list:
    """A list field as a list of items: never a string, so len() counts items, not characters. A stringified array,
    on its own or as an item of a list, is unpacked into its items."""
    if _empty(v):
        return []
    if isinstance(v, str):
        arr = _parse_array(v)
        if arr is not None:
            return as_list(arr)
        parts = [x.strip() for x in SPLIT.split(v)]
        return [x for x in parts if x and not _empty(x)] or [v.strip()]
    if isinstance(v, (list, tuple)):
        out = []
        for x in v:
            if isinstance(x, str) and _parse_array(x) is not None:
                out.extend(as_list(x))
            elif not _empty(x):
                out.append(x)
        return out
    return [v]


_CONFIRM = re.compile(r"符合|一致|匹配|准确|正常|正确|相符|吻合")
_CONTRA = re.compile(r"不符|不一致|不匹配|冲突|矛盾|错|缺|漏|但是|但|然而|却|反而|不同|相反|未|没有|没|并非|不是")
# "没有冲突" / "无明显矛盾" / "未发现问题": a problem word that is denied. Removed before looking for real contrasts, so the
# denial itself no longer reads as one (the old check saw "没有" and "冲突" and called "…一致，没有冲突" a conflict).
_NEGATED = re.compile(r"(?:没有|并无|毫无|无|不存在|未见|未发现)(?:任何|明显)?(?:的)?(?:参考)?"
                      r"(?:冲突|矛盾|不符|不一致|不匹配|问题|缺失|遗漏|异常|错误)")


def _non_conflict(why) -> bool:
    """True when the judge wrote a confirmation ("与镜头内容一致，没有冲突") or a denial ("无明显冲突") instead of a
    conflict. A real contrast left after removing the denials ("却", "但", "不符") keeps it a conflict."""
    if _empty(why):
        return True
    s = str(why)
    stripped = _NEGATED.sub("", s)
    if _CONTRA.search(stripped):
        return False
    return stripped != s or bool(_CONFIRM.search(stripped))


# field names and placeholders the model sometimes leaves as an "anchor" or a bare conflict string
_NOISE = {"anchor", "why", "shots", "covers_script", "follows_skill", "missing_variants", "first_frame_ok",
          "video_prompt_ok", "matches_shot", "actions", "state_changes", "reference_conflicts", "image_prompt",
          "video_prompt", "end_image_prompt"}
# a "conflict" that only compares the prompts with the shot's timing is a first-frame / prompt question, not a reference
# (anchor appearance) conflict: those are scored by first_frame_ok and video_prompt_ok
_PROMPT_TALK = re.compile(r"image_prompt|video_prompt|end_image_prompt|图像提示|视频提示|首帧")
_APPEARANCE = re.compile(r"外观|服装|衣|穿|发型|妆|造型|颜色|色调|参考图|锚点外观|天气|白天|夜|季节|年龄|场景不")


def _prompt_timing_only(why: str) -> bool:
    return bool(_PROMPT_TALK.search(why)) and not _APPEARANCE.search(why)


def _no_anchor(a) -> bool:
    return _empty(a) or str(a).strip() == "?"          # "?" is this module's own placeholder for an unnamed anchor


def _known(name: str, known_anchors) -> bool:
    if not known_anchors:
        return False
    from .workflow_rules import root
    n = str(name).strip()
    return n in known_anchors or root(n) in known_anchors


def as_conflicts(v, known_anchors=None) -> list[dict]:
    """reference_conflicts as [{"anchor", "why"}]: a bare string becomes one conflict whose reason is that string.
    Dropped: confirmations and denials, field names and placeholders, prompt-timing remarks, and (when the snapshot's
    anchors are known) a bare anchor name with no reason."""
    out = []
    for x in as_list(v):
        if isinstance(x, dict):
            anchor, why = x.get("anchor"), x.get("why")
            if str(anchor or "").strip().lower() in _NOISE:
                continue
            if _no_anchor(anchor) and isinstance(why, str) and _parse_array(why) is not None:
                out.extend(as_conflicts(_parse_array(why), known_anchors))      # a stringified array as the reason
                continue
            if isinstance(why, str) and why.strip() and (_non_conflict(why) or _prompt_timing_only(why)):
                continue                                   # {"anchor": "小禾", "why": "无冲突" / "符合描述"}: not a conflict
            if _no_anchor(anchor) and isinstance(why, str) and why.strip().lower() in _NOISE:
                continue                                   # stored {"anchor": "?", "why": "anchor"}
            if _no_anchor(anchor) and isinstance(why, str) and _known(why, known_anchors):
                continue                                   # stored {"anchor": "?", "why": "农人"}: a name, no reason
            if known_anchors and not _no_anchor(anchor) and _empty(why) and _known(anchor, known_anchors):
                continue                                   # {"anchor": "农人"}: a name, no reason
            if not (_no_anchor(anchor) and _empty(why)):
                out.append({**x, "anchor": anchor if not _empty(anchor) else "?", "why": why or ""})
        else:
            s = str(x)
            if s.strip().lower() in _NOISE or _non_conflict(s) or _prompt_timing_only(s) or _known(s, known_anchors):
                continue
            out.append({"anchor": "?", "why": s})
    return out


def known_anchor_names(snap: dict) -> set[str]:
    """The snapshot's anchor names and their root names (a state variant keeps its root: 小禾（湿）is 小禾)."""
    from .workflow_rules import root
    names = {str(a.get("name") or "").strip() for a in (snap or {}).get("anchors") or [] if isinstance(a, dict)}
    return {n for n in names | {root(n) for n in names} if n}


def _missing(v) -> list:
    """missing_variants without the notes that say nothing is missing ("均已通过锚点变体覆盖，没有缺失")."""
    return [m for m in as_list(v) if not (isinstance(m, str) and _non_conflict(m))]


def _flag(v):
    """True / False / None for the three yes-no fields; "false" or "否" as a string means False."""
    if isinstance(v, str):
        s = v.strip().lower()
        return True if s in TRUE else False if s in FALSE else None
    return v


def normalise(j: dict, known_anchors=None) -> dict:
    """One judged shot with every field in the shape the checks expect. Idempotent."""
    j = dict(j or {})
    j["actions"], j["state_changes"] = as_list(j.get("actions")), as_list(j.get("state_changes"))
    j["reference_conflicts"] = as_conflicts(j.get("reference_conflicts"), known_anchors)
    for k in ("first_frame_ok", "video_prompt_ok", "matches_shot"):
        if k in j:
            j[k] = _flag(j[k])
    return j


def shot_ok(j: dict, known_anchors=None) -> bool:
    j = normalise(j, known_anchors)
    return (len(j["actions"]) <= MAX_ACTIONS and len(j["state_changes"]) <= MAX_CHANGES
            and j.get("first_frame_ok") is not False and j.get("video_prompt_ok") is not False
            and j.get("matches_shot") is not False and not j["reference_conflicts"])


def problems(j: dict, known_anchors=None) -> list[tuple[str, str]]:
    """(stage, message) for one judged shot."""
    j = normalise(j, known_anchors)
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


def summarise(res: dict, n_shots: int, require_all: bool = False, known_anchors=None) -> dict:
    """Score = shots without problems / shots. With require_all (the live judge), a reply that judged fewer shots than
    the storyboard has is incomplete: score None ("text_judge_incomplete"), never a 0 for the shots it skipped."""
    res = {**res, "covers_script": _flag(res.get("covers_script")), "follows_skill": _flag(res.get("follows_skill"))}
    shots = [normalise(j, known_anchors) for j in (res.get("shots") or []) if isinstance(j, dict)]
    ok = sum(1 for j in shots if shot_ok(j, known_anchors))
    out = {"shots_ok": ok, "shots_judged": len(shots), "covers_script": res.get("covers_script"),
           "follows_skill": res.get("follows_skill"), "missing_variants": _missing(res.get("missing_variants")), "shots": shots}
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
        for m in _missing(res.get("missing_variants")):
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
            "speaker", "narration", "image_prompt", "video_prompt", "end_image_prompt", "start_state", "end_state")
    base = {"类型": skill or "未指定", "剧本": snap.get("script") or {},
            "锚点": [{k: a.get(k) for k in ("type", "name", "visual_prompt", "variant_of") if a.get(k)} for a in snap.get("anchors") or []]}
    rows = [{k: s.get(k) for k in keep if s.get(k)} for s in shots]
    ids = [str(s.get("id") or f"S{i + 1:02d}") for i, s in enumerate(shots)]
    for r, sid in zip(rows, ids):
        r["id"] = sid
    batches = [list(range(i, min(i + BATCH, len(rows)))) for i in range(0, len(rows), BATCH)]

    def brief_for(b: list[int], part: int, parts: int) -> str:
        brief = {**base, "分镜": [rows[i] for i in b]}
        if parts > 1:
            # coverage of the script is judged on the whole storyboard; only these shots are judged one by one
            brief["说明"] = (f"分镜较长，分 {parts} 批评审，这是第 {part} 批：只逐个评审「分镜」里的镜头；"
                           "「全部分镜概要」只用于判断 covers_script。")
            brief["全部分镜概要"] = [{"id": sid, "action": s.get("action") or s.get("scene") or ""} for sid, s in zip(ids, shots)]
        return json.dumps(brief, ensure_ascii=False)

    def ask(b: list[int], part: int, parts: int) -> list[tuple[dict, list[int]]]:
        """One batch, retried once. spec v5.3 E53-3: when the retry still ends in truncated JSON and the batch has more
        than two shots, its two halves are judged on their own (each with the same rule) and merged afterwards."""
        payload = brief_for(b, part, parts)
        reply = None
        last_err: Exception | None = None
        for _attempt in range(2):
            try:
                cand = llm.chat_json(PROMPT, payload, model=model())
                if isinstance(cand,list):
                    cand = {"shots":cand}
                got = [j for j in (cand.get("shots") or []) if isinstance(j, dict)]
                reply = cand
                last_err = None
                if len(got) >= len(b):
                    break
            except (json.JSONDecodeError, ValueError) as e:
                last_err = e
        if last_err is not None and reply is None:
            if isinstance(last_err, json.JSONDecodeError) and len(b) > 2:
                mid = len(b) // 2
                return ask(b[:mid], part, max(parts, 2)) + ask(b[mid:], part, max(parts, 2))
            raise last_err
        return [(reply, b)]

    pairs: list[tuple[dict, list[int]]] = []
    try:
        for k, b in enumerate(batches, 1):
            pairs.extend(ask(b, k, len(batches)))
    except Exception as e:  # noqa: BLE001
        return {"score": None, "evidence": f"text judge error: {str(e)[:200]}", "detail": {}, "confidence": 0.0}
    replies = [r for r, _ in pairs]
    split = len(pairs) > len(batches)
    res = merge_batches(replies, [[ids[i] for i in b] for _, b in pairs]) if len(pairs) > 1 else replies[0]
    d = summarise(res, len(shots), require_all=True, known_anchors=known_anchor_names(snap))
    d["batches"] = len(batches)
    if split:
        d["split_batches"] = len(pairs)                    # how many calls the halves took (E53-3)
    if d["score"] is None:
        return {"score": None, "confidence": 0.0, "detail": d,
                "evidence": f"text_judge_incomplete: the judge returned {d['shots_judged']}/{len(shots)} shots; not scored"}
    ev = f"{d['shots_ok']}/{len(shots)} 个镜头没有问题" + ("；分镜没有覆盖剧本" if d["covers_script"] is False else "") \
        + ("；剧本不符合类型要求" if d["follows_skill"] is False else "")
    return {"score": d["score"], "evidence": ev, "detail": d, "confidence": 0.8}
