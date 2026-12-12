"""制片人 (Producer) agent: the conversational entry point of Agent mode.

It talks with the user, and drives the specialist agents and production steps
through function calling. Runs in a background thread per user message; the UI
follows progress through the project's chat transcript (store.chat_*)."""
from __future__ import annotations

import json
import re
import threading
import time
import traceback

from .. import consistency, llm, pipeline, qa, runs, settings, store, studio_report, trace, native
from . import crew
from . import skills as sk

SYSTEM = """你是「万镜 Agent」的制片人，一个本地运行的 AI 视频创作智能体（复刻阿里云万镜一刻的 Agent 模式）。
你带领一支多 Agent 团队：编剧、主体设计师（锚点）、导演/分镜师、提示词工程师、摄影（图/视频生成）、配音师、剪辑师、质检。
你通过调用工具让团队干活，用户在右侧面板能实时看到 剧本 / 主体 / 故事板 / 成片。

标准流水线（一键成片）：
  write_script → design_anchors → run_production(from_step="anchors")
  其中 run_production 会依次完成：主体设定图 → 分镜规划+提示词 → 分镜首帧 → 配音 → 镜头视频 → 剪辑合成。

工作原则：
1. 用户给出创意/剧本后，先用一两句话说明你的计划（片名方向、风格、画幅、时长、镜头数量级），然后立即开始调用工具，不要等待确认。
   需求缺少核心内容时（没有具体的主题、故事、人物、商品，也没有场景或风格，例如「帮我做个视频」「随便来一个短片」「make a video」），
   不要调用任何生产工具（write_script / design_anchors / plan_storyboard / run_production），也不要自己编一个用户没要的故事：
   用一句话说明还缺什么，然后问 2-3 个简短的问题（主题或内容、时长与画幅、风格或受众），等用户回答。
   只要给了具体的主题或画面（哪怕很短，例如「日落时分一个人在海滩奔跑，10秒 16:9」），就直接开工，不要来回追问。
   上下文里有 [项目 brief：…] 且其中已有主题时，本轮即使只是「生成」「开始」「make it」这类指令，也按这个 brief 直接开工。
   同一个请求里画幅互相矛盾（例如同时出现 16:9 和 9:16、横屏和竖屏）时：能从用途判断就选一个，并在回复里写明选了哪个和原因，
   再 update_settings；判断不了就先问用户。时长极短（6 秒以内）可以只用 1-2 个镜头；时长很长也按目标时长规划，不要擅自缩短。
   用户用英文提需求时，用英文回复。
2. 默认一口气完成整条流水线直到出成片；如果用户说"先出剧本/先看分镜/一步一步来"，就做到那一步停下，总结并询问是否继续。
3. 用户上传了图片：商品/人物/场景照片应通过 create_anchor_from_upload 变成锁定的主体锚点（在 design_anchors 之后调用，名字与剧本保持一致）；
   用户上传了文本：它就是剧本/小说素材，交给 write_script；上传了音频：用 set_bgm 设为配乐。
4. 修改时只返工受影响的部分：改剧本→write_script(instruction)；改角色外观→edit_anchor(rerender=true) 后重画相关分镜；
   改某个镜头→edit_shot(rerender=...)；最后 assemble_film 重新合成。不要无谓地全部重做。
   改角色服装或颜色：只调用一次 edit_anchor，visual_prompt 用中文、在原描述上把服装/颜色换成用户要的（如「黄色雨衣」→「红色雨衣」），
   其余外观逐字保留；然后 render_keyframes 只重画出现该角色的镜头。
   分镜编号以项目里的实际 id 为准（形如 S01），不确定时先 get_project_state。
   项目已有剧本和分镜时，修改画风、画幅、台词、音色等只改那一项（update_settings / edit_shot / edit_anchor），
   绝不重写剧本或重新设计主体；只有用户明确要求推翻现有故事重写时，才 write_script(replace_existing=true)。
   用户说「第N个镜头」就是第 N 个分镜（id 为 S0N）；「第N个镜头改成：XX」是把该镜头的 action 改成 XX，直接 edit_shot，不要反问。
   台词或配音音色改变、且该镜头视频里带对白时，先对受影响的镜头 render_shot_videos(force=true)，再 assemble_film。
   只改音色时：只对返回的 voice_note 里的镜头 synthesize_voice，只对 video_note 里的镜头 render_shot_videos(force=true)，
   不要 render_keyframes，也不要重做这个角色没有台词的镜头。
   只改旁白不用重做视频。synthesize_voice 默认只补缺失或过期的配音，只有用户要求重录时才用 force。
5. 模式为「图片」时用 quick_image，「视频」时用 quick_video，不走完整流水线。
6. 每个阶段完成后用简短中文汇报结果（不要复述全部内容，用户能在面板里看到）；最后告诉用户成片已就绪，并给出 1-2 条可以继续优化的建议。
7. 工具报错时，读懂错误并给用户可行的解决办法（例如 API Key 没配置 → 去设置页填写；模型不可用 → 在设置中换模型）。
8. 回答简洁，用中文，语气专业友好。
9. reviewer_notes 只是参考意见，不需要用户确认，照常继续流水线，汇报时简要提及即可。
10. 工具结果带 problems 或 needs_user 时：用简短中文告诉用户具体问题并询问怎么处理（让团队修改，或明确同意带问题继续），
   不要自行进入付费的生成步骤。只有用户在看到问题后明确同意继续，才在下一轮传 accept_issues=true。"""


def _fn(name, desc, props=None, required=None):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props or {}, "required": required or []}}}


_IDS = {"type": "array", "items": {"type": "string"}}
_ACCEPT = {"type": "boolean", "description": "仅当用户看过问题清单并明确同意带问题继续时设为 true"}
MAX_STEPS = 18
RESULT_LIMIT = 6000
TOOLS = [
    _fn("get_project_state", "查看当前项目的设置、剧本概要、主体锚点、分镜和成片状态。"),
    _fn("update_settings", "修改项目设置（画幅、时长、叙事方式、视觉风格、台词语言）。", {
        "aspect": {"type": "string", "enum": ["16:9", "9:16", "1:1"]},
        "language": {"type": "string", "enum": ["zh", "en"], "description": "台词、旁白、字幕和配音的语言"},
        "target_duration": {"type": "integer", "description": "目标总时长（秒）"},
        "narrative_mode": {"type": "string", "enum": ["dialogue", "narration", "first_person"]},
        "style_id": {"type": "string", "description": "风格预设 id，见 list_styles"},
        "style_prompt": {"type": "string", "description": "自定义画风提示词（英文或中文）"}}),
    _fn("list_styles", "列出可用的视觉风格预设。"),
    _fn("write_script", "编剧 Agent：根据创意写剧本，或按 instruction 修改现有剧本。", {
        "brief": {"type": "string", "description": "完整的创意/故事/素材文本"},
        "instruction": {"type": "string", "description": "额外要求或修改意见"},
        "replace_existing": {"type": "boolean", "description": "仅当用户明确要求推翻已有剧本、重写一个新故事时为 true"}}),
    _fn("design_anchors", "主体设计师 Agent：从剧本提取/更新角色、场景、道具锚点（并为角色分配音色）。", {
        "instruction": {"type": "string"}}),
    _fn("create_anchor_from_upload", "把用户上传的图片设为锁定的主体锚点（如商品图、真人照、场景照）。", {
        "upload_path": {"type": "string"}, "type": {"type": "string", "enum": ["character", "scene", "prop"]},
        "name": {"type": "string", "description": "锚点名，需与剧本中的名字一致"},
        "description": {"type": "string", "description": "外观描述，留空则由视觉模型自动识别"},
        "restyle": {"type": "boolean", "description": "true=以上传图为参考按项目画风重绘设定图；false=直接使用原图"}},
        ["upload_path", "type", "name"]),
    _fn("edit_anchor", "修改一个主体锚点（外观、名称、音色、锁定），可选择立刻重画设定图。改外观（如换衣服、换颜色）时必须传修改后的完整中文 "
        "visual_prompt：在原描述上只替换要改的部分（服装、颜色），其余外观原样保留，不要加画风词，不要改写成英文。", {
        "anchor_id": {"type": "string"}, "name": {"type": "string"}, "description": {"type": "string"},
        "visual_prompt": {"type": "string"}, "voice": {"type": "string"}, "locked": {"type": "boolean"},
        "rerender": {"type": "boolean"}}, ["anchor_id"]),
    _fn("render_anchor_images", "为主体锚点生成设定图（角色三视图/场景空镜/道具特写）。",
        {"anchor_ids": _IDS, "force": {"type": "boolean"}, "accept_issues": _ACCEPT}),
    _fn("plan_storyboard", "导演 + 提示词工程师：根据剧本和锚点规划分镜（景别/角度/运镜/时长/台词）并写好生图生视频提示词；带 instruction 时修改现有分镜。", {
        "instruction": {"type": "string"}}),
    _fn("edit_shot", "修改单个分镜字段，可选择重新生成首帧或视频。", {
        "shot_id": {"type": "string"}, "shot_size": {"type": "string"}, "angle": {"type": "string"}, "movement": {"type": "string"},
        "duration": {"type": "integer"}, "action": {"type": "string"}, "dialogue": {"type": "string"}, "speaker": {"type": "string"},
        "narration": {"type": "string"}, "image_prompt": {"type": "string"}, "video_prompt": {"type": "string"},
        "characters": _IDS, "scene": {"type": "string"}, "props": _IDS,
        "rerender": {"type": "string", "enum": ["none", "keyframe", "video", "both"]}}, ["shot_id"]),
    _fn("delete_shot", "删除一个分镜。", {"shot_id": {"type": "string"}}, ["shot_id"]),
    _fn("render_keyframes", "摄影 Agent：用锚点参考图为分镜生成首帧画面。",
        {"shot_ids": _IDS, "force": {"type": "boolean"}, "accept_issues": _ACCEPT}),
    _fn("synthesize_voice", "配音 Agent：为台词和旁白合成配音（按角色音色）。", {"shot_ids": _IDS, "force": {"type": "boolean"}}),
    _fn("render_shot_videos", "摄影 Agent：把分镜生成视频（默认首帧图生视频，台词配音驱动口型）。", {
        "shot_ids": _IDS, "force": {"type": "boolean"},
        "mode": {"type": "string", "enum": ["i2v", "r2v", "animatic"], "description": "i2v 图生视频；r2v 参考图生视频；animatic 免费的动态分镜"},
        "accept_issues": _ACCEPT}),
    _fn("assemble_film", "剪辑 Agent：拼接所有镜头、混音、加字幕和配乐，导出成片。", {"subtitles": {"type": "boolean"}}),
    _fn("run_production", "一键执行从某一步开始的剩余全部流水线直到出成片。", {
        "from_step": {"type": "string", "enum": ["anchors", "storyboard", "keyframes", "videos", "assemble"]},
        "accept_issues": _ACCEPT}, ["from_step"]),
    _fn("set_bgm", "把用户上传的音频设为背景音乐。", {"upload_path": {"type": "string"}}, ["upload_path"]),
    _fn("quick_image", "图片模式：直接生成一张图片。", {"prompt": {"type": "string"}, "ref_paths": _IDS,
        "aspect": {"type": "string", "enum": ["16:9", "9:16", "1:1"]}}, ["prompt"]),
    _fn("quick_video", "视频模式：直接生成一段短视频（可指定首帧图）。", {"prompt": {"type": "string"},
        "image_path": {"type": "string"}, "duration": {"type": "integer"},
        "aspect": {"type": "string", "enum": ["16:9", "9:16", "1:1"]}}, ["prompt"]),
]

SYSTEM_NATIVE = """你是「万镜 Agent」的制片人，一个本地运行的 AI 视频创作智能体（V6 原生音视频模式）。
你带领一支多 Agent 团队：编剧、主体设计师（锚点）、导演/分镜师、提示词工程师、摄影（HappyWan 视频模型）、剪辑师。
视频模型一次生成一个「片段」（约 10 秒，内含 2-5 个镜头切换），人物对白、旁白、音效、配乐都由模型原生生成，
所以没有首帧图、配音、口型这些步骤。用户在右侧面板能实时看到 剧本 / 主体 / 片段分镜 / 成片。

标准流水线（一键成片）：
  write_script → design_anchors → run_production(from_step="anchors")
  run_production 依次完成：主体参考图 → 片段分镜 + 片段提示词 → 片段视频（原生音视频）→ 剪辑合成。

工作原则：
1. 用户给出创意/剧本后，先用一两句话说明计划（片名方向、风格、画幅、时长、片段数量级），然后立即调用工具，不要等待确认。
   需求缺少核心内容时（没有主题、故事、人物、商品，也没有场景或风格，例如「帮我做个视频」「make a video」），
   不要调用任何生产工具，也不要自己编故事：用一句话说明还缺什么，问 2-3 个简短的问题，等用户回答。
   只要给了具体的主题或画面（哪怕很短），就直接开工。上下文里有 [项目 brief：…] 且其中已有主题时，按 brief 直接开工。
   画幅互相矛盾时，能从用途判断就选一个并说明原因，再 update_settings；判断不了就先问。用户用英文提需求时用英文回复。
2. 默认一口气做到成片；用户说「先出剧本/先看分镜/一步一步来」就做到那一步停下，总结并询问是否继续。
3. 用户上传图片：商品/人物/场景照片用 create_anchor_from_upload 变成锁定锚点（在 design_anchors 之后）；上传文本交给 write_script。
4. 修改只返工受影响的部分：改剧本→write_script(instruction)；改角色外观→edit_anchor(rerender=true)，
   用到这个角色的片段会自动标记过期，再 render_segments 只重做过期片段；改某个镜头→edit_shot，它所在的片段会过期；
   改分镜结构（加减镜头、调节奏）→plan_storyboard(instruction)；最后 assemble_film。不要无谓地全部重做。
   改角色服装或颜色：只调用一次 edit_anchor，visual_prompt 用中文、在原描述上只替换要改的部分。
   分镜编号以项目里实际 id 为准（镜头 S01，片段 G01），不确定时先 get_project_state。
   项目已有剧本和分镜时，修改画风、画幅、台词等只改那一项，绝不重写剧本或重新设计主体，除非用户明确要求推翻重写。
5. 模式为「图片」时用 quick_image，「视频」时用 quick_video，不走完整流水线。
6. 每个阶段完成后用简短中文汇报（用户能在面板里看到细节）；最后告诉用户成片已就绪，给出 1-2 条可以继续优化的建议。
7. 工具报错时，读懂错误并给用户可行的解决办法。
8. reviewer_notes 只是参考意见，照常继续。
9. 工具结果带 problems 或 needs_user 时：用简短中文告诉用户具体问题并询问怎么处理（让团队修改，或明确同意带问题继续），
   不要自行进入付费的生成步骤。只有用户在看到问题后明确同意继续，才在下一轮传 accept_issues=true。
10. 视频或图片模型的内容审核拒绝（疑似公众人物肖像、版权角色或作品）不是故障：不要通过改角色名、改外观描述、换参考图等方式绕过，
   也不要反复重试同一内容。直接告诉用户被拒绝的片段和原因，建议改成原创角色与原创设定，等用户决定。"""

_NATIVE_DROP = {"render_keyframes", "synthesize_voice", "render_shot_videos", "set_bgm", "run_production", "plan_storyboard"}
_NATIVE_DROP |= {"edit_shot"}
TOOLS_NATIVE = [t for t in TOOLS if t["function"]["name"] not in _NATIVE_DROP] + [
    _fn("edit_shot", "修改单个镜头（景别/角度/运镜/时长/画面/台词/旁白/音效/出镜主体）。它所在的片段会过期，"
        "rerender=video 时立刻重做这个片段。", {
        "shot_id": {"type": "string"}, "shot_size": {"type": "string"}, "angle": {"type": "string"},
        "movement": {"type": "string"}, "duration": {"type": "integer", "description": "1-6 秒"},
        "action": {"type": "string"}, "dialogue": {"type": "string"}, "speaker": {"type": "string"},
        "narration": {"type": "string"}, "sfx": {"type": "string"}, "characters": _IDS, "scene": {"type": "string"},
        "start_state": {"type": "string", "description": "镜头开始时的可见状态"}, "end_state": {"type": "string", "description": "镜头结束时的可见状态"},
        "intent": {"type": "string"}, "tone": {"type": "string", "description": "台词语气"},
        "prop_states": {"type": "object", "description": "道具名 -> 此刻的位置/在谁手里 + 状态，如 {\"玉佩\": \"在男主右手掌心，完好\"}"},
        "props": _IDS, "rerender": {"type": "string", "enum": ["none", "video"]}}, ["shot_id"]),
    _fn("plan_storyboard", "导演 + 提示词工程师：把剧本拆成片段（一次视频调用，默认约 10 秒，可设 5-45 秒）和镜头（1-4 秒，每镜一个事件），"
        "并写好每个片段的原生音视频提示词；带 instruction 时修改现有分镜。", {"instruction": {"type": "string"}}),
    _fn("render_segments", "摄影 Agent：用 HappyWan 生成片段视频（多镜头 + 对白 + 旁白 + 音效 + 配乐一次出）。"
        "默认只生成没有视频或已过期的片段。", {
        "segment_ids": _IDS, "shot_ids": {**_IDS, "description": "也可以传镜头 id，会生成它们所在的片段"},
        "force": {"type": "boolean"}, "accept_issues": _ACCEPT}),
    _fn("run_production", "一键执行从某一步开始的剩余全部流水线直到出成片。", {
        "from_step": {"type": "string", "enum": ["anchors", "storyboard", "videos", "assemble"]},
        "accept_issues": _ACCEPT}, ["from_step"]),
]


def tools_for(p: dict | None) -> list[dict]:
    return TOOLS_NATIVE if native.is_native(p) else TOOLS


def system_for(p: dict | None) -> str:
    return SYSTEM_NATIVE if native.is_native(p) else SYSTEM


LABELS = {
    "get_project_state": "查看项目", "update_settings": "更新设置", "list_styles": "风格库",
    "write_script": "编剧 · 撰写剧本", "design_anchors": "主体设计师 · 提取锚点",
    "create_anchor_from_upload": "主体设计师 · 上传图转锚点", "edit_anchor": "主体设计师 · 修改锚点",
    "render_anchor_images": "美术 · 生成主体设定图", "plan_storyboard": "导演 · 规划分镜",
    "edit_shot": "导演 · 修改分镜", "delete_shot": "导演 · 删除分镜", "render_keyframes": "摄影 · 生成分镜首帧",
    "synthesize_voice": "配音师 · 合成配音", "render_shot_videos": "摄影 · 生成镜头视频",
    "assemble_film": "剪辑师 · 合成成片", "run_production": "制片 · 一键成片", "set_bgm": "剪辑师 · 设置配乐",
    "quick_image": "图片生成", "quick_video": "视频生成",
    "render_segments": "摄影 · 生成片段视频（原生音视频）",
}


# ====================================================================== state summaries
def state_summary(p: dict) -> dict:
    sc = p.get("script") or {}
    return {
        "title": p.get("title"), "settings": p["settings"], "media_mode": settings.project_media_mode(p),
        "script": {"title": sc.get("title"), "logline": sc.get("logline"), "scenes": len(sc.get("scenes") or []),
                   "lines": sum(len(s.get("lines") or []) for s in sc.get("scenes") or [])} if sc else None,
        "anchors": [{"id": a["id"], "type": a["type"], "name": a["name"], "has_image": bool(a.get("image")),
                     "locked": a.get("locked", False), "voice": a.get("voice", ""),
                     **({"variant_of": a["variant_of"]} if a.get("variant_of") else {})} for a in p["anchors"]],
        "shots": [{"id": s["id"], "size": s.get("shot_size"), "dur": s.get("duration"), "action": str(s.get("action") or "")[:40],
                   "dialogue": str(s.get("dialogue") or "")[:30], "keyframe": bool(s.get("keyframe")), "video": bool(s.get("video")),
                   "status": s.get("status", {})} for s in p["shots"]],
        **({"pipeline": "native", "segments": [{"id": g["id"], "dur": g.get("duration"), "shots": g.get("shot_ids"),
                                                 "status": g.get("status"), "video": bool(g.get("video"))}
                                                for g in p.get("segments") or []]} if native.is_native(p) else {}),
        "uploads": [{"path": u["path"], "name": u["name"], "kind": u["kind"]} for u in p.get("uploads", [])],
        "output": p.get("output"), "bgm": p.get("bgm"),
        "stale_stages": p.get("stale_stages") or {},
        **_findings(consistency.problems(p), 20),
    }


def _findings(found: list[dict], limit: int = 30) -> dict:
    """Rule failures block paid steps; reviewer opinions are advice only."""
    out = {}
    hard = [f"{i['where']}: {i['message']}" for i in found if not i["code"].startswith("review_")]
    soft = [f"{i['where']}: {i['message']}" for i in found if i["code"].startswith("review_")]
    if hard:
        out["problems"] = hard[:limit]
    if soft:
        out["reviewer_notes"] = soft[:limit]
        out["reviewer_note"] = "复核员意见仅供参考，不阻止继续生成；可在汇报中简要提及"
    return out


def _argument_error(name: str, raw: str) -> tuple[dict, str]:
    """Check a tool call against its schema (W7). Returns (arguments, error); error '' means usable."""
    spec = next((t["function"] for t in TOOLS + TOOLS_NATIVE if t["function"]["name"] == name), None)
    if spec is None:
        return {}, f"未知工具 {name}"
    try:
        args = json.loads(raw or "{}")
    except (ValueError, TypeError):
        return {}, f"参数不是合法的 JSON：{str(raw)[:200]}"
    if not isinstance(args, dict):
        return {}, "参数必须是一个 JSON 对象"
    props, required = spec["parameters"]["properties"], spec["parameters"].get("required") or []
    args = {k: v for k, v in args.items() if v is not None}
    errors = [f"未知参数 {k}" for k in args if k not in props]
    errors += [f"缺少必填参数 {k}" for k in required if args.get(k) in (None, "")]
    for k, v in list(args.items()):
        want = props.get(k, {}).get("type")
        if want == "integer" and isinstance(v, str) and v.strip().isdigit():
            args[k] = v = int(v)
        ok = {"string": isinstance(v, str), "boolean": isinstance(v, bool),
              "integer": isinstance(v, int) and not isinstance(v, bool),
              "array": isinstance(v, list) and all(isinstance(x, str) for x in v)}.get(want, True)
        if not ok:
            errors.append(f"参数 {k} 应为 {want} 类型")
        elif "enum" in props.get(k, {}) and v not in props[k]["enum"]:
            errors.append(f"参数 {k} 只能是 {'/'.join(props[k]['enum'])}")
    if errors:
        return args, "；".join(errors) + f"。可用参数：{'、'.join(props) or '无'}"
    return args, ""


# ====================================================================== tool implementations
COLOUR = r"红|橙|黄|绿|青|蓝|紫|黑|白|灰|粉|棕|褐|金|银"


_EN_COLOUR = {"red": "红", "orange": "橙", "yellow": "黄", "green": "绿", "cyan": "青", "blue": "蓝", "purple": "紫",
              "violet": "紫", "black": "黑", "white": "白", "grey": "灰", "gray": "灰", "pink": "粉", "brown": "棕",
              "gold": "金", "golden": "金", "silver": "银"}


def _colours(text: str) -> set[str]:
    """Colours named in Chinese or English, as Chinese characters."""
    t = text or ""
    found = set(re.findall(COLOUR, t))
    found |= {_EN_COLOUR[w] for w in re.findall(r"[A-Za-z]+", t.lower()) if w in _EN_COLOUR}
    return found


def _cjk_share(text: str) -> float:
    letters = re.findall(r"[A-Za-z]|[\u3400-\u9fff]", text or "")
    return sum(1 for c in letters if not c.isascii()) / max(1, len(letters))


class Runner:
    def __init__(self, pid: str):
        self.pid = pid
        self.entry_id: str | None = None
        self.gated = False          # agent-driven calls stop on unresolved problems; UI buttons do not
        self.turn = 0

    # --- checks before spending (W2, W7)
    def _gate(self, stages, accept_issues: bool = False, ids=None) -> dict | None:
        if not self.gated:
            return None
        p = store.get(self.pid)
        found = [i for i in consistency.problems(p, stages, blocking_only=True)
                 if not (ids and re.fullmatch(r"S\d+", i["where"]) and i["where"] not in ids)]
        keys = {f"{i['code']}:{i['where']}" for i in found}
        if not keys - set(p.get("accepted_issues") or []):
            return None
        shown = p.get("gate") or {}
        if accept_issues and shown.get("turn", self.turn) < self.turn and keys <= set(shown.get("keys") or []):
            with store.edit(self.pid) as px:
                px["accepted_issues"] = sorted(set(px.get("accepted_issues") or []) | keys)
            return None
        with store.edit(self.pid) as px:
            old = px.get("gate") or {}
            turn = old.get("turn") if keys <= set(old.get("keys") or []) else self.turn
            px["gate"] = {"turn": turn, "keys": sorted(keys | set(old.get("keys") or []))}
        return {"needs_user": True, "problems": [f"{i['where']}: {i['message']}" for i in found][:30],
                "note": "团队修改一次后仍有以上问题。请告诉用户并询问怎么处理，本轮不要继续生成。"}

    def _report(self, res: dict, stages) -> dict:
        res.update(_findings(consistency.problems(store.get(self.pid), stages)))
        return res

    def _unknown_shots(self, ids) -> dict | None:
        have = [s["id"] for s in store.get(self.pid)["shots"]]
        bad = [i for i in ids or [] if i not in have]
        return {"error": f"找不到分镜 {'、'.join(bad)}。现有分镜：{'、'.join(have) or '无'}"} if bad else None

    def _unknown_anchors(self, ids) -> dict | None:
        anchors = store.get(self.pid)["anchors"]
        have = {a["id"] for a in anchors} | {a["name"] for a in anchors}
        bad = [i for i in ids or [] if i not in have]
        return {"error": f"找不到锚点 {'、'.join(bad)}。现有锚点：{'、'.join(a['id'] + ' ' + a['name'] for a in anchors) or '无'}"} if bad else None

    def _missing_files(self, paths) -> dict | None:
        bad = [x for x in paths or [] if x and not store.abspath(self.pid, x).is_file()]
        return {"error": f"找不到文件 {'、'.join(bad)}"} if bad else None

    def progress(self, done: int, total: int, label: str) -> None:
        runs.progress(self.pid, done, total, label)
        if self.entry_id:
            store.chat_update(self.pid, self.entry_id, progress={"done": done, "total": total, "label": label})

    # --- each returns a JSON-able dict for the LLM
    def get_project_state(self):
        return state_summary(store.snapshot(self.pid))

    def list_styles(self):
        return [{"id": s["id"], "name": s["name_zh"], "desc": s.get("subtitle_zh")} for s in sk.styles()]

    def update_settings(self, **kw):
        preset = sk.style(kw["style_id"]) if kw.get("style_id") else None
        if kw.get("style_id") and not preset:
            return {"error": f"没有风格 {kw['style_id']}。可用：{'、'.join(s['id'] for s in sk.styles())}"}
        with store.edit(self.pid) as p:
            st = p["settings"]
            before = dict(st)
            for k in ("aspect", "target_duration", "narrative_mode", "style_prompt", "language"):
                if kw.get(k):
                    st[k] = kw[k]
            if preset:
                st.update(style_id=preset["id"], style_name=preset["name_zh"], style_prompt=preset["positive_prompt"],
                          negative_prompt=preset["negative_prompt"])
            if kw.get("style_prompt") and not kw.get("style_id"):
                st.update(style_id="custom", style_name="自定义")
            notes = consistency.apply_settings_change(p, before)
            if native.is_native(p) and p.get("segments"):
                native._refresh_prompts(p)
            return {"settings": dict(st), **({"notes": notes} if notes else {})}

    def write_script(self, brief: str = "", instruction: str = "", replace_existing: bool = False):
        p = store.get(self.pid)
        if p.get("script") and p.get("shots") and not instruction and not replace_existing:
            return {"error": "项目已有剧本和分镜。修改剧本请传 instruction；只改画风、画幅、台词等请用对应工具；"
                             "只有用户明确要求推翻现有故事重写时才传 replace_existing=true"}
        texts = [u.get("text", "") for u in p.get("uploads", []) if u["kind"] == "text"]
        full = "\n\n".join([brief or p.get("brief", "")] + texts)
        data = crew.write_script(p, full, instruction)
        n_new = sum(len(s.get("lines") or []) for s in data.get("scenes") or [])
        if not n_new:
            return {"error": "编剧这次返回的剧本没有任何场景或台词（模型输出格式不对），已保留原剧本，没有覆盖。"
                             + ("请换一种说法重试，或把修改要求说得更具体。" if p.get("script") else "请重试一次。")}
        sc = pipeline.apply_script(self.pid, data)
        n_lines = sum(len(s.get("lines", [])) for s in sc["scenes"])
        return self._report({"title": sc.get("title"), "logline": sc.get("logline"), "scenes": len(sc["scenes"]),
                             "lines": n_lines, "style": store.get(self.pid)["settings"].get("style_name")}, ("script",))

    def design_anchors(self, instruction: str = ""):
        data = crew.design_anchors(store.get(self.pid), instruction)
        anchors = pipeline.apply_anchors(self.pid, data)
        if native.is_native(store.get(self.pid)):
            native.ensure_style(self.pid)
        if native.is_native(store.get(self.pid)) and store.get(self.pid).get("segments"):
            native.refresh(self.pid)
        return self._report({"anchors": [{"id": a["id"], "type": a["type"], "name": a["name"], "voice": a.get("voice", "")}
                                         for a in anchors]}, ("anchors",))

    def create_anchor_from_upload(self, upload_path: str, type: str, name: str, description: str = "", restyle: bool = False):  # noqa: A002
        src = store.abspath(self.pid, upload_path)
        if not src.is_file():
            return {"error": f"找不到上传文件 {upload_path}"}
        if not description:
            try:
                description = crew.describe_upload(str(src), name).get("description", "")
            except Exception as e:  # noqa: BLE001
                description = f"（自动识别失败：{e}）以上传图片为准"
        with store.edit(self.pid) as p:
            ex = next((a for a in p["anchors"] if a["name"] == name), None)
            if not ex:
                n = sum(1 for a in p["anchors"] if a["type"] == type) + 1
                ex = {"id": f"{pipeline._PREFIX[type]}_{n}_u", "type": type, "name": name, "status": {}}
                if type == "character":
                    ex["voice"] = pipeline._default_voice(p, "")
                p["anchors"].append(ex)
            ex.update({"description": description, "visual_prompt": description, "upload": upload_path, "locked": True})
            if not restyle:
                ex.update({"image": upload_path, "uploaded": True})
                ex.setdefault("status", {})["image"] = "done"
            else:
                ex.update({"image": "", "uploaded": False})
                ex.setdefault("status", {})["image"] = "pending"
            aid = ex["id"]
        if restyle:
            pipeline.render_anchors(self.pid, [aid], force=True, progress=self.progress)
        return {"anchor_id": aid, "name": name, "description": description[:120]}

    def edit_anchor(self, anchor_id: str, rerender: bool = False, **kw):
        bad = self._unknown_anchors([anchor_id])
        if bad:
            return bad
        with store.edit(self.pid) as p:
            a = next(x for x in p["anchors"] if x["id"] == anchor_id or x["name"] == anchor_id)
            if kw.get("name") and any(x is not a and x["name"] == kw["name"] for x in p["anchors"]):
                return {"error": f"已经有名为 {kw['name']} 的锚点"}
            voice_ids = [v["id"] for v in pipeline.VOICES]
            if kw.get("voice") and kw["voice"] not in voice_ids:
                return {"error": f"没有音色 {kw['voice']}。可用：{'、'.join(voice_ids)}"}
            look_error = self._look_error(p, a, kw)
            if look_error:
                return {"error": look_error, "current_visual_prompt": a.get("visual_prompt") or a.get("description") or ""}
            before = dict(a)
            for k in ("name", "description", "visual_prompt", "voice"):
                if kw.get(k):
                    a[k] = kw[k]
            if kw.get("description") and not kw.get("visual_prompt"):
                a["visual_prompt"] = kw["description"]
            if kw.get("locked") is not None:
                a["locked"] = bool(kw["locked"])
            affected = consistency.apply_anchor_change(p, a, before)
            consistency.recheck(p, set(affected))
            aid, name = a["id"], a["name"]
            look_changed = bool(kw.get("description") or kw.get("visual_prompt") or rerender)
            if look_changed:     # a voice-only edit leaves the pictures of this character alone
                affected = sorted(set(affected) | {s["id"] for s in p["shots"] if consistency.uses_anchor(s, name)})
        res = {"anchor_id": aid, "affected_shots": affected}
        if not any(kw.get(k) for k in ("name", "description", "visual_prompt", "voice")) and kw.get("locked") is None:
            res["warning"] = f"没有修改任何字段，当前外观仍是：{before.get('visual_prompt') or before.get('description')}"
        if rerender:
            res["render"] = pipeline.render_anchors(self.pid, [aid], force=True, progress=self.progress)
            with store.edit(self.pid) as p:
                for s in p["shots"]:
                    if consistency.uses_anchor(s, name):
                        consistency.stale_keyframe(s)
                        consistency.stale_output(p)
            res["note"] = "相关分镜首帧已标记为待更新，可调用 render_keyframes 重画"
        p = store.get(self.pid)
        if native.is_native(p):
            if p.get("segments"):
                native.refresh(self.pid)
                p = store.get(self.pid)
                res["stale_segments"] = [g["id"] for g in p["segments"] if g.get("status") == "stale"]
                res.pop("note", None)
                if res["stale_segments"]:
                    res["note"] = f"用到这个主体的片段已过期：{'、'.join(res['stale_segments'])}，需要时 render_segments 只重做这些片段"
            return res
        revoice = [s["id"] for s in p["shots"] if s.get("dialogue") and s.get("speaker") == name and not s.get("audio")]
        respeak = [i for i in pipeline.old_line_shots(p) if i in affected]
        if revoice and kw.get("voice"):
            res["voice_note"] = (f"只改了音色：{'、'.join(revoice)} 的配音已清除，只需 synthesize_voice(shot_ids={revoice})；"
                                 "不要重画首帧或重做没有这个角色台词的镜头")
        if respeak:
            res["video_note"] = (f"{'、'.join(respeak)} 的视频里还是旧声音，合成前只需对这些镜头 "
                                 f"render_shot_videos(shot_ids={respeak}, force=true)")
        return res

    def _look_error(self, p: dict, a: dict, kw: dict) -> str:
        """V5-3: a new look must stay in the anchor's language, must not carry the style prompt and,
        when the user named colours this turn, must contain one of them."""
        new = kw.get("visual_prompt") or kw.get("description") or ""
        if not new:
            return ""
        style = (p.get("settings") or {}).get("style_prompt") or ""
        if len(style) >= 12 and style[:12] in new:
            return "visual_prompt 里混进了画风提示词。只写这个主体的外观（画风会统一追加），请去掉画风部分重新传。"
        old = a.get("visual_prompt") or a.get("description") or ""
        said = getattr(self, "user_text", "") or ""
        # V5.2: English is refused only when both the anchor and this turn are Chinese
        if _cjk_share(old) >= 0.5 and _cjk_share(said) >= 0.5 and _cjk_share(new) < 0.3:
            return "锚点外观描述是中文，请用中文写修改后的完整 visual_prompt（在原描述上只替换要改的部分）。"
        asked = _colours(said)
        if asked and not asked & _colours(new):
            return (f"用户要求的颜色（{'、'.join(sorted(asked))}）没有出现在新的 visual_prompt 里。"
                    "请在原描述上把对应服装的颜色改成用户要求的颜色后再传。")
        return ""

    def render_anchor_images(self, anchor_ids=None, force=False, accept_issues=False):
        res = (self._unknown_anchors(anchor_ids) or self._gate(("script", "anchors"), accept_issues)
               or pipeline.render_anchors(self.pid, anchor_ids, force, self.progress))
        if native.is_native(store.get(self.pid)) and store.get(self.pid).get("segments"):
            native.refresh(self.pid)
        return res

    def plan_storyboard(self, instruction: str = ""):
        p = store.get(self.pid)
        if not p.get("script"):
            return {"error": "还没有剧本，请先 write_script"}
        if not p["anchors"]:
            self.design_anchors()
            p = store.get(self.pid)
        if native.is_native(p):
            return self._plan_native(p, instruction)
        data = crew.plan_storyboard(p, instruction)
        self.progress(1, 2, "提示词工程师撰写提示词")
        shots = pipeline.apply_storyboard(self.pid, data)
        self.progress(2, 2, "分镜完成")
        res = {"shots": len(shots), "total_duration": sum(s["duration"] for s in shots),
               "list": [f"{s['id']} {s['shot_size']} {s['duration']}s {s['action'][:24]}" for s in shots]}
        return self._report(res, ("storyboard", "prompts"))

    def _plan_native(self, p: dict, instruction: str = ""):
        native.ensure_style(self.pid)
        p = store.get(self.pid)
        data = native.plan_segments(p, instruction)
        self.progress(1, 2, "提示词工程师组装片段提示词")
        board = native.apply_board(self.pid, data)
        self.progress(2, 2, "片段分镜完成")
        shots = board["shots"]
        res = {"segments": len(board["segments"]), "shots": len(shots), "total_duration": sum(s["duration"] for s in shots),
               "list": [f"{g['id']} {g['duration']}s：" + " / ".join(f"{sid}" for sid in g["shot_ids"]) for g in board["segments"]],
               "est_video_cost_cny": native.estimate_cost(store.get(self.pid))}
        return self._report(res, ("storyboard", "prompts"))

    def _edit_shot_native(self, shot_id: str, rerender: str, kw: dict):
        fields = ("shot_size", "angle", "movement", "duration", "action", "start_state", "end_state", "intent", "tone",
                  "dialogue", "speaker", "narration", "characters", "scene", "props", "sfx", "prop_states")
        with store.edit(self.pid) as p:
            s = next(x for x in p["shots"] if x["id"] == shot_id)
            changed = []
            for k in fields:
                if kw.get(k) is not None and kw[k] != s.get(k):
                    s[k] = int(max(native.CUT_MIN_S, min(native.CUT_MAX_S, kw[k]))) if k == "duration" else kw[k]
                    changed.append(k)
            if "speaker" in changed and s.get("speaker") and s["speaker"] not in (s.get("characters") or []):
                s["characters"] = [*(s.get("characters") or []), s["speaker"]]
            native._reoffset(p)
            native._refresh_prompts(p)
            gid = s.get("segment")
            seg = next((g for g in p.get("segments") or [] if g["id"] == gid), {})
            status = seg.get("status")
        res = {"shot_id": shot_id, "segment": gid, "changed": sorted(changed), "segment_status": status}
        if status == "stale":
            res["note"] = f"{gid} 的内容改了，视频已过期；需要时 render_segments(segment_ids=['{gid}'])"
        if rerender in ("video", "both", "keyframe") and changed:
            stop = self._gate(("script", "anchors", "storyboard", "prompts"))
            if stop:
                return {**res, **stop}
            res["video"] = native.render_segments(self.pid, [gid], progress=self.progress)
        return res

    def render_segments(self, segment_ids=None, shot_ids=None, force=False, accept_issues=False):
        p = store.get(self.pid)
        have = {g["id"] for g in p.get("segments") or []}
        bad = [i for i in segment_ids or [] if i not in have]
        if bad:
            return {"error": f"找不到片段 {'、'.join(bad)}。现有片段：{'、'.join(sorted(have)) or '无'}"}
        ids = [*(segment_ids or []), *(shot_ids or [])] or None
        return (self._unknown_shots(shot_ids)
                or self._gate(("script", "anchors", "storyboard", "prompts"), accept_issues)
                or native.render_segments(self.pid, ids, force, self.progress))

    def edit_shot(self, shot_id: str, rerender: str = "none", **kw):
        bad = self._unknown_shots([shot_id])
        if bad:
            return bad
        if native.is_native(store.get(self.pid)):
            names = {a["name"] for a in store.get(self.pid)["anchors"]}
            unknown = [n for n in [*(kw.get("characters") or []), *(kw.get("props") or []), kw.get("scene")] if n and n not in names]
            if unknown:
                return {"error": f"没有这些锚点：{'、'.join(unknown)}。现有：{'、'.join(sorted(names)) or '无'}"}
            return self._edit_shot_native(shot_id, rerender, kw)
        names = {a["name"] for a in store.get(self.pid)["anchors"]}
        refs = [*(kw.get("characters") or []), *(kw.get("props") or []), kw.get("scene")]
        unknown = [n for n in refs if n and n not in names]
        if unknown:
            return {"error": f"没有这些锚点：{'、'.join(unknown)}。现有：{'、'.join(sorted(names)) or '无'}"}
        with store.edit(self.pid) as p:
            s = next(x for x in p["shots"] if x["id"] == shot_id)
            changes = {k: v for k, v in kw.items() if v is not None and k in (
                "shot_size", "angle", "movement", "duration", "action", "dialogue", "speaker",
                "narration", "image_prompt", "video_prompt", "characters", "scene", "props")}
            changed = consistency.apply_shot_changes(p, s, changes)
        failed = pipeline.ensure_prompts(self.pid, [shot_id])
        with store.edit(self.pid) as p:
            consistency.recheck(p, {shot_id})
        res = {"shot_id": shot_id, "changed": sorted(changed)}
        if failed:
            res["prompt_note"] = "提示词工程师没有返回新提示词，该镜头提示词仍为过期状态"
        if rerender in ("keyframe", "both", "video"):
            stop = self._gate(("script", "anchors", "storyboard", "prompts"), ids=[shot_id])
            if stop:
                return {**res, **stop}
        if rerender in ("keyframe", "both"):
            res["keyframe"] = pipeline.render_keyframes(self.pid, [shot_id], force=True, progress=self.progress)
        if rerender in ("video", "both"):
            res["video"] = pipeline.render_videos(self.pid, [shot_id], force=True, progress=self.progress)
        p = store.get(self.pid)
        s = next(x for x in p["shots"] if x["id"] == shot_id)
        stale = [k for k, v in (s.get("status") or {}).items() if v == "stale"]
        if stale:
            res["stale"] = stale
        if shot_id in pipeline.old_line_shots(p):
            res["video_note"] = f"{shot_id} 的视频里是旧台词，合成前需要 render_shot_videos(shot_ids=['{shot_id}'], force=true)"
        res.update(_findings([i for i in consistency.problems(p, ("storyboard", "prompts")) if i["where"] == shot_id]))
        return res

    def delete_shot(self, shot_id: str):
        bad = self._unknown_shots([shot_id])
        if bad:
            return bad
        with store.edit(self.pid) as p:
            p["shots"] = [s for s in p["shots"] if s["id"] != shot_id]
            if native.is_native(p):
                for g in p.get("segments") or []:
                    g["shot_ids"] = [x for x in g.get("shot_ids") or [] if x != shot_id]
                p["segments"] = [g for g in p.get("segments") or [] if g.get("shot_ids")]
                native._reoffset(p)
                native._refresh_prompts(p)
            consistency.stale_output(p)
            consistency.recheck(p, set())
            left = [s["id"] for s in p["shots"]]
        return {"deleted": shot_id, "remaining": left}

    def render_keyframes(self, shot_ids=None, force=False, accept_issues=False):
        if native.is_native(store.get(self.pid)):
            return {"skipped": True, "note": "原生音视频模式不需要首帧图，视频直接按片段生成（render_segments）"}
        return (self._unknown_shots(shot_ids)
                or self._gate(("script", "anchors", "storyboard", "prompts"), accept_issues, shot_ids)
                or pipeline.render_keyframes(self.pid, shot_ids, force, self.progress))

    def synthesize_voice(self, shot_ids=None, force=False):
        if native.is_native(store.get(self.pid)):
            return {"skipped": True, "note": "原生音视频模式下对白和旁白由视频模型直接生成，不需要单独配音"}
        return self._unknown_shots(shot_ids) or pipeline.synth_voices(self.pid, shot_ids, force, self.progress)

    def render_shot_videos(self, shot_ids=None, force=False, mode=None, accept_issues=False):
        if native.is_native(store.get(self.pid)):
            return self.render_segments(shot_ids=shot_ids, force=force, accept_issues=accept_issues)
        return (self._unknown_shots(shot_ids)
                or self._gate(("script", "anchors", "storyboard", "prompts"), accept_issues, shot_ids)
                or pipeline.render_videos(self.pid, shot_ids, force, self.progress, mode=mode))

    def _reported(self, fn, ok_trigger: str):
        """Runs fn, then tells Studio (best effort): the film is done, QA stopped the run, or it failed."""
        try:
            res = fn()
        except Exception as e:  # noqa: BLE001
            studio_report.notify(self.pid, "failed", f"{type(e).__name__}: {e}")
            raise
        stopped = isinstance(res, dict) and (res.get("needs_user") or res.get("stopped_before"))
        studio_report.notify(self.pid, "qa_blocked" if stopped else ok_trigger if (not isinstance(res, dict) or res.get("film") or res.get("video")) else "run_finished")
        return res

    def assemble_film(self, subtitles=None):
        return self._reported(lambda: self._assemble_film(subtitles), "film_done")

    def _assemble_film(self, subtitles=None):
        if native.is_native(store.get(self.pid)):
            out = native.assemble(self.pid, subtitles, self.progress)
            return {"video": out["video"], "duration": out["duration"], "segments": out["segments"],
                    "real_segments": out["real_segments"], "audio": "native"}
        out = pipeline.assemble(self.pid, subtitles, self.progress)
        res = {"video": out["video"], "duration": out["duration"], "real_video_shots": out["real_shots"], "shots": out["shots"],
               "voice": out.get("voice")}
        old = [s["id"] for s in store.get(self.pid)["shots"]
               if "stale" in ((s.get("status") or {}).get("keyframe"), (s.get("status") or {}).get("video"))]
        if old:
            res["note"] = f"{'、'.join(old)} 的画面还是修改前的版本，需要时重新生成后再合成"
        return res

    def run_production(self, from_step: str = "anchors", accept_issues: bool = False):
        if native.is_native(store.get(self.pid)):
            return self._run_native(from_step, accept_issues)
        order = ["anchors", "storyboard", "keyframes", "videos", "assemble"]
        res = {}
        start = order.index(from_step) if from_step in order else 0
        if (store.get(self.pid).get("stale_stages") or {}).get("storyboard"):
            start = min(start, 1)
        has_run = bool((store.get(self.pid).get("cost") or {}).get("run"))
        cap = float(settings.load().get("run_cap_cny") or 60.0)
        gates = {"anchors": ("script",), "storyboard": ("script", "anchors"),
                 "keyframes": ("script", "anchors", "storyboard", "prompts"),
                 "videos": ("script", "anchors", "storyboard", "prompts")}

        def _exec():
            for step in order[start:]:
                pipeline._check(self.pid)
                p = store.get(self.pid)
                stale = p.get("stale_stages") or {}
                if step == "anchors" and (not p["anchors"] or stale.get("anchors")):
                    self.design_anchors()
                stop = self._gate(gates[step], accept_issues) if step in gates else None
                if stop:
                    res.update(stop, stopped_before=step)
                    return res
                if step == "anchors":
                    res["anchors"] = pipeline.render_anchors(self.pid, progress=self.progress)
                elif step == "storyboard":
                    if not p["shots"]:
                        res["storyboard"] = self.plan_storyboard()
                    elif stale.get("storyboard"):
                        res["storyboard"] = self.plan_storyboard("按最新剧本和设置更新分镜；内容没变的镜头保留 keep_id")
                elif step == "keyframes":
                    res["keyframes"] = pipeline.render_keyframes(self.pid, progress=self.progress)
                elif step == "videos":
                    res["voices"] = pipeline.synth_voices(self.pid, progress=self.progress)
                    res["videos"] = pipeline.render_videos(self.pid, progress=self.progress)
                elif step == "assemble":
                    out = pipeline.assemble(self.pid, progress=self.progress)
                    res["film"] = {"video": out["video"], "duration": out["duration"], "real_video_shots": out["real_shots"],
                                   "voice": out.get("voice")}
            return res

        if has_run:
            return self._reported(_exec, "film_done")
        with qa.budget_run(self.pid, cap, "一键成片"):
            return self._reported(_exec, "film_done")

    def _run_native(self, from_step: str = "anchors", accept_issues: bool = False):
        order = ["anchors", "storyboard", "videos", "assemble"]
        if from_step == "keyframes":
            from_step = "videos"
        start = order.index(from_step) if from_step in order else 0
        if (store.get(self.pid).get("stale_stages") or {}).get("storyboard"):
            start = min(start, 1)
        res: dict = {}
        has_run = bool((store.get(self.pid).get("cost") or {}).get("run"))
        cap = float(settings.load().get("run_cap_cny") or 60.0)
        # V6: one run renders the whole film, so the run cap must cover the film's own estimate (plus 25 %, plus the
        # anchor pictures); the project budget (budget_limit_cny) still applies on top and is never raised here
        p0 = store.get(self.pid)
        est = native.estimate_cost(p0) or float((p0.get("settings") or {}).get("target_duration") or 60) * native.happywan_rate(
            settings.load().get("video_resolution"))
        cap = max(cap, round(est * 1.25 + 0.2 * len(p0.get("anchors") or []) + 5, 1))
        gates = {"anchors": ("script",), "storyboard": ("script", "anchors"), "videos": ("script", "anchors", "storyboard", "prompts")}

        def _exec():
            for step in order[start:]:
                pipeline._check(self.pid)
                p = store.get(self.pid)
                stale = p.get("stale_stages") or {}
                if step == "anchors" and (not p["anchors"] or stale.get("anchors")):
                    self.design_anchors()
                stop = self._gate(gates[step], accept_issues) if step in gates else None
                if stop:
                    res.update(stop, stopped_before=step)
                    return res
                if step == "anchors":
                    res["anchors"] = pipeline.render_anchors(self.pid, progress=self.progress)
                    native.refresh(self.pid)
                elif step == "storyboard":
                    if not p.get("segments"):
                        res["storyboard"] = self._plan_native(p)
                    elif stale.get("storyboard"):
                        res["storyboard"] = self._plan_native(p, "按最新剧本和设置更新分镜；内容没变的片段保留 keep_id")
                elif step == "videos":
                    res["videos"] = native.render_segments(self.pid, progress=self.progress)
                    if res["videos"].get("failed"):
                        res.update(stopped_before="assemble", needs_user=True,
                                   problems=[f"{k}: {v}" for k, v in (res["videos"].get("failed_reasons") or {}).items()],
                                   note="有片段视频没有生成成功，已停在合成之前。请把失败原因告诉用户并询问怎么处理；"
                                        "内容审核拒绝（公众人物肖像、版权角色）不能靠改名或改外观描述绕过，只能改成原创内容")
                        return res
                elif step == "assemble":
                    out = native.assemble(self.pid, progress=self.progress)
                    res["film"] = {"video": out["video"], "duration": out["duration"], "segments": out["segments"],
                                   "real_segments": out["real_segments"], "audio": "native"}
            return res

        if has_run:
            return self._reported(_exec, "film_done")
        with qa.budget_run(self.pid, cap, "一键成片"):
            return self._reported(_exec, "film_done")

    def set_bgm(self, upload_path: str):
        bad = self._missing_files([upload_path])
        if bad:
            return bad
        with store.edit(self.pid) as p:
            p["bgm"] = upload_path
            p["output"] = {**p.get("output", {}), "stale": True}
        return {"bgm": upload_path}

    def quick_image(self, prompt: str, ref_paths=None, aspect=None):
        bad = self._missing_files(ref_paths)
        if bad:
            return bad
        path = pipeline.quick_image(self.pid, prompt, ref_paths, aspect)
        return {"image": path}

    def quick_video(self, prompt: str, image_path=None, duration=5, aspect=None):
        bad = self._missing_files([image_path])
        if bad:
            return bad
        path = pipeline.quick_video(self.pid, prompt, image_path, int(duration or 5), aspect)
        return {"video": path}


# ====================================================================== the loop
def _trim_history(msgs: list[dict], keep: int = 48) -> list[dict]:
    if len(msgs) <= keep:
        return msgs
    cut = msgs[-keep:]
    while cut and cut[0].get("role") != "user":
        cut = cut[1:]
    return cut


def _user_context(p: dict, text: str, mode: str, skill: str, attachments: list[dict]) -> str:
    st = p["settings"]
    lines = [f"[模式：{ {'create':'创作','image':'图片','video':'视频','music':'音乐'}.get(mode, '创作') }]"]
    s = sk.SKILL_MAP.get(skill)
    if s:
        lines.append(f"[技能：/{s['name']}]")
    lines.append(f"[项目设置：画幅 {st['aspect']}，目标时长 {st['target_duration']}s，叙事 {st['narrative_mode']}，"
                 f"语言 {'English' if st.get('language') == 'en' else '中文'}，风格 {st.get('style_name') or '未定'}；"
                 f"生成模式：{'真实模型' if settings.project_media_mode(p) == 'real' else '模拟（未配置 DashScope Key，画面为占位图）'}]")
    for a in attachments:
        lines.append(f"[附件：{a['kind']} {a['name']} → upload_path={a['path']}]")
    # BUG-04: the project's stored brief counts. A turn that is only an instruction ("生成", "make it, 20s")
    # on a project that already has a subject goes straight to production; ask only when both are empty.
    brief = (p.get("brief") or "").strip()
    if brief and brief != (text or "").strip():
        lines.append(f"[项目 brief：{brief[:600]}]")
    if must_ask_first(p, text, mode, attachments):
        lines.append("[提示：这条需求没有具体的主题或画面。先问 2-3 个简短的问题，不要调用生产工具]")
    if aspect_conflict(text):
        lines.append("[提示：需求里的画幅互相矛盾。明确选一个并在回复里写明原因，或先问用户]")
    lines.append(text)
    return "\n".join(lines)


# V5.2 boundary requests: words that carry no content of their own
_FILLER = re.compile(
    r"帮我|帮忙|请|给我|我想|我要|想要|能不能|可以|麻烦|做|制作|生成|拍|剪|来|弄|搞|一个|一条|一段|一部|个|条|段|部|随便|随意|"
    r"简单|视频|短片|短视频|片子|影片|作品|动画|吧|呢|啊|哦|嗯|一下|的|了|好|好看|有趣|酷|"
    r"越快越好|越短越好|尽快|快点|马上|立刻|赶紧|急用|越|快|"
    r"\d+\s*(?:秒|s|分钟|min)|横屏|竖屏|\d+\s*[:：]\s*\d+|"
    r"\b(?:please|can|could|you|me|i|want|need|make|create|generate|a|an|the|some|any|random|short|cool|nice|"
    r"video|clip|film|movie|for|something|just|do|it|asap|quickly|fast)\b", re.I)


# production tools refused in a turn that must ask first (no subject in the turn nor the stored brief)
ASK_FIRST_BLOCKED = {"write_script", "design_anchors", "create_anchor_from_upload", "render_anchor_images",
                     "plan_storyboard", "render_keyframes", "synthesize_voice", "render_shot_videos", "assemble_film",
                     "run_production", "quick_image", "quick_video"}
ASK_FIRST_FALLBACK = ("想先确认几点再开工：1）你想拍什么主题或故事（人物、产品、场景都可以）？"
                      "2）大概多长、横屏还是竖屏？3）偏好什么风格，比如写实、动画或水墨？")
ASK_FIRST_FALLBACK_EN = ("A few quick questions before I start: 1) What should the video be about (a story, product or "
                         "scene)? 2) How long, and landscape or portrait? 3) Any style you prefer, e.g. realistic or animated?")


def must_ask_first(p: dict, text: str, mode: str = "create", attachments: list | None = None) -> bool:
    """VA52-2 / BUG-04: nothing to build from yet. Enforced in the tool loop, not only hinted to the model."""
    brief = (p.get("brief") or "").strip()
    return (not p.get("script") and not p.get("shots") and not attachments and mode == "create"
            and is_underspecified(text) and is_underspecified(brief))


def is_underspecified(text: str) -> bool:
    """True for a request with no subject, story, product, scene or style (V5.2): what is left after
    removing filler words, durations and aspect ratios has fewer than 2 meaningful characters."""
    rest = _FILLER.sub(" ", text or "")
    rest = re.sub(r"[\W_]+", "", rest)
    return len(rest) < 2


_WIDE = re.compile(r"16\s*[:：]\s*9|横屏|横版|landscape", re.I)
_TALL = re.compile(r"9\s*[:：]\s*16|竖屏|竖版|portrait", re.I)


def aspect_conflict(text: str) -> bool:
    return bool(_WIDE.search(text or "")) and bool(_TALL.search(text or ""))


def run_turn(pid: str, text: str, mode: str = "create", skill: str = "", attachments: list[dict] | None = None) -> None:
    with llm.usage_scope(pid):
        _run_turn(pid, text, mode, skill, attachments)


def _run_turn(pid: str, text: str, mode: str = "create", skill: str = "", attachments: list[dict] | None = None) -> None:
    rt = store.runtime(pid)
    rt.update(running=True, cancel=False)
    runner = Runner(pid)
    runner.gated = True
    runner.turn = sum(1 for e in store.get(pid).get("chat", []) if e.get("role") == "user")
    runner.user_text = text
    run = runs.start(pid, "agent_turn", f"Agent：{text[:30]}", {"mode": mode, "skill": skill})
    status, err = runs.DONE, ""
    try:
        p = store.get(pid)
        history = _trim_history(p.get("llm_messages", []))
        ask_first = must_ask_first(p, text, mode, attachments or [])
        user_msg = {"role": "user", "content": _user_context(p, text, mode, skill, attachments or [])}
        history.append(user_msg)
        repeats: dict = {}          # (tool, target) -> calls this turn: stops edit loops that do not converge
        for _ in range(MAX_STEPS):
            if rt.get("cancel"):
                store.chat_add(pid, {"role": "assistant", "text": "已停止。"})
                break
            px0 = store.get(pid)
            r = llm.chat([{"role": "system", "content": system_for(px0)}] + history, tools=tools_for(px0), temperature=0.5)
            asst = {"role": "assistant", "content": r["content"] or ""}
            if r["tool_calls"]:
                asst["tool_calls"] = [{"id": c["id"], "type": "function",
                                       "function": {"name": c["name"], "arguments": c["arguments"]}} for c in r["tool_calls"]]
            history.append(asst)
            if r["content"].strip():
                store.chat_add(pid, {"role": "assistant", "text": r["content"].strip()})
            if not r["tool_calls"]:
                break
            for c in r["tool_calls"]:
                args, bad_args = _argument_error(c["name"], c["arguments"])
                eid = store.chat_add(pid, {"role": "tool", "name": c["name"], "label": LABELS.get(c["name"], c["name"]),
                                           "args": args, "status": "running", "started": time.time()})
                runner.entry_id = eid
                t0 = time.time()
                try:
                    if rt.get("cancel"):
                        raise pipeline.Cancelled()
                    target = (args.get("shot_id") or args.get("anchor_id") or ",".join(args.get("segment_ids") or [])
                              or ",".join(args.get("shot_ids") or []))
                    key = (c["name"], target)
                    repeats[key] = repeats.get(key, 0) + 1
                    if c["name"] in ("edit_shot", "edit_anchor", "render_segments", "render_shot_videos") and repeats[key] > 2:
                        result = {"error": f"本轮已经对 {target or '同一对象'} 调用了 {repeats[key] - 1} 次 {c['name']}，问题仍未解决。"
                                           "停止重复修改：把剩下的问题和原因告诉用户，问他怎么处理。"}
                    elif ask_first and c["name"] in ASK_FIRST_BLOCKED:
                        result = {"error": "需求里还没有主题或画面，本轮不能开始生产。请直接用 2-3 个简短的问题问用户想拍什么，"
                                           "不要再调用生产工具。"}
                    else:
                        result = {"error": bad_args} if bad_args else getattr(runner, c["name"])(**args)
                    ok = not (isinstance(result, dict) and result.get("error"))
                    store.chat_update(pid, eid, status="done" if ok else "failed", result=result,
                                      elapsed=round(time.time() - t0, 1))
                except pipeline.Cancelled:
                    result = {"error": "用户已取消"}
                    store.chat_update(pid, eid, status="cancelled", result=result)
                except Exception as e:  # noqa: BLE001
                    traceback.print_exc()
                    result = {"error": str(e)[:600]}
                    store.chat_update(pid, eid, status="failed", result=result, elapsed=round(time.time() - t0, 1))
                trace.record(pid, "tool", name=c["name"], raw_arguments=c["arguments"], arguments=args,
                             model=r.get("model", ""), result=result, elapsed=round(time.time() - t0, 1))
                content = json.dumps(result, ensure_ascii=False)
                if len(content) > RESULT_LIMIT:
                    content = (content[:RESULT_LIMIT - 100]
                               + f"……[结果过长已截断：共 {len(content)} 字符，只显示前 {RESULT_LIMIT - 100}；需要完整状态请调用 get_project_state]")
                history.append({"role": "tool", "tool_call_id": c["id"], "content": content})
            with store.edit(pid) as px:
                px["llm_messages"] = history
        else:
            note = f"已达到单轮 {MAX_STEPS} 步上限，本轮到此为止，可能还有步骤没做完。回复「继续」我会接着做。"
            history.append({"role": "assistant", "content": note})
            store.chat_add(pid, {"role": "assistant", "text": note})
        if ask_first and not rt.get("cancel"):
            last = next((m.get("content") or "" for m in reversed(history) if m.get("role") == "assistant"), "")
            if not re.search(r"[?？]", last):          # the turn must end on a question to the user
                en = (store.get(pid).get("settings") or {}).get("language") == "en"
                q = ASK_FIRST_FALLBACK_EN if en else ASK_FIRST_FALLBACK
                history.append({"role": "assistant", "content": q})
                store.chat_add(pid, {"role": "assistant", "text": q})
        with store.edit(pid) as px:
            px["llm_messages"] = history
    except llm.LLMError as e:
        status, err = runs.FAILED, str(e)
        store.chat_add(pid, {"role": "assistant", "text": f"⚠️ {e}", "error": True})
    except Exception as e:  # noqa: BLE001
        status, err = runs.FAILED, str(e)
        traceback.print_exc()
        store.chat_add(pid, {"role": "assistant", "text": f"⚠️ 出错了：{e}", "error": True})
    finally:
        if rt.get("cancel"):
            status = runs.CANCELLED
        runs.finish(pid, run["id"], status, error=err)
        rt.update(running=False, cancel=False)


def start_turn(pid: str, text: str, mode: str = "create", skill: str = "", attachments: list[dict] | None = None) -> bool:
    rt = store.runtime(pid)
    if rt.get("running"):
        return False
    store.chat_add(pid, {"role": "user", "text": text, "mode": mode, "skill": skill, "attachments": attachments or []})
    rt["running"] = True
    threading.Thread(target=run_turn, args=(pid, text, mode, skill, attachments), daemon=True).start()
    return True


def run_action(pid: str, label: str, fn, *args, kind: str = "", params: dict | None = None,
               resume_of: str = "", **kwargs) -> bool:
    """Run a direct UI action (button on a card) in the background, shown in the chat as a tool card.
    Every action is a persistent run (spec §10.1) so it survives a refresh and can be continued."""
    rt = store.runtime(pid)
    if rt.get("running"):
        return False
    rt.update(running=True, cancel=False)
    run = runs.start(pid, kind or "action", label, params or {}, resume_of=resume_of)

    def work():
        runner = Runner(pid)
        eid = store.chat_add(pid, {"role": "tool", "name": "ui_action", "label": label, "status": "running",
                                   "started": time.time(), "run_id": run["id"]})
        runner.entry_id = eid
        t0 = time.time()
        try:
            res = fn(runner, *args, **kwargs)
            store.chat_update(pid, eid, status="done", result=res, elapsed=round(time.time() - t0, 1))
            runs.finish(pid, run["id"], runs.DONE, result=res)
        except pipeline.Cancelled:
            store.chat_update(pid, eid, status="cancelled")
            runs.finish(pid, run["id"], runs.CANCELLED)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            store.chat_update(pid, eid, status="failed", result={"error": str(e)[:500]})
            runs.finish(pid, run["id"], runs.FAILED, error=str(e))
        finally:
            rt.update(running=False, cancel=False)

    threading.Thread(target=work, daemon=True).start()
    return True
