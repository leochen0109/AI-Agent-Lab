"""The specialist agents (编剧 / 主体设计师 / 导演 / 提示词工程师 / 质检).

Each one is a single structured LLM call that reads and writes the project JSON.
The orchestrator (制片人, see orchestrator.py) decides when to call which.
"""
from __future__ import annotations

import json
import re
from typing import Any

from .. import llm, trace, v54, validate
from ..providers.dashscope import VOICES
from . import craft
from . import skills as sk

NARRATIVE = {
    "dialogue": "对白演绎：人物之间用台词推进剧情，可少量旁白。",
    "narration": "旁白解说：由画外旁白（解说员）讲述，人物基本不开口，可偶尔一句关键台词。",
    "first_person": "第一人称解说：主角用'我'的口吻做画外独白讲述自己的故事。",
}


def _skill_guide(project: dict) -> str:
    s = sk.SKILL_MAP.get(project.get("skill") or "")
    return f"【技能：{s['name']}】{s['guide']}" if s else ""


def _style_line(project: dict) -> str:
    st = project["settings"]
    return st.get("style_name") or st.get("style_id") or "未指定（由你根据题材判断）"


def _compact(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _ask(stage: str, project: dict, system: str, user: str, temperature: float, check=None,
         **extra) -> tuple[dict, list[dict]]:
    """One text stage call plus its rule check, recorded under the project folder (W1)."""
    meta: list = []
    error, data, issues = "", None, []
    try:
        with llm.usage_scope(project.get("id")):
            data = _normalize_stage_dict(stage, llm.chat_json(system, user, temperature=temperature, meta=meta))
        if check:
            try:
                issues = check(data)
            except Exception as e:  # noqa: BLE001  (output with an unexpected shape)
                issues = [validate.issue("bad_shape", stage, f"输出结构不符合要求：{e}")]
        return data, issues
    except Exception as e:  # noqa: BLE001
        error = str(e)[:600]
        raise
    finally:
        trace.record(project.get("id"), stage, prompt_version=trace.prompt_version(system),
                     model=meta[-1]["model"] if meta else "", temperature=temperature, system=system, input=user,
                     replies=meta, output=data, validation=issues, error=error, **extra)


# a model sometimes answers with the bare list instead of the wrapping object
_LIST_KEYS = {"anchors": "anchors", "storyboard": "shots", "script": "scenes",
              "prompts": "prompts", "storyboard_review": "shots"}   # the keys those stages read


def _normalize_stage_dict(stage: str, data: Any) -> dict:
    """Make sure a stage output is a dict: a top-level JSON list is wrapped under the stage's key
    (anchors -> {"anchors": [...]}, storyboard -> {"shots": [...]}, script -> {"scenes": [...]}, else "items")."""
    if isinstance(data, dict):
        return data
    if isinstance(data, list):
        return {_LIST_KEYS.get(stage, "items"): data}
    return {"raw": data}


def _hard_count(issues: list[dict]) -> int:
    return sum(1 for i in issues if not str(i.get("code", "")).startswith("review_"))


def _checked(stage: str, project: dict, system: str, user: str, temperature: float, check) -> dict:
    """Ask once; if the rules fail, send the problems back to the same agent once (W2).
    What is still wrong afterwards is returned in data["_issues"] for the user to see."""
    data, issues = _ask(stage, project, system, user, temperature, check, attempt=1)
    if issues:
        fix = (f"{user}\n\n你上一版的输出：\n{_compact(data)}\n\n它违反了以下硬性规则。请逐条修正后重新输出完整 JSON，"
               f"没有问题的部分保持不变：\n{validate.render(issues)}")
        target = (project.get("settings") or {}).get("target_duration")
        if stage == "storyboard" and target and float(target) <= 25:
            fix += (f"\n注意：目标只有 {float(target):.0f} 秒，总时长不能超过 {float(target) * 1.15:.0f} 秒。"
                    "拆分镜头时缩短原镜头，不要另加没有台词的空镜或过渡镜头，每个镜头至少 2 秒。")
        try:
            data2, issues2 = _ask(stage, project, system, fix, 0.3, check, attempt=2, repair_of=issues)
            # a repair may not trade a reviewer note for a hard rule failure
            # an empty answer has no rule failures, so it would always "win": a repair that lost the content is never taken
            # (2026-12-12 text-stage eval: an empty script replaced a real one and the director made up another story)
            lost = bool(_items(stage, data)) and not _items(stage, data2)
            if not lost and (_hard_count(issues2), len(issues2)) <= (_hard_count(issues), len(issues)):
                data, issues = data2, issues2
                if isinstance(data, dict):
                    data["_repaired"] = True
        except llm.LLMError as e:  # keep the first answer and report its problems
            print(f"[{stage}] repair call failed: {e}")
    data = _normalize_stage_dict(stage, data)
    if stage in _MUST_HAVE and not _items(stage, data):
        raise llm.LLMError(f"{_MUST_HAVE[stage]}两次都没有返回内容，请重试")
    data["_issues"] = issues
    return data


_MUST_HAVE = {"script": "编剧", "storyboard": "分镜师"}      # stages whose output is useless when empty


def _items(stage: str, data: Any) -> int:
    """How many items the stage's main list holds (scenes, shots, anchors ...); 0 when it is missing or empty."""
    key = _LIST_KEYS.get(stage)
    if not key:
        return 1
    d = _normalize_stage_dict(stage, data)
    v = d.get(key)
    return len(v) if isinstance(v, list) else 0


def _target(project: dict, instruction: str = "") -> float | None:
    """Length target for the rule check. Not applied to explicit change requests (they may ask for
    a different length) or to the canned demo story."""
    if instruction or llm.is_fixed_story():
        return None
    return float(project["settings"].get("target_duration") or 0) or None


# =====================================================================  编剧 Screenwriter
SCREENWRITER_SYS = """你是「万镜」视频创作团队的编剧 Agent，擅长短视频、短剧、广告和电影短片剧本。
根据用户创意写出可以直接拍摄（生成）的分场剧本。要求：
- 必须给出非空 title。原始需求中写明的数字及单位、必须出现的内容、声音形式必须落实到场景的具体行动或台词。
- 画面化：每一行动作描述都应能变成一个画面，避免心理描写和无法拍出来的抽象句。
- 时长控制：中文台词/旁白约每秒 4 个字；全片总时长接近目标时长。
- 角色数量克制（一般不超过 4 个有名字的角色），场景数量克制（一般 1-4 个），便于保持一致性。
- 名字固定：同一角色/场景在全剧中只用一个名字。scene 的 location 用简短固定的场景名。
- 台词和旁白朗读总时长不得超过目标时长；单句不超过 40 字，长句拆成多行。
- 不要出现真实存在的名人、品牌 logo 或受版权保护的角色。
{craft}
只输出 JSON，结构：
{
 "title": "片名",
 "logline": "一句话梗概",
 "genre": "类型",
 "tone": "基调",
 "style_suggestion": "推荐的视觉风格（从给定风格列表中选 id）",
 "scenes": [
   {"id": "sc1", "heading": "1 场景名 时间 内/外", "location": "场景名", "time": "日/夜/黄昏…", "summary": "本场概要",
    "lines": [
      {"type": "action", "text": "动作/画面描述"},
      {"type": "dialogue", "speaker": "角色名", "emotion": "情绪", "text": "台词"},
      {"type": "narration", "speaker": "旁白", "text": "旁白内容"}
    ]}
 ]
}""".replace("{craft}", craft.SCRIPT_CRAFT)


ENGLISH_SCRIPT = ("Language: ENGLISH. Write title, logline, summary, every dialogue line and every narration line in "
                  "natural, idiomatic English (never Chinese). Speak at about 2.5 words per second when timing lines. "
                  "Keep the JSON keys exactly as specified; scene location names may be English.")
ENGLISH_BOARD = ("Language: ENGLISH. Copy dialogue and narration from the script verbatim in English, never translate "
                 "them into Chinese. Keep shot_size / angle / movement / transition strictly to the allowed Chinese "
                 "values listed in the rules (for example 中景, 平视, 固定, 切); action, beats and states may be English.")


def _language_line(project: dict, stage: str) -> str:
    """VA53-1: an English project gets English lines; camera enums stay in the allowed set."""
    if (project.get("settings") or {}).get("language") != "en":
        return ""
    return ENGLISH_SCRIPT if stage == "script" else ENGLISH_BOARD


def write_script(project: dict, brief: str, instruction: str = "") -> dict:
    st = project["settings"]
    style_ids = ", ".join(f"{s['id']}({s['name_zh']})" for s in sk.styles())
    parts = [
        f"用户创意 / 素材：\n{brief or project.get('brief', '')}",
        _skill_guide(project),
        f"叙事方式：{NARRATIVE.get(st.get('narrative_mode', 'dialogue'))}",
        f"目标时长：约 {st.get('target_duration', 60)} 秒；画幅 {st.get('aspect', '16:9')}。",
        f"当前视觉风格：{_style_line(project)}；可选风格 id：{style_ids}",
        _language_line(project, "script"),
    ]
    if project.get("uploads"):
        parts.append("用户上传的素材：" + "；".join(f"{u['name']}（{u.get('note') or u['kind']}）" for u in project["uploads"]))
    if project.get("script") and instruction:
        parts.append(f"当前剧本：{_compact(project['script'])}\n\n修改要求：{instruction}\n请在当前剧本基础上修改，未提到的部分保持不变，输出完整剧本。")
    elif instruction:
        parts.append(f"补充要求：{instruction}")
    target = _target(project, instruction)

    source = brief or project.get("brief", "") or (project.get("script") or {}).get("title", "")
    keep = project.get("script") or {}

    def check(d):
        script = _fill_script_meta(_clean_script(d), source, keep)
        return validate.check_script(script, target) + validate.requirement_issues(
            source, [line for _, line in validate._script_lines(script)])

    return _fill_script_meta(_clean_script(_checked("script", project, SCREENWRITER_SYS, "\n\n".join(p for p in parts if p),
                                                    0.85, check)), source, keep)


def _txt(v) -> str:
    """Any model value as plain text: lists are joined, objects give their text-like field."""
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        return "；".join(x for x in (_txt(i) for i in v) if x)
    if isinstance(v, dict):
        for k in ("text", "line", "content", "value", "description", "name"):
            if v.get(k):
                return _txt(v[k])
    return ""


def _line(raw, kind: str = "") -> dict | None:
    """One script line from whatever the model wrote: {"type","speaker","text"}, {"character","line"}, a bare string."""
    if isinstance(raw, str):
        return {"type": kind or "action", "text": raw} if raw.strip() else None
    if not isinstance(raw, dict):
        return None
    text = _txt(raw.get("text") or raw.get("line") or raw.get("content"))
    if not text.strip():
        return None
    typ = raw.get("type") if raw.get("type") in validate.LINE_TYPES else kind
    speaker = _txt(raw.get("speaker") or raw.get("character") or raw.get("role"))
    if not typ:
        typ = "dialogue" if speaker and validate.base_name(speaker) not in validate.NARRATORS else ("narration" if speaker else "action")
    out = {"type": typ, "text": text}
    if speaker and typ != "action":
        out["speaker"] = speaker
    if raw.get("emotion"):
        out["emotion"] = _txt(raw["emotion"])
    return out


def _clean_script(data: dict) -> dict:
    """Normalise the screenwriter's output. Models sometimes answer with scenes shaped as {action: [...], dialogue:
    [{character, line}]} or with objects where text is expected; every text field leaves here as a string."""
    scenes = [sc for sc in (data.get("scenes") or []) if isinstance(sc, dict)]
    out = []
    for i, sc in enumerate(scenes, 1):
        lines = []
        for raw in sc.get("lines") or []:
            ln = _line(raw)
            if ln:
                lines.append(ln)
        if not lines:              # alternative shape: separate action / dialogue / narration lists
            for kind, key in (("action", "action"), ("dialogue", "dialogue"), ("narration", "narration")):
                vals = sc.get(key)
                for raw in (vals if isinstance(vals, list) else [vals] if vals else []):
                    ln = _line(raw, kind)
                    if ln:
                        lines.append(ln)
        clean = {k: _txt(sc.get(k)) for k in ("heading", "location", "summary")}
        clean["time"] = _txt(sc.get("time") or sc.get("time_of_day"))
        clean["id"] = _txt(sc.get("id") or sc.get("scene_id")) or f"sc{i}"
        clean["lines"] = lines
        for k, v in sc.items():           # keep anything else the model added, as long as it is not a text field
            if k not in clean and k not in ("lines", "action", "dialogue", "narration", "time_of_day", "scene_id"):
                clean[k] = v
        if lines or clean["location"] or clean["heading"]:
            out.append(clean)
    data["scenes"] = out
    for k in ("title", "logline", "summary", "style_suggestion"):
        if k in data:
            data[k] = _txt(data[k])
    return data


def _fill_script_meta(data: dict, brief: str, keep: dict | None = None) -> dict:
    """Core-14 round 1: the model often answers with the bare list of scenes, which arrives as {"scenes": [...]} with
    no title. A missing title failed script_schema, the repair answered with a bare list again, and the pipeline then
    stopped to ask the user about a missing title (no shots at all in a one-turn evaluation). The title is metadata:
    keep the current script's title on an edit, otherwise take a short one from the brief. Logged in _fitted."""
    if not data.get("scenes") or str(data.get("title") or "").strip():
        return data
    old = str((keep or {}).get("title") or "").strip()
    if old:
        title = old
    else:
        first = re.split(r"[，。！？；：,.!?;:\n]", re.sub(r"^\s*(用户创意\s*/\s*素材：)?\s*", "", brief or ""))[0].strip()
        if re.search(r"[A-Za-z]", first) and not re.search(r"[㐀-鿿]", first):
            title = " ".join(first.split()[:6])
        else:
            title = first[:12]
        named = re.search(r"《([^》]{1,24})》", brief or "")
        phrase = re.split(r"：|(?<!\d):(?!\d)", brief or "", maxsplit=1)
        if named:
            title = named[1]
        elif len(phrase) > 1 and (len(phrase[0]) > 12 or re.search(r"\d|竖屏|横屏|视频|短片|要求|故事|创意|素材|广告|需求|剧情", phrase[0])):
            title = re.split(r"[。，,.!！？；;]", phrase[1])[0].strip()[:24]
        title = title or "未命名短片"
    data["title"] = title
    data.setdefault("logline", (brief or "").strip()[:60])
    data["_fitted"] = list(data.get("_fitted") or []) + [f"剧本没有片名，按需求补为「{title}」"]
    return data


# =====================================================================  主体设计师 Anchor designer
ANCHOR_SYS = """你是「万镜」视频创作团队的主体设计师（美术指导）Agent。
你的任务是从剧本中提取需要在多个镜头中保持一致的「主体锚点」：角色(character)、场景(scene)、道具(prop)。
每个锚点会先生成一张设定图，之后所有分镜都以它作为参考图，保证不崩脸、不穿帮。
规则：
- 角色：只描述长期固定的外观（性别、年龄感、脸型五官、发型发色、体型、标志性服装与配色、配饰），不要写表情和动作。
  不要写手里拿着、怀里抱着、背着的物件或某个姿势：设定图会喂给每个镜头，写进去的物件会出现在所有镜头里。
  这类物件如需保持一致，做成道具锚点。也不要写“手中无物”“空手”这类否定描述，镜头里角色可能拿东西。
  会在剧情里被摘下、掉落、交出、打碎或拼合的随身物件（玉佩、项链、戒指、信物、钥匙）即使是戴在身上的，也不要写进角色外观，
  只做道具锚点：写进角色外观后，参考图会让它出现在每个镜头的身上，掉落之后也还挂在脖子上。
- 不要把会在剧情中改变的临时状态写进锚点：淋湿、弄脏、受伤、流泪、满或空、日落前后的色调。锚点写故事开始时最常见的中性状态，
  变化之后的样子做成状态变体锚点；场景锚点不写动态（奔跑、涟漪、飘动）。
- 状态变体：同一角色换装或脱下外套、同一场景在不同时间/天气/光线下（如暴风雨夜与风平浪静的黎明）、同一道具的不同状态
  （如熄灭的灯与点亮的灯）外观明显不同时，必须各做一个锚点：名称写成「基础名(状态)」，variant_of 填基础锚点名称，
  visual_prompt 写该状态下的完整外观。基础锚点也要写明它是哪种状态。
  逐场检查剧本：同一角色前后出现「穿着/脱下雨衣外套」「淋湿/干爽」，同一场景前后出现「暴风雨/风平浪静」「白天/夜晚」
  （包括各场 time 字段的日/夜），就必须有对应的变体锚点，不能只做一个基础锚点。
- 会被分开、打碎或拼合的道具（掰成两半的玉佩、断成两截的长命锁、撕开的信）：基础锚点画完整的样子，
  再为每个部分各做一个变体锚点，名称写成「道具名(左半)」「道具名(右半)」或「道具名(碎片)」，variant_of 填基础锚点，
  visual_prompt 只写这一部分单独存在时的样子（形状、断口、还剩哪些纹样）。各部分的设定图会以完整道具的图为参考来画，保证拼起来对得上。
- 剧本里每个有台词的角色都要有角色锚点；每个场景的 location 都要有场景锚点，名称与剧本 location 一致（变体加括号）。
- 场景：描述空间结构、关键陈设、材质、光线时间、色调氛围，不含人物。
- 道具：只提取对剧情重要、会反复出现的物件（最多 4 个），描述形状、材质、颜色、细节。
""" + craft.ANCHOR_TEXT_CRAFT + """
- visual_prompt：用于文生图的详细中文描述（60-120字），把外观特征写全写具体，不写画风（画风另外统一加）。
- 为每个角色从音色列表中选择最贴合的 voice。
- 已锁定(locked)的锚点不要修改，原样保留其 name。
只输出 JSON：
{"anchors":[{"type":"character|scene|prop","name":"名称","variant_of":"","description":"简短中文设定","visual_prompt":"详细外观描述",
  "gender":"male|female|","age":"年龄感","voice":"音色id（仅角色）"}],
 "remove":["需要删除的旧锚点名称（通常为空）"]}"""


def design_anchors(project: dict, instruction: str = "") -> dict:
    voices = "; ".join(f"{v['id']}={v['name']}({v['gender']})" for v in VOICES)
    existing = [{k: a.get(k) for k in ("type", "name", "variant_of", "description", "visual_prompt", "screen_text", "gender", "age",
                                       "voice", "locked")}
                for a in project.get("anchors", [])]
    parts = [
        f"剧本：{_compact(project.get('script') or {'brief': project.get('brief')})}",
        f"音色列表：{voices}",
        f"已有锚点：{_compact(existing)}" if existing else "",
        "用户上传素材：" + "；".join(f"{u['name']}：{u.get('note') or ''}" for u in project.get("uploads", [])) if project.get("uploads") else "",
        f"修改要求：{instruction}" if instruction else "",
    ]
    voice_ids = {v["id"] for v in VOICES}

    def check(d):
        items = [i for i in d.get("anchors") or [] if isinstance(i, dict)]
        fixed = {(i.get("name") or "").strip() for i in items}
        others = [{**a, "locked": True} for a in project.get("anchors", []) if a.get("name") not in fixed]
        d["_fitted"] = validate.fit_anchor_names(items + others, project.get("script"))
        merged = {a["name"]: a for a in project.get("anchors", []) if a.get("locked") or a["name"] not in set(d.get("remove") or [])}
        for item in d.get("anchors") or []:
            name = (item.get("name") or "").strip()
            if not (name in merged and merged[name].get("locked")):
                merged[name] = {**merged.get(name, {}), **item, "name": name}
        for item in d.get("anchors") or []:      # a variant of a missing base is drawn on its own
            if (item.get("variant_of") or "").strip() and item["variant_of"].strip() not in merged:
                item["variant_of"] = ""
                merged.get((item.get("name") or "").strip(), {})["variant_of"] = ""
        return validate.check_anchors(list(merged.values()), project.get("script"), voice_ids)

    data = _checked("anchors", project, ANCHOR_SYS, "\n\n".join(p for p in parts if p), 0.6, check)
    source = "\n".join((project.get("brief") or "", instruction or "", _compact(project.get("script") or {})))
    previous = {a["name"]: a.get("screen_text") for a in existing}
    for item in data.get("anchors") or []:
        if not isinstance(item, dict) or "screen_text" not in item:
            continue
        field = craft.screen_text(item["screen_text"])
        if field and field["text"] not in source and field != previous.get(item.get("name")):
            field = {}
        item["screen_text"] = field
    return data


# =====================================================================  导演 Director (storyboard)
DIRECTOR_SYS = """你是「万镜」视频创作团队的导演 / 分镜师 Agent。把剧本拆成可逐个生成视频的分镜镜头。
规则：
1. 一个镜头 = 一个主要动作/一个视觉节拍；每个镜头 2-10 秒（最长不超过 15 秒）。
   - beats：按先后顺序列出本镜头里的动作，最多 2 个。
   - state_changes：本镜头内发生的离散状态变化，最多 1 处，没有就填 []。下面每一类都算 1 处变化：
     开关（灯亮/灯灭、屏幕亮起、门开/关、盒盖打开）、穿戴（戴上/摘下、穿上/脱下）、拿放（取出/放下/捧起/递出）、
     姿态（站起/坐下/弯腰/直起/转身/停下）、位置（走到/走向/进入/离开某处）、表情（由紧张转为放松、露出笑容）、
     出现/消失（文字、Logo、按钮、物件浮现或消失）、环境或场景的变换（由暗变亮、切换为另一个空间）。
     action、beats 和 end_state 里写到的变化都要算进来，两类变化同时出现就是 2 处。
   - 超过 1 处变化时，先删去次要的那处（例如去掉表情变化，或把 Logo 浮现放到下一个镜头），
     只有两处都必不可少时才拆成两个镜头；短片（目标 20 秒以内）优先删，不要拆。
   - 超过上限必须拆成多个镜头，不要压缩进一个镜头。"先…再…然后…"里的每一步都单独计数；
     action 里写了「然后/随后/接着/最后」超过 1 次，就说明动作超过 2 个。
   - 拆分后的镜头可以短到 2-4 秒；拆分时缩短各镜头，保持全片总时长接近目标，不要因为拆分把总时长拉长。
2. start_state / end_state：分别写本镜头第一帧和最后一帧的画面状态（人物姿态与位置、手中物件、灯光、天气）。
   action 描述从 start_state 到 end_state 的过程；start_state 必须是动作发生之前的样子。相邻镜头的状态要衔接。
3. 一个镜头最多一个说话人；多人对话拆成正反打镜头。speaker 必须同时写进 characters。
4. 剧本里的台词和旁白必须逐字照录到某个镜头的 dialogue / narration，不能漏、不能改写。
   每个镜头台词加旁白的字数不超过 (duration-0.5)×4；放不下就拆到相邻镜头或加长该镜头。
5. 景别从：大远景/远景/全景/中景/近景/特写/大特写 中选；角度从：平视/俯视/仰视/鸟瞰/过肩/主观视角/荷兰角 中选；
   运镜从：固定/缓慢推进/拉远/左摇/右摇/跟拍/环绕/升降/手持 中选。景别要有节奏变化，开场常用建立镜头。
6. characters/scene/props 只能逐字使用给定锚点的名称（含括号），只列画面中可见的。
   同一主体有多个状态变体（variant_of）时，按本镜头的状态选对应变体：服装、天气、时间、光线、物件状态必须与锚点外观一致。
   以 start_state 为准选变体：首帧已脱下外套就用「角色(脱下外套)」变体，风平浪静的镜头不要引用暴风雨场景。
7. narration 填画外旁白（旁白解说或第一人称模式使用），dialogue+speaker 填画内台词。
8. transition 可选：切/淡入/淡出/叠化，默认切。
9. 输出前自行相加：所有镜头时长之和与目标总时长相差不超过 10%。每个有台词或旁白的镜头至少要 (字数÷4+0.5) 秒，
   所以先给有台词/旁白的镜头分配时长，剩下的秒数再分给无台词的画面镜头；剩不下就少用无台词镜头，
   不要让无台词的过渡镜头把总时长顶出上限。
10. 若是修改已有分镜：对没有改动的镜头，在 keep_id 中填写原镜头 id。
只输出 JSON：
{"shots":[{"keep_id":"","scene":"场景锚点名","characters":["角色名"],"props":["道具名"],"shot_size":"中景","angle":"平视",
 "movement":"缓慢推进","duration":5,"action":"画面中发生了什么（人物动作+神态+环境变化）","beats":["动作1"],"state_changes":[],
 "start_state":"首帧状态","end_state":"尾帧状态","dialogue":"","speaker":"","narration":"","transition":"切"}]}"""


REVIEW_SYS = """你是分镜复核员，独立检查分镜是否可拍。只看文字。对每个镜头给出：
- actions：先后发生的独立动作（同一动作的细节、表情、环境动态、运镜不算单独动作）。
- state_changes：离散状态变化。开关（灯亮/灯灭、屏幕亮起、门或盒盖开关）、穿戴、拿放物件、姿态（站起/坐下/弯腰/直起/转身/停下）、
  位置（走到/进入/离开）、表情转变（由烦躁转为平静、露出笑容）、文字/Logo/物件浮现或消失、环境变换，各算 1 处。
- conflicts：引用的锚点外观与本镜头要求相矛盾之处（天气、时间、光线、服装、物件状态）。锚点外观会直接生成参考图喂给模型。
  只列明确矛盾，没有就填 []。
只输出 JSON：{"shots":[{"id":"S01","actions":["…"],"state_changes":[],"conflicts":[{"anchor":"名称","why":"原因"}]}]}"""

_SHOT_KEYS = ("scene", "characters", "props", "shot_size", "angle", "movement", "duration", "action", "dialogue",
              "speaker", "narration", "transition", "start_state", "end_state", "state_changes")


def anchor_briefs(project: dict) -> list[dict]:
    """What the director and prompt engineer know about each reference (W5)."""
    out = []
    for a in project.get("anchors", []):
        item = {"type": a["type"], "name": a["name"], "look": a.get("visual_prompt") or a.get("description")}
        if a.get("screen_text"):
            item["screen_text"] = a["screen_text"]
        if a.get("variant_of"):
            item["variant_of"] = a["variant_of"]
        out.append(item)
    return out


def review_storyboard(project: dict, shots: list[dict]) -> list[dict]:
    """Independent count of actions / state changes and reference contradictions (W3, W5)."""
    brief = [{"id": s["id"], **{k: s.get(k) for k in ("scene", "characters", "props", "shot_size", "duration", "action",
                                                      "start_state", "end_state")}} for s in shots]
    try:
        data, _ = _ask("storyboard_review", project, REVIEW_SYS,
                       f"锚点：{_compact(anchor_briefs(project))}\n\n分镜：{_compact(brief)}", 0.0)
    except llm.LLMError as e:
        print(f"[storyboard_review] skipped: {e}")
        return []
    out = []
    for r in data.get("shots") or []:
        sid = r.get("id") or "?"
        acts, changes = r.get("actions") or [], r.get("state_changes") or []
        if len(acts) > validate.MAX_BEATS:
            out.append(validate.issue("review_crowded", sid, f"复核认为本镜头有 {len(acts)} 个先后动作（{'；'.join(map(str, acts))[:80]}），请拆分"))
        if len(changes) > 1:
            # Release v1 dev pattern: "请拆分" made the repair split shots (and stretch short films) where the director
            # rule says to drop the minor change first; text, buttons and logos can already be there in the first frame
            out.append(validate.issue("review_crowded", sid, f"复核认为本镜头有 {len(changes)} 处状态变化（{'；'.join(map(str, changes))[:80]}），"
                                      "只保留 1 处：先删去次要的变化（文字、按钮、Logo 等可以在首帧就已存在，不必浮现），"
                                      "两处都必不可少时再拆镜头"))
        for c in r.get("conflicts") or []:
            if isinstance(c, dict) and c.get("anchor"):
                out.append(validate.issue("review_ref_conflict", sid, f"参考「{c['anchor']}」与镜头矛盾：{str(c.get('why', ''))[:80]}"))
    return out


def _budget_line(target) -> str:
    lo, hi = validate.shot_budget(target)
    line = (f"镜头数量：{lo} 到 {hi} 个，平均每个镜头 3 到 5 秒。总时长优先于拆分：时间不够时合并或删去次要动作，"
            f"不要为了把动作拆开而超出目标时长。")
    try:
        t = float(target or 0)
    except (TypeError, ValueError):
        t = 0.0
    if 0 < t <= 25:
        line += (f"短片总时长不能超过 {t * (1 + validate.DURATION_TOLERANCE):.0f} 秒：不要加没有台词、旁白和状态变化的空镜或过渡镜头，"
                 "每个镜头至少 2 秒，空镜会把总时长顶出上限。")
    return line


def plan_storyboard(project: dict, instruction: str = "") -> dict:
    st = project["settings"]
    parts = [
        f"剧本：{_compact(project.get('script'))}",
        f"锚点：{_compact(anchor_briefs(project))}",
        f"叙事方式：{NARRATIVE.get(st.get('narrative_mode', 'dialogue'))}；目标总时长约 {st.get('target_duration', 60)} 秒；画幅 {st.get('aspect')}",
        _budget_line(st.get("target_duration", 60)),
        _language_line(project, "storyboard"),
        _skill_guide(project),
    ]
    if project.get("shots") and instruction:
        cur = [{"id": s["id"], **{k: s.get(k) for k in _SHOT_KEYS}} for s in project["shots"]]
        parts.append(f"当前分镜：{_compact(cur)}\n修改要求：{instruction}\n输出修改后的完整分镜列表。")
    elif instruction:
        parts.append(f"补充要求：{instruction}")
    beats = validate.script_beats(project.get("script"))
    if beats:
        parts.append("剧本里带【】标记的关键节拍（如闪回、插入画面、时间码节拍）必须都出现在分镜里，一个都不能丢：\n"
                     + "\n".join(f"- 【{b['label']}】{b['body'][:40]}" for b in beats)
                     + "\n不足 2 秒的节拍不要单独成镜，并入相邻镜头的 action 里，写明是插入画面。")
    target = _target(project, instruction)
    coverage = not instruction and not llm.is_fixed_story()

    def check(d):
        sh = d.get("shots") or []
        d["_fitted"] = (validate.fit_enums(sh) + validate.fit_speakers(sh, project.get("anchors", []))
                        + validate.fit_durations(sh) + validate.fit_total(sh, target)
                        + validate.fit_total_duration(sh, target))
        shots = [{**s, "id": f"S{i:02d}"} for i, s in enumerate(d.get("shots") or [], 1)]
        found = validate.check_storyboard(shots, project.get("anchors", []), project.get("script"), target, coverage)
        found += v54.prop_conflicts(shots, project.get("anchors", []))     # soft review findings, never blocking
        if shots and not llm.is_fixed_story():
            found += review_storyboard(project, shots)
        return found

    data = _checked("storyboard", project, DIRECTOR_SYS, "\n\n".join(p for p in parts if p), 0.6, check)
    if target:
        _prune_silent(project, data, target, coverage)
    return data


def _wordless(s: dict) -> bool:
    return not (s.get("dialogue") or "").strip() and not (s.get("narration") or "").strip()


def _silent(s: dict) -> bool:
    return _wordless(s) and not s.get("state_changes")


def _prune_silent(project: dict, data: dict, target: float, coverage: bool) -> None:
    """Over the length budget after the repair: drop silent b-roll (no line, no narration, no state
    change) one shot at a time, trailing or back-to-back silent shots first, keeping at least two shots.
    fit_total_duration itself never deletes shots."""
    shots = data.get("shots") or []
    limit = target * (1 + validate.DURATION_TOLERANCE)
    beats = validate.script_beats(project.get("script"))

    def total() -> float:
        try:
            return sum(float(s.get("duration") or 0) for s in shots)
        except (TypeError, ValueError):
            return 0.0
    if total() <= limit:
        return
    old_ids = [f"S{i:02d}" for i in range(1, len(shots) + 1)]
    for s, sid in zip(shots, old_ids):
        s["_old_id"] = sid
    dropped: list[str] = []
    loose: list[str] = []
    while total() > limit and len(shots) > 2:
        silent = [i for i, s in enumerate(shots) if _silent(s) and not validate.carries_beat(s, beats)]
        strict = bool(silent)
        if not silent:     # last resort: a wordless shot whose only content is a state change
            silent = [i for i, s in enumerate(shots) if _wordless(s) and not validate.carries_beat(s, beats)]
        if not silent:
            break
        pair = [i for i in silent if (i - 1 in silent) or (i + 1 in silent)]
        pick = max(pair) if pair else max(silent)
        sid = shots.pop(pick)["_old_id"]
        (dropped if strict else loose).append(sid)
    if loose:
        dropped += loose
    if not dropped:
        for s in shots:
            s.pop("_old_id", None)
        return
    strict_ids = [d for d in dropped if d not in loose]
    notes = [f"总时长超出目标，删去无台词、无旁白、无状态变化的空镜 {'、'.join(strict_ids)}"] if strict_ids else []
    if loose:
        notes.append(f"删去空镜后仍超出目标，再删去没有台词和旁白的过渡镜头 {'、'.join(loose)}")
    notes += validate.fit_total_duration(shots, target)
    data["_fitted"] = list(data.get("_fitted") or []) + notes
    renum = {s["_old_id"]: f"S{i:02d}" for i, s in enumerate(shots, 1)}
    for s in shots:
        s.pop("_old_id", None)
    with_ids = [{**s, "id": f"S{i:02d}"} for i, s in enumerate(shots, 1)]
    found = validate.check_storyboard(with_ids, project.get("anchors", []), project.get("script"), target, coverage)
    for i in data.get("_issues") or []:
        if str(i.get("code", "")).startswith("review_") and i.get("where") in renum:
            found.append({**i, "where": renum[i["where"]]})
    data["_issues"] = found


# =====================================================================  提示词工程师 Prompt engineer
PROMPT_SYS = """你是「万镜」视频创作团队的提示词工程师 Agent，负责把分镜翻译成图像/视频模型最容易理解的提示词。
对每个镜头输出：
- image_prompt：首帧画面的中文提示词（80-160字），画的是 start_state（动作开始之前），不要画出动作的结果。
  首帧是 start_state 那一瞬间的静止画面：照 start_state 的人物姿态、位置、手中物件、表情、灯光和天气写，
  不要写「准备…」「即将…」「正要…」「打算…」「伸手去…」这类动作将要发生的说法，也不要写 end_state 才有的表情、物件状态或结果。
  首帧是一张静止图：只写 start_state 那一刻的样子，不写 end_state 才有的东西（如 start_state 平静时不写微笑），
  不写「逐渐」「愈发」「由…变为…」这类过程词，过程只写进 video_prompt。
  结构：景别+角度 → 主体（用【锚点名】逐字指代角色/场景/道具，并点出其最关键的1-2个外观特征）→ 姿态与表情 → 环境与光线 → 构图。
  本镜头 characters 里的每个角色都必须出现；不要提及本镜头 characters/scene/props 以外的锚点。
  characters 为空的镜头（空镜、转场、黑场）画面里不能有任何角色锚点。
  不要写画风（会统一追加），不要让画面出现字幕或文字（除非剧情要求的招牌等）。
  涉及手握道具、推门、涉水、火焰等物理交互时，明确写出自然接触位置与重心关系，避免悬浮与穿模。
- video_prompt：图生视频的运动提示词（40-90字），只描述从首帧开始这几秒内发生的变化：人物动作、表情变化、环境动态、镜头运动。
  动作幅度符合真实物理惯性，不引入新人物，不改变场景；仅当说话人面部清晰可见（近景/特写/中景正面或侧面）且有台词时，
  写「【角色名】开口说话，口型与神态自然」，远景或背影镜头不要强求张嘴特写。
  只拍手部或物件的特写/大特写（画面里没有脸）时，不写开口说话、口型、神态、表情，台词按画外音处理。
  只写本镜头 beats 里的动作和 state_changes 里的那 1 处变化：不要用「随后」「然后」「接着」追加分镜里没有的动作，
  不要另加表情转变、文字/Logo 浮现、转身、停下等分镜没写的变化（每一个都算一处状态变化）。
  video_prompt 必须执行本镜头的 action，并把画面带到 end_state：action 或 end_state 里有移动、下坠、晕染、
  标题/字幕/Logo 出现等变化时，要写出这个变化，不能写「保持绝对静止」「无实际位移」「无其他动态元素」。
- end_image_prompt：仅当分镜的 state_changes 非空时填写，描述 end_state 的尾帧画面（机位、景别、构图与首帧一致，
  只改变发生变化的部分）；否则填空字符串。
- start_state / end_state / state_changes：分镜里缺少时由你补写；已有的原样返回。
- conflicts：锚点外观与本镜头要求矛盾时列出 {"anchor":"名称","why":"原因"}，否则 []。
参考画风与上一镜尾帧状态只用于保持光线、站位和道具状态连续。
只输出 JSON：{"prompts":[{"id":"S01","image_prompt":"…","video_prompt":"…","end_image_prompt":"","start_state":"…",
"end_state":"…","state_changes":[],"conflicts":[]}]}"""


def _prompt_request(project: dict, batch: list[dict]) -> str:
    shots = project.get("shots") or []
    pos = {s.get("id"): i for i, s in enumerate(shots)}
    brief = []
    for s in batch:
        item = {"id": s["id"], **{k: s.get(k) for k in ("scene", "characters", "props", "shot_size", "angle", "movement",
                                                         "duration", "action", "dialogue", "speaker", "start_state",
                                                         "end_state", "state_changes")}}
        i = pos.get(s["id"], 0)
        if i > 0 and shots[i - 1].get("end_state"):
            item["previous_shot_end_state"] = shots[i - 1]["end_state"]
        brief.append(item)
    st = project["settings"]
    return (f"锚点：{_compact(anchor_briefs(project))}\n\n画幅：{st.get('aspect')}；参考画风：{st.get('style_name') or '未指定'}"
            f"\n\n分镜：{_compact(brief)}")


def _merged(shot: dict, pr: dict) -> dict:
    changes = shot.get("state_changes") if shot.get("state_changes") is not None else pr.get("state_changes")
    return {**shot, "image_prompt": pr.get("image_prompt"), "video_prompt": pr.get("video_prompt"),
            "end_image_prompt": pr.get("end_image_prompt"), "state_change": bool(changes)}


def _add_mentioned(anchors: list[dict], shot: dict, pr: dict) -> list[str]:
    """A prompt that still names a prop the shot does not list (after the repair call) is fixed here:
    the prompt is what gets drawn, so the shot takes that prop as a reference. A character is never
    added this way (V4.0 final polish): who is in a shot is the director's call, so a character the
    shot does not list stays a rule failure, is sent back once and is shown to the user."""
    kinds = {a.get("name"): a.get("type") for a in anchors}
    have = {validate.base_name(x) for x in [shot.get("scene"), shot.get("speaker"), *(shot.get("characters") or []),
                                            *(shot.get("props") or [])] if x}
    chars, props = [], []
    for label in ("image_prompt", "video_prompt", "end_image_prompt"):
        for m in validate._MENTION.findall(pr.get(label) or ""):
            if m in kinds and validate.base_name(m) not in have:
                if kinds[m] == "prop":
                    props.append(m)
                else:
                    continue
                have.add(validate.base_name(m))
    if chars:
        pr["add_characters"] = chars
    if props:
        pr["add_props"] = props
    return chars + props


def engineer_prompts(project: dict, shots: list[dict], issues: list[dict] | None = None) -> dict[str, dict]:
    """Prompts per shot id. A shot that is missing or breaks a rule is requested again once (W9);
    one that is still missing is left out (never filled with the raw action) and reported in `issues`."""
    names = project.get("anchors", [])
    out: dict[str, dict] = {}
    found: dict[str, list[dict]] = {}

    def problems(shot: dict, pr: dict | None) -> list[dict]:
        if not pr or not pr.get("image_prompt") or not pr.get("video_prompt"):
            return [validate.issue("prompt_missing", shot["id"], "没有返回这个镜头的 image_prompt / video_prompt")]
        merged = _merged(shot, pr)
        merged["characters"] = [*(merged.get("characters") or []), *(pr.get("add_characters") or [])]
        merged["props"] = [*(merged.get("props") or []), *(pr.get("add_props") or [])]
        return validate.check_prompts([merged], names)

    def ask(batch: list[dict], extra: str, attempt: int, temperature: float) -> dict[str, dict]:
        def check(d):
            got = {p.get("id"): p for p in d.get("prompts", [])}
            return [i for s in batch for i in problems(s, got.get(s["id"]))]
        data, _ = _ask("prompts", project, PROMPT_SYS, _prompt_request(project, batch) + extra, temperature, check,
                       attempt=attempt)
        return {p["id"]: p for p in data.get("prompts", []) if p.get("id")}

    for i in range(0, len(shots), 12):
        batch = shots[i:i + 12]
        got = ask(batch, "", 1, 0.5)
        bad = {s["id"]: problems(s, got.get(s["id"])) for s in batch}
        redo = [s for s in batch if bad[s["id"]]]
        if redo:
            notes = validate.render([i for s in redo for i in bad[s["id"]]])
            try:
                again = ask(redo, f"\n\n上一版有以下问题，请只为这些镜头重新输出并逐条修正：\n{notes}", 2, 0.3)
            except llm.LLMError as e:
                print(f"[prompts] repair call failed: {e}")
                again = {}
            for s in redo:
                new = again.get(s["id"])
                if new and len(problems(s, new)) <= len(bad[s["id"]]):
                    got[s["id"]], bad[s["id"]] = new, problems(s, new)
        for s in batch:
            pr = got.get(s["id"])
            if pr and pr.get("image_prompt") and pr.get("video_prompt"):
                if _add_mentioned(names, s, pr):
                    bad[s["id"]] = problems(s, pr)
                if any(i["code"] == "prompt_lipsync_no_face" for i in bad[s["id"]]):
                    stripped = validate.strip_lip_clauses(pr["video_prompt"])
                    if stripped != pr["video_prompt"]:
                        pr["video_prompt"] = stripped
                        pr.setdefault("auto_fixes", []).append("手部/物件特写：删去视频提示词里的说话与口型描述")
                        bad[s["id"]] = problems(s, pr)
                out[s["id"]] = pr
            found[s["id"]] = list(bad[s["id"]])
            for c in (pr or {}).get("conflicts") or []:
                if isinstance(c, dict) and c.get("anchor"):
                    found[s["id"]].append(validate.issue("review_ref_conflict", s["id"],
                                                         f"参考「{c['anchor']}」与镜头矛盾：{str(c.get('why', ''))[:80]}"))
    if issues is not None:
        issues.extend(i for s in shots for i in found.get(s["id"], []))
    return out


# =====================================================================  质检 QA (vision)
QA_PROMPT = """你是视频创作团队的质检 Agent。第1张图是待检查的分镜首帧，后面的图依次是参考锚点：{refs}。
分镜要求：{action}
检查：角色外观是否与参考一致（脸、发型、服装）、场景是否一致、画面是否符合分镜要求、是否有畸形手指/多余肢体/乱码文字。
只输出 JSON：{{"score": 1-10, "issues": ["问题"], "fix": "如果需要重画，给出一句修正提示词；否则空字符串"}}"""


def review_keyframe(keyframe_path: str, ref_paths: list[str], ref_names: list[str], action: str) -> dict:
    return llm.vision_json(QA_PROMPT.format(refs="、".join(ref_names) or "无", action=action), [keyframe_path] + ref_paths[:4])


def describe_upload(path: str, hint: str = "") -> dict:
    prompt = ("请描述这张图片中的主体，用于后续生成视频时保持外观一致。" + (f"用户说明：{hint}。" if hint else "") +
              '只输出 JSON：{"type":"character|prop|scene","name":"简短名称","description":"外观描述，60-120字，具体到颜色材质形状特征"}')
    return llm.vision_json(prompt, [path])


def slug(text: str) -> str:
    return re.sub(r"[^\w一-鿿]+", "_", text)[:24].strip("_") or "item"
