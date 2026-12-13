"""V6 (产品优化方案 A3): craft rules distilled from three skills, one block per stage.

Sources (checked 2026-12-12, see ../../THIRD_PARTY_NOTICES.md):
- screenwriting-skills, https://github.com/jtydhr88/screenwriting-skills (MIT, original structure and checklists only):
  sw-workflow, sw-story-structure, sw-scene-craft, sw-dialogue, sw-character-conflict, plus the seven-step "accordion"
  rule from sw-truby-anatomy for short films. Only our own summary of the principles is used; no quoted book text.
- clipshot (skill name cinematic-storyboard-design), https://github.com/TanShilongMario/clipshot (MIT): the text half only,
  i.e. the timecoded shot-table columns, the one-task-per-shot rule, the continuous-move node rule and the camera
  language from references/cinematic-language.md and references/action-cinematography.md. No 3x3 grid, no keyframes.
- happywan-pe, the official HappyWan prompt skill: rules taken from the official HappyWan prompt guide (overview ->
  reference binding -> global setting -> shot design; sound syntax; anti-filler). When the original skill folder is
  installed on Leo's machine, diff it against compose_prompt in app/native.py.

Every block is versioned; the version is written into the project's trace with the stage output.
"""
from __future__ import annotations

import re

CRAFT_VERSION = "craft-v6.1"

# ---------------------------------------------------------------- script (screenwriting-skills)
SCRIPT_CRAFT = """编剧方法（来自 screenwriting-skills 的短片规则，逐条落实，不要复述）：
1. 短片走完七步：主角的缺陷/需求 → 明确具体的欲望 → 对手或阻力 → 计划 → 正面交锋 → 揭示（主角或观众看清真相） → 新的平衡。广告和资讯也要有「问题 → 转折 → 结果」。
2. 起承转合：开场 3-5 秒就进入冲突或悬念（入戏要快，宜近不宜远，不要先交代往事）；承部步步升级；转是高潮，由动作或揭示造成；合要短，有余味。先想好结尾再写。
3. 每一场都有被押上的价值（如信任/怀疑、输/赢），场末必须翻转或加深；没有翻转的场是解说，删掉或把信息并入别处。晚进早出：冲突完全解决前就离场。
4. 动作优于对白：能用可见的动作、道具、表情表达的，不用台词说。每场给人物一件具体的事做，不写「站着说话」「坐着聊天」。
5. 对白：每句台词背后有目的（说服、试探、隐瞒、反击），有潜台词，不要把心里话直白说出（不写「我很难过」「我爱你」式的直给台词）；不要让人物告诉对方双方都已知道的事；台词符合人物身份和口吻，遮住名字也能分辨是谁在说；短句、口语、具体名词。
6. 细节要具体可视（「牙缝里塞着火腿」而不是「他很虚荣」），一个关键道具贯穿全片，每次出现都改变一次局面。
7. 人物克制：短片有名字的人物不超过 4 个，每人一个鲜明的具体特征。
8. 禁用空泛词：不要在动作描述里写「氛围感」「电影感」「有张力」「唯美」「震撼」「高级感」「情绪饱满」这类不能被拍出来的词。"""

# ---------------------------------------------------------------- storyboard (clipshot, text half)
STORYBOARD_CRAFT = """分镜方法（来自 clipshot 电影分镜设计的镜头表规则）：
A. 每个镜头只承担一个主要任务（建立空间、揭示道具、看清反应……）并只写一个事件：action_count 必须是 1。一个镜头里有两个事件就拆成两个镜头；
   同一片段里的相邻镜头由视频模型一次生成，这才是「一次多镜头」，不是把几件事塞进一个镜头。
B. 每个镜头写 start_state（镜头开始时画面里的状态）和 end_state（镜头结束时变成什么样），两者必须不同或由台词推进；写可见的位置、姿态、道具状态。
C. 动作段落按「触发 → 动作 → 反应 → 空间结果」选必要的环节拆镜；景别按观众获知信息的顺序安排，不机械套用远景→中景→特写。插入特写必须有明确任务（动作触点、关键道具、身体反应）。
D. 运镜要改变信息或关系：推=带入发现或压力，拉=揭示代价或孤立，跟=共享方向和速度，固定=让调度在框内发生。复杂运镜写成「起始构图→触发→路径→结束构图」，一个镜头只用一种主要运镜。
E. 连续性：人物出入画方向、视线方向、关键道具在哪只手、站位，在相邻镜头保持一致；越轴要有动机。
F. intent 写这个镜头让观众知道或感受到什么，要落到观众体验（「他第一次发现钥匙不在口袋」），不写「增强氛围」「更有电影感」。
G. 片段转场优先用动作匹配、图形匹配、声音桥、遮挡转场，写在 transition_note 里（可空）。"""

# ---------------------------------------------------------------- segment prompt (happywan-pe rules)
PROMPT_RULES_VERSION = "happywan-pe-guide-2026-12-12"

# filler the HappyWan guide tells us never to write: these say nothing the model can draw
import json as _json
from pathlib import Path as _Path
_vocab = _Path(__file__).resolve().parents[3] / "Shared/slop.json"
SLOP_WORDS = tuple(_json.loads(_vocab.read_text("utf8"))) if _vocab.exists() else ('氛围感', '电影感', '有张力', '张力十足', '唯美', '震撼', '高级感', '情绪饱满', '史诗感', '质感拉满', '充满故事感', '意境深远', '美轮美奂', '大片感')

_SLOP_RE = re.compile("|".join(map(re.escape, SLOP_WORDS)))


def slop_hits(text: str) -> list[str]:
    """Filler words found in a piece of storyboard or prompt text (in order, no repeats)."""
    return list(dict.fromkeys(_SLOP_RE.findall(text or "")))


def ref_line(kind: str) -> str:
    """What a reference image controls and what it must not control (HappyWan guide: 只参考X，不参考Y)."""
    return {
        "character": "只参考长相、发型、体型和服装，不参考背景、光线和姿势",
        "scene": "只参考空间布局、陈设和主色调，不参考其中的人物",
        "prop": "只参考形状、颜色、材质和纹样，不参考摆放位置和背景",
    }.get(kind, "只参考外观")


def strip_slop(text: str) -> str:
    """Remove filler words from text we compose ourselves (never from the user's own lines)."""
    out = _SLOP_RE.sub("", text or "")
    return re.sub(r"[，,]{2,}", "，", out).strip("，, ")


PHYSICS_VERSION = "physics-p0-v1"
RISK_KEYWORDS = {
    "hand_fine": ("系扣", "扣子", "写字", "书写", "穿针", "打结", "弹琴", "捏起", "拧开"),
    "liquid": ("倒水", "倒入", "倾倒", "斟", "滴落", "溅起", "洒出", "搅拌", "注入"),
    "eat_drink": ("吃下", "吃饭", "喝水", "喝下", "喝了", "咬一口", "咀嚼", "吞咽", "啜"),
    "contact": ("握手", "拥抱", "递给", "接过", "搀扶", "牵手", "递向"),
    "fast_motion": ("奔跑", "冲刺", "急转", "跳起", "打斗", "挥拳", "猛然转身"),
    "break_restore": ("碎裂", "破碎", "裂开", "复原", "融化", "燃烧", "熄灭", "变形"),
    "mirror": ("镜子", "镜面", "倒影", "反射"),
    "crowd": ("人群", "人流", "众人", "围观"),
    "soft_material": ("裙摆", "披风", "长发", "面团", "胶水", "黏", "丝带"),
}
RISK_TAGS = frozenset(RISK_KEYWORDS)
RISK_ALIASES = {
    alias: tag for tag, names in {
        "hand_fine": "手部精细操作 精细操作 手部操作",
        "liquid": "液体 液体倾倒 倒水 倾倒 滴落 搅拌",
        "eat_drink": "吃喝 饮食 吃喝入口 进食 吞咽",
        "contact": "接触 肢体接触 递物 交接 握手 拥抱",
        "fast_motion": "快速动作 快速运动 奔跑 快速奔跑 跳跃",
        "break_restore": "碎裂 复原 变形 破碎复原 燃烧 融化",
        "mirror": "镜面 镜面反射 反射 倒影",
        "crowd": "人群 多人同框 群众",
        "soft_material": "柔性材料 软材料 布料 头发 黏体 纸张",
    }.items() for alias in names.split()
}
PHYSICS_CRAFT = """物理与穿帮预防：
1. action 涉及下列风险时先选 risk（最多两个，用数组，多余风险改拍结果），按对应方法改写：
hand_fine 系扣、写字、穿针、捏取等只特写一次接触，或遮挡、出画后切结果。
liquid 倾倒、滴落、搅拌用固定机位连续拍少量液体的起点、接触、停止，液面水平，中途不切。
eat_drink 吃喝停在嘴边之前或切反应，不拍咀嚼吞咽。
contact 握手、拥抱、递物仅一个接触点，硬切交接前后或过肩遮挡。
fast_motion 奔跑、急转、跳跃、打斗放慢，局部跟拍脚步或背影，或硬切起止姿态。
break_restore 碎裂、复原、燃烧、融化、变形只硬切前后状态。
mirror 避免正对镜面、玻璃、水面，反射虚焦或置于边缘。
crowd 五人以上同框时虚化人群，清晰主体最多两人。
soft_material 布料、头发、黏体、透明片、纸张写清运动止点。
2. 写准备→接触→结果与重量反应，如左手先托杯底，右手倾壶，水落杯中，杯身微沉。
3. 等待、换料和形变用同构图硬切省略过程，在 transition_note 说明，镜内不变形。
4. 有 risk 先写 physics 再写动作，列 2-3 条可见约束，每条至多24字，选接触点、支撑重力、速度或材质，至少一句就地否定，如手指不穿过瓶身。无风险填空串和空数组。
5. 材料运动写到止点，如拉起一小段黏丝后断回杯中，不出现长丝。
6. 接触、落稳或放下后可停半秒。
7. 风险动作独占一镜，至少1.5秒，每段最多两镜有风险，多余改插入特写、反应镜头或硬切结果。
8. 每段 layout 用40字以内锁定主体和道具左右方位、手或人物入画侧及主光方向。
9. 用可见动作和道具表达气味、情绪、魔法和时间，不用烟雾、光斑、粒子、发光或自动变形替代。"""
RISK_GENERAL = "物体遵守重力，与支撑面有接触阴影，不漂浮；道具不凭空出现、消失或增殖；人物肢体不穿过物体或彼此"
RISK_TAIL = {
    "hand_fine": "每只手五根手指，指节自然，手不变形",
    "liquid": "液体只在容器内或沿写明的路径流动，液面水平，不穿透容器",
    "eat_drink": "食物和杯沿不穿过嘴唇，嘴部不变形",
    "contact": "交接时只有一个接触点，双方的手不融合、不换手",
    "fast_motion": "动作有惯性和落地缓冲，四肢数量与比例不变",
    "break_restore": "碎片和复原只出现在写明的硬切之后",
    "mirror": "反射与实物动作一致，不出现多余人物",
    "crowd": "背景人物不贴近主体，不与主体融合",
    "soft_material": "布料、头发、黏体在写明的止点停下",
}


TEXT_VERSION = "text-p0-v1"
TEXT_CRAFT = """画面文字控制：
1. 默认无可读字。招牌、包装、纸张、票据、屏幕等非必要字面用浅景深虚焦、手或景物遮挡、背面构图，写入 action，避开正面文字特写。
2. 仅需求、修改指令或剧本明确要求观众读到的原文才可入画。只在对应镜头增加 screen_text 对象，含 text（逐字原文）、position（载体和位置，如盒盖中央）、font（黑体、宋体或无衬线体）。每镜一行，最多8字或16个半角字符，正对镜头、高对比、固定清晰。长句改用原有对白或旁白传达，不删改日期、价格、产品名，不在动作描述里重复字样。
3. 禁止自创招牌、包装文案、字幕、角标、水印和标志。不把对白、旁白、角色名或场景名自动印在画面中。无必读原文时省略 screen_text。"""
TEXT_RULE = ("仅允许本镜明确指定的画面文字，未指定则无可读字；其余字面用虚焦、遮挡或背面构图，"
             "不得自行添加招牌、包装文字、字幕、角标、标志或水印，不生成乱码文字")


def screen_text(value) -> dict:
    if isinstance(value, str):
        value = {"text": value}
    if not isinstance(value, dict) or not isinstance(value.get("text"), str):
        return {}
    text = value["text"].strip()
    if not text or not text.isprintable() or sum(1 if c.isascii() else 2 for c in text) > 16:
        return {}
    position = value.get("position")
    if not isinstance(position, str) or not re.fullmatch(r"[一-鿿A-Za-z0-9 ]{1,20}", position.strip()):
        position = "载体中央"
    font = value.get("font")
    return {"text": text, "position": position.strip(), "font": font if font in ("宋体", "无衬线体") else "黑体"}

ANCHOR_TEXT_CRAFT = """主体设定图文字规则：
- 名称仅供识别，不画姓名、视图标题、说明、字幕、水印或额外标志。visual_prompt 只描述造型，禁止杜撰文案。
- 角色衣服、徽章、胸牌用纯色或几何图案；场景店招、海报、屏幕用无字色块、侧面、遮挡或局部虚焦；道具包装、票据、书页用背面或无字版式。保持主体轮廓和材质清晰。
- 只有需求、修改指令或剧本明确要求可读的字，才在该主体增加 screen_text 对象，含 text（逐字原文，一行最多8个汉字或16个半角字符）、position（如包装正面中央）、font（黑体、宋体或无衬线体）。不要把文字重复写入 visual_prompt，不能缩写或编造数字。其余主体省略此字段。"""

ANCHOR_SURFACES = {
    "character": "服装、徽章和胸牌用纯色或几何纹样，不加姓名和视图标签，各视角图案一致",
    "scene": "店招、路牌、海报和屏幕用无字色块、侧面构图、遮挡或局部虚焦，建筑与空间保持清晰",
    "prop": "包装、标签、票据、书页和屏幕用背面构图或无字版式，保留物件结构与材质细节",
}
ANCHOR_NEGATIVE = "乱码文字，伪文字，错别字，残缺笔画，重复字符，随机字母，额外文案，字幕，水印"


def anchor_text_rule(anchor: dict) -> str:
    field = screen_text(anchor.get("screen_text"))
    rule = "整图无可读文字。"
    if field:
        rule = (f"仅在{field['position']}显示「{field['text']}」，{field['font']}，单行高对比，"
                "笔画完整，逐字准确，不增删。若无法准确呈现则留白。其余区域无字。")
    return ("文字限制：" + rule + "除指定字样外，" + ANCHOR_SURFACES[anchor["type"]]
            + "。主体名称仅供识别，不照抄参考图杂字，不加字幕、水印、角标或乱码。")


def anchor_negative(anchor: dict, style_negative: str) -> str:
    terms = re.split("[,，]", style_negative or "")
    if screen_text(anchor.get("screen_text")):
        terms = [t for t in terms if t.strip().lower() not in {"text", "letters", "文字", "文本", "字母"}]
    else:
        terms.insert(0, "可读文字")
    return "，".join([ANCHOR_NEGATIVE, *(t.strip() for t in terms if t.strip())])
