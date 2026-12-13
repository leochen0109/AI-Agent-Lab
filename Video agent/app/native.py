"""V6 native audio-video pipeline (see ../V6_Spec.md §2).

One HappyWan call renders a whole *segment*: several shots, the dialogue, voice-over narration, sound effects and music
in one pass. The storyboard therefore has two levels:

    segment  G01 .. Gnn   one video call, 5-45 s (settings.segment_seconds, default 10)
    shot     S01 .. Snn   one camera cut inside a segment, 1-6 s

Shots keep the S01 ids and the field names the UI, edit tools and Studio already read; each shot carries `segment` and
`offset` (seconds from the start of its segment). Segment metadata lives in project["segments"].

Removed from this path on purpose: keyframes, end frames, TTS, post lip-sync, AI music. Consistency across segments
comes from the anchors' reference images (cited as @图1, @图2, ... in every segment prompt) plus a fixed look and voice
description per character.

V6 Rev 4 (产品优化方案 A2/A3): the director follows the storyboard rules distilled from clipshot and the segment prompt
follows the official HappyWan prompt guide (happywan-pe); both live in app/agents/craft.py. Every shot keeps one event
(action_count == 1) with start_state and end_state; adjacent shots of a segment share one generation.

Only projects with settings.pipeline == "native" use this module; older projects keep the classic pipeline.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import time
from pathlib import Path

from . import prop_guard, llm, media, qa, runs, settings, store, trace, validate
from .agents import craft, crew
from .providers.dashscope import VOICES

NATIVE = "native"
CUT_MIN_S, CUT_MAX_S = 1, 6
STATIC_MAX_S = 4            # a wordless shot longer than this is "one picture held too long" (A2)
SEG_MIN_S = 5
SEG_DEFAULT_S = 10          # default target per call: a re-render stays cheap and cross-shot consistency stays high
SEG_HARD_MAX_S = 45         # V6 S3: HappyWan renders 2-45 s per call; the plan allows segments of 5-45 s
MAX_REFS = 50
CHARS_PER_S = 4.0
FAST_CHARS_PER_S = 5.5       # still natural for a native-audio model; beyond this a line must be split
PROMPT_LIMIT = 25000
REVIEW_MODES = ("auto_pass", "auto_fixed", "needs_user", "user_confirmed")


# ====================================================================== mode
def is_native(p: dict | None) -> bool:
    return bool(p) and ((p.get("settings") or {}).get("pipeline") == NATIVE)


def default_pipeline(s: dict | None = None) -> str:
    s = s or settings.load()
    return NATIVE if (s.get("pipeline_default") or NATIVE) == NATIVE else "classic"


def seg_limits(p: dict | None = None, s: dict | None = None) -> tuple[int, int, int]:
    """(min, target, max) segment seconds for this project."""
    s = s or settings.load()
    st = (p or {}).get("settings") or {}
    try:
        target = int(st.get("segment_seconds") or s.get("segment_seconds") or SEG_DEFAULT_S)
    except (TypeError, ValueError):
        target = SEG_DEFAULT_S
    target = max(SEG_MIN_S, min(SEG_HARD_MAX_S, target))
    hi = max(target, min(SEG_HARD_MAX_S, target + max(5, target // 2)))
    return SEG_MIN_S, target, hi


def shots_per_segment(target: int) -> tuple[int, int]:
    """How many cuts one call should hold: 2-5 at 10 s, up to about one cut per 3 s for long segments."""
    return 2, max(5, -(-target // 3))


# ====================================================================== director (A2, A3)
DIRECTOR_SYS = """你是「万镜」视频创作团队的导演 / 分镜师 Agent。视频模型 HappyWan 一次调用生成一个「片段」：
片段里有多个镜头切换，人物对白、画外旁白、音效和配乐也在同一次生成里出来。你的任务是把剧本拆成片段，再把每个片段拆成镜头。

{storyboard_craft}
{physics_craft}
{text_craft}
{prop_craft}

节奏与信息量：
1. 镜头要短而满。每个镜头 1-4 秒，最长 6 秒且只用于一句较长的台词；没有台词和旁白的镜头不超过 4 秒。
2. 每个镜头的 action 写出可见的具体动作，并至少再写一样：表情或眼神、手上的细节、镜头运动、环境变化（光、雨、人流、物件）。
   关键动作完成后允许停一拍，不必追加新动作。不要写「人物站着」「镜头停留」「画面静止」这种只放一张图的镜头。action 写 20-60 字，具体可拍，不用空泛形容词。
3. 片段：同一场景、同一段连续时间放在一个片段里；换场景或时间跳跃就开新片段。每个片段约 {seg_target} 秒
   （{seg_min}-{seg_max} 秒），含 {shots_min}-{shots_max} 个镜头。片段时长 = 其中镜头时长之和。每个片段用 beat 写一句「这一段发生了什么」。

声音（模型原生生成，不再后期配音）：
4. 剧本里的台词和旁白必须逐字照录到某个镜头的 dialogue / narration，不能漏、不能改写；tone 写说话的语气（如「压低声音，急促」）。
   一个镜头最多一个说话人（speaker 必须写进 characters）；多人对话拆成正反打。台词加旁白的字数不超过 (duration-0.5)×4。
5. narration 是画外旁白；sfx 写本镜头的关键音效（脚步、开门、雨声、杯子碰撞），没有就留空。
6. 每个片段写 music（配乐的情绪、乐器、强弱变化；不要配乐就写「无配乐」）和 ambience（环境声）。

道具连续性（防穿帮）：
7. 镜头里出现或被提到的每个道具，都写进 props，并在 prop_states 里写清它此刻的「位置/在谁手里 + 状态」，
   例如 {{"玉佩":"系在女主颈间的红绳上，完好"}}、{{"玉佩":"在男主右手掌心"}}。状态要和前一个镜头衔接；
   道具不会自己碎裂、复原、变成另一个样子或换到别人手里，除非 action 或 transition_note 明示交接或硬切前后状态。

引用规则：
8. scene / characters / props 只能逐字使用给定锚点名称（含括号），只列画面中可见的；片段的 scene 填该片段的主场景锚点。
   景别从：大远景/远景/全景/中景/近景/特写/大特写；角度从：平视/俯视/仰视/鸟瞰/过肩/主观视角/荷兰角；
   运镜从：固定/缓慢推进/拉远/左摇/右摇/跟拍/环绕/升降/手持 中选。transition 从：切/淡入/淡出/叠化 中选，默认切。
9. 输出前自行相加：全部片段时长之和与目标总时长相差不超过 10%。
10. 修改已有分镜时，没有改动的片段在 keep_id 填原片段 id。

只输出 JSON：
{{"segments":[{{"keep_id":"","scene":"场景锚点名","beat":"这一段发生的核心事件","music":"配乐描述","ambience":"环境声",
 "layout":"一句空间锚点","transition":"切","transition_note":"",
 "shots":[{{"shot_size":"全景","angle":"平视","movement":"缓慢推进","duration":3,"characters":["角色名"],"props":[],
   "risk":"","physics":[],"action":"具体画面：谁在做什么、表情、细节、环境变化","start_state":"镜头开始时的可见状态","end_state":"镜头结束时变成的状态",
   "action_count":1,"intent":"观众此刻知道或感受到什么","dialogue":"","speaker":"","tone":"","narration":"","sfx":"音效","prop_states":{{}}}},
  {{"shot_size":"近景","angle":"过肩","movement":"固定","duration":2,"characters":["角色名"],"props":["道具名"],
   "risk":"liquid","physics":["左手托稳杯底","水流细而连续，落点在杯中央","水不溢出杯沿"],
   "action":"右手倾壶，水落入杯中，杯身微沉，壶回正后水流停住","start_state":"…","end_state":"…","action_count":1,"intent":"…","dialogue":"台词原文","speaker":"角色名",
   "tone":"语气","narration":"","sfx":"","prop_states":{{"道具名":"在谁手里/在哪里 + 状态"}}}}]}}]}}"""

_SEG_KEYS = ("scene", "beat", "music", "ambience", "transition", "transition_note", "layout")
_SHOT_KEYS = ("shot_size", "angle", "movement", "duration", "characters", "props", "action", "start_state", "end_state",
              "action_count", "intent", "dialogue", "speaker", "tone", "narration", "sfx", "prop_states", "risk", "physics", "screen_text")


def director_system(p: dict) -> str:
    lo, target, hi = seg_limits(p)
    smin, smax = shots_per_segment(target)
    return DIRECTOR_SYS.format(seg_target=target, seg_min=lo, seg_max=hi, shots_min=smin, shots_max=smax,
                               storyboard_craft=craft.STORYBOARD_CRAFT, physics_craft=craft.PHYSICS_CRAFT,
                               text_craft=craft.TEXT_CRAFT, prop_craft=prop_guard.DIRECTOR)


def current_board(p: dict) -> list[dict]:
    shots = {s["id"]: s for s in p.get("shots") or []}
    out = []
    for g in p.get("segments") or []:
        out.append({"id": g["id"], **{k: g.get(k) for k in _SEG_KEYS},
                    "shots": [{"id": sid, **{k: shots[sid].get(k) for k in _SHOT_KEYS}}
                              for sid in g.get("shot_ids") or [] if sid in shots]})
    return out


def plan_segments(p: dict, instruction: str = "") -> dict:
    """Director call (with one repair pass on hard-rule failures). Returns {"segments": [...], "_issues": [...]}."""
    st = p["settings"]
    target = crew._target(p, instruction)
    parts = [
        f"剧本：{crew._compact(p.get('script'))}",
        f"原始需求：{p.get('brief','')}。数字、指定主体和声音形式都要落实到镜头。",
        f"锚点：{crew._compact(crew.anchor_briefs(p))}",
        f"叙事方式：{crew.NARRATIVE.get(st.get('narrative_mode', 'dialogue'))}；目标总时长约 {st.get('target_duration', 60)} 秒；"
        f"画幅 {st.get('aspect')}",
        crew._language_line(p, "storyboard"),
        crew._skill_guide(p),
    ]
    if p.get("segments") and instruction:
        parts.append(f"当前分镜：{crew._compact(current_board(p))}\n修改要求：{instruction}\n输出修改后的完整片段列表。")
    elif instruction:
        parts.append(f"补充要求：{instruction}")
    coverage = not instruction and not llm.is_fixed_story()
    anchors = p.get("anchors", [])

    def check(d):
        segs = normalize(d)
        d["_fitted"] = fit(segs, anchors)
        d["_fitted"] += fit_duration(segs, target, seg_limits(p), p.get("brief"))
        d["segments"] = segs
        issues = check_board(segs, anchors, p.get("script"), target, coverage, seg_limits(p))
        lines = [{"type": key, "text": sh.get(key)} for g in segs for sh in g["shots"]
                 for key in ("dialogue","narration","action","subtitle","start_state","end_state")]
        return issues + validate.requirement_issues(p.get("brief"), lines)

    system, user = director_system(p), "\n\n".join(x for x in parts if x)
    data, issues = crew._ask("segments", p, system, user, 0.6, check, physics_v=craft.PHYSICS_VERSION, text_v=craft.TEXT_VERSION, prop_v=prop_guard.VERSION, attempt=1)
    hard = lambda found: sum(1 for i in found if not str(i.get("code", "")).startswith("review_"))
    if hard(issues):
        blocking = [i for i in issues if not i["code"].startswith("review_")]
        fix = (f"{user}\n\n你上一版输出的片段分镜：\n{crew._compact({'segments': data.get('segments')})}\n\n"
               f"它违反了以下硬性规则。请逐条修正后重新输出完整的片段分镜 JSON（顶层必须是 {{\"segments\": [...]}}，"
               f"每个片段必须有 shots，不要输出剧本）：\n{validate.render(blocking)}")
        try:
            data2, issues2 = crew._ask("segments", p, system, fix, 0.3, check, physics_v=craft.PHYSICS_VERSION, text_v=craft.TEXT_VERSION, prop_v=prop_guard.VERSION, attempt=2, repair_of=blocking)
            # a repair that lost the board (no shots, or a script instead of segments) is never taken
            if _shot_count(data2) and (hard(issues2), len(issues2)) <= (hard(issues), len(issues)):
                data, issues = data2, issues2
                data["_repaired"] = True
        except llm.LLMError as e:
            print(f"[segments] repair call failed: {e}")
    if not _shot_count(data):
        raise llm.LLMError("导演没有返回任何镜头（两次都没有拿到有效的片段分镜），请重试")
    # Check once, after repair selection. Text advisories cannot initiate a repair call.
    source = "\n".join([p.get("brief") or "", instruction or "", crew._compact(p.get("script") or {})])
    number = 0
    for segment in data["segments"]:
        for shot in segment["shots"]:
            number += 1
            field = shot.get("screen_text") or {}
            if shot.pop("_text_invalid", False):
                issues.append(validate.issue("review_text_length", f"S{number:02d}", "画面文字超长或格式无效，未截断原文，请确认短句"))
            if field and not segment.get("keep_id") and field["text"] not in source:
                shot.pop("screen_text")
                issues.append(validate.issue("review_text_source", f"S{number:02d}", "画面文字无原文依据，已取消可读字要求"))
    data["_issues"] = issues
    return data


def _shot_count(d: dict) -> int:
    return sum(len(g.get("shots") or []) for g in (d.get("segments") or []))


def normalize(d: dict) -> list[dict]:
    """Accept {"segments": [...]}, a bare list, or (from a confused model) {"shots": [...]} as one segment per scene."""
    segs = d.get("segments")
    if segs is None and isinstance(d.get("items"), list):
        segs = d["items"]
    if segs is None and isinstance(d.get("shots"), list):
        segs, cur = [], None
        for s in d["shots"]:
            if not cur or s.get("scene") != cur.get("scene"):
                cur = {"scene": s.get("scene", ""), "shots": []}
                segs.append(cur)
            cur["shots"].append(s)
    out = []
    for g in segs or []:
        if not isinstance(g, dict) or ("lines" in g and "shots" not in g):   # a script scene, not a segment
            continue
        shots = [_clean_shot(s) for s in (g.get("shots") or []) if isinstance(s, dict)]
        seg = {k: g.get(k) for k in ("keep_id", *_SEG_KEYS)}
        for k in _SEG_KEYS:
            seg[k] = crew._txt(seg.get(k))
        seg["layout"] = seg["layout"][:40]
        seg["keep_id"] = crew._txt(seg.get("keep_id"))
        out.append({**seg, "shots": shots})
    return out


_PREFIX_OF = {"character": "char", "scene": "scene", "prop": "prop"}
_TEXT_KEYS = ("shot_size", "angle", "movement", "action", "dialogue", "speaker", "narration", "sfx", "scene",
              "start_state", "end_state", "intent", "tone")


def _risk_tags(value) -> list[str]:
    values = value if isinstance(value, list) else [value]
    tags = []
    for item in values:
        for word in re.split(r"[,，、;/；\s]+", str(item).lower()):
            tag = craft.RISK_ALIASES.get(word, word)
            if tag in craft.RISK_TAGS and tag not in tags:
                tags.append(tag)
    return tags[:2]


def _physics_lines(value) -> list[str]:
    values = value if isinstance(value, list) else [value]
    lines = (part.strip().rstrip("。")[:24] for x in values if isinstance(x, str)
             for part in re.split(r"[；;\n]", x))
    return list(dict.fromkeys(filter(None, lines)))[:3]


_screen_text = craft.screen_text


def _clean_shot(s: dict) -> dict:
    """Every text field a string, whatever shape the director used: {"dialogue": {"speaker", "text"}}, a nested
    {"audio": {"dialogue", "narration", "sfx"}}, lists of actions, ids instead of names (fixed later by fit)."""
    s = dict(s)
    if "screen_text" in s:
        value = s["screen_text"]
        s["screen_text"] = _screen_text(value)
        if value and not s["screen_text"]:
            s["_text_invalid"] = True
    s["risk"] = _risk_tags(s.get("risk"))
    s["physics"] = _physics_lines(s.get("physics"))
    audio = s.pop("audio", None)
    if isinstance(audio, dict):
        for k in ("dialogue", "narration", "sfx"):
            if audio.get(k) and not s.get(k):
                s[k] = audio[k]
    d = s.get("dialogue")
    if isinstance(d, dict):
        if not s.get("speaker"):
            s["speaker"] = d.get("speaker") or d.get("character") or ""
        s["dialogue"] = d.get("text") or d.get("line") or d.get("content") or ""
    elif isinstance(d, list):
        first = next((x for x in d if isinstance(x, dict)), None)
        if first and not s.get("speaker"):
            s["speaker"] = first.get("speaker") or first.get("character") or ""
    for k in _TEXT_KEYS:
        if k in s and not isinstance(s[k], str):
            s[k] = crew._txt(s[k])
    for k in ("characters", "props"):
        v = s.get(k)
        s[k] = [crew._txt(x) for x in v if crew._txt(x)] if isinstance(v, list) else ([crew._txt(v)] if crew._txt(v) else [])
    if not isinstance(s.get("prop_states"), dict):
        s["prop_states"] = {}
    s["prop_states"] = {crew._txt(k): crew._txt(v) for k, v in s["prop_states"].items() if crew._txt(v)}
    if "action_count" in s:
        try:
            s["action_count"] = int(s["action_count"])
        except (TypeError, ValueError):
            s["action_count"] = len(s["action_count"]) if isinstance(s["action_count"], list) else 0
    return s


def _num(v, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


_PROP_PREFIX = re.compile(r"^(?:完整的|完整|整块|整个|半块|半个|一块|一个|一只|一把|一张|一条|一枚|一封|一本|一盏|一瓶|旧|老|破旧|泛黄|小|大)+")


def prop_core(name: str) -> str:
    """The noun people use for a prop in running text: 半块玉佩 -> 玉佩, 泛黄旧照片 -> 照片."""
    base = validate.base_name(name)
    core = _PROP_PREFIX.sub("", base)
    return core if len(core) >= 2 else base


def _shot_text(s: dict) -> str:
    return "".join(str(s.get(k) or "") for k in ("action", "dialogue", "narration", "start_state", "end_state", "prop_states", "subtitle"))


def mentions(shot, anchors, kind):
    text = _shot_text(shot)
    return [a["name"] for a in anchors if a.get("type") == kind and a.get("name") and a["name"] in text]


def mentioned_props(s: dict, anchors: list[dict]) -> list[str]:
    """Prop anchors a shot talks about without listing them (S20 「持玉佩的手」): they must be sent as references too,
    or the model draws some other jade."""
    props = [a for a in anchors if a.get("type") == "prop" and not a.get("variant_of")]
    cores: dict[str, list[str]] = {}
    for a in props:
        cores.setdefault(prop_core(a["name"]), []).append(a["name"])
    text = _shot_text(s)
    have = set(s.get("props") or [])
    out = []
    for core, names in cores.items():
        if len(names) != 1 or not (core in text or names[0] in text):
            continue
        family = {names[0], *[v["name"] for v in anchors if (v.get("variant_of") or "") == names[0]]}
        if have & family:
            continue                                  # the director already chose the whole or one of its parts
        pick = names[0]
        for v in anchors:                             # 「左半」「碎片」 in the text: the part, not the whole
            if (v.get("variant_of") or "") == names[0]:
                label = re.search(r"[（(]([^）)]+)[）)]", v["name"])
                if label and label.group(1) in text:
                    pick = v["name"]
                    break
        out.append(pick)
    return out


def carry_prop_states(shots: list[dict], anchors: list[dict]) -> list[str]:
    """Fill each shot's prop list and prop states: a mentioned prop is added, and a prop whose state the director did not
    write keeps the state of the last shot that stated it (a prop does not change unless a shot says so)."""
    notes, last = [], {}
    for s in shots:
        for name in mentioned_props(s, anchors):
            s["props"] = [*(s.get("props") or []), name]
            notes.append(f"{s.get('id') or '镜头「' + str(s.get('action', ''))[:10] + '…」'} 提到了「{prop_core(name)}」，已把道具「{name}」加入参考")
        states = s.get("prop_states") if isinstance(s.get("prop_states"), dict) else {}
        states = {k: str(v) for k, v in states.items() if k and v}
        for name in s.get("props") or []:
            if name not in states and name in last:
                states[name] = last[name]
        s["prop_states"] = states
        last.update(states)
    return notes


def fit(segs: list[dict], anchors: list[dict]) -> list[str]:
    """Deterministic, explained fixes before the rule check: integer durations in range, enum spellings, a speaker
    that is missing from characters, a segment scene taken from its shots."""
    notes: list[str] = []
    names = {a.get("name"): a.get("type") for a in anchors}
    by_id = {a.get("id"): a.get("name") for a in anchors if a.get("id")}
    try:                                             # char_xiaojingyan -> 萧景琰 (pinyin of the anchor name)
        from pypinyin import lazy_pinyin
        for a in anchors:
            py = "".join(lazy_pinyin(validate.base_name(a.get("name") or ""))).lower()
            if py:
                by_id.setdefault(f"{_PREFIX_OF.get(a.get('type'), a.get('type'))}_{py}", a.get("name"))
                by_id.setdefault(py, a.get("name"))
    except Exception:  # noqa: BLE001
        pass
    for g in segs:                                   # a director that wrote anchor ids (char_1) instead of names
        for s in g["shots"]:
            if s.get("speaker") in by_id:
                s["speaker"] = by_id[s["speaker"]]
            for k in ("characters", "props"):
                s[k] = [by_id.get(x, x) for x in s.get(k) or []]
    for gi, g in enumerate(segs, 1):
        for si, s in enumerate(g["shots"], 1):
            d = _num(s.get("duration"), 2)
            nd = int(max(CUT_MIN_S, min(CUT_MAX_S, round(d))))
            if nd != d:
                s["duration"] = nd
                if abs(nd - d) >= 1:
                    notes.append(f"G{gi:02d} 第{si}镜时长 {d:g}s 调整为 {nd}s")
            else:
                s["duration"] = nd
            for key, allowed in (("shot_size", validate.SHOT_SIZES), ("angle", validate.ANGLES),
                                 ("movement", validate.MOVEMENTS)):
                v = s.get(key)
                if v and v not in allowed:
                    hit = next((a for a in allowed if a in str(v) or str(v) in a), None)
                    if hit:
                        s[key] = hit
            need = (validate.spoken_units(s.get("dialogue") or "") + validate.spoken_units(s.get("narration") or "")) / CHARS_PER_S
            if need and need + 0.5 > s["duration"] and s["duration"] < CUT_MAX_S:
                nd2 = int(min(CUT_MAX_S, -(-(need + 0.5) // 1)))
                notes.append(f"G{gi:02d} 第{si}镜台词需要约 {need:.1f}s，时长 {s['duration']}s 延长到 {nd2}s")
                s["duration"] = nd2
            sp = (s.get("speaker") or "").strip()
            cast = s.get("characters") or []
            if sp and names.get(sp) == "character" and sp not in cast:
                s["characters"] = [*cast, sp]
                notes.append(f"G{gi:02d} 第{si}镜：说话人「{sp}」补进 characters")
        if not g.get("scene"):
            sc = next((s.get("scene") for s in g["shots"] if s.get("scene")), "")
            if sc:
                g["scene"] = sc
        if (g.get("transition") or "切") not in validate.TRANSITIONS:
            g["transition"] = "切"
    for g in segs:
        for sh in g["shots"]:
            for key, extra in (("characters", mentions(sh, anchors, "character")), ("props", mentioned_props(sh, anchors))):
                for name in extra:
                    if name not in sh[key]:
                        sh[key].append(name)
                        notes.append(f"补全 {key}：{name}")
            scenes = mentions(sh, anchors, "scene")
            if len(scenes) == 1 and not sh.get("scene"):
                sh["scene"] = scenes[0]
    notes += carry_prop_states([s for g in segs for s in g["shots"]], anchors)
    return notes


def fit_duration(segs, target, limits, brief=""):
    """Trim optional inserts first, then combine compatible action cuts or shorten spare holds."""
    import math
    if not target:
        return []
    low, _, high = limits
    lower, upper = math.ceil(target * .85), math.floor(target * 1.15)
    def duration(g):
        return sum(s["duration"] for s in g["shots"])
    total = before = sum(map(duration, segs))
    def silent(s):
        return not (s.get("dialogue") or s.get("narration"))
    claims = validate.requirements(brief)
    for g in segs:
        for s in list(g["shots"][1:-1]):
            if total <= upper:
                break
            if (silent(s) and not any(s.get(k) for k in ("intent","key","key_event","subtitle","prop_states"))
                    and not any(validate.contains_claim(_shot_text(s), c) for c in claims)
                    and duration(g)-s["duration"] >= low and total-s["duration"] >= lower):
                g["shots"].remove(s)
                total -= s["duration"]
    for g in segs:
        shots = g["shots"]
        for i in reversed(range(1,len(shots))):
            if total <= upper or len(shots) <= 2:
                break
            a,b = shots[i-1:i+1]
            if not (silent(a) and silent(b) and a.get("action") and a["action"] == b.get("action")
                    and a.get("scene")==b.get("scene") and not b.get("intent")):
                continue
            combined = max(a["duration"], b["duration"])
            saving = min(a["duration"], b["duration"])
            if duration(g)-saving >= low and total-saving >= lower:
                a.update(duration=combined, end_state=b.get("end_state"))
                shots.pop(i)
                total -= saving
    while total > upper or total < lower:
        previous = total
        for g in segs:
            for sh in sorted(g["shots"], key=lambda x:x["duration"], reverse=total>upper):
                spoken = sum(validate.spoken_units(sh.get(k) or "") for k in ("dialogue","narration"))
                if total > upper and duration(g)>low and sh["duration"]>max(1, math.ceil(spoken/CHARS_PER_S+.5)):
                    sh["duration"] -= 1
                    total -= 1
                elif total < lower and duration(g)<high and sh["duration"] < (STATIC_MAX_S if silent(sh) else CUT_MAX_S):
                    sh["duration"] += 1
                    total += 1
        if previous == total:
            break
    return [f"按取整后镜头时长调整：{before} → {total} 秒"] if before != total else []


def check_board(segs: list[dict], anchors: list[dict], script: dict | None, target_s: float | None,
                coverage: bool = True, limits: tuple[int, int, int] = (SEG_MIN_S, SEG_DEFAULT_S, SEG_HARD_MAX_S)) -> list[dict]:
    """V6 storyboard rules (Spec §2.5). Codes starting with review_ never block."""
    issue = validate.issue
    if not segs or not any(g["shots"] for g in segs):
        return [issue("segments_schema", "分镜", "没有任何片段或镜头")]
    lo, _target, hi = limits
    kind = {a.get("name"): a.get("type") for a in anchors}
    out: list[dict] = []
    total = 0.0
    n = 0
    single_short_film = bool(target_s and target_s < lo)
    for gi, g in enumerate(segs, 1):
        gid = f"G{gi:02d}"
        shots = g["shots"]
        gdur = sum(_num(s.get("duration")) for s in shots)
        total += gdur
        if not shots:
            out.append(issue("seg_empty", gid, "片段里没有镜头"))
            continue
        if not single_short_film and not lo <= gdur <= hi:
            out.append(issue("seg_duration", gid, f"片段时长 {gdur:g} 秒，必须在 {lo}-{hi} 秒之间：太短就并入相邻片段，太长就拆成两个片段"))
        if gdur >= 5 and len(shots) < 2:
            out.append(issue("seg_sparse", gid, f"片段 {gdur:g} 秒只有 1 个镜头，信息量不够：拆成 2-5 个镜头"))
        sc = g.get("scene")
        if sc and kind.get(sc) != "scene":
            out.append(issue("ref_unknown" if sc not in kind else "ref_type", gid, f"片段场景「{sc}」不是场景锚点"))
        if sum(bool(_risk_tags(sh.get("risk"))) for sh in shots) > 2:
            out.append(issue("review_risk_dense", gid, "本段高风险镜头过多，建议改写为插入特写、反应镜头或硬切结果"))
        sizes = []
        for s in shots:
            n += 1
            sid = f"S{n:02d}"
            bound = set(s.get("characters") or []) | set(s.get("props") or []) | {s.get("scene"), sc}
            for name in [*mentions(s, anchors, "character"), *mentions(s, anchors, "scene"), *mentioned_props(s, anchors)]:
                if name not in bound:
                    out.append(issue("unbound_anchor", sid, f"镜头提到{name}，请绑定对应主体"))
            dur = _num(s.get("duration"))
            act = (s.get("action") or "").strip()
            dlg, sp = (s.get("dialogue") or "").strip(), (s.get("speaker") or "").strip()
            narr = (s.get("narration") or "").strip()
            if not act:
                out.append(issue("shot_schema", sid, "缺少 action"))
            elif len(validate.norm(act)) < 10:
                out.append(issue("review_thin_action", sid, f"action 太单薄（{act[:20]}），写出动作、表情、细节或环境变化"))
            if re.search("变成|化为|融化|瞬间|逐渐变|慢慢变|长出|复原", act):
                out.append(issue("review_morph_in_shot", sid, "镜头内发生变形，建议用同构图硬切给出前后状态"))
            if _risk_tags(s.get("risk")):
                if not any(map(_negative, _physics_lines(s.get("physics")))):
                    out.append(issue("review_risk_unguarded", sid, "高风险镜头缺少物理约束或就地否定"))
                if dur < 1.5 or _num(s.get("action_count")) > 1:
                    out.append(issue("review_risk_crowded", sid, "高风险动作应独占一个镜头，时长不少于 1.5 秒"))
            elif any(word in act for words in craft.RISK_KEYWORDS.values() for word in words):
                out.append(issue("review_risk_untagged", sid, "疑似高风险动作未标注，建议标注并按绕开方式改写"))
            # A2 invariant: one event per shot, with the state it starts from and the state it ends in
            ac = s.get("action_count")
            if isinstance(ac, int) and ac > 1:
                out.append(issue("shot_multi_event", sid, f"一个镜头写了 {ac} 个事件：拆成 {ac} 个镜头，每个镜头只写一个事件"))
            if not (s.get("start_state") or "").strip() or not (s.get("end_state") or "").strip():
                out.append(issue("shot_state_missing", sid, "缺少 start_state / end_state：写出镜头开始和结束时画面里的可见状态"))
            elif validate.norm(s["start_state"]) == validate.norm(s["end_state"]) and not dlg and not narr:
                out.append(issue("review_state_static", sid, "起止状态相同、也没有台词：这个镜头里什么都没有发生"))
            slop = craft.slop_hits(" ".join(str(s.get(k) or "") for k in ("action", "intent", "start_state", "end_state")))
            if slop:
                out.append(issue("review_slop", sid, f"出现空泛词「{'、'.join(slop)}」：改成能被拍出来的动作、光线或声音"))
            if not CUT_MIN_S <= dur <= CUT_MAX_S:
                out.append(issue("shot_duration", sid, f"镜头时长 {s.get('duration')!r} 必须是 {CUT_MIN_S}-{CUT_MAX_S} 秒"))
            elif dur > STATIC_MAX_S and not dlg and not narr:
                out.append(issue("cut_static", sid, f"没有台词和旁白的镜头 {dur:g} 秒，超过 {STATIC_MAX_S} 秒，会变成一张图停在那里：缩短或拆成两个镜头"))
            for key, want, values in (("characters", "character", s.get("characters") or []),
                                      ("props", "prop", s.get("props") or [])):
                for v in values:
                    if v not in kind:
                        out.append(issue("ref_unknown", sid, f"{key} 里的「{v}」不是已有锚点名称"))
                    elif kind[v] != want:
                        out.append(issue("ref_type", sid, f"{key} 里的「{v}」是 {kind[v]} 锚点，不能放在这里"))
            if dlg and not sp:
                out.append(issue("shot_speaker", sid, "有台词但没有 speaker"))
            if sp and not dlg:
                out.append(issue("shot_speaker", sid, "有 speaker 但没有台词"))
            if dlg and sp and validate.base_name(sp) not in validate.NARRATORS:
                cast = s.get("characters") or []
                if not any(c == sp or validate.base_name(c) == validate.base_name(sp) for c in cast):
                    out.append(issue("shot_speaker", sid, f"说话人「{sp}」不在本镜头的 characters 中"))
            units = validate.spoken_units(dlg) + validate.spoken_units(narr)
            if units and units / FAST_CHARS_PER_S > dur + 0.05:
                out.append(issue("line_too_long", sid, f"台词/旁白共约 {units:.0f} 字，{dur:g} 秒的镜头即使快语速也说不完："
                                                       f"把这句拆到相邻的两个镜头（每镜最多 {CUT_MAX_S} 秒），不要删改台词原文"))
            elif units and units / CHARS_PER_S + 0.5 > dur + 0.05:
                out.append(issue("review_line_fast", sid, f"台词/旁白约 {units:.0f} 字，{dur:g} 秒内语速偏快，可接受"))
            missing_state = [x for x in s.get("props") or [] if not (s.get("prop_states") or {}).get(x)]
            if missing_state:
                out.append(issue("review_prop_state", sid, f"道具 {'、'.join(missing_state)} 没写位置和状态，容易穿帮（掉落后又回到身上、碎了又复原）"))
            sizes.append(s.get("shot_size"))
        for i in range(2, len(sizes)):
            if sizes[i] and sizes[i] == sizes[i - 1] == sizes[i - 2]:
                out.append(issue("review_flat_rhythm", gid, f"连续三个镜头都是{sizes[i]}，景别缺少变化"))
                break
    if target_s and abs(total - target_s) > target_s * validate.DURATION_TOLERANCE:
        out.append(issue("total_duration", "分镜", f"总时长 {total:g} 秒，与目标 {target_s:g} 秒相差超过 15%"))
    if coverage and script:
        flat = [s for g in segs for s in g["shots"]]
        said = validate.norm("".join((s.get("dialogue") or "") + (s.get("narration") or "") for s in flat))
        for _sc, line in validate._script_lines(script):
            if line.get("type") not in ("dialogue", "narration"):
                continue
            t = validate.norm(line.get("text"))
            if t and t not in said:
                out.append(issue("line_missing", "分镜", f"剧本里的这句没有放进任何镜头（需原文照录）：{line['text'][:30]}"))
    return out


# ====================================================================== apply
def apply_board(pid: str, data: dict) -> dict:
    """Write segments + flattened shots. A kept segment (keep_id) with the same shots keeps its video."""
    issues = data.pop("_issues", None)
    fitted = data.pop("_fitted", None)
    repaired = data.pop("_repaired", False)
    segs = normalize(data)
    with store.edit(pid) as p:
        old = {g["id"]: g for g in p.get("segments") or []}
        old_shots = {sh["id"]: sh for sh in p.get("shots") or []}
        new_segs, new_shots, n = [], [], 0
        for gi, g in enumerate(segs, 1):
            gid = f"G{gi:02d}"
            keep = old.get(g.get("keep_id") or "")
            seg = {"id": gid, "scene": g.get("scene") or "", "beat": g.get("beat") or "", "music": g.get("music") or "",
                   "ambience": g.get("ambience") or "", "transition": g.get("transition") or "切",
                   "transition_note": g.get("transition_note") or "", "shot_ids": []}
            seg["layout"] = g["layout"]
            if not keep or keep.get("prop_v"):
                seg["prop_v"] = prop_guard.VERSION
            if not keep or keep.get("text_v"):
                seg["text_v"] = craft.TEXT_VERSION
            if not keep or keep.get("physics_v"):
                seg["physics_v"] = craft.PHYSICS_VERSION
            if keep:
                for k in ("video", "video_fp", "real", "usage", "sent_refs", "qc", "status", "rendered_at", "error"):
                    if k in keep:
                        seg[k] = keep[k]
            offset = 0.0
            for raw in g["shots"]:
                n += 1
                sid = f"S{n:02d}"
                dur = int(max(CUT_MIN_S, min(CUT_MAX_S, round(_num(raw.get("duration"), 2)))))
                shot = {"id": sid, "segment": gid, "offset": round(offset, 2), "duration": dur,
                        "scene": raw.get("scene") or seg["scene"], "characters": list(raw.get("characters") or []),
                        "props": list(raw.get("props") or []), "shot_size": raw.get("shot_size") or "中景",
                        "angle": raw.get("angle") or "平视", "movement": raw.get("movement") or "固定",
                        "risk": raw["risk"], "physics": raw["physics"],
                        "action": raw.get("action") or "", "start_state": raw.get("start_state") or "",
                        "end_state": raw.get("end_state") or "", "action_count": raw.get("action_count") or 1,
                        "intent": raw.get("intent") or "", "dialogue": raw.get("dialogue") or "",
                        "speaker": raw.get("speaker") or "", "tone": raw.get("tone") or "",
                        "narration": raw.get("narration") or "",
                        "sfx": raw.get("sfx") or "", "transition": "切", "status": {},
                        "prop_states": dict(raw.get("prop_states") or {}) if isinstance(raw.get("prop_states"), dict) else {}}
                if seg.get("text_v"):
                    previous = (keep or {}).get("shot_ids") or []
                    index = len(seg["shot_ids"])
                    if index < len(previous):
                        shot["screen_text"] = old_shots.get(previous[index], {}).get("screen_text") or {}
                    else:
                        shot["screen_text"] = raw.get("screen_text") or {}
                offset += dur
                seg["shot_ids"].append(sid)
                new_shots.append(shot)
            seg["duration"] = int(offset)
            new_segs.append(seg)
        p["segments"] = new_segs
        p["shots"] = new_shots
        fresh = {g["id"] for g, raw in zip(new_segs, segs) if raw.get("keep_id") not in old}
        p["auto_fixes"] = list(fitted or []) + prop_guard.bind(new_shots, p.get("anchors") or [], fresh)
        rs = set(p.get("repaired_stages") or []) - {"storyboard"}
        if repaired:
            rs.add("storyboard")
        p["repaired_stages"] = sorted(rs)
        if issues is not None:
            p.setdefault("checks", {})["storyboard"] = list(issues)
        (p.get("stale_stages") or {}).pop("storyboard", None)
        _refresh_prompts(p)
        p["output"] = {**(p.get("output") or {}), "stale": True} if p.get("output") else {}
        return {"segments": new_segs, "shots": new_shots}


# ====================================================================== prompts (A1, A4)
def voice_desc(voice_id: str) -> str:
    v = next((x for x in VOICES if x["id"] == voice_id), None)
    if not v:
        return ""
    label = v["name"].split("·")[-1].strip()
    return label + ("声" if not label.endswith(("声", "音")) else "")


def narrator_desc(p: dict) -> str:
    """The voice-over must not sound like anyone on screen: when the narrator voice is also a character's voice,
    use the first catalogue voice of the same gender that no character uses."""
    st = p.get("settings") or {}
    want = st.get("narrator_voice") or settings.load().get("narrator_voice") or "Ethan"
    used = {a.get("voice") for a in p.get("anchors") or [] if a.get("type") == "character" and a.get("voice")}
    if want in used:
        gender = next((v["gender"] for v in VOICES if v["id"] == want), "male")
        alt = next((v["id"] for v in VOICES if v["gender"] == gender and v["id"] not in used), None)
        if alt:
            want = alt
        else:
            return "沉稳的画外解说声，与画面中所有人物的声音明显不同"
    d = voice_desc(want)
    return f"{d}，与画面中人物的声音不同" if d else ""


def _anchor(p: dict, name: str) -> dict | None:
    for a in p.get("anchors") or []:
        if a.get("name") == name:
            return a
    base = validate.base_name(name)
    return next((a for a in p.get("anchors") or [] if validate.base_name(a.get("name", "")) == base), None)


def _has_image(pid: str, a: dict) -> bool:
    if not a.get("image"):
        return False
    try:
        return store.abspath(pid, a["image"]).is_file()
    except Exception:  # noqa: BLE001
        return False


def segment_refs(p: dict, seg: dict) -> list[dict]:
    return _required_refs(p, seg)[:MAX_REFS]


def _required_refs(p: dict, seg: dict) -> list[dict]:
    """Anchors this segment uses, in citation order: characters, then scenes, then props (first appearance)."""
    shots = {s["id"]: s for s in p.get("shots") or []}
    chars, scenes, props = [], [], []
    if seg.get("scene"):
        scenes.append(seg["scene"])
    for sid in seg.get("shot_ids") or []:
        s = shots.get(sid) or {}
        chars += [c for c in [*(s.get("characters") or []), *mentions(s, p.get("anchors", []), "character")] if c not in chars]
        if s.get("speaker") and validate.base_name(s["speaker"]) not in validate.NARRATORS and s["speaker"] not in chars:
            chars.append(s["speaker"])
        if s.get("scene") and s["scene"] not in scenes:
            scenes.append(s["scene"])
        props += [x for x in [*(s.get("props") or []), *mentioned_props(s, p.get("anchors") or [])] if x not in props]
    out, seen = [], set()
    for name in chars + scenes + props:
        a = _anchor(p, name)
        if a and a["id"] not in seen:
            seen.add(a["id"])
            out.append(a)
    return out


def _look(a: dict, limit: int = 60, drop: list[str] | None = None) -> str:
    """Short look of an anchor. `drop`: prop nouns whose clauses are removed from a character's look, so a prop the
    story moves around (a jade pendant that falls) is described by its own state, not as part of the outfit."""
    t = (a.get("visual_prompt") or a.get("description") or "").strip()
    t = re.sub(r"\s+", " ", t)
    if drop:
        parts = [x for x in re.split(r"(?<=[，。；,;])", t) if x and not any(d in x for d in drop)]
        t = "".join(parts)
    return t[:limit].rstrip("，,。. ") if t else ""


_KIND = {"character": "角色", "scene": "场景", "prop": "道具"}


_PHYSICS_RULE = "动作遵守真实重力和惯性，接触先受力再产生结果，状态变化只在写明的硬切处发生"
_PHYSICS_NEGATIVE = "不用烟雾、光斑、粒子或自动变形代替动作。"


def _physics_parts(seg: dict, shots: list[dict]) -> tuple[str, list[str], str]:
    layout = (seg.get("layout") or "")[:40].rstrip("。")
    lock = f"空间锁定：{layout}。本段所有镜头保持这一方位和主光方向，人物不换手。" if layout else ""
    tags = dict.fromkeys(tag for shot in shots for tag in (shot.get("_risks") or _risk_tags(shot.get("risk"))) if tag in craft.RISK_TAIL)
    tail = "防崩清单：" + "；".join([craft.RISK_GENERAL, *(craft.RISK_TAIL[t] for t in tags)]) + "。"
    # Reserve fixed lines, separators and newlines. Keep complete constraints, negatives first.
    budget = 400 - len(lock + tail + _PHYSICS_RULE + _PHYSICS_NEGATIVE) - 2 - bool(lock)
    chosen = [set() for _ in shots]
    clauses = [_physics_lines(sh.get("physics")) for sh in shots]
    order = [sorted(range(len(row)), key=lambda j: not _negative(row[j])) for row in clauses]
    for rank in range(3):
        for i, indices in enumerate(order):
            if rank >= len(indices):
                continue
            j = indices[rank]
            cost = len(clauses[i][j]) + (1 if chosen[i] else 4)
            if cost <= budget:
                chosen[i].add(j)
                budget -= cost
    inline = ["物理：" + "；".join(row[j] for j in sorted(ids)) + "。" if ids else ""
              for row, ids in zip(clauses, chosen)]
    return lock, inline, tail


def _negative(line: str) -> bool:
    return "不" in line or line.startswith(("没有", "无", "未"))


def compose_prompt(p: dict, seg: dict, with_images: set[str] | None = None) -> tuple[str, list[dict]]:
    """The HappyWan prompt for one segment and the anchors sent as reference images (in @图N order).

    Structure from the official HappyWan prompt guide (happywan-pe, see app/agents/craft.py):
      1. one-sentence overview (type, core event, tone)
      2. reference binding: @图N and what it controls / must not control
      3. global setting: scene, characters (look + voice), props, style, aspect
      4. shot design: 第N个镜头[a-b秒] size, angle, move: action, start -> end state, line 「」, sound { }
      5. sound bed (ambience, score under the dialogue), continuity and short negatives

    with_images: anchor ids that have a picture on disk. Anchors without one are still described in words but get no
    @图N, so the prompt never cites an image that is not sent."""
    st = p.get("settings") or {}
    refs_all = segment_refs(p, seg)
    sent = [a for a in refs_all if with_images is None or a["id"] in with_images]
    idx = {a["name"]: i for i, a in enumerate(sent, 1)}
    english = st.get("language") == "en"
    shots = {s["id"]: s for s in p.get("shots") or []}
    seg_shots = [shots[sid] for sid in seg.get("shot_ids") or [] if sid in shots]

    def tag(name: str) -> str:
        a = _anchor(p, name)
        if a and a["name"] in idx:
            return f"{validate.base_name(a['name'])}（@图{idx[a['name']]}）"
        return validate.base_name(name)

    lines: list[str] = []
    # 1. overview
    sc = p.get("script") or {}
    genre = crew._txt(sc.get("genre")) or "剧情"
    tone = crew._txt(sc.get("tone"))
    beat = (seg.get("beat") or "").strip().rstrip("。") or next((x.get("action", "")[:40] for x in seg_shots if x.get("action")), "")
    total = sum(int(x.get("duration") or 0) for x in seg_shots)
    overview = f"{genre}短片中的一个 {total} 秒片段，{len(seg_shots)} 个镜头：{beat}。"
    if tone:
        overview += f"基调{tone.rstrip('。')}。"
    lines.append(craft.strip_slop(overview) if craft.slop_hits(overview) else overview)
    # 2. reference binding
    if sent:
        lines.append("参考图：" + "；".join(f"@图{i} 是{_KIND.get(a['type'], '')}「{validate.base_name(a['name'])}」，{craft.ref_line(a['type'])}"
                                         for i, a in enumerate(sent, 1)) + "。")
    # 3. global setting
    prop_nouns = [prop_core(a["name"]) for a in p.get("anchors") or [] if a.get("type") == "prop"]
    cast = []
    for a in refs_all:
        desc = _look(a, 80 if a["type"] == "prop" else 60, prop_nouns if a["type"] == "character" else None)
        extra = [desc] if desc else []
        if a["type"] == "character" and a.get("voice"):
            vd = voice_desc(a["voice"])
            if vd:
                extra.append(f"声音：{vd}，{'英语' if english else '普通话'}")
        name = tag(a["name"]) if a["name"] in idx else validate.base_name(a["name"])
        cast.append(f"{_KIND.get(a['type'], '')}「{name}」" + (f"（{'；'.join(extra)}）" if extra else ""))
    style = craft.strip_slop(st.get("style_prompt") or st.get("style_name") or "")
    setting = f"全局设定：{'；'.join(cast)}。" if cast else "全局设定："
    lines.append(setting + (f"画风：{style.rstrip('。')}。" if style else "") + f"画幅 {st.get('aspect', '16:9')}，镜头之间硬切。")
    if seg.get("prop_v"):
        fields = prop_guard.lettering(p)
        seg_shots = [prop_guard.protect(sh, fields) for sh in seg_shots]
    physics = bool(seg.get("physics_v"))
    if physics:
        lock, inline, tail = _physics_parts(seg, seg_shots)
        if lock:
            lines.append(lock)
    # 4. shot design
    t = 0
    nv = narrator_desc(p)
    for k, s in enumerate(seg_shots, 1):
        d = int(s.get("duration") or 2)
        head = f"第{k}个镜头[{t}-{t + d}秒] {s.get('shot_size', '中景')}，{s.get('angle', '平视')}，{s.get('movement', '固定')}："
        body = s.get("action") or ""
        for name in sorted({*(s.get("characters") or []), *(s.get("props") or [])}, key=len, reverse=True):
            base = validate.base_name(name)
            if base and base in body and name in idx:
                body = body.replace(base, tag(name), 1)
        part = head + body.rstrip("。") + "。"
        if s.get("start_state") and s.get("end_state"):
            part += f"（起：{s['start_state'].strip().rstrip('。')}；止：{s['end_state'].strip().rstrip('。')}）"
        if physics:
            part += inline[k - 1]
        if seg.get("prop_v") and s.get("_guard"):
            part += "操作约束：" + s["_guard"] + "。"
        if seg.get("text_v") and (field := _screen_text(s.get("screen_text"))):
            facing = "指定面固定" if seg.get("prop_v") else "正面固定"
            part += (f"画面文字：{field['position']}仅显示「{field['text']}」，{field['font']}，"
                     f"单行高对比，{facing}，逐字一致，不增删。")
        if s.get("dialogue"):
            tone_s = (s.get("tone") or "").strip().rstrip("。")
            part += f"{tag(s.get('speaker') or '')}{'（' + tone_s + '）' if tone_s else ''}说：「{s['dialogue'].strip()}」"
        if s.get("narration"):
            part += f"画外音（VO{('，' + nv) if nv else ''}）：「{s['narration'].strip()}」"
        if s.get("sfx"):
            part += "{" + s["sfx"].strip().rstrip("。") + "}"
        states = s.get("prop_states") if isinstance(s.get("prop_states"), dict) else {}
        shown = [*(s.get("props") or []), *mentioned_props(s, p.get("anchors") or [])]
        st_txt = [f"{tag(n)}{('：' + states[n].strip().rstrip('。')) if states.get(n) else ''}" for n in dict.fromkeys(shown)]
        if st_txt:
            part += "道具：" + "；".join(st_txt) + "。"
        lines.append(part)
        t += d
    # 5. sound bed, continuity, negatives
    sound = []
    if seg.get("ambience"):
        sound.append(f"环境声为{seg['ambience'].strip().rstrip('。')}")
    music = (seg.get("music") or "").strip().rstrip("。")
    if music and music not in ("无", "无配乐", "无BGM"):
        sound.append(f"背景音乐：{music}，始终压在对白之下")
    elif music:
        sound.append("无BGM")
    if sound:
        lines.append("声音：" + "；".join(sound) + "。")
    seg_props = [a for a in refs_all if a["type"] == "prop"]
    for whole in {a.get("variant_of") for a in seg_props if a.get("variant_of")}:
        parts = [a for a in p.get("anchors") or [] if a.get("variant_of") == whole]
        if parts:
            part_names = "、".join("「" + a["name"] + "」" for a in parts)
            lines.append(f"道具关系：{part_names}"
                         f"是同一个「{validate.base_name(whole)}」分开后的几部分；单独出现时只有这一部分，断口形状与参考图一致，"
                         "只有镜头里写明拼合时才合成完整的一个。")
    if seg_props:
        names = "、".join(f"「{validate.base_name(a['name'])}」" for a in seg_props)
        lines.append(f"道具连续性：{names}在每个镜头里都是同一个物件，形状、颜色、纹样与参考一致；"
                     "只在上面写明的位置和状态出现，镜头里没写的变化（碎裂、复原、变成另一个、换到别人手里、回到身上）都不能发生。")
    rules = ["人物外观、服装和声音在每个镜头里与参考保持一致" if sent else "人物外观、服装和声音在每个镜头里保持一致",
             "台词只由指定人物说出，口型与台词同步，画外音不对口型",
             "每个镜头只用写明的一种主要运镜",
             "纸张、牌匾、屏幕上只出现参考里明确写出的几个大字，其余是看不清的笔迹或线条，不要生成成段的乱码文字"]
    if style:
        rules.insert(0, "全片统一画风：每个镜头都保持上面的画风和色调，不要在写实、动画、插画之间切换")
    if english:
        rules[-3] = "台词只由指定人物用英语说出，口型与台词同步，画外音不对口型"
    if seg.get("text_v"):
        rules[-1] = craft.TEXT_RULE
    if physics:
        rules.append(_PHYSICS_RULE)
    lines.append("要求：" + "；".join(rules) + "。")
    if physics:
        lines.append(tail)
    lines.append("不要：无字幕，无水印，不出现参考以外的人物，不切到片段以外的场景。" + (_PHYSICS_NEGATIVE if physics else ""))
    return "\n".join(lines), sent


def clear_obsolete_ref_errors(p: dict) -> None:
    """Drop only legacy name matches unrelated to the saved board, without refreshing render inputs."""
    checks = p.get("checks") or {}
    if not is_native(p) or not any(i.get("code") == "unbound_anchor" for i in checks.get("prompts") or []):
        return
    names = {a["name"] for a in p.get("anchors") or []}
    obsolete = set()
    for seg in p.get("segments") or []:
        if not seg.get("shot_ids"):
            continue
        required = {a["name"] for a in _required_refs(p, seg)}
        obsolete.update((seg["id"], f"{name} 没有对应参考图") for name in names - required)
    checks["prompts"] = [i for i in checks["prompts"] if i.get("code") != "unbound_anchor"
                          or (i.get("where"), i.get("message")) not in obsolete]


def check_prompt(p: dict, seg: dict, prompt: str, sent: list[dict]) -> list[dict]:
    issue = validate.issue
    out = []
    if len(prompt) > PROMPT_LIMIT:
        out.append(issue("prompt_too_long", seg["id"], f"提示词 {len(prompt)} 字，超过 {PROMPT_LIMIT}"))
    cited = {int(x) for x in re.findall(r"@?图(\d+)", prompt)}
    bound = {x["id"] for i, x in enumerate(sent, 1) if re.search(rf"@图{i}(?!\d)", prompt)}
    # A name inside another anchor's description does not make it a visible subject.
    for a in _required_refs(p, seg):
        name = a.get("name")
        if name and a["id"] not in bound:
            out.append(issue("unbound_anchor", seg["id"], f"{name} 没有对应参考图"))
    if craft.slop_hits(prompt):
        out.append(issue("prompt_slop", seg["id"], "空泛词：" + "、".join(craft.slop_hits(prompt))))
    if cited and max(cited) > len(sent):
        out.append(issue("prompt_ref_outside", seg["id"], f"提示词引用了图{max(cited)}，但只发送了 {len(sent)} 张参考图"))
    shots = {s["id"]: s for s in p.get("shots") or []}
    flat = validate.norm(prompt)
    for sid in seg.get("shot_ids") or []:
        s = shots.get(sid) or {}
        for claim in validate.requirements(p.get("brief")):
            if validate.contains_claim(_shot_text(s), claim) and not validate.contains_claim(prompt, claim):
                out.append(issue("prompt_claim_missing", sid, f"提示词缺少{claim}"))
        for key in ("dialogue", "narration"):
            if s.get(key) and validate.norm(s[key]) not in flat:
                out.append(issue("prompt_line_dropped", sid, f"{key} 没有原文写进片段提示词"))
    return out


def fingerprint(prompt: str, refs: list[str], duration: int, aspect: str, s: dict) -> str:
    raw = "|".join([prompt, ",".join(refs), str(duration), aspect, str(s.get("video_model")), str(s.get("video_resolution"))])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _refresh_prompts(p: dict) -> None:
    """Recompose every segment prompt from its shots and anchors; mark a rendered segment stale when its request
    would change (A4: only what actually changed is re-rendered)."""
    pid = p["id"]
    s = settings.load()
    with_images = {a["id"] for a in p.get("anchors") or [] if _has_image(pid, a)}
    issues = []
    shots = {x["id"]: x for x in p.get("shots") or []}
    for seg in p.get("segments") or []:
        prompt, sent = compose_prompt(p, seg, with_images)
        seg["prompt"] = prompt
        seg["refs"] = [a["id"] for a in sent]
        seg["duration"] = int(sum(int(shots[x]["duration"]) for x in seg.get("shot_ids") or [] if x in shots))
        refs = [a.get("image", "") for a in sent]
        seg["fingerprint"] = fingerprint(prompt, refs, seg["duration"], p["settings"].get("aspect", "16:9"), s)
        if seg.get("video") and seg.get("video_fp") and seg["video_fp"] != seg["fingerprint"]:
            seg["status"] = "stale"
        elif not seg.get("video"):
            seg["status"] = seg.get("status") if seg.get("status") == "failed" else "pending"
        issues += check_prompt(p, seg, prompt, sent)
        for sid in seg.get("shot_ids") or []:
            if sid in shots:
                shots[sid].setdefault("status", {})["prompts"] = "done"
                shots[sid]["video_prompt"] = f"（片段 {seg['id']} 一次生成，见片段提示词）"
    p.setdefault("checks", {})["prompts"] = issues


def _reoffset(p: dict) -> None:
    """Recompute each shot's offset in its segment and the segment length after an edit or delete."""
    shots = {x["id"]: x for x in p.get("shots") or []}
    for g in p.get("segments") or []:
        t = 0
        for sid in g.get("shot_ids") or []:
            if sid in shots:
                shots[sid]["offset"] = t
                t += int(shots[sid].get("duration") or 0)
        g["duration"] = t


DEFAULT_STYLE = "cinematic_realism"


def ensure_style(pid: str) -> str:
    """A film with no style lets every HappyWan call pick its own look (anime in one segment, live action in the next).
    Before anchors are drawn, a style-less project gets the script's suggestion or the cinematic-realism preset."""
    from .agents import skills as sk
    with store.edit(pid) as p:
        st = p["settings"]
        if st.get("style_prompt"):
            st["style_prompt"] = craft.strip_slop(st["style_prompt"])
        if st.get("style_prompt") or st.get("style_name"):
            return st.get("style_name") or "自定义"
        sug = str((p.get("script") or {}).get("style_suggestion") or "").split("(")[0].strip()
        preset = (sk.style(sug) if sug else None) or sk.style(DEFAULT_STYLE)
        if not preset:
            return ""
        st.update(style_id=preset["id"], style_name=preset["name_zh"], style_prompt=craft.strip_slop(preset["positive_prompt"]),
                  negative_prompt=preset["negative_prompt"])
        p.setdefault("auto_fixes", []).append(f"项目没有指定画风，统一为「{preset['name_zh']}」，避免不同片段画风不一致")
        return preset["name_zh"]


def refresh(pid: str) -> dict:
    with store.edit(pid) as p:
        _refresh_prompts(p)
        return {"segments": len(p.get("segments") or []), "prompt_issues": len(p["checks"].get("prompts") or [])}


# ====================================================================== render (A1)
def happywan_rate(resolution: str) -> float:
    r = (resolution or "1080P").upper()
    return {"480P": 0.36, "720P": 0.72}.get(r, 1.44)       # CNY per second, from the published USD tiers x 7.2


def estimate_cost(p: dict, s: dict | None = None) -> float:
    s = s or settings.load()
    secs = sum(int(g.get("duration") or 0) for g in p.get("segments") or [])
    return round(secs * happywan_rate(s.get("video_resolution")), 2)


def _mock_video(pid: str, p: dict, seg: dict, out: Path) -> Path:
    size = media.frame_size(p["settings"].get("aspect", "16:9"), 720)
    shots = {s["id"]: s for s in p.get("shots") or []}
    body = "\n".join(f"{sid} {shots[sid].get('shot_size', '')} {shots[sid].get('duration')}s {shots[sid].get('action', '')[:28]}"
                     for sid in seg.get("shot_ids") or [] if sid in shots)
    img = media.placeholder_image(out.with_suffix(".jpg"), f"{seg['id']} · 原生音视频片段（模拟）", body, size, tag="MOCK")
    return media.animatic(img, out, float(seg.get("duration") or 4), size, "缓慢推进")


def render_segments(pid: str, ids: list[str] | None = None, force: bool = False, progress=None) -> dict:
    """One HappyWan call per segment that has no video, a stale one, or force. Mock media makes a labelled animatic."""
    from .pipeline import Media, _check, _parallel, _noop
    progress = progress or _noop
    with store.edit(pid) as p:
        _refresh_prompts(p)
    p = store.get(pid)
    if not p.get("segments"):
        raise RuntimeError("还没有片段分镜，请先规划分镜")
    want = [g for g in p["segments"] if (not ids or g["id"] in ids or set(g.get("shot_ids") or []) & set(ids))]
    todo = [g["id"] for g in want if force or g.get("status") in ("pending", "stale", "failed", None) or not g.get("video")]
    if not todo:
        return {"rendered": [], "skipped": [g["id"] for g in want], "note": "片段视频都已是最新"}
    m = Media(pid)
    s = m.s
    if m.ds:
        estimate = sum(g["duration"] * happywan_rate(s.get("video_resolution")) for g in want if g["id"] in todo)
        if s.get("segment_review", True):
            estimate += len(todo) * qa.UNIT_COST_CNY["omni_qa"]
        qa.check_budget(pid, estimate, s)
    d = store.project_dir(pid) / "videos"
    d.mkdir(exist_ok=True)

    def one(gid: str):
        _check(pid)
        px = store.get(pid)
        seg = next(g for g in px["segments"] if g["id"] == gid)
        anchors = {a["id"]: a for a in px.get("anchors") or []}
        refs = [store.abspath(pid, anchors[i]["image"]) for i in seg.get("refs") or [] if i in anchors and anchors[i].get("image")]
        from . import segment_qc
        sent = [i for i in seg.get("refs", []) if i in anchors and anchors[i].get("image")]
        def generate(index):
            _check(pid)
            out = d / f"{gid}_{int(time.time() * 1000)}_{index}.mp4"
            return m.video_native(seg["prompt"], out, refs=refs, duration=int(seg["duration"]),
                                  aspect=px["settings"].get("aspect", "16:9"), seg_id=gid,
                                  mock=lambda o: _mock_video(pid, px, seg, o))

        def inspect(path):
            return segment_qc.check(pid, path, refs, [anchors[i]["name"] for i in sent], s, bool(m.ds))
        _mark(pid, gid, status="running", error="")
        t0 = time.time()
        try:
            (path, info), checks = segment_qc.generate_checked(generate, inspect)
        except Exception as e:  # noqa: BLE001
            why = policy_reason(str(e))
            _mark(pid, gid, status="failed", error=(why or str(e))[:400], policy_block=bool(why))
            trace.record(pid, "video_call", mode="native", segment=gid, real=bool(m.ds), error=str(e)[:400],
                         prompt=seg["prompt"], refs=[Path(r).name for r in refs], duration=seg["duration"])
            raise
        real = bool(m.ds)
        actual = media.probe(path)
        trace.record(pid, "video_call", mode="native", segment=gid, model=s.get("video_model") if real else "mock",
                     real=real, prompt=seg["prompt"], refs=[Path(r).name for r in refs], duration=seg["duration"],
                     aspect=px["settings"].get("aspect"), output=Path(path).name, has_audio=bool(actual.get("has_audio")),
                     output_duration=actual.get("duration"), elapsed_s=round(time.time() - t0, 1), usage=info.get("usage"))
        with store.edit(pid) as pe:
            g = next(x for x in pe["segments"] if x["id"] == gid)
            if g.get("video"):
                g.setdefault("history", []).append(g["video"])   # earlier takes stay on disk
            g.update(sent_refs=sent, qc=checks, video=store.rel(pid, path), video_fp=g.get("fingerprint"), status="done", real=real,
                     usage=info.get("usage") or {}, rendered_at=time.time(), error="",
                     has_audio=bool(actual.get("has_audio")), video_duration=actual.get("duration"))
            for sx in pe["shots"]:
                if sx.get("segment") == gid:
                    sx.setdefault("status", {})["video"] = "done"
            pe["output"] = {**(pe.get("output") or {}), "stale": True} if pe.get("output") else {}

    errors = _parallel(pid, todo, one, int(s.get("video_workers") or 2), progress, "生成片段视频（原生音视频）")
    p = store.get(pid)
    done = [g["id"] for g in p["segments"] if g["id"] in todo and g.get("status") == "done"]
    failed = [g for g in p["segments"] if g["id"] in todo and g.get("status") != "done"]
    return {"rendered": done, "failed": [g["id"] for g in failed], "errors": errors[:5],
            "failed_reasons": {g["id"]: g.get("error", "") for g in failed},
            **({"policy_blocked": [g["id"] for g in failed if g.get("policy_block")]} if any(g.get("policy_block") for g in failed) else {}),
            "real": bool(m.ds), "est_cost_cny": round(sum(int(g["duration"]) for g in p["segments"] if g["id"] in done)
                                                      * happywan_rate(s.get("video_resolution")), 2) if m.ds else 0.0}


POLICY = {
    "FaceDetectionSuspect": "模型的内容审核拒绝了：参考图或画面疑似真实公众人物的肖像",
    "IPInfringementSuspect": "模型的内容审核拒绝了：输出疑似涉及版权角色或作品",
    "DataInspectionFailed": "内容审核未通过：提示词或参考图里有不允许生成的内容",
}


def policy_reason(err: str) -> str:
    """A content-moderation refusal is not a glitch to retry or reword around: say what it is and what to change."""
    for code, why in POLICY.items():
        if code.lower() in (err or "").lower():
            return why + "。这类拒绝不能通过改名或改外观描述绕过，请改用原创角色和原创设定后重新生成。"
    return ""


def _mark(pid: str, gid: str, **kw) -> None:
    with store.edit(pid) as p:
        for g in p.get("segments") or []:
            if g["id"] == gid:
                g.update(kw)


# ====================================================================== assemble
def assemble(pid: str, subtitles: bool | None = None, progress=None, allow_failed: bool = False) -> dict:
    from .pipeline import _check, _noop
    progress = progress or _noop
    s0 = settings.load()
    subtitles = s0.get("burn_subtitles", True) if subtitles is None else subtitles
    with store.edit(pid) as p:
        _refresh_prompts(p)
    p = store.get(pid)
    segs = p.get("segments") or []
    if not segs:
        raise RuntimeError("还没有片段分镜")
    missing = [g["id"] for g in segs if not g.get("video") or not store.abspath(pid, g["video"]).is_file()]
    stale = [g["id"] for g in segs if g.get("status") == "stale"]
    if missing and not allow_failed:
        raise RuntimeError(f"片段 {'、'.join(missing)} 还没有视频，请先生成片段视频")
    if stale and not allow_failed:
        raise RuntimeError(f"片段 {'、'.join(stale)} 的内容改过，视频已过期，请先重新生成这些片段")
    size = media.frame_size(p["settings"].get("aspect", "16:9"), int(s0.get("render_height") or 1080))
    crf = int(s0.get("render_crf") or 18)
    d = store.project_dir(pid) / "render"
    d.mkdir(exist_ok=True)
    shots = {x["id"]: x for x in p["shots"]}
    clips, durs, trans, srt_rel = [], [], [], []
    for i, g in enumerate(segs):
        _check(pid)
        progress(i, len(segs), "合成成片")
        src = store.abspath(pid, g["video"]) if g.get("video") else None
        if not src or not src.is_file():
            src = _mock_video(pid, p, g, d / f"ph_{g['id']}.mp4")
        vlen = media.probe(src)["duration"] or float(g["duration"])
        scale = vlen / max(1.0, float(g["duration"]))
        items = []
        for sid in g.get("shot_ids") or []:
            sx = shots.get(sid)
            if not sx:
                continue
            st_ = float(sx.get("offset") or 0) * scale
            en_ = (float(sx.get("offset") or 0) + float(sx["duration"])) * scale
            for key in ("dialogue", "narration"):
                if sx.get(key):
                    items.append((sx[key].strip(), st_ + 0.1, max(st_ + 0.6, en_ - 0.05)))
        subs = []
        if subtitles:
            for k, (txt, a, b) in enumerate(items):
                subs.append((media.subtitle_png(txt, size, d / f"sub_{g['id']}_{k}.png"), a, b))
        clip = d / f"clip_{g['id']}.mp4"
        media.build_clip(video=src, out=clip, size=size, duration=round(vlen, 2), voices=[], native_volume=1.0,
                         subtitles=subs, fade_in=(i == 0), fade_out=(i == len(segs) - 1), crf=max(12, crf - 2))
        clips.append(clip)
        durs.append(media.frames_to_sec(media.sec_to_frames(vlen)))
        trans.append((g.get("transition") or "切") if i else "")
        srt_rel.append(items)
    progress(len(segs), len(segs), "合成成片")
    stamp = time.strftime("%H%M%S")
    final = d / f"final_{stamp}.mp4"
    raw = d / f"premix_{stamp}.mp4"
    raw, starts = media.concat_xfade(clips, durs, trans, raw, bgm=None, crf=crf)
    note = ""
    if not any(g.get("real") for g in segs):
        shutil.move(str(raw), str(final))         # mock segments are silent: nothing to normalise
        note = "模拟片段没有声音（真实片段的对白、旁白、音效、配乐由 HappyWan 原生生成）"
    else:
        try:
            media.loudnorm(raw, final, float(s0.get("target_lufs", -16.0)), float(s0.get("target_true_peak", -1.5)))
            raw.unlink(missing_ok=True)
        except Exception as e:  # noqa: BLE001
            shutil.move(str(raw), str(final))
            note = f"响度标准化失败：{str(e)[:120]}"
    srt = []
    for st0, items in zip(starts, srt_rel):
        for txt, a, b in items:
            srt.append(f"{len(srt) + 1}\n{media.srt_time(st0 + a)} --> {media.srt_time(st0 + b)}\n{txt}\n")
    srt_path = d / f"final_{stamp}.srt"
    srt_path.write_text("\n".join(srt), encoding="utf-8")
    t = media.probe(final)["duration"]
    v_len, a_len = media.stream_duration(final, "v"), media.stream_duration(final, "a")
    cover = d / f"cover_{stamp}.jpg"
    try:
        media.extract_frame(final, cover, at=min(1.0, t / 3))
    except Exception:  # noqa: BLE001
        cover = None
    for old in list(d.glob("final_*")) + list(d.glob("cover_*")) + list(d.glob("premix_*")):
        if old.stem.split("_")[-1] != stamp:
            try:
                old.unlink()
            except Exception:  # noqa: BLE001
                pass
    trace.record(pid, "assembly", mode="native", segments=len(segs), duration=round(t, 2), subtitles=bool(subtitles),
                 missing=missing, video_track=round(v_len, 2), audio_track=round(a_len, 2))
    with store.edit(pid) as px:
        real = sum(1 for g in px["segments"] if g.get("real"))
        px["output"] = {"segment_qc": {g["id"]:g.get("qc",[]) for g in px["segments"]},
                        "video": store.rel(pid, final), "srt": store.rel(pid, srt_path),
                        "cover": store.rel(pid, cover) if cover else "", "duration": round(t, 1), "stale": False,
                        "made_at": time.time(), "pipeline": NATIVE, "segments": len(px["segments"]),
                        "real_segments": real, "real_shots": sum(len(g.get("shot_ids") or []) for g in px["segments"] if g.get("real")),
                        "shots": len(px["shots"]), "resolution": f"{size[0]}x{size[1]}", "bgm": "native",
                        "bgm_note": note or "声音全部由视频模型原生生成（对白、旁白、音效、配乐）",
                        "loudness": media.loudness(final), "video_track": round(v_len, 2), "audio_track": round(a_len, 2),
                        "size_mb": round(final.stat().st_size / 1e6, 1),
                        "voice": {"summary": "原生音频", "native": True}}
        return px["output"]


# ====================================================================== review badges (A8)
STAGES = (("script", "剧本"), ("anchors", "主体锚点"), ("storyboard", "片段分镜"), ("prompts", "片段提示词"),
          ("videos", "片段视频"), ("assemble", "合成成片"))


def review_modes(p: dict) -> list[dict]:
    """How each stage was reviewed (Spec A8). auto_pass: rules passed; auto_fixed: rules passed after the deterministic
    fit or the one repair call; needs_user: blocking issues, paid steps wait; user_confirmed: the user accepted them."""
    checks = p.get("checks") or {}
    accepted = set(p.get("accepted_issues") or [])
    traces_fixed = set(p.get("repaired_stages") or [])
    out = []
    for key, label in STAGES:
        found = [i for i in checks.get(key) or [] if not str(i.get("code", "")).startswith("review_")]
        done = _stage_done(p, key)
        if not done:
            mode, note = "pending", "尚未执行"
        elif found and all(f"{i['code']}:{i['where']}" in accepted for i in found):
            mode, note = "user_confirmed", f"用户已确认带 {len(found)} 个问题继续"
        elif found:
            mode, note = "needs_user", f"{len(found)} 个规则问题，付费步骤暂停等待确认"
        elif key in traces_fixed or (key == "storyboard" and p.get("auto_fixes")):
            mode, note = "auto_fixed", "规则检查发现问题，已自动修复后通过"
        else:
            mode, note = "auto_pass", "规则检查全部通过，自动放行"
        if key in ("videos", "assemble") and mode == "auto_pass":
            note = "工作流检查通过（画面与声音质量不自动判，需人工观看）"
        out.append({"stage": key, "label": label, "mode": mode, "note": note,
                    "advisory": len([i for i in checks.get(key) or [] if str(i.get("code", "")).startswith("review_")])})
    return out


def _stage_done(p: dict, key: str) -> bool:
    if key == "script":
        return bool(p.get("script"))
    if key == "anchors":
        return bool(p.get("anchors"))
    if key in ("storyboard", "prompts"):
        return bool(p.get("segments"))
    if key == "videos":
        return bool(p.get("segments")) and all(g.get("status") == "done" for g in p["segments"])
    if key == "assemble":
        return bool((p.get("output") or {}).get("video")) and not (p.get("output") or {}).get("stale")
    return False
