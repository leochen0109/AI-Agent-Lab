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
