"""Deterministic rules for the text stages (V4 §2, W2). No model calls here.

Each check returns a list of issues: {"code", "where", "message"}. Messages are Chinese because
they are sent back to the agent that produced the output and shown to the user."""
from __future__ import annotations

import re

SHOT_SIZES = ("大远景", "远景", "全景", "中景", "近景", "特写", "大特写")
ANGLES = ("平视", "俯视", "仰视", "鸟瞰", "过肩", "主观视角", "荷兰角")
MOVEMENTS = ("固定", "缓慢推进", "拉远", "左摇", "右摇", "跟拍", "环绕", "升降", "手持")
TRANSITIONS = ("切", "淡入", "淡出", "叠化")
LINE_TYPES = ("action", "dialogue", "narration")
ANCHOR_TYPES = ("character", "scene", "prop")
NARRATORS = ("旁白", "解说", "解说员", "画外音", "我", "独白")

CHARS_PER_S = 4.0
MAX_SHOT_S, MIN_SHOT_S = 15, 2
MAX_BEATS = 2
DURATION_TOLERANCE = 0.15


def issue(code: str, where: str, message: str) -> dict:
    return {"code": code, "where": where, "message": message}


def render(issues: list[dict]) -> str:
    return "\n".join(f"- [{i['where']}] {i['message']}" for i in issues)


# ---------------------------------------------------------------- text helpers
def spoken_units(text: str) -> float:
    """Roughly how many Chinese syllables a line takes to say."""
    t = text or ""
    cjk = len(re.findall(r"[㐀-鿿]", t))
    words = len(re.findall(r"[A-Za-z]+", t))
    digits = len(re.findall(r"\d", t))
    return cjk + words * 1.5 + digits


def norm(text: str) -> str:
    return re.sub(r"[\W_]+", "", text or "").lower()


def base_name(name: str) -> str:
    """"林夏(雨衣脱下)" -> "林夏"."""
    return re.split(r"[(（·]", name or "", maxsplit=1)[0].strip()


def _common_run(a: str, b: str, n: int = 2) -> bool:
    return any(a[i:i + n] in b for i in range(max(0, len(a) - n + 1)))


def _script_lines(script: dict | None):
    for sc in (script or {}).get("scenes") or []:
        for line in sc.get("lines") or []:
            if isinstance(line, dict):
                yield sc, line


# ---------------------------------------------------------------- script
def check_script(script: dict, target_s: float | None = None) -> list[dict]:
    out: list[dict] = []
    if not isinstance(script, dict) or not script.get("scenes"):
        return [issue("script_schema", "剧本", "缺少 scenes")]
    if not (script.get("title") or "").strip():
        out.append(issue("script_schema", "剧本", "缺少片名 title"))
    spoken = 0.0
    for i, sc in enumerate(script["scenes"], 1):
        where = sc.get("id") or f"场{i}"
        if not (sc.get("location") or "").strip():
            out.append(issue("script_schema", where, "缺少场景 location"))
        if not sc.get("lines"):
            out.append(issue("script_schema", where, "本场没有任何内容行"))
        for line in sc.get("lines") or []:
            typ = line.get("type")
            text = (line.get("text") or "").strip()
            if typ not in LINE_TYPES:
                out.append(issue("script_schema", where, f"行类型 {typ!r} 不在 {'/'.join(LINE_TYPES)} 中"))
                continue
            if not text:
                out.append(issue("script_schema", where, "有空的内容行"))
            if typ == "dialogue" and not (line.get("speaker") or "").strip():
                out.append(issue("script_schema", where, f"台词缺少说话人：{text[:20]}"))
            if typ != "action":
                units = spoken_units(text)
                spoken += units
                if units > CHARS_PER_S * (MAX_SHOT_S - 1):
                    out.append(issue("script_line_long", where, f"单句超过一个镜头能说完的长度，请拆句：{text[:20]}…"))
    if target_s and spoken / CHARS_PER_S > target_s * (1 + DURATION_TOLERANCE):
        out.append(issue("script_too_long", "剧本",
                         f"台词和旁白朗读约 {spoken / CHARS_PER_S:.0f} 秒，超过目标时长 {target_s:.0f} 秒，请删减"))
    return out


# ---------------------------------------------------------------- anchors
def check_anchors(anchors: list[dict], script: dict | None, voices: set[str] | None = None) -> list[dict]:
    out: list[dict] = []
    names = [(a.get("name") or "").strip() for a in anchors]
    for a, name in zip(anchors, names):
        where = name or "锚点"
        if not name:
            out.append(issue("anchor_schema", where, "锚点缺少名称"))
            continue
        if names.count(name) > 1:
            out.append(issue("anchor_duplicate", where, "锚点名称重复"))
        if a.get("type") not in ANCHOR_TYPES:
            out.append(issue("anchor_schema", where, f"类型 {a.get('type')!r} 无效"))
        if len((a.get("visual_prompt") or a.get("description") or "").strip()) < 8:
            out.append(issue("anchor_schema", where, "外观描述缺失或过短"))
        if voices and a.get("type") == "character" and a.get("voice") and a["voice"] not in voices:
            out.append(issue("anchor_schema", where, f"音色 {a['voice']!r} 不在音色列表中"))
        parent = (a.get("variant_of") or "").strip()
        if parent and parent not in names:
            out.append(issue("anchor_variant", where, f"variant_of 指向不存在的锚点 {parent!r}"))
    chars = [n for a, n in zip(anchors, names) if a.get("type") == "character"]
    scenes = [n for a, n in zip(anchors, names) if a.get("type") == "scene"]
    seen: set[str] = set()
    for sc, line in _script_lines(script):
        sp = (line.get("speaker") or "").strip()
        if line.get("type") != "dialogue" or not sp or base_name(sp) in NARRATORS or sp in seen:
            continue
        seen.add(sp)
        if not any(n == sp or base_name(n) == base_name(sp) for n in chars):
            out.append(issue("anchor_missing", sp, f"剧本里的说话人「{sp}」没有角色锚点"))
    for sc in (script or {}).get("scenes") or []:
        loc = (sc.get("location") or "").strip()
        if loc and loc not in seen and not any(_common_run(loc, n) or n in loc for n in scenes):
            seen.add(loc)
            out.append(issue("anchor_missing", loc, f"剧本场景「{loc}」没有场景锚点（名称请与剧本一致）"))
    return out


# ---------------------------------------------------------------- storyboard
def check_storyboard(shots: list[dict], anchors: list[dict], script: dict | None = None,
                     target_s: float | None = None, coverage: bool = True, states: bool = True) -> list[dict]:
    """`states` adds the V4 rules (beats, start and end state); turn it off for older projects."""
    if not shots:
        return [issue("shots_schema", "分镜", "没有任何镜头")]
    kind = {a.get("name"): a.get("type") for a in anchors}
    out: list[dict] = []
    total = 0.0
    for n, s in enumerate(shots, 1):
        sid = s.get("id") or f"S{n:02d}"
        if not (s.get("action") or "").strip():
            out.append(issue("shot_schema", sid, "缺少 action"))
        for key, allowed in (("shot_size", SHOT_SIZES), ("angle", ANGLES), ("movement", MOVEMENTS),
                             ("transition", TRANSITIONS)):
            v = s.get(key)
            if v and v not in allowed:
                out.append(issue("shot_enum", sid, f"{key}={v!r} 不在可选值 {'/'.join(allowed)} 中"))
        try:
            dur = float(s.get("duration"))
        except (TypeError, ValueError):
            dur = 0.0
        if not MIN_SHOT_S <= dur <= MAX_SHOT_S:
            out.append(issue("shot_duration", sid, f"时长 {s.get('duration')!r} 必须是 {MIN_SHOT_S}-{MAX_SHOT_S} 秒"))
        total += dur
        for key, want, values in (("scene", "scene", [s.get("scene")] if s.get("scene") else []),
                                  ("characters", "character", s.get("characters") or []),
                                  ("props", "prop", s.get("props") or [])):
            for v in values:
                if v not in kind:
                    out.append(issue("ref_unknown", sid, f"{key} 里的「{v}」不是已有锚点名称"))
                elif kind[v] != want:
                    out.append(issue("ref_type", sid, f"{key} 里的「{v}」是 {kind[v]} 锚点，不能放在这里"))
        dlg, sp = (s.get("dialogue") or "").strip(), (s.get("speaker") or "").strip()
        if dlg and not sp:
            out.append(issue("shot_speaker", sid, "有台词但没有 speaker"))
        if sp and not dlg:
            out.append(issue("shot_speaker", sid, "有 speaker 但没有台词"))
        if dlg and sp:
            cast = s.get("characters") or []
            if base_name(sp) not in NARRATORS and not any(c == sp or base_name(c) == base_name(sp) for c in cast):
                out.append(issue("shot_speaker", sid, f"说话人「{sp}」不在本镜头的 characters 中"))
            others = [c for c in kind if kind[c] == "character" and base_name(c) != base_name(sp)]
            if any(re.search(re.escape(base_name(c)) + r"\s*[:：]", dlg) for c in others):
                out.append(issue("shot_one_speaker", sid, "一个镜头里出现了多个说话人，请拆成两个镜头"))
        need = (spoken_units(dlg) + spoken_units(s.get("narration") or "")) / CHARS_PER_S
        if need > dur + 0.05 and dur:
            out.append(issue("line_too_long", sid, f"台词/旁白约需 {need:.1f} 秒，超过镜头时长 {dur:.0f} 秒"))
        if states:
            beats = s.get("beats")
            if not isinstance(beats, list) or not beats:
                out.append(issue("shot_beats", sid, "缺少 beats（按顺序列出本镜头的动作）"))
            elif len(beats) > MAX_BEATS:
                out.append(issue("shot_crowded", sid,
                                 f"本镜头有 {len(beats)} 个先后动作，最多 {MAX_BEATS} 个，请拆成多个镜头"))
            if not (s.get("start_state") or "").strip() or not (s.get("end_state") or "").strip():
                out.append(issue("shot_state", sid, "缺少 start_state 或 end_state"))
            changes = s.get("state_changes")
            if isinstance(changes, list) and len(changes) > 1:
                out.append(issue("shot_crowded", sid, f"本镜头有 {len(changes)} 处状态变化，最多 1 处，请拆成多个镜头"))
    if target_s and abs(total - target_s) > target_s * DURATION_TOLERANCE:
        out.append(issue("total_duration", "分镜", f"镜头总时长 {total:.0f} 秒，与目标 {target_s:.0f} 秒相差超过 15%"))
    if coverage and script:
        said = norm("".join((s.get("dialogue") or "") for s in shots))
        told = norm("".join((s.get("narration") or "") for s in shots))
        for sc, line in _script_lines(script):
            if line.get("type") not in ("dialogue", "narration"):
                continue
            t = norm(line.get("text"))
            if t and t not in said and t not in told:
                out.append(issue("line_missing", "分镜", f"剧本里的这句没有放进任何镜头（需原文照录）：{line['text'][:30]}"))
    return out


def shot_budget(target_s: float | None) -> tuple[int, int]:
    """How many shots a film of this length can hold: one shot is 2.5 to 6 s on average."""
    t = float(target_s or 0)
    if t <= 0:
        return (1, 40)
    return (max(2, int(-(-t // 6))), max(3, int(t // 2.5)))


def fit_durations(shots: list[dict]) -> list[str]:
    """Deterministic repair: lengthen a shot whose line needs a little more time than it has
    (up to the 15 s limit). Cheaper and more reliable than asking the model again."""
    notes = []
    for n, s in enumerate(shots, 1):
        try:
            dur = float(s.get("duration"))
        except (TypeError, ValueError):
            continue
        if not MIN_SHOT_S <= dur <= MAX_SHOT_S:
            new = int(max(MIN_SHOT_S, min(MAX_SHOT_S, round(dur))))
            notes.append(f"{s.get('id') or f'S{n:02d}'} 时长 {dur:g}s → {new}s（允许 {MIN_SHOT_S}-{MAX_SHOT_S}s）")
            s["duration"] = dur = new
        need = (spoken_units(s.get("dialogue") or "") + spoken_units(s.get("narration") or "")) / CHARS_PER_S
        if need > dur + 0.05 and need + 0.5 <= MAX_SHOT_S:
            new = int(-(-(need + 0.5) // 1))
            notes.append(f"{s.get('id') or f'S{n:02d}'} 时长 {dur:.0f}s → {new}s（台词约需 {need:.1f}s）")
            s["duration"] = new
    return notes


_ENUM_DEFAULTS = (("shot_size", SHOT_SIZES, "中景"), ("angle", ANGLES, "平视"), ("movement", MOVEMENTS, "固定"),
                  ("transition", TRANSITIONS, "切"))


def fit_enums(shots: list[dict]) -> list[str]:
    """Deterministic repair: a camera value outside the allowed list becomes the closest
    allowed one that names it, or the neutral default."""
    notes = []
    for n, s in enumerate(shots, 1):
        for key, allowed, default in _ENUM_DEFAULTS:
            v = s.get(key)
            if v and v not in allowed:
                new = next((a for a in allowed if a in str(v) or str(v) in a), default)
                notes.append(f"{s.get('id') or f'S{n:02d}'} {key} {v} → {new}")
                s[key] = new
    return notes


def fit_total(shots: list[dict], target_s: float | None, max_ratio: float = 0.4) -> list[str]:
    """Deterministic repair of the total length: when the storyboard is off target by at most
    `max_ratio`, scale shot durations (never below what a shot's line needs, never past 15 s).
    A larger gap is left for the director or the user, because it needs shots added or removed."""
    try:
        durs = [float(s.get("duration")) for s in shots]
    except (TypeError, ValueError):
        return []
    total = sum(durs)
    if not target_s or not total or abs(total - target_s) <= target_s * DURATION_TOLERANCE:
        return []
    factor = target_s / total
    # shortening only trims hold time (lines keep what they need), so it may go further than lengthening
    if factor > 1 + max_ratio or factor < 0.6:
        return []
    lows = []
    for s, d in zip(shots, durs):
        need = (spoken_units(s.get("dialogue") or "") + spoken_units(s.get("narration") or "")) / CHARS_PER_S
        low = max(MIN_SHOT_S, int(-(-(need + 0.5) // 1)) if need else MIN_SHOT_S)
        lows.append(low)
        s["duration"] = int(max(low, min(MAX_SHOT_S, round(d * factor))))
    # rounding short shots can undo the scaling: move one second at a time where there is room
    for _ in range(len(shots) * MAX_SHOT_S):
        cur = sum(s["duration"] for s in shots)
        if abs(cur - target_s) <= max(1.0, target_s * 0.05):
            break
        if cur > target_s:
            room = [(s["duration"] - lo, i) for i, (s, lo) in enumerate(zip(shots, lows)) if s["duration"] > lo]
        else:
            room = [(MAX_SHOT_S - s["duration"], i) for i, s in enumerate(shots) if s["duration"] < MAX_SHOT_S]
        if not room:
            break
        i = max(room)[1]
        shots[i]["duration"] += -1 if cur > target_s else 1
    return [f"镜头总时长 {total:.0f}s → {sum(float(s['duration']) for s in shots):.0f}s（目标 {target_s:.0f}s，按比例调整各镜头时长）"]


# ---------------------------------------------------------------- prompts
_MENTION = re.compile(r"【([^】]{1,30})】")


# V4.0 final polish: wording patterns behind the spot-review defects (Leo, v4_release, 24/30)
_LIP_WORDS = re.compile(r"开口|说话|口型|嘴唇|张嘴|嘴部|唇形|神态|表情")
_FACE_WORDS = re.compile(r"脸|面部|面孔|五官|嘴|唇|眼|眉|表情|神情|头部|侧颜|正脸")
_HAND_OBJECT_WORDS = re.compile(r"手|指|掌|腕")
_PROGRESSIVE = re.compile(r"逐渐|渐渐|愈发|越来越|慢慢地?(?:变|转|化)|由.{1,10}?(?:变|转|过渡|演变)(?:为|成|到)|渐变为")
# the subject (not the camera) is said not to move
_STATIC_CLAIMS = re.compile(r"(?<!镜头)(?<!镜头保持)(?<!机位)(?<!机位保持)(?:绝对静止|完全静止|纹丝不动|无实际位移|无任何位移|没有位移)")
# end states that need the subject to move or something to appear
_MOTION_END = re.compile(r"下坠|坠落|落下|落入|移动|走|跑|飞|倒下|转身|抬|起身|坐下|站起|推|拉开|升起|降下|晕染|扩散|流动|出现|浮现|消失|离开|靠近")
_OVERLAY = re.compile(r"标题|字幕|文字|大字|logo|Logo|LOGO|slogan|Slogan|标语")
_NEGATION = re.compile(r"(?:无|没有|不|未|不含|去除|没)[^，。；,;]{0,4}$")
# visible results that must not be in a first frame when only the end state has them
_RESULT_TERMS = (("笑", r"笑"), ("哭", r"哭|泪"))


def _present(text: str, pattern: str) -> bool:
    """True if `pattern` occurs in `text` without a negation just before it ("无文字" is not text)."""
    for m in re.finditer(pattern, text or ""):
        if not _NEGATION.search(text[max(0, m.start() - 6):m.start()]):
            return True
    return False


def _hands_or_object_close_up(s: dict, img: str) -> bool:
    if s.get("shot_size") not in ("特写", "大特写"):
        return False
    framed = (s.get("action") or "") + (s.get("start_state") or "") + img
    if _present(img, _FACE_WORDS.pattern):
        return False
    return bool(_HAND_OBJECT_WORDS.search(framed)) or (not s.get("characters") and bool(s.get("props")))


def _changes(s: dict) -> bool:
    a, b = norm(s.get("start_state")), norm(s.get("end_state"))
    return bool(s.get("state_changes")) or bool(a and b and a != b)


def check_prompt_states(s: dict) -> list[dict]:
    """Prompt wording that contradicts the shot (V4.0 final polish). Deterministic, phrase based:
    it only catches the obvious cases; the LLM judge and the spot review still cover meaning."""
    sid = s.get("id", "?")
    img, vid = s.get("image_prompt") or "", s.get("video_prompt") or ""
    start, end = s.get("start_state") or "", s.get("end_state") or ""
    out: list[dict] = []
    if _hands_or_object_close_up(s, img) and _LIP_WORDS.search(vid):
        out.append(issue("prompt_lipsync_no_face", sid,
                         "手部/物件特写的画面里没有脸，video_prompt 不能写开口说话、口型、神态或表情；台词按画外音处理"))
    m = _PROGRESSIVE.search(img)
    if m:
        out.append(issue("prompt_first_frame_motion", sid,
                         f"image_prompt 是静止首帧，不能写渐变过程（「{m.group(0)}」）；只画 start_state，变化写进 video_prompt"))
    for label, pat in _RESULT_TERMS:
        kept = re.search(r"保持[^，。；,;]{0,4}" + pat, end)           # "保持微笑": it was there from the start
        if (_present(img, pat) and _present(end + (s.get("action") or ""), pat) and start and not kept
                and not _present(start, pat)):
            out.append(issue("prompt_first_frame_result", sid,
                             f"image_prompt 画出了结束状态的「{label}」，但 start_state 是「{start[:30]}」；首帧只画 start_state"))
    if _changes(s):
        m = _STATIC_CLAIMS.search(vid)
        if m and _MOTION_END.search(end + (s.get("action") or "")):
            out.append(issue("prompt_video_static", sid,
                             f"本镜头从「{start[:20]}」变到「{end[:20]}」，video_prompt 却写「{m.group(0)}」；必须写出这个变化"))
        if _present(end, _OVERLAY.pattern) and not _present(start, _OVERLAY.pattern) and not _present(vid, _OVERLAY.pattern):
            out.append(issue("prompt_overlay_missing", sid,
                             "end_state 要出现标题/字幕/Logo，video_prompt 没有写它出现的过程"))
    return out


def check_prompts(shots: list[dict], anchors: list[dict], states: bool = True) -> list[dict]:
    names = [a.get("name") for a in anchors]
    out: list[dict] = []
    for s in shots:
        sid = s.get("id", "?")
        img, vid = (s.get("image_prompt") or "").strip(), (s.get("video_prompt") or "").strip()
        if not img or not vid:
            out.append(issue("prompt_missing", sid, "缺少 image_prompt 或 video_prompt"))
            continue
        action = (s.get("action") or "").strip()
        if img == action or vid == action:
            out.append(issue("prompt_fallback", sid, "提示词只是原样复制了分镜动作"))
        in_shot = [x for x in [s.get("scene"), s.get("speaker"), *(s.get("characters") or []), *(s.get("props") or [])] if x]
        bases = {base_name(x) for x in in_shot}
        for label in ("image_prompt", "video_prompt", "end_image_prompt"):
            for m in _MENTION.findall(s.get(label) or ""):
                known = m in names or any(base_name(n) == m for n in names)
                if not known:
                    out.append(issue("prompt_ref_unknown", sid, f"{label} 里的【{m}】不是已有锚点名称"))
                elif m not in in_shot and base_name(m) not in bases:
                    kind = next((a.get("type") for a in anchors if a.get("name") == m or base_name(a.get("name")) == m), "")
                    if kind == "character":
                        out.append(issue("prompt_ref_outside", sid,
                                         f"{label} 写了不在本镜头 characters 里的角色【{m}】"
                                         f"（本镜头角色：{'、'.join(s.get('characters') or []) or '无'}）；请从提示词中删掉"))
                    else:
                        out.append(issue("prompt_ref_outside", sid, f"{label} 提到了本镜头没有的【{m}】"))
        for c in s.get("characters") or []:
            if c not in img and base_name(c) not in img:
                out.append(issue("prompt_ref_missing", sid, f"image_prompt 没有写出本镜头的角色【{c}】"))
        out.extend(check_prompt_states(s))
        if states and s.get("state_change") and not (s.get("end_image_prompt") or "").strip():
            out.append(issue("prompt_end_missing", sid, "本镜头有状态变化，缺少 end_image_prompt"))
    return out
