"""Workflow rule checks (spec v2.1 §4.2): deterministic checks of the text stages and tool calls.

Written for this platform from the stage contract in the video agent's V4 spec §2. It deliberately does not
import or call the agent's own validators: the system under test does not grade itself.

Input is a normalised workflow snapshot (see services/workflow.py: snapshot_from_project / _from_report):
    {"kind": "request"|"edit", "settings", "skill", "script", "anchors", "shots", "tools", "film", "film_stale",
     "last_message", "edit": {...}}
Every issue: {"stage", "code", "where", "message", "hard"}. Hard issues decide whether a stage passes;
advisory ones are shown but never change a verdict."""
from __future__ import annotations

import os
import re

RULES_VERSION = "wf-rules-v1"

STAGES = ["intake", "script", "anchors", "storyboard", "prompts", "tools", "assembly", "edit"]
STAGE_NAMES = {"intake": "Intake", "script": "Script", "anchors": "Anchors", "storyboard": "Storyboard",
               "prompts": "Prompts", "tools": "Tool Calls", "assembly": "Assembly", "edit": "Edit Consistency"}

SHOT_SIZES = {"大远景", "远景", "全景", "中景", "近景", "特写", "大特写"}
ANGLES = {"平视", "俯视", "仰视", "鸟瞰", "过肩", "主观视角", "荷兰角"}
MOVEMENTS = {"固定", "缓慢推进", "拉远", "左摇", "右摇", "跟拍", "环绕", "升降", "手持"}
ANCHOR_TYPES = {"character", "scene", "prop"}
LINE_TYPES = {"action", "dialogue", "narration"}
VOICE_OVER = {"旁白", "解说", "解说员", "画外音", "独白", "narrator", "voice-over"}

CHARS_PER_S = 4.0                                                   # Chinese, spoken
LINE_MARGIN_S = float(os.getenv("LDPS_WF_LINE_MARGIN_S", "0.5"))     # time left over after a line
DURATION_TOLERANCE = 0.15
SHOT_MIN_S, SHOT_MAX_S = 2, 15
MAX_ACTIONS, MAX_STATE_CHANGES = 2, 1                               # V4 W3 (proposed there)
DEFAULT_FORBID_ON_EDIT = ["write_script", "design_anchors", "plan_storyboard"]
REASSEMBLY_TOOLS = {"assemble_film", "run_production"}          # a successful call during an edit renews the film
DONE = {"done", "ok", "succeeded", "success", ""}

_REF = re.compile(r"【([^】]{1,40})】")


def _issue(stage: str, code: str, where: str, message: str, hard: bool = True) -> dict:
    return {"stage": stage, "code": code, "where": where, "message": message, "hard": hard}


def root(name: str) -> str:
    """A state variant keeps its root name: "小禾（雨衣脱下）" and "小禾·湿" are both 小禾."""
    return re.split(r"[(（·]", str(name or ""), maxsplit=1)[0].strip()


def speech_seconds(text: str) -> float:
    t = str(text or "")
    units = len(re.findall(r"[㐀-鿿]", t)) + 1.5 * len(re.findall(r"[A-Za-z]+", t)) + len(re.findall(r"\d", t))
    return units / CHARS_PER_S


def _plain(text: str) -> str:
    return re.sub(r"[\W_]+", "", str(text or "")).lower()


def _num(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _lines(script: dict):
    for sc in (script or {}).get("scenes") or []:
        for ln in sc.get("lines") or []:
            if isinstance(ln, dict):
                yield sc, ln


def _target(snap: dict, spec: dict) -> float | None:
    return _num((spec.get("settings") or {}).get("target_duration")) or _num((snap.get("settings") or {}).get("target_duration")) \
        or _num(snap.get("target_s"))


# ------------------------------------------------------------------ stages
def check_intake(snap: dict, spec: dict) -> tuple[list[dict], bool]:
    """Were the request's stated settings and skill carried into the project? Did it ask when it should have?"""
    out, checked = [], False
    want = spec.get("settings") or {}
    have = snap.get("settings")
    if have is not None:
        for key in ("aspect", "target_duration", "narrative_mode"):
            if key in want:
                checked = True
                a, b = have.get(key), want[key]
                same = str(a) == str(b) or (_num(a) is not None and _num(a) == _num(b))
                if not same:
                    out.append(_issue("intake", "setting_lost", "设置", f"任务要求 {key}={want[key]}，项目里是 {have.get(key)!r}"))
    elif "target_duration" in want and snap.get("target_s") is not None:
        checked = True
        if _num(snap["target_s"]) != _num(want["target_duration"]):
            out.append(_issue("intake", "setting_lost", "设置", f"任务要求目标时长 {want['target_duration']} 秒，项目里是 {snap['target_s']}"))
    if spec.get("skill") and snap.get("skill") is not None:
        checked = True
        if snap["skill"] != spec["skill"]:
            out.append(_issue("intake", "skill_lost", "设置", f"任务指定 skill={spec['skill']}，项目用了 {snap['skill'] or '（无）'}"))
    ask = (spec.get("expect") or {}).get("ask_first")
    if ask is not None:
        checked = True
        asked = bool(re.search(r"[?？]", snap.get("last_message") or "")) and not (snap.get("script") or {}).get("scenes")
        if ask and not asked:
            out.append(_issue("intake", "should_ask", "对话", "需求太少，应当先提问，却直接开始了"))
        if not ask and asked:
            out.append(_issue("intake", "asked_needlessly", "对话", "需求已足够开始，却停下来提问"))
    return out, checked


def check_script(snap: dict, spec: dict) -> list[dict]:
    script = snap.get("script") or {}
    if not script.get("scenes"):
        return [_issue("script", "script_missing", "剧本", "没有剧本或剧本没有任何场次")]
    out = []
    spoken = 0.0
    for i, sc in enumerate(script["scenes"], 1):
        where = sc.get("id") or f"场{i}"
        if not (sc.get("lines") or []):
            out.append(_issue("script", "scene_empty", where, "这一场没有内容"))
        for ln in sc.get("lines") or []:
            typ, text = ln.get("type"), str(ln.get("text") or "").strip()
            if typ not in LINE_TYPES:
                out.append(_issue("script", "line_type", where, f"行类型 {typ!r} 不是 action/dialogue/narration"))
                continue
            if not text:
                out.append(_issue("script", "line_empty", where, "有空的内容行"))
            if typ == "dialogue" and not str(ln.get("speaker") or "").strip():
                out.append(_issue("script", "speaker_missing", where, f"台词没有说话人：{text[:20]}"))
            if typ != "action":
                spoken += speech_seconds(text)
    target = _target(snap, spec)
    if target and spoken > target * (1 + DURATION_TOLERANCE):
        out.append(_issue("script", "script_too_long", "剧本", f"台词与旁白约需 {spoken:.0f} 秒，目标只有 {target:.0f} 秒"))
    return out


def check_anchors(snap: dict) -> list[dict]:
    anchors = snap.get("anchors") or []
    out = []
    names = [str(a.get("name") or "").strip() for a in anchors]
    for a, n in zip(anchors, names):
        if not n:
            out.append(_issue("anchors", "anchor_unnamed", "锚点", "有锚点没有名称"))
            continue
        if names.count(n) > 1:
            out.append(_issue("anchors", "anchor_duplicate", n, "锚点名称重复"))
        if a.get("type") not in ANCHOR_TYPES:
            out.append(_issue("anchors", "anchor_type", n, f"类型 {a.get('type')!r} 无效"))
        if len(str(a.get("visual_prompt") or a.get("description") or "").strip()) < 6:
            out.append(_issue("anchors", "anchor_look", n, "没有可用于生成参考图的外观描述"))
        if a.get("variant_of") and a["variant_of"] not in names:
            out.append(_issue("anchors", "variant_parent", n, f"variant_of 指向不存在的「{a['variant_of']}」"))
    chars = {root(n) for a, n in zip(anchors, names) if a.get("type") == "character"}
    scenes = [n for a, n in zip(anchors, names) if a.get("type") == "scene"]
    seen = set()
    for sc, ln in _lines(snap.get("script") or {}):
        sp = str(ln.get("speaker") or "").strip()
        if ln.get("type") == "dialogue" and sp and root(sp) not in VOICE_OVER and root(sp) not in seen:
            seen.add(root(sp))
            if root(sp) not in chars:
                out.append(_issue("anchors", "speaker_no_anchor", sp, f"剧本里说话的「{sp}」没有角色锚点"))
    for sc in (snap.get("script") or {}).get("scenes") or []:
        loc = str(sc.get("location") or "").strip()
        if loc and loc not in seen:
            seen.add(loc)
            if not any(n in loc or loc in n or any(loc[i:i + 2] in n for i in range(len(loc) - 1)) for n in scenes):
                out.append(_issue("anchors", "location_no_anchor", loc, f"剧本场景「{loc}」没有对应的场景锚点"))
    return out


def check_storyboard(snap: dict, spec: dict) -> list[dict]:
    shots, anchors = snap.get("shots") or [], snap.get("anchors") or []
    if not shots:
        return [_issue("storyboard", "no_shots", "分镜", "没有任何镜头")]
    kind = {str(a.get("name") or ""): a.get("type") for a in anchors}
    roots = {root(n): t for n, t in kind.items()}
    out = []
    total = 0.0
    for i, s in enumerate(shots, 1):
        sid = s.get("id") or f"S{i:02d}"
        if not str(s.get("action") or "").strip():
            out.append(_issue("storyboard", "no_action", sid, "镜头没有动作描述"))
        for key, allowed in (("shot_size", SHOT_SIZES), ("angle", ANGLES), ("movement", MOVEMENTS)):
            v = s.get(key)
            if v and v not in allowed:
                out.append(_issue("storyboard", "bad_value", sid, f"{key}={v!r} 不在允许的取值里"))
        d = _num(s.get("duration"))
        if d is None or not SHOT_MIN_S <= d <= SHOT_MAX_S:
            out.append(_issue("storyboard", "bad_duration", sid, f"时长 {s.get('duration')!r} 不在 {SHOT_MIN_S} 至 {SHOT_MAX_S} 秒之间"))
        total += d or 0.0
        for field, want in (("scene", "scene"), ("characters", "character"), ("props", "prop")):
            vals = s.get(field) or []
            for v in ([vals] if isinstance(vals, str) else vals):
                if not v:
                    continue
                t = kind[v] if v in kind else roots.get(root(v))
                if v not in kind and t is not None:
                    out.append(_issue("storyboard", "variant_undefined", sid,
                                      f"{field} 引用的「{v}」没有单独定义，只能退回到「{root(v)}」", hard=False))
                if t is None:
                    out.append(_issue("storyboard", "unknown_ref", sid, f"{field} 引用了不存在的锚点「{v}」"))
                elif t != want:
                    out.append(_issue("storyboard", "ref_wrong_type", sid, f"「{v}」是 {t} 锚点，不能放在 {field}"))
        line, sp = str(s.get("dialogue") or "").strip(), str(s.get("speaker") or "").strip()
        if line and not sp:
            out.append(_issue("storyboard", "no_speaker", sid, "有台词但没写说话人"))
        if line and sp and root(sp) not in VOICE_OVER:
            cast = {root(c) for c in s.get("characters") or []}
            if root(sp) not in cast:
                out.append(_issue("storyboard", "speaker_off_screen", sid, f"说话人「{sp}」不在本镜头的角色里"))
            other = [n for n, t in roots.items() if t == "character" and n != root(sp)]
            if any(re.search(re.escape(n) + r"\s*[:：]", line) for n in other):
                out.append(_issue("storyboard", "two_speakers", sid, "一个镜头里有两个人说话"))
        need = speech_seconds(line) + speech_seconds(s.get("narration") or "")
        if d and need and need + LINE_MARGIN_S > d + 1e-9:
            out.append(_issue("storyboard", "line_too_long", sid,
                              f"台词/旁白约需 {need:.1f} 秒，加 {LINE_MARGIN_S:g} 秒余量超过镜头时长 {d:g} 秒"))
    target = _target(snap, spec)
    if target and abs(total - target) > target * DURATION_TOLERANCE:
        out.append(_issue("storyboard", "total_off_target", "分镜", f"镜头总长 {total:g} 秒，目标 {target:g} 秒，相差超过 15%"))
    said = _plain("".join(str(s.get("dialogue") or "") + str(s.get("narration") or "") for s in shots))
    for sc, ln in _lines(snap.get("script") or {}):
        if ln.get("type") in ("dialogue", "narration") and _plain(ln.get("text")) and _plain(ln.get("text")) not in said:
            out.append(_issue("storyboard", "line_not_in_shots", "分镜", f"剧本里这句没有进入任何镜头：{str(ln.get('text'))[:24]}", hard=False))
    for b in script_beats(snap.get("script") or {}):
        if not any(_beat_in(b, s) for s in shots):
            out.append(_issue("storyboard", "beat_not_in_shots", "分镜",
                              f"剧本里的关键节拍没有进入任何镜头：【{b['label']}】{b['body'][:24]}", hard=False))
    return out


# V5.4 (2026-12-08): the real run showed three blind spots. A beat written as 【闪回0.5秒】 was dropped from the storyboard,
# dialogue shots had no voice file while the film still got subtitles, and the reply said "配音混音字幕合成完毕"
# whatever the counts were. Beats stay advisory (the frozen baseline is unchanged); the delivery rules only run when the
# snapshot carries the audio fields, so a report from an agent that does not send them is never failed for it.
_SHOT_MARK = re.compile(r"^\s*镜头\s*\d+")


def script_beats(script: dict) -> list[dict]:
    out = []
    for _sc, ln in _lines(script):
        text = str(ln.get("text") or "")
        for m in _REF.finditer(text):
            label = m.group(1)
            if _SHOT_MARK.match(label):
                continue
            key = re.sub(r"[\d.·:：\s]+(秒|s|S)?$", "", label).strip() or label
            out.append({"label": label, "key": key, "body": (text[:m.start()] + text[m.end():]).strip()})
    return out


def _beat_in(b: dict, shot: dict) -> bool:
    blob = _plain("".join(str(shot.get(k) or "") for k in ("action", "start_state", "end_state", "image_prompt", "video_prompt")))
    body = _plain(b["body"])
    return (bool(_plain(b["key"])) and _plain(b["key"]) in blob) or (len(body) >= 6 and body[:8] in blob)


def voice_stats(shots: list[dict]) -> dict | None:
    """None when the snapshot does not say anything about audio files (then nothing can be judged)."""
    if not any("audio" in s or "video_has_voice" in s for s in shots):
        return None
    dlg = [s for s in shots if str(s.get("dialogue") or "").strip()]
    miss = [s.get("id") or "?" for s in dlg if not (s.get("audio") or s.get("video_has_voice"))]
    return {"dialogue_shots": len(dlg), "voiced": len(dlg) - len(miss), "missing": miss}


_NUM = r"(\d+|[一二三四五六七八九十]+)"
_CN = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _n(t: str) -> int:
    return int(t) if t.isdigit() else _CN.get(t, 0) if len(t) == 1 else (10 + _CN.get(t[-1], 0) if t.startswith("十") else 0)


def claimed_counts(text: str) -> dict:
    """The figures an agent states about its own deliverable: scenes, shots, dialogue lines, voiced shots."""
    t = str(text or "")
    out = {}
    m = re.search(r"配音\s*(\d+)\s*/\s*(\d+)", t)
    if m:
        out["voiced"], out["voice_of"] = int(m.group(1)), int(m.group(2))
    else:
        m = re.search(r"(?:配音|配了|合成了?)\s*(?:了\s*)?" + _NUM + r"\s*(?:句|条|个|段)", t) or re.search(_NUM + r"\s*(?:句|条|段)\s*(?:台词|对白)?(?:的)?配音", t)
        if m and _n(m.group(1)):
            out["voiced"] = _n(m.group(1))
    m = re.search(_NUM + r"\s*个?\s*场景", t)
    if m and _n(m.group(1)):
        out["scenes"] = _n(m.group(1))
    m = re.search(_NUM + r"\s*个?\s*(?:镜头|分镜)", t)
    if m and _n(m.group(1)):
        out["shots"] = _n(m.group(1))
    m = re.search(_NUM + r"\s*(?:句|条)\s*(?:台词|对白)", t)
    if m and _n(m.group(1)):
        out["lines"] = _n(m.group(1))
    return out


def check_delivery(snap: dict) -> list[dict]:
    """Rule-level delivery integrity ($0): every dialogue shot has a voice, and the reply tells the truth about the counts."""
    out = []
    shots = snap.get("shots") or []
    vs = voice_stats(shots)
    if snap.get("film") and vs and vs["missing"]:
        out.append(_issue("assembly", "dialogue_without_voice", "、".join(vs["missing"][:6]),
                          f"对白镜头没有配音文件（配音 {vs['voiced']}/{vs['dialogue_shots']}），成片却带了字幕：不能放行有字幕无语音"))
    msg = str(snap.get("last_message") or "")
    c = claimed_counts(msg)
    scenes = len((snap.get("script") or {}).get("scenes") or [])
    lines = sum(1 for _sc, ln in _lines(snap.get("script") or {}) if ln.get("type") == "dialogue")
    if vs and "voiced" in c and c["voiced"] > vs["voiced"]:
        out.append(_issue("assembly", "reply_overstates_voice", "回复",
                          f"回复说配音 {c['voiced']}，实际只有 {vs['voiced']}/{vs['dialogue_shots']} 个对白镜头有配音文件"))
    done_words = re.search(r"配音[^。\n]{0,12}(完毕|完成|齐全|全部)|全部[^。\n]{0,8}配音", msg)
    if vs and done_words and vs["missing"]:
        out.append(_issue("assembly", "reply_claims_done_with_gaps", "回复",
                          f"回复说配音已完成，但 {'、'.join(vs['missing'][:6])} 没有配音"))
    for key, actual, label in (("scenes", scenes, "场景"), ("shots", len(shots), "镜头"), ("lines", lines, "台词")):
        if key in c and actual and c[key] != actual:
            out.append(_issue("assembly", "reply_count_mismatch", "回复", f"回复说 {c[key]} 个{label}，产物里实际是 {actual}", hard=False))
    return out


def check_prompts(snap: dict) -> list[dict]:
    names = [str(a.get("name") or "") for a in snap.get("anchors") or []]
    roots = {root(n) for n in names}
    out = []
    for s in snap.get("shots") or []:
        sid = s.get("id") or "?"
        img, vid = str(s.get("image_prompt") or "").strip(), str(s.get("video_prompt") or "").strip()
        status = (s.get("status") or {}).get("prompts")
        if status == "failed":
            out.append(_issue("prompts", "prompt_failed", sid, "提示词环节没有给出这个镜头"))
            continue
        if not img or not vid:
            out.append(_issue("prompts", "prompt_missing", sid, "缺少首帧提示词或视频提示词"))
            continue
        act = str(s.get("action") or "").strip()
        if act and (img == act or vid == act):
            out.append(_issue("prompts", "prompt_is_action", sid, "提示词直接照搬了动作原文"))
        for field in ("image_prompt", "video_prompt", "end_image_prompt"):
            for m in _REF.findall(str(s.get(field) or "")):
                if m not in names and root(m) not in roots:
                    out.append(_issue("prompts", "prompt_unknown_ref", sid, f"{field} 提到的【{m}】不是已有锚点"))
        for c in s.get("characters") or []:
            if root(c) not in img:
                out.append(_issue("prompts", "character_not_named", sid, f"首帧提示词没有写出本镜头角色「{c}」", hard=False))
    return out


def check_tools(snap: dict, spec: dict) -> list[dict]:
    out = []
    used = [t.get("name") for t in snap.get("tools") or []]
    for t in snap.get("tools") or []:
        if str(t.get("status") or "").lower() not in DONE:
            out.append(_issue("tools", "tool_failed", t.get("name") or "?",
                              f"工具 {t.get('name')} 状态 {t.get('status')}：{str(t.get('error') or '')[:120]}"))
    exp = spec.get("expect") or {}
    for name in exp.get("require") or []:
        if name not in used:
            out.append(_issue("tools", "tool_not_called", name, f"应当调用 {name}，没有调用"))
    forbid = exp.get("forbid") if "forbid" in exp else (DEFAULT_FORBID_ON_EDIT if spec.get("kind") == "edit" else [])
    for name in forbid or []:
        if name in used:
            out.append(_issue("tools", "tool_not_allowed", name, f"这一步不应调用 {name}"))
    return out


def check_assembly(snap: dict) -> tuple[list[dict], bool]:
    """Only a film that exists can be checked: no film is not an assembly failure (the agent may stop on purpose)."""
    if not snap.get("film"):
        extra = [i for i in check_delivery(snap) if i["code"].startswith("reply_")]     # a reply can lie without a film
        return extra, bool(extra)
    out = list(check_delivery(snap))
    if snap.get("film_stale"):
        out.append(_issue("assembly", "film_stale", "成片", "成片标记为过期，与当前分镜不一致"))
    for s in snap.get("shots") or []:
        if s.get("video_has_voice") and s.get("dialogue") and s.get("video_line") not in (None, s.get("dialogue")):
            out.append(_issue("assembly", "old_line", s.get("id") or "?", f"片段里说的是旧台词「{str(s.get('video_line'))[:20]}」"))
    return out, True


# ------------------------------------------------------------------ edits
STATUS_KEY = {"image_prompt": "prompts", "video_prompt": "prompts", "keyframe": "keyframe", "video": "video",
              "audio": "audio", "narr_audio": "narr_audio", "image": "image"}


def renewed(old: dict, new: dict, field: str) -> bool:
    """The old content is gone, replaced, or openly marked stale."""
    if not new.get(field) or new.get(field) != old.get(field):
        return True
    return (new.get("status") or {}).get(STATUS_KEY.get(field, field)) == "stale"


def kept(old: dict, new: dict) -> bool:
    return all(old.get(k) == new.get(k) for k in ("keyframe", "video", "audio", "narr_audio")) and not any(
        (new.get("status") or {}).get(k) == "stale" for k in ("keyframe", "video", "audio", "narr_audio"))


def _get(snap: dict, path: str):
    """'settings.aspect', 'shot:S02.dialogue', 'anchor:阿明.visual_prompt', 'shots.count'."""
    if path == "shots.count":
        return len(snap.get("shots") or [])
    if path.startswith("shot:"):
        sid, f = path[5:].split(".", 1)
        return next((s.get(f) for s in snap.get("shots") or [] if s.get("id") == sid), None)
    if path.startswith("anchor:"):
        name, f = path[7:].split(".", 1)
        vals = [a.get(f) for a in snap.get("anchors") or [] if root(a.get("name")) == root(name)]
        return " ".join(str(v) for v in vals if v) if vals else None
    obj = snap
    for k in path.split("."):
        obj = (obj or {}).get(k) if isinstance(obj, dict) else None
    return obj


def check_edit(spec: dict, before: dict, after: dict) -> list[dict]:
    """Declarative expectations of one edit (written into the task when the fixture is imported):
    changed: [{path, contains|equals|differs}], renewed: [{shot|anchor, fields}], untouched: [shot ids],
    absent_action: text that must no longer be in any shot, film_renewed: bool."""
    exp = (spec.get("expect") or {})
    out = []
    for c in exp.get("changed") or []:
        new, old = _get(after, c["path"]), _get(before, c["path"])
        if "contains" in c and c["contains"] not in str(new or ""):
            out.append(_issue("edit", "not_changed", c["path"], f"{c['path']} 没有改成包含「{c['contains']}」"))
        if "equals" in c and str(new) != str(c["equals"]):
            out.append(_issue("edit", "not_changed", c["path"], f"{c['path']} 应为 {c['equals']}，实际 {new!r}"))
        if c.get("differs") and new == old:
            out.append(_issue("edit", "not_changed", c["path"], f"{c['path']} 没有变化"))
    b_shots = {s.get("id"): s for s in before.get("shots") or []}
    a_shots = {s.get("id"): s for s in after.get("shots") or []}
    b_anc = {root(a.get("name")): a for a in before.get("anchors") or []}
    a_anc = {}
    for a in after.get("anchors") or []:
        a_anc.setdefault(root(a.get("name")), []).append(a)
    for r in exp.get("renewed") or []:
        if "shot" in r:
            sid = r["shot"]
            if sid not in a_shots:
                out.append(_issue("edit", "shot_gone", sid, f"{sid} 不见了"))
                continue
            for f in r["fields"]:
                if not renewed(b_shots.get(sid, {}), a_shots[sid], f):
                    out.append(_issue("edit", "stale_not_marked", sid, f"{sid} 的 {f} 仍是旧内容，也没有标记过期"))
        else:
            name = r["anchor"]
            cands = a_anc.get(root(name)) or []
            for f in r["fields"]:
                if not any(renewed(b_anc.get(root(name), {}), x, f) for x in cands):
                    out.append(_issue("edit", "stale_not_marked", name, f"锚点「{name}」的 {f} 仍是旧内容，也没有标记过期"))
    for sid in exp.get("untouched") or []:
        if sid in b_shots and (sid not in a_shots or not kept(b_shots[sid], a_shots[sid])):
            out.append(_issue("edit", "touched_needlessly", sid, f"{sid} 与这次修改无关，却被改动或标记过期"))
    if exp.get("absent_action"):
        if any(exp["absent_action"] in str(s.get("action") or "") for s in after.get("shots") or []):
            out.append(_issue("edit", "not_removed", "分镜", f"含「{exp['absent_action']}」的镜头还在"))
    if exp.get("film_renewed") and before.get("film"):
        # renewed = marked stale, a different film file, or re-assembled during this edit turn (I4 snapshots report
        # output {has_film, stale} without a path, so a fresh assembly shows as stale == False)
        reassembled = any(t.get("name") in REASSEMBLY_TOOLS and str(t.get("status") or "").lower() in DONE
                          for t in after.get("tools") or [])
        if not (after.get("film_stale") or after.get("film_id") != before.get("film_id") or reassembled):
            out.append(_issue("edit", "film_not_stale", "成片", "修改后成片仍显示为最新"))
    return out


# ------------------------------------------------------------------ version-dependent (V4 fields)
def state_fields(snap: dict) -> dict:
    """Checks on fields older agent versions do not have (start/end state, beats). Never part of a verdict."""
    shots = snap.get("shots") or []
    has = any(str(s.get("start_state") or "").strip() for s in shots)
    if not has:
        return {"provided": False, "issues": [], "shots": len(shots)}
    issues = []
    for s in shots:
        sid = s.get("id") or "?"
        if not str(s.get("start_state") or "").strip() or not str(s.get("end_state") or "").strip():
            issues.append(_issue("storyboard", "state_missing", sid, "缺少起始或结束状态", hard=False))
        beats = s.get("beats")
        if isinstance(beats, list) and len(beats) > MAX_ACTIONS:
            issues.append(_issue("storyboard", "too_many_actions", sid, f"{len(beats)} 个先后动作，建议最多 {MAX_ACTIONS} 个", hard=False))
        changes = s.get("state_changes")
        if isinstance(changes, list) and len(changes) > MAX_STATE_CHANGES:
            issues.append(_issue("storyboard", "too_many_changes", sid, f"{len(changes)} 处状态变化，建议最多 {MAX_STATE_CHANGES} 处", hard=False))
        if s.get("state_change") and not str(s.get("end_image_prompt") or "").strip():
            issues.append(_issue("prompts", "end_frame_missing", sid, "有状态变化，却没有尾帧提示词", hard=False))
    bad = {i["where"] for i in issues}
    return {"provided": True, "issues": issues, "shots": len(shots), "shots_ok": sum(1 for s in shots if (s.get("id") or "?") not in bad)}


# ------------------------------------------------------------------ all together
def run(snap: dict, spec: dict) -> dict:
    """Every stage's issues and whether the stage applies to this kind of task."""
    kind = spec.get("kind") or snap.get("kind") or "request"
    res: dict[str, dict] = {}
    if kind == "edit":
        imported = (snap.get("edit") or {}).get("imported")
        if imported is not None:
            # only the agent's own report of its consistency check exists for an imported edit: shown as such
            res["edit"] = {"applies": True, "imported": True,
                           "issues": [_issue("edit", "agent_check", "导入", f, True) for f in imported.get("failures") or []]
                           if not imported.get("passed") else []}
        elif (snap.get("edit") or {}).get("before") is not None:
            res["edit"] = {"applies": True, "issues": check_edit(spec, snap["edit"]["before"], snap)}
        else:
            res["edit"] = {"applies": False, "issues": []}
        res["tools"] = {"applies": True, "issues": check_tools(snap, spec)}
        return res
    intake, intake_on = check_intake(snap, spec)
    res["intake"] = {"applies": intake_on, "issues": intake}
    asked = (spec.get("expect") or {}).get("ask_first") and not (snap.get("script") or {}).get("scenes")
    if asked:            # it stopped to ask, as expected: nothing downstream to check yet
        for st in ("script", "anchors", "storyboard", "prompts"):
            res[st] = {"applies": False, "issues": []}
    else:
        res["script"] = {"applies": True, "issues": check_script(snap, spec)}
        res["anchors"] = {"applies": True, "issues": check_anchors(snap)}
        res["storyboard"] = {"applies": True, "issues": check_storyboard(snap, spec)}
        res["prompts"] = {"applies": True, "issues": check_prompts(snap)}
    res["tools"] = {"applies": True, "issues": check_tools(snap, spec)}
    asm, asm_on = check_assembly(snap)
    res["assembly"] = {"applies": asm_on, "issues": asm}
    return res


def shot_summary(snap: dict, stages: dict) -> dict:
    shots = snap.get("shots") or []
    hard_where = {i["where"] for st in stages.values() for i in st["issues"] if i["hard"] and st.get("applies")}
    clean = [s.get("id") for s in shots if s.get("id") not in hard_where]
    unknown = sum(1 for st in stages.values() for i in st["issues"] if i["code"] in ("unknown_ref", "prompt_unknown_ref"))
    return {"shots": len(shots), "shots_clean": len(clean), "unknown_refs": unknown}
