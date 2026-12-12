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


# Spoken time of a line as the voice track will have it (2026-12-08, Core-14 round 1): syllables at CHARS_PER_S plus
# a short pause at each sentence or clause mark, and the margin synth_voices adds after the recording. The storyboard
# budgets shots with the same figure the voices will need, so recording a line no longer pushes the film over target.
PAUSE_S = 0.15
VOICE_MARGIN_S = 0.6
_PAUSES = re.compile(r"[，。！？；：、,.!?;:…]")


def speech_s(text: str) -> float:
    """Seconds a line takes to say: syllables plus clause pauses (no margin)."""
    t = text or ""
    units = spoken_units(t)
    return units / CHARS_PER_S + PAUSE_S * len(_PAUSES.findall(t)) if units else 0.0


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


# ---------------------------------------------------------------- V5.4 A3: key beats written into the script's action lines
_MARK_RE = re.compile(r"【([^】]{1,24})】")
_SHOT_MARK_RE = re.compile(r"^\s*镜头\s*\d+")        # 【镜头3·3s】 is a shot marker the writer used, not a story beat


def script_beats(script: dict | None) -> list[dict]:
    """Action lines that carry a 【...】 beat marker such as 【闪回0.5秒】 or 【插入：手机屏幕】.
    Each one is a key event the storyboard must keep."""
    out = []
    for sc, line in _script_lines(script):
        if line.get("type") not in ("action", "narration", "dialogue"):
            continue
        text = str(line.get("text") or "")
        for m in _MARK_RE.finditer(text):
            label = m.group(1)
            if _SHOT_MARK_RE.match(label):
                continue
            body = (text[:m.start()] + text[m.end():]).strip()
            key = re.sub(r"[\d.·:：\s]+(秒|s|S)?$", "", label).strip() or label
            out.append({"label": label, "key": key, "body": body, "scene": sc.get("id") or sc.get("heading") or ""})
    return out


def _shot_blob(s: dict) -> str:
    return norm("".join(str(s.get(k) or "") for k in ("action", "start_state", "end_state", "notes", "image_prompt",
                                                      "video_prompt", "transition")))


def carries_beat(shot: dict, beats: list[dict]) -> bool:
    blob = _shot_blob(shot)
    return any((norm(b["key"]) and norm(b["key"]) in blob) or (len(norm(b["body"])) >= 6 and norm(b["body"])[:8] in blob)
               for b in beats)


def check_beats(shots: list[dict], script: dict | None, hard: bool = True) -> list[dict]:
    out = []
    for b in script_beats(script):
        if not any(carries_beat(s, [b]) for s in shots):
            out.append(issue("beat_missing" if hard else "review_beat_missing", "分镜",
                             f"剧本里的关键节拍没有进入任何镜头：【{b['label']}】{b['body'][:30]}"
                             "（不足 2 秒的节拍并入相邻镜头的 action，写明它是插入画面）"))
    return out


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


# ---------------------------------------------------------------- visible states (V5-1)
_GARMENTS = r"(?:雨衣|外套|大衣|西装|斗篷|风衣|夹克|披风|蓑衣|长袍)"
# (label, anchor type, side A pattern, side B pattern, A label, B label)
STATE_PAIRS = (
    ("wet", "character", r"淋湿|湿透|浑身湿|湿漉漉|湿发|被雨打湿|雨水打湿|衣服湿", r"干爽|擦干|换上干|烘干|衣服干", "淋湿", "干爽"),
    ("garment", "character", r"穿(?:着|上|好)?[^，。；,;]{0,6}" + _GARMENTS,
     r"(?:脱下|脱掉|脱去|挂起|挂在|取下)[^，。；,;]{0,4}" + _GARMENTS + "|" + _GARMENTS + r"[^，。；,;]{0,4}(?:脱下|挂在|挂起)",
     "穿着外衣", "外衣已脱下"),
    ("weather", "scene", r"暴风雨|暴雨|风暴|狂风|惊涛|巨浪|雷雨|大雨|骤雨", r"风平浪静|雨过天晴|雨后|雨停|晴朗|晴天|天晴|海面平静|平静的海",
     "暴风雨", "风平浪静"),
    ("daylight", "scene", r"白天|白昼|正午|清晨|早晨|上午|下午|日光|烈日", r"夜晚|深夜|夜里|夜色|午夜|月光|星空|夜景|入夜",
     "白天", "夜晚"),
)


def state_sides(text: str, kind: str = "") -> dict[str, set[str]]:
    """Which side of each visible-state pair a text asserts ({"wet": {"A"}}). Negated mentions do not count."""
    out: dict[str, set[str]] = {}
    for label, typ, a, b, *_ in STATE_PAIRS:
        if kind and typ != kind:
            continue
        sides = {side for side, pat in (("A", a), ("B", b)) if _present(text or "", pat)}
        if sides:
            out[label] = sides
    return out


def _side_name(label: str, side: str) -> str:
    pair = next(p for p in STATE_PAIRS if p[0] == label)
    return pair[4] if side == "A" else pair[5]


def _scene_time_side(sc: dict) -> str:
    t = sc.get("time") or ""
    if "夜" in t:
        return "B"
    if re.search(r"日|晨|午|早|白天", t):
        return "A"
    return ""


def _look(a: dict) -> str:
    return (a.get("visual_prompt") or "") + (a.get("description") or "") + (a.get("name") or "")


def check_anchor_states(anchors: list[dict], script: dict | None) -> list[dict]:
    """V5-1: a character or scene whose visible state flips inside the script (raincoat on and off,
    storm and calm, day and night, wet and dry) needs a state variant (`基础名(状态)`, variant_of)."""
    out: list[dict] = []
    scenes = (script or {}).get("scenes") or []
    for a in anchors:
        name, typ = (a.get("name") or "").strip(), a.get("type")
        if not name or a.get("variant_of") or typ not in ("character", "scene"):
            continue
        base = base_name(name)
        seen: dict[str, set[str]] = {}
        for sc in scenes:
            loc = (sc.get("location") or "").strip()
            if typ == "scene":
                if not loc or not (loc in (name, base) or base_name(loc) == base):
                    continue
                texts = [sc.get("heading") or "", sc.get("summary") or "",
                         *[ln.get("text") or "" for ln in sc.get("lines") or []
                           if isinstance(ln, dict) and ln.get("type") == "action"]]
                side = _scene_time_side(sc)
                if side:
                    seen.setdefault("daylight", set()).add(side)
            else:
                texts = [ln.get("text") or "" for ln in sc.get("lines") or []
                         if isinstance(ln, dict) and ln.get("type") == "action" and base in (ln.get("text") or "")]
            for t in texts:
                for label, sides in state_sides(t, typ).items():
                    seen.setdefault(label, set()).update(sides)
        family = [a, *[v for v in anchors if (v.get("variant_of") or "").strip() == name]]
        for label, sides in seen.items():
            if sides != {"A", "B"} or len(family) > 1:
                continue          # one state only, or variants already modelled
            out.append(issue("anchor_variant_missing", name,
                             f"剧本里「{name}」既有「{_side_name(label, 'A')}」也有「{_side_name(label, 'B')}」，"
                             f"请为另一种状态做变体锚点：名称写成「{base}(状态)」，variant_of 填「{name}」"))
    return out


def check_ref_states(s: dict, anchors: list[dict]) -> list[dict]:
    """V5-1: the shot's first frame (start_state, else action) contradicts the visible state of a
    referenced character or scene anchor. A matching variant, when there is one, is suggested."""
    sid = s.get("id", "?")
    state = s.get("start_state") or s.get("action") or ""
    if not state:
        return []
    by_name = {a.get("name"): a for a in anchors}
    out: list[dict] = []
    for ref, typ in [(s.get("scene"), "scene"), *[(c, "character") for c in s.get("characters") or []]]:
        a = by_name.get(ref)
        if not a or a.get("type") != typ:
            continue
        look = state_sides(_look(a), typ)
        for label, sides in state_sides(state, typ).items():
            have = look.get(label)
            if len(sides) != 1 or not have or len(have) != 1 or have == sides:
                continue
            want = next(iter(sides))
            root = a.get("variant_of") or a.get("name")
            family = [x for x in anchors if x is not a and (x.get("name") == root or (x.get("variant_of") or "") == root)]
            match = next((x["name"] for x in family if want in state_sides(_look(x), typ).get(label, set())), "")
            hint = (f"请改用变体「{match}」" if match
                    else f"请为「{base_name(root)}」做「{_side_name(label, want)}」状态的变体锚点")
            out.append(issue("ref_state_conflict", sid,
                             f"镜头首帧是「{_side_name(label, want)}」，引用的「{ref}」锚点是「{_side_name(label, next(iter(have)))}」；{hint}"))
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
    out.extend(check_anchor_states(anchors, script))
    out.extend(check_prop_parts(anchors, script))
    return out


_SPLIT = re.compile(r"一分为二|分成两半|断成两半|掰成两半|断为两半|两半|半块|半枚|半个|左半|右半|断裂|碎成|摔碎|裂成|拼合|合二为一|严丝合缝")


def check_prop_parts(anchors: list[dict], script: dict | None) -> list[dict]:
    """V6: a prop the story splits, breaks or joins must have its parts as variants of the whole (长命锁 ->
    长命锁(左半) / 长命锁(右半)), drawn from the whole's picture. With one anchor only, the video model draws the
    whole object where the story shows a half, and a broken piece "heals" between shots."""
    out: list[dict] = []
    texts = [ln.get("text") or "" for _sc, ln in _script_lines(script)]
    texts += [a.get("visual_prompt") or a.get("description") or "" for a in anchors if a.get("type") == "character"]
    for a in anchors:
        if a.get("type") != "prop" or a.get("variant_of"):
            continue
        name = (a.get("name") or "").strip()
        core = re.sub(r"^(?:完整的?|整块|整个|半块|半个|一块|一个|一枚|一把|旧|老)+", "", base_name(name)) or base_name(name)
        hits = [t for t in texts + [a.get("visual_prompt") or ""] if core in t and _SPLIT.search(t)]
        if not hits:
            continue
        parts = [v for v in anchors if (v.get("variant_of") or "").strip() == name]
        if len(parts) >= 2:
            continue
        out.append(issue("prop_parts_missing", name,
                         f"剧情里「{core}」会被分开/打碎/拼合，请把「{name}」画成完整状态，再为每个部分各做一个变体锚点："
                         f"名称写成「{core}(左半)」「{core}(右半)」（或「{core}(碎片)」），variant_of 填「{name}」，"
                         "visual_prompt 写这一部分单独看时的样子（形状、断口），不要写另一半"))
    return out


# ---------------------------------------------------------------- storyboard
_SEQUENCE = re.compile(r"然后|随后|接着|随即|[，,]\s*(?:再|之后|最后)")

# Kinds of visible state change a reader counts separately (calibrated on dev-split judge labels:
# a shot whose action has two or more kinds was judged "more than one state change" 70% of the time).
CHANGE_CUES: dict[str, re.Pattern] = {k: re.compile(v) for k, v in {
    "expression": r"露出[^，。；]{0,8}(?:笑|微笑|笑容)|(?:表情|神情|神色|眼神)[^，。；]{0,6}(?:变|转|舒展|放松)|眉头舒展|嘴角上扬|破涕为笑",
    "posture": r"弯腰|直起|站起|坐下|蹲下|起身|转身|停下|躺下|跪下|抬起头|低下头|侧身转向",
    "appear": r"浮现|弹出|亮起|熄灭|消失|显现|出现在|飞入",
    "open_close": r"打开|合上|关上|推开|拉开|掀开|盖上",
    "wear": r"戴上|戴入|摘下|穿上|脱下|披上",
    "take": r"取出|拿起|放下|捧起|递出|接过|掏出|抓起",
    "move_to": r"走向|走到|跑向|走进|进入|离开|冲向|扑向|来到",
    "transform": r"由[^，。；]{1,12}(?:变|转)(?:为|成)|变为|转为|切换为|转化为|化为",
}.items()}


CHANGE_NAMES = {"expression": "表情转变", "posture": "姿态变化", "appear": "出现/消失", "open_close": "开合",
                "wear": "穿戴", "take": "拿放物件", "move_to": "位置移动", "transform": "状态转变"}


def change_kinds(text: str) -> list[str]:
    """Which kinds of state change a text describes (heuristic, for a non-blocking reviewer note)."""
    t = text or ""
    return [k for k, p in CHANGE_CUES.items() if p.search(t)]


def sequence_count(text: str) -> int:
    """Sequential steps written into one text ("A，然后B，随后C" = 3). V5-2."""
    t = text or ""
    return 1 + len(_SEQUENCE.findall(t)) if t.strip() else 0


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
        if need and need + 0.5 > dur + 0.05 and dur:
            out.append(issue("line_too_long", sid, f"台词/旁白约需 {need:.1f} 秒，加 0.5 秒余量超过镜头时长 {dur:.0f} 秒"))
        if states:
            out.extend(check_ref_states(s, anchors))
            beats = s.get("beats")
            split = "请拆成两个镜头，拆分时缩短各自时长，保持全片总时长与目标相差不超过 15%"
            if not isinstance(beats, list) or not beats:
                out.append(issue("shot_beats", sid, "缺少 beats（按顺序列出本镜头的动作）"))
            elif len(beats) > MAX_BEATS:
                out.append(issue("shot_crowded", sid, f"本镜头有 {len(beats)} 个先后动作，最多 {MAX_BEATS} 个，{split}"))
            else:
                n = max(sum(sequence_count(b) for b in beats), sequence_count(s.get("action") or ""))
                if n > MAX_BEATS:
                    out.append(issue("shot_crowded", sid,
                                     f"action/beats 里写了 {n} 个先后动作（然后/随后/接着…），最多 {MAX_BEATS} 个，{split}"))
            if not (s.get("start_state") or "").strip() or not (s.get("end_state") or "").strip():
                out.append(issue("shot_state", sid, "缺少 start_state 或 end_state"))
            changes = s.get("state_changes")
            if isinstance(changes, list) and len(changes) > 1:
                out.append(issue("shot_crowded", sid, f"本镜头有 {len(changes)} 处状态变化，最多 1 处，{split}"))
            else:
                kinds = change_kinds(s.get("action") or "")
                if len(kinds) > 1:   # non-blocking: drives the one repair pass, never stops production
                    names = "、".join(CHANGE_NAMES[k] for k in kinds)
                    out.append(issue("review_state_changes", sid,
                                     f"action 里写了 {len(kinds)} 类状态变化（{names}），最多 1 处：删去次要的变化，"
                                     "两处都必不可少时再拆镜头"))
    if target_s and abs(total - target_s) > target_s * DURATION_TOLERANCE:
        delta = total - target_s
        advice = (f"超出目标约 {delta:.0f} 秒，请删减冗余镜头或压缩空镜时长" if delta > 0
                  else f"比目标少约 {-delta:.0f} 秒，请补充镜头或延长画面镜头的时长")
        out.append(issue("total_duration", "分镜",
                         f"镜头总时长 {total:.0f} 秒，与目标 {target_s:.0f} 秒相差超过 15%：{advice}"))
    if script:
        out += check_beats(shots, script, hard=bool(coverage))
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


MAX_SHOTS = 45


def shot_budget(target_s: float | None) -> tuple[int, int]:
    """How many shots a film of this length can hold: one shot is 2.5 to 6 s on average.
    V5.2: a film of 6 s or less is 1 or 2 shots; a long film is capped at MAX_SHOTS."""
    t = float(target_s or 0)
    if t <= 0:
        return (1, 40)
    if t <= 6:
        return (1, 2)
    hi = min(MAX_SHOTS, max(3, int(t // 2.5)))
    return (min(hi, max(2, int(-(-t // 6)))), hi)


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
        need = _spoken_need(s)
        if need and need + VOICE_MARGIN_S > dur + 0.05 and need + VOICE_MARGIN_S <= MAX_SHOT_S:
            new = int(-(-(need + VOICE_MARGIN_S) // 1))
            notes.append(f"{s.get('id') or f'S{n:02d}'} 时长 {dur:.0f}s → {new}s（台词约需 {need:.1f}s）")
            s["duration"] = new
    return notes


def _spoken_need(s: dict) -> float:
    d, n = speech_s(s.get("dialogue") or ""), speech_s(s.get("narration") or "")
    return d + n + (0.2 if d and n else 0.0)          # synth_voices leaves 0.2 s between a line and the narration


def _floor_s(s: dict) -> int:
    """Shortest safe duration for a shot: MIN_SHOT_S, or what its voice track will need (speech_s + VOICE_MARGIN_S)."""
    need = _spoken_need(s)
    return max(MIN_SHOT_S, int(-(-(need + VOICE_MARGIN_S) // 1)) if need else MIN_SHOT_S)


def fit_total_duration(shots: list[dict], target_s: float | None) -> list[str]:
    """V5.2 deterministic total-length repair, run after fit_durations / fit_total.

    Over budget: take one second at a time from the shot with the most slack (duration above its
    spoken floor) until the total is within tolerance or no slack is left. Under budget: add one
    second at a time to the shortest shot below MAX_SHOT_S, visual shots (no line) first.
    Never goes outside MIN_SHOT_S..MAX_SHOT_S and never below a line's spoken time; a shot that is
    already shorter than its floor is left alone. A gap that slack cannot close is left to the
    director (see the total_duration advice in check_storyboard)."""
    if not target_s or not shots:
        return []
    try:
        durs = [float(s.get("duration")) for s in shots]
    except (TypeError, ValueError):
        return []
    total = sum(durs)
    hi = int(target_s * (1 + DURATION_TOLERANCE))
    lo = int(-(-(target_s * (1 - DURATION_TOLERANCE)) // 1))
    if lo <= total <= target_s * (1 + DURATION_TOLERANCE):
        return []
    for s, d in zip(shots, durs):
        s["duration"] = int(round(d))
    floors = [_floor_s(s) for s in shots]
    cur = sum(s["duration"] for s in shots)
    while cur > hi:
        room = [(s["duration"] - f, -i) for i, (s, f) in enumerate(zip(shots, floors)) if s["duration"] > f]
        if not room:
            break
        i = -max(room)[1]
        shots[i]["duration"] -= 1
        cur -= 1
    while cur < lo:
        room = [(bool(_spoken_need(s)), s["duration"], i) for i, s in enumerate(shots) if s["duration"] < MAX_SHOT_S]
        if not room:
            break
        i = min(room)[2]
        shots[i]["duration"] += 1
        cur += 1
    if cur == round(total):
        return []
    kind = "压缩" if cur < total else "延长"
    return [f"镜头总时长 {total:.0f}s → {cur}s（目标 {target_s:.0f}s，{kind}画面余量，不动台词所需时长）"]


def fit_speakers(shots: list[dict], anchors: list[dict]) -> list[str]:
    """V5.2 deterministic speaker / cast repair (shot_speaker):
    a speaker without a line is cleared; a narrator's "dialogue" becomes narration; a known
    character who speaks but is missing from `characters` is added to it."""
    chars = [a.get("name") for a in anchors if a.get("type") == "character" and a.get("name")]
    notes: list[str] = []
    for n, s in enumerate(shots, 1):
        sid = s.get("id") or f"S{n:02d}"
        sp, dlg = (s.get("speaker") or "").strip(), (s.get("dialogue") or "").strip()
        if sp and not dlg:
            s["speaker"] = ""
            notes.append(f"{sid} 没有台词，清除说话人「{sp}」")
            continue
        if dlg and not sp:
            cast = [c for c in s.get("characters") or [] if c in chars]
            if len(s.get("characters") or []) == 1 and len(cast) == 1:
                s["speaker"] = cast[0]
                notes.append(f"{sid} 台词没有说话人，按画面里唯一的角色设为「{cast[0]}」")
            elif not s.get("characters"):
                old = (s.get("narration") or "").strip()
                s["narration"] = f"{old} {dlg}".strip() if old else dlg
                s["dialogue"] = ""
                notes.append(f"{sid} 台词没有说话人且画面里没有角色，改为旁白（画外音）")
            continue
        if not dlg or not sp:
            continue
        match = next((c for c in chars if c == sp), None) or next((c for c in chars if base_name(c) == base_name(sp)), None)
        if match is None and base_name(sp) in NARRATORS:
            old = (s.get("narration") or "").strip()
            s["narration"] = f"{old} {dlg}".strip() if old else dlg
            s["dialogue"], s["speaker"] = "", ""
            notes.append(f"{sid} 「{sp}」不是画面里的角色，台词改为旁白")
            continue
        cast = s.get("characters") or []
        if match and not any(c == sp or base_name(c) == base_name(sp) for c in cast):
            s["characters"] = [*cast, match]
            notes.append(f"{sid} 说话人「{sp}」加入本镜头角色")
    return notes


def fit_anchor_names(anchors: list[dict], script: dict | None) -> list[str]:
    """Deterministic name alignment between script speakers and character anchors.

    A non-narrator speaker with no character anchor of the same (base) name takes over the one
    unlocked base character anchor whose base name contains it or is contained in it
    ("主播" <-> "新闻主播"), when exactly one such anchor exists and no other speaker already
    matches it. The anchor is renamed to the speaker's base name, together with its variants
    (`variant_of` and the base part of their names). Locked anchors are never renamed."""
    notes: list[str] = []
    speakers: list[str] = []
    for _sc, line in _script_lines(script):
        sp = (line.get("speaker") or "").strip()
        if line.get("type") == "dialogue" and sp and base_name(sp) not in NARRATORS and sp not in speakers:
            speakers.append(sp)
    chars = [a for a in anchors if a.get("type") == "character" and (a.get("name") or "").strip()]

    def matches(a: dict, sp: str) -> bool:
        return a["name"] == sp or base_name(a["name"]) == base_name(sp)

    taken = {id(a) for a in chars for sp in speakers if matches(a, sp)}
    names = {a.get("name") for a in anchors}
    for sp in speakers:
        if any(matches(a, sp) for a in chars):
            continue
        want = base_name(sp)
        cands = [a for a in chars if id(a) not in taken and not a.get("locked") and not a.get("variant_of")
                 and (want in base_name(a["name"]) or base_name(a["name"]) in want)]
        if len(cands) != 1 or want in names:
            continue
        a = cands[0]
        old = a["name"]
        a["name"] = want
        names.add(want)
        taken.add(id(a))
        for v in anchors:
            if (v.get("variant_of") or "").strip() == old:
                v["variant_of"] = want
                vn = v.get("name") or ""
                if base_name(vn) == old and vn != old:
                    v["name"] = want + vn[len(old):]
        notes.append(f"角色锚点「{old}」改名为「{want}」，与剧本说话人一致")
    return notes


_LIP_CLAUSE_SPLIT = re.compile(r"(?<=[，。；！？,;!?])")


def strip_lip_clauses(text: str) -> str:
    """Remove the clauses of a video prompt that describe speaking, mouth shape or expression
    (deterministic fallback for prompt_lipsync_no_face). Keeps the text when nothing would be left."""
    parts = [c for c in _LIP_CLAUSE_SPLIT.split(text or "") if c]
    kept = [c for c in parts if not _LIP_WORDS.search(c)]
    out = "".join(kept).strip()
    return out if out else (text or "")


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
        low = _floor_s(s)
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


def no_face_close_up(s: dict) -> bool:
    """A 特写/大特写 whose first frame shows hands or objects but no face (V4.0 polish, reused by V5-4)."""
    return _hands_or_object_close_up(s, s.get("image_prompt") or "")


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


def requirements(brief):
    text = brief or ""
    claims = re.findall(r"\d+(?:\.\d+)?\s*(?:小时|分贝|克|公里|公斤|款|天)", text)
    for group in re.findall(r"(?:必须出现|必须包含|必须展示|务必出现)[：:\s]*([^，。；！？\n]+)", text):
        claims.extend(x.strip("「」《》 ") for x in re.split("[、和]", group))
    return list(dict.fromkeys(c for c in claims if c))


def requirement_issues(brief, lines):
    brief = brief or ""
    text = "。".join(str(x.get("text") or "") for x in lines)
    kinds = {x.get("type") for x in lines if x.get("text")}
    missing = [c for c in requirements(brief) if not contains_claim(text, c)]
    if "旁白" in brief and "对白" in brief and re.search(r"旁白[或/]对白|对白[或/]旁白", brief):
        if not kinds.intersection({"dialogue", "narration"}):
            missing.append("旁白或对白")
        brief = re.sub(r"旁白[或/]对白|对白[或/]旁白","",brief)
    for name, kind in (("旁白", "narration"), ("对白", "dialogue")):
        forbidden = any(k in brief for k in ("不要"+name, "无"+name, "没有"+name, "只用音乐", "不要台词"))
        if forbidden and kind in kinds:
            missing.append("不要"+name)
        elif not forbidden and name in brief and kind not in kinds:
            missing.append(name)
    return [issue("requirement_missing", "需求约束", "请落实：" + c) for c in missing]


def contains_claim(text, c):
    compact = re.sub(r"\s+", "", c)
    return bool(re.search((r"(?<![\d.])" if compact[0].isdigit() else "") + re.escape(compact), re.sub(r"\s+", "", text)))
