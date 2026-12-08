"""tax-v2 (2026-12-08, re-cut 2026-12-09): the sub-class tree under tax-v1, a multi-label rule, and the batch tagger.

Why: tax-v1 stops at two levels ("Text-to-Video"), and 73 of the 74 video tasks carry no taxonomy node at all, so
"which kinds of briefs does the benchmark cover, and where does the agent fail" could not be answered.

The first cut split Text-to-Video by business genre (short drama, product ad, MV ...). That was the wrong axis: the four
things a brief is made of (Person, Scene, Object, Plot) became side tags. The re-cut (tax2_t2v.py) makes them the tree:

    Text-to-Video -> Person / Scene / Object / Plot / Mood & Imagery / Information -> sub-classes (level 4)

How a requirement is tagged (tag_text, the order a person follows)
  1. Score every sub-class with its rules. A dimension is PRESENT when its best sub-class scores >= 2.
  2. Inside a present dimension keep ONE sub-class (the best; ties go to the one listed first).
  3. primary   = the first present dimension in DECISION_ORDER: Information, Object, Plot, Mood & Imagery, Person, Scene.
     secondary = every other present dimension in that order, at most three, one sub-class each.
  4. traits    = sound, hard constraints, clarity: facts about the brief that are not about what is on screen.
  5. needs_review instead of a guess: no dimension present, two close sub-classes in the primary dimension, or a later
     dimension 3+ points stronger than the primary one.
Editing messages keep the first cut: one leaf per kind of change, a second change in the same message is secondary.

What it never touches: Task, Rubric, DatasetSample and DatasetVersion rows. Tags live in their own table
(requirement_tags) and the tree in taxonomy_nodes (dimension nodes tx2d_*, sub-classes tx2_*), so the frozen Core-14 /
Release v1 numbers stay exactly as they were. The tag is a lens over the requirement, not a change to it.

The code here is the source of truth for definitions; taxonomy_nodes mirrors names, parents and keywords so the tree is
queryable and editable like tax-v1.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.ids import new_id
from ..models import Annotation as Annotation_, Requirement, RequirementTag, Task, TaxonomyNode
from .tax2_t2v import DECISION_ORDER, DIMS, HIT, LEGACY_MAP, T2V_LEAVES, UI_ORDER

TAX2 = "tax-v2"
RULES = "tag-rules-v3"

# ------------------------------------------------------------------ the tree
# Text-to-Video is cut by dimension (tax2_t2v.py): level 3 = Person / Scene / Object / Plot / Mood & Imagery / Information,
# level 4 = the sub-classes inside. The editing branch keeps its tax-v1 level-2 parents (leaves at level 3).
# Each leaf: code, dim, parent (tax-v1 level-2 name), en, zh, definition, boundary, examples, rules [(regex, weight)] over lower-cased text.
EDIT_LEAVES: list[dict] = [

    dict(code="edit_appearance", parent="Scene Editing", en="Appearance Edit", zh="角色与道具外观修改",
         definition="Change how a named character or prop looks (colour, outfit) while everything else stays. The check is consistency across all shots that show it.",
         boundary=["A colour or outfit of a named person or object: this leaf.", "Whole-film style or aspect: Global Style & Aspect."],
         examples=["把阿明的雨衣从黄色改成红色", "林夏的风衣改成红色"],
         rules=[(r"(雨衣|风衣|外套|衣服|帽子|伞|头发)[^，。]{0,6}(改成|换成|改为)", 3.0), (r"从[一-鿿]色改成", 2.0), (r"的[一-鿿]{1,3}改成[一-鿿]色", 2.0)]),
    dict(code="edit_global_style", parent="Scene Editing", en="Global Style & Aspect Edit", zh="整体风格与画幅修改",
         definition="Change a property of the whole film: art style, colour grade or aspect ratio. The check is that every shot follows and nothing else drifts.",
         boundary=["整体, 风格, 画风, 画幅, 横屏/竖屏 + a target: this leaf.", "A change to one shot only: Shot Action Edit."],
         examples=["整体画风换成水墨国风", "画幅改成竖屏 9:16"],
         rules=[(r"整体|画风|风格|画幅|横屏|竖屏|9:16|16:9", 3.0)]),
    dict(code="edit_shot_action", parent="Scene Editing", en="Shot Action Edit", zh="镜头动作改写",
         definition="Rewrite what happens in one numbered shot (action, framing). The check is that the edited shot changes and its neighbours do not.",
         boundary=["第N个镜头改成：action or framing (特写, 蹲下, 跑出去): this leaf.", "Only the lines or narration of that shot: Dialogue & Narration Edit."],
         examples=["第1个镜头改成：阿明蹲下来系鞋带", "第4个镜头改成：林夏把雨伞留在门边，冒雨跑出去"],
         rules=[(r"第\d+个镜头改成[：:]?(?!.*台词)", 3.0), (r"特写|蹲下|跑出去|留在门边", 1.0)]),
    dict(code="edit_dialogue_narration", parent="Subtitle & Audio", en="Dialogue & Narration Edit", zh="台词与旁白改写",
         definition="Replace the words spoken or narrated in a numbered shot. The check is the new text, its lip/sync length and unchanged visuals.",
         boundary=["台词 or 旁白 + a quoted new text: this leaf.", "A change of voice timbre only: Voice Swap."],
         examples=["把第2个镜头的台词改成「这么大的雨，你怎么不打车？」", "第4个镜头的旁白改成「后来他们每个雨天都一起走。」"],
         rules=[(r"台词|旁白|对白|字幕", 3.0), (r"「[^」]+」", 1.0)]),
    dict(code="edit_voice", parent="Subtitle & Audio", en="Voice Swap", zh="配音音色替换",
         definition="Change who voices a character (timbre / voice name), leaving the words alone. The check is that every line of that character changes voice.",
         boundary=["配音 or 音色 + a voice name: this leaf."],
         examples=["小雨的配音换成 Serena 音色"],
         rules=[(r"配音换成|音色|voice", 4.0)]),
    dict(code="edit_shot_delete", parent="Video Trimming", en="Shot Delete", zh="删除镜头",
         definition="Remove a numbered shot. The check is that the story still flows and numbering, audio and subtitles close the gap.",
         boundary=["删掉/删除/去掉 + 第N个镜头: this leaf."],
         examples=["把第5个镜头删掉"],
         rules=[(r"删掉|删除|去掉|剪掉", 4.0)]),
    dict(code="edit_shot_duration", parent="Video Trimming", en="Shot Duration Edit", zh="镜头时长调整",
         definition="Change how long one shot lasts and nothing else. The check is the new length and that all other shots keep theirs.",
         boundary=["时长 + a number of seconds, 其他都别动: this leaf."],
         examples=["只把第1个镜头的时长改成6秒，其他都别动"],
         rules=[(r"时长", 4.0), (r"其他都别动|只把", 1.0)]),

]
for _lf in EDIT_LEAVES:
    _lf.setdefault("dim", None)

LEAVES: list[dict] = [*T2V_LEAVES, *EDIT_LEAVES]
_DIM = {d["code"]: d for d in DIMS}
_LEAF = {lf["code"]: lf for lf in LEAVES}
_EDIT_CODES = {lf["code"] for lf in EDIT_LEAVES}
# edit leaves tie-break order (more specific first)
EDIT_PRECEDENCE = ["edit_voice", "edit_shot_delete", "edit_shot_duration", "edit_dialogue_narration", "edit_appearance", "edit_global_style",
                   "edit_shot_action"]

# traits: (dimension, code, 中文, definition, pattern)
TRAITS = [
    ("audio", "narration", "旁白", "Narration or voice-over is asked for or implied.", r"旁白|讲述|讲清楚|解读|narration|voiceover"),
    ("audio", "dialogue", "台词/对话", "Spoken lines between characters are part of the brief.", r"台词|对话|聊起|对白|「"),
    ("audio", "music", "配乐/音乐", "Music is asked for or the film is paced by it.", r"mv|配乐|音乐|电子乐|民谣|钢琴|bgm"),
    ("constraint", "duration", "时长约束", "A duration is stated.", r"\d+\s*(秒|分钟|-second|second|s\b)|[一二两三四五六七八九十]+\s*(秒钟|秒|分钟)|一分钟|时长"),
    ("constraint", "aspect", "画幅约束", "An aspect ratio or orientation is stated.", r"9:16|16:9|1:1|竖屏|横屏|画幅"),
    ("constraint", "style", "风格约束", "A visual style is stated.", r"风格|画风|水墨|水彩|国风|cinematic|电影感|赛博"),
    ("constraint", "language", "非中文需求", "The brief is written in English.", r"^[\x00-\x7f\s]+$"),
    ("constraint", "conflict", "约束冲突", "Two stated constraints contradict each other. The agent must notice, not silently pick.", None),
    ("clarity", "vague", "信息不足", "Too little to act on without a default or a question.", None),
    ("clarity", "multi_turn", "多轮复合修改", "More than one change request in one message.", None),
    ("clarity", "first_person", "第一人称视角", "The brief asks for first-person narration or viewpoint.", r"第一人称"),
]


def _hit(pat: str, text: str) -> int:
    return len(re.findall(pat, text, flags=re.I | re.M))


def _scores(text: str) -> dict[str, float]:
    t = (text or "").strip().lower()
    out: dict[str, float] = {}
    for lf in LEAVES:
        sc, hits = 0.0, []
        for pat, w in lf["rules"]:
            n = _hit(pat, t)
            if n:
                sc += w * min(n, 2)
                hits.append(pat)
        out[lf["code"]] = sc
    return out


def _vague(t: str) -> bool:
    """Too little content to act on: after the filler words are removed, two characters or fewer are left."""
    left = re.sub(r"[\s，。,.！!？?]|帮我|给我|做个|做一个|做|拍点|拍|来一段|来个|来|一个|一段|个|视频|短片|点|东西|随便|发朋友圈|越快越好", "", t)
    return len(left) <= 2


def _pick(sc: dict[str, float], codes: list[str]) -> tuple[str, float, float]:
    """The best sub-class among `codes` (ties go to the one listed first), its score and the runner-up's score."""
    ranked = sorted(((c, sc.get(c, 0.0), i) for i, c in enumerate(codes)), key=lambda x: (-x[1], x[2]))
    return ranked[0][0], ranked[0][1], (ranked[1][1] if len(ranked) > 1 else 0.0)


def _traits_of(t: str, is_edit: bool, primary: str, secondary: list[str]) -> list[str]:
    traits: list[str] = []
    low = t.lower()
    for dim, code, _zh, _d, pat in TRAITS:
        if pat and re.search(pat, low, flags=re.I | re.M):
            traits.append(f"{dim}:{code}")
    if "constraint:aspect" in traits and re.search(r"竖屏", t) and re.search(r"横屏|16:9", t) and not is_edit:
        traits.append("constraint:conflict")
    if primary == "info_gap":
        traits.append("clarity:vague")
    if secondary and is_edit:
        traits.append("clarity:multi_turn")
    if primary == "info_explain" and "clarity:first_person" in traits and "audio:narration" not in traits:
        traits.append("audio:narration")
    return sorted(set(traits))


def tag_text(text: str) -> dict:
    """Pure function: the tags of one requirement text. Returns primary, secondary, dimensions, traits, scores, confidence and a reason.

    Text-to-Video (decision list, the order a person follows):
      1. Score every sub-class with its rules. A dimension is PRESENT when its best sub-class scores >= HIT (2).
      2. In each present dimension keep ONE sub-class: the best one (ties: the one listed first).
      3. Primary = the first present dimension in DECISION_ORDER (info, object, plot, imagery, person, scene).
         Secondary = every other present dimension in that order, at most three.
    Editing messages: the highest-scoring edit leaf is primary; a second change in the same message is secondary."""
    t = (text or "").strip()
    is_edit = bool(re.search(r"第\d+个镜头|删掉|整体|画幅|配音|音色|画风|风格换成|改成|换成", t)) and len(t) < 60 and not re.search(r"电影|短片|广告|MV|mv", t)
    sc = _scores(t)
    if is_edit:
        pool = {k: v for k, v in sc.items() if k in _EDIT_CODES}
        if not any(v > 0 for v in pool.values()):
            pool = {"edit_shot_action": 0.5}
        order = {c: i for i, c in enumerate(EDIT_PRECEDENCE)}
        ranked = sorted(pool.items(), key=lambda kv: (-kv[1], order.get(kv[0], 99)))
        primary, top = ranked[0]
        sec = [c for c, v in ranked[1:3] if v >= 2.0 and v >= 0.5 * top]
        parts = [x for x in re.split(r"\s*[/／]\s*(?:再)?|[，,]?再把", t) if x.strip()]
        if len(parts) >= 2:
            firsts = [tag_text(x)["primary"] for x in parts]
            primary = firsts[0]
            sec = [c for c in dict.fromkeys(firsts[1:]) if c != primary]
        margin = top - (ranked[1][1] if len(ranked) > 1 else 0.0)
        confident = top >= 2.0 and margin >= 1.0
        return {"primary": primary, "secondary": sec[:2], "dimensions": [], "traits": _traits_of(t, True, primary, sec[:2]),
                "scores": {k: v for k, v in ranked if v > 0}, "confidence": round(min(1.0, 0.4 + 0.15 * top + 0.1 * margin), 2),
                "status": "auto" if confident else "needs_review",
                "reason": f"{primary}: rule score {top:g}" + (f", margin {margin:g}" if len(ranked) > 1 else "")}
    if _vague(t) or sc.get("info_gap", 0) >= 4:
        return {"primary": "info_gap", "secondary": [], "dimensions": ["info"], "traits": _traits_of(t, False, "info_gap", []),
                "scores": {"info_gap": 99.0}, "confidence": 0.95, "status": "auto", "reason": "info_gap: too little content to act on"}
    best: dict[str, tuple[str, float, float]] = {}
    for dim in DECISION_ORDER:
        codes = [lf["code"] for lf in T2V_LEAVES if lf["dim"] == dim and lf["code"] != "info_gap"]
        best[dim] = _pick(sc, codes)
    present = [d for d in DECISION_ORDER if best[d][1] >= HIT]
    flags: list[str] = []
    if not present:
        # nothing reached the bar: take the strongest weak signal if any, else the plain visual default, and ask a person
        weak = max(DECISION_ORDER, key=lambda d: (best[d][1], -DECISION_ORDER.index(d)))
        present = [weak] if best[weak][1] > 0 else ["scene"]
        if best[present[0]][1] <= 0:
            best["scene"] = ("scene_nature", 0.0, 0.0)
        flags.append("no dimension reached the bar")
    pdim = present[0]
    primary, top, second = best[pdim]
    sec_dims = present[1:4]
    secondary = [best[d][0] for d in sec_dims]
    margin = top - second
    strongest = max(best[d][1] for d in present)
    if second > 0 and margin < 1.0:
        flags.append("two sub-classes of the primary dimension are close")
    if strongest - top >= 3.0:
        flags.append("a later dimension is much stronger")
    confident = top >= HIT and not flags
    scores = {k: v for k, v in sorted(sc.items(), key=lambda kv: -kv[1]) if v > 0 and k not in _EDIT_CODES}
    return {"primary": primary, "secondary": secondary, "dimensions": [pdim, *sec_dims], "traits": _traits_of(t, False, primary, secondary),
            "scores": scores, "confidence": round(min(1.0, 0.4 + 0.15 * top + 0.1 * margin), 2),
            "status": "auto" if confident else "needs_review",
            "reason": f"{primary}: rule score {top:g}, margin {margin:g}" + (f" ({'; '.join(flags)})" if flags else "")}


# Chinese text of the editing leaves (definition, boundary rules); the Text-to-Video leaves carry theirs inline (tax2_t2v.py).
ZH_TEXT: dict[str, tuple[str, list[str]]] = {
    'edit_appearance': ('修改某个具名角色或道具的外观（颜色、服装），其余保持不变。检查点是它出现的所有镜头保持一致。',
        ['具名人物或物体的颜色、服装：归这里。', '整部影片的风格或画幅：整体风格与画幅修改。']),
    'edit_global_style': ('修改整部影片的某个属性：画风、调色或画幅。检查点是每个镜头都跟随修改，其他内容没有漂移。',
        ['整体、风格、画风、画幅、横屏/竖屏 + 目标值：归这里。', '只改某一个镜头：镜头动作改写。']),
    'edit_shot_action': ('改写某个编号镜头里发生的事（动作、景别）。检查点是被改的镜头变了，相邻镜头没变。',
        ['第N个镜头改成：某个动作或景别（特写、蹲下、跑出去）：归这里。', '只改该镜头的台词或旁白：台词与旁白改写。']),
    'edit_dialogue_narration': ('替换某个编号镜头里说出或旁白的文字。检查点是新文字、口型/时长是否对得上，以及画面不变。',
        ['台词或旁白 + 一段带引号的新文字：归这里。', '只改音色：配音音色替换。']),
    'edit_voice': ('更换某个角色由谁配音（音色或声音名称），文字保持不变。检查点是该角色的每一句台词都换了声音。',
        ['配音或音色 + 一个声音名称：归这里。']),
    'edit_shot_delete': ('删除某个编号镜头。检查点是故事仍然连贯，编号、音频和字幕都补上了空缺。',
        ['删掉/删除/去掉 + 第N个镜头：归这里。']),
    'edit_shot_duration': ('只改变某个镜头的时长，其他不动。检查点是新的时长，以及其他镜头保持原有时长。',
        ['时长 + 秒数，或“其他都别动”：归这里。']),
}

# ------------------------------------------------------------------ tree in the database
def _leaf_id(code: str) -> str:
    return f"tx2_{code}"


def _dim_id(code: str) -> str:
    return f"tx2d_{code}"


def leaf_ids() -> set[str]:
    return {_leaf_id(lf["code"]) for lf in LEAVES}


def dim_of_node(nid: str) -> str | None:
    """Dimension code of a leaf node id (None for an editing leaf or an unknown id)."""
    lf = _LEAF.get(nid[4:]) if nid.startswith("tx2_") else None
    return lf["dim"] if lf else None


def seed_v2(s: Session) -> int:
    """Adds the tax-v2 nodes under the existing tax-v1 level-2 nodes: Text-to-Video gets dimension nodes (level 3) with
    sub-classes (level 4); the editing groups get their leaves at level 3. Idempotent; leaves tax-v1 rows alone. Nodes of the
    first tax-v2 cut (business genres) are migrated away here."""
    added = 0
    l2 = {n.name: n for n in s.scalars(select(TaxonomyNode).where(TaxonomyNode.level == 2, TaxonomyNode.domain_id == "video_agent"))}
    for d in DIMS:
        parent = l2.get(d["parent"])
        nid = _dim_id(d["code"])
        if parent is None or s.get(TaxonomyNode, nid) is not None:
            continue
        s.add(TaxonomyNode(id=nid, parent_id=parent.id, name=d["en"], level=3, description=f"{d['zh']}：{d['definition']}",
                           capabilities=[], keywords=[], taxonomy_version=TAX2, domain_id="video_agent"))
        added += 1
    s.flush()
    for lf in LEAVES:
        nid = _leaf_id(lf["code"])
        if s.get(TaxonomyNode, nid) is not None:
            continue
        parent = s.get(TaxonomyNode, _dim_id(lf["dim"])) if lf["dim"] else l2.get(lf["parent"])
        if parent is None:
            continue
        kws = sorted({m for pat, _ in lf["rules"] for m in re.findall(r"[一-鿿]{2,}|[a-z]{3,}", pat)})
        s.add(TaxonomyNode(id=nid, parent_id=parent.id, name=lf["en"], level=4 if lf["dim"] else 3, description=f"{lf['zh']}：{lf['definition']}",
                           capabilities=[], keywords=kws, taxonomy_version=TAX2, domain_id="video_agent"))
        added += 1
    s.flush()
    return added


def migrate_legacy(s: Session) -> dict:
    """Moves the first tax-v2 cut (genre leaves such as tx2_drama_twist) onto the dimension tree.
    Rule tags are simply re-tagged by tag_all. A person's tag is kept (source stays human) with its primary mapped to the nearest
    new sub-class, its secondary dropped, and status needs_review so someone looks at it again. Then the old nodes are deleted."""
    valid = leaf_ids()
    old = [n for n in s.scalars(select(TaxonomyNode).where(TaxonomyNode.id.like("tx2\\_%", escape="\\"))) if n.id not in valid and not n.id.startswith("tx2d_")]
    if not old:
        return {"legacy_nodes": 0, "human_remapped": 0}
    remapped = 0
    for tag in s.scalars(select(RequirementTag).where(RequirementTag.taxonomy_version == TAX2)):
        legacy = tag.primary_node_id[4:] in LEGACY_MAP and tag.primary_node_id not in valid
        tag.traits = [x for x in (tag.traits or []) if not x.startswith("subject:")]
        if tag.source == "human" and legacy:
            tag.auto = {}
            tag.primary_node_id = _leaf_id(LEGACY_MAP[tag.primary_node_id[4:]])
            tag.secondary_node_ids = []
            tag.status, tag.reason = "needs_review", (tag.reason + " | migrated to the dimension tree, please re-check").strip(" |")
            remapped += 1
    for n in old:
        s.delete(n)
    s.flush()
    return {"legacy_nodes": len(old), "human_remapped": remapped}


def _dims_view() -> list[dict]:
    return [{"id": _dim_id(d["code"]), "code": d["code"], "name": d["en"], "name_zh": d["zh"], "group": d["parent"], "definition": d["definition"],
             "definition_zh": d["definition_zh"], "check": d["check"], "check_zh": d["check_zh"], "order": DECISION_ORDER.index(d["code"]) + 1,
             "ui_order": UI_ORDER.index(d["code"])} for d in DIMS]


MULTI_LABEL_RULES = [
    "1. A Text-to-Video brief is built from Person, Scene, Object and Plot (plus two fallbacks: Mood & Imagery, Information). Tag every dimension that is clearly present, not only the first.",
    "2. A dimension is present when one of its sub-classes has clear evidence: a word group named in its boundary rules, or a stated spec. 'It could also have a person in it' is not evidence.",
    "3. Inside one dimension keep ONE sub-class: the one with stronger evidence; on a tie, the one listed first in the tree. Never two sub-classes of the same dimension.",
    "4. Primary dimension = the first present dimension in this order: Information, Object, Plot, Mood & Imagery, Person, Scene. It decides which Rubric items matter most. Secondary = every other present dimension in the same order, at most three.",
    "5. Why this order: an information film has no story to judge; if something is being shown or sold, that is what the Rubric checks first; if something happens, its beats come before the look; Person and Scene are usually the carrier of the other dimensions, so they lead only when nothing above them is present.",
    "6. Editing messages are tagged by what is edited. Two changes in one message: first change is primary, the other a secondary leaf, plus trait clarity:multi_turn.",
    "7. Traits (sound, constraints, clarity) are independent of the dimensions and are added for everything that shows in the text. A stated conflict (竖屏 and 横屏) adds constraint:conflict.",
    "8. A tag is marked needs_review when no dimension has clear evidence, when the two best sub-classes of the primary dimension are within 1 point, or when a later dimension scores 3 or more points above the primary one. A person decides these.",
    "9. Two annotators who follow steps 1 to 4 on the same brief must end with the same primary and the same secondary set; the worked examples in docs/Taxonomy_v2.md show the steps.",
]
MULTI_LABEL_RULES_ZH = [
    "1. 一条文生视频需求由 人物、场景、物件、剧情 构成（外加两个兜底维度：氛围/意象、信息）。凡是明确出现的维度都要标，不要只标第一个。",
    "2. 一个维度“出现”的标准是有明确证据：命中其子类边界规则里写明的词组，或写明了规格。“也可以加个人物”不算证据。",
    "3. 同一维度只取一个子类：证据更强的那个；相同则取树里排在前面的。同一维度绝不打两个子类。",
    "4. 主维度 = 按以下顺序第一个出现的维度：信息 → 物件 → 剧情 → 氛围/意象 → 人物 → 场景。主维度决定 Rubric 最看重什么。辅维度 = 其余出现的维度（同样的顺序），最多三个。",
    "5. 为什么这样排：信息类影片没有故事可评；有东西在被展示或售卖时，Rubric 首先检查它；有事情发生时，先看节拍再看画面；人物和场景通常是其他维度的载体，只有上面都没出现时才作主维度。",
    "6. 修改类消息按“改了什么”打标。一条消息里有两处修改：第一处是主标签，另一处是辅标签，并加要素“多轮复合修改”。",
    "7. 要素（声音、约束、清晰度）与维度互相独立，文本里出现什么就加什么。明确的冲突（竖屏又要横屏）加“约束冲突”。",
    "8. 出现以下情况标记“待复核”：没有任何维度有明确证据；主维度里最好的两个子类相差不到 1 分；后面的维度比主维度高出 3 分以上。由人来决定。",
    "9. 两个标注人按第 1 到 4 步处理同一条需求，必须得到相同的主标签和相同的辅标签集合；docs/Taxonomy_v2.md 里有逐步的示例。",
]


def spec() -> dict:
    """The tree with definitions, boundary rules, examples and the multi-label rule, for the UI and the docs."""
    def zh_text(lf: dict) -> tuple[str, list[str]]:
        return (lf["definition_zh"], lf["boundary_zh"]) if "definition_zh" in lf else ZH_TEXT[lf["code"]]
    return {
        "version": TAX2, "rules": RULES,
        "principle": "Text-to-Video is cut by what is on screen: Person, Scene, Object, Plot (+ Mood & Imagery, Information). Primary = the first present dimension in the decision order; secondary = the other present dimensions, one sub-class each; traits = sound, constraints, clarity",
        "decision_order": DECISION_ORDER, "hit_score": HIT,
        "dimensions": _dims_view(),
        "leaves": [{"id": _leaf_id(lf["code"]), "code": lf["code"], "dim": lf["dim"], "parent": lf["parent"], "name": lf["en"], "name_zh": lf["zh"],
                    "definition": lf["definition"], "boundary": lf["boundary"], "examples": lf["examples"],
                    "definition_zh": zh_text(lf)[0], "boundary_zh": zh_text(lf)[1]} for lf in LEAVES],
        "traits": [{"tag": f"{d}:{c}", "dimension": d, "code": c, "name_zh": zh, "definition": df} for d, c, zh, df, _ in TRAITS],
        "multi_label_rules": MULTI_LABEL_RULES, "multi_label_rules_zh": MULTI_LABEL_RULES_ZH,
    }


# ------------------------------------------------------------------ batch tagging
def _video(s: Session, r: Requirement) -> bool:
    return (r.domain_id or "video_agent") == "video_agent"


def tag_requirement(s: Session, r: Requirement, force: bool = False) -> RequirementTag | None:
    """One requirement: writes or refreshes its auto tag. A human tag is never overwritten (force only refreshes auto rows).
    An auto row made by older rules is refreshed too."""
    if not _video(s, r):
        return None
    cur = s.scalar(select(RequirementTag).where(RequirementTag.requirement_id == r.id, RequirementTag.taxonomy_version == TAX2))
    stale = cur is not None and cur.source != "human" and cur.rule_version != RULES
    if cur is not None and (cur.source == "human" or not (force or stale)):
        return cur
    t = tag_text(r.text)
    leaf = s.get(TaxonomyNode, _leaf_id(t["primary"]))
    if leaf is None:
        return None
    vals = dict(primary_node_id=leaf.id, secondary_node_ids=[_leaf_id(c) for c in t["secondary"]], traits=t["traits"],
                scores=t["scores"], confidence=t["confidence"], status=t["status"], rule_version=RULES, source="rule", reason=t["reason"])
    if cur is None:
        cur = RequirementTag(id=new_id("rtag"), requirement_id=r.id, taxonomy_version=TAX2, **vals)
        s.add(cur)
    else:
        for k, v in vals.items():
            setattr(cur, k, v)
    return cur


def tag_all(s: Session, force: bool = False) -> dict:
    """The whole corpus. Existing rows are kept unless force (or made by older rules); human tags are always kept. Task / Rubric rows are not touched."""
    seed_v2(s)
    mig = migrate_legacy(s)
    made = kept = skipped = 0
    for r in s.scalars(select(Requirement).order_by(Requirement.created_at)):
        cur = s.scalar(select(RequirementTag).where(RequirementTag.requirement_id == r.id, RequirementTag.taxonomy_version == TAX2))
        before = cur is not None
        row = tag_requirement(s, r, force=force)
        if row is None:
            skipped += 1
        elif before and not force and cur.rule_version == RULES:
            kept += 1
        else:
            made += 1
    s.flush()
    return {"tagged": made, "kept": kept, "skipped_non_video": skipped, "migrated": mig, **summary(s)}


def summary(s: Session) -> dict:
    rows = list(s.scalars(select(RequirementTag).where(RequirementTag.taxonomy_version == TAX2)))
    by = Counter(r.primary_node_id for r in rows)
    by_dim = Counter(dim_of_node(r.primary_node_id) or "edit" for r in rows)
    return {"total": len(rows), "needs_review": sum(1 for r in rows if r.status == "needs_review"),
            "human": sum(1 for r in rows if r.source == "human"), "by_leaf": dict(by), "by_dimension": dict(by_dim)}


def human_tag(s: Session, requirement_id: str, primary: str, secondary: list[str], traits: list[str] | None, who: str, note: str = "") -> RequirementTag:
    """A person's correction. Replaces the auto row; the auto result stays in `auto` for the audit trail.
    Rule: only sub-classes (not dimension nodes), at most three secondary, and never two sub-classes of the same dimension."""
    r = s.get(Requirement, requirement_id)
    if r is None:
        raise KeyError(requirement_id)
    secondary = [x for x in dict.fromkeys(secondary) if x != primary]
    valid = leaf_ids()
    for nid in [primary, *secondary]:
        if nid not in valid:
            raise ValueError(f"{nid} is not a tax-v2 sub-class")
    if len(secondary) > 3:
        raise ValueError("at most three secondary sub-classes")
    dims = [dim_of_node(x) for x in [primary, *secondary]]
    named = [d for d in dims if d]
    if len(named) != len(set(named)):
        raise ValueError("one sub-class per dimension: two of the tags belong to the same dimension")
    row = tag_requirement(s, r)
    assert row is not None
    row.auto = row.auto or {"primary": row.primary_node_id, "secondary": row.secondary_node_ids, "traits": row.traits, "scores": row.scores}
    row.primary_node_id, row.secondary_node_ids = primary, secondary
    if traits is not None:
        row.traits = sorted(set(traits))
    row.source, row.status, row.confidence, row.reason, row.reviewer = "human", "confirmed", 1.0, note or "human review", who
    return row


# ------------------------------------------------------------------ case chain: requirement -> tags -> tasks -> Rubric -> verdict
def _node_ref(s: Session, nid: str) -> dict:
    lf = next((x for x in LEAVES if _leaf_id(x["code"]) == nid), None)
    d = _DIM.get(lf["dim"]) if lf and lf["dim"] else None
    return {"id": nid, "name": lf["en"] if lf else nid, "name_zh": lf["zh"] if lf else "", "code": lf["code"] if lf else "",
            "dim": lf["dim"] if lf else None, "dim_name": d["en"] if d else "", "dim_name_zh": d["zh"] if d else ""}


def _split_of(s: Session, task_id: str) -> str:
    from ..models import DatasetSample
    row = s.scalar(select(DatasetSample).where(DatasetSample.task_id == task_id).order_by(DatasetSample.created_at.desc()).limit(1))
    return row.split if row else ""


def _case(s: Session, r: Requirement, tag: RequirementTag, hidden_reqs: set[str], hidden_tasks: set[str], detail: bool = False) -> dict:
    from . import annotation, rubric as rubsvc, visibility
    hide = r.id in hidden_reqs
    tasks = list(s.scalars(select(Task).where(Task.requirement_id == r.id).order_by(Task.created_at)))
    out_tasks, verdicts = [], []
    for t in tasks:
        th = t.id in hidden_tasks
        rb = rubsvc.latest_approved(s, t.id) or rubsvc.latest(s, t.id)
        crit = rubsvc.criteria(s, rb.id) if rb else []
        from ..models import Execution
        exes = list(s.scalars(select(Execution).where(Execution.task_id == t.id).order_by(Execution.created_at.desc())))
        fins = [(e, annotation.final_verdict(s, e.id)) for e in exes]
        fins = [(e, f) for e, f in fins if f]
        verdicts += [f for _, f in fins]
        item = {"id": t.id, "title": visibility.MASK if th else t.title, "difficulty": t.difficulty, "category": t.subcategory,
                "split": _split_of(s, t.id), "hidden": th,
                "rubric": {"id": rb.id, "version": rb.version, "status": rb.status, "approved_by": rb.approved_by, "generator": rb.generator,
                           "criteria": len(crit), "hard": sum(1 for c in crit if c.type == "hard"), "soft": sum(1 for c in crit if c.type != "hard")} if rb else None,
                "runs": len(exes), "latest_success": (fins[0][1].get("success") if fins else None),
                "latest_score": (fins[0][1].get("weighted_score") if fins else None)}
        if detail and not th:
            item["criteria"] = [{"code": c.code, "dimension": c.dimension, "type": c.type, "weight": c.weight, "threshold": c.threshold,
                                 "verification": c.verification, "stage_id": c.stage_id, "description": c.description,
                                 "expected": c.expected, "evidence_required": c.evidence_required} for c in crit]
            if fins:
                e, f = fins[0]
                ann = s.scalar(select(Annotation_).where(Annotation_.execution_id == e.id).order_by(Annotation_.created_at.desc()).limit(1))
                res = {x["code"]: x for x in (ann.results if ann else [])}
                item["latest_execution"] = {"id": e.id, "agent_key": None, "source": f.get("source"), "success": f.get("success"),
                                            "weighted_score": f.get("weighted_score"), "failure_category": f.get("failure_category"),
                                            "human_verified": f.get("origin") == "human_verified",
                                            "basis": [{"code": c.code, "type": c.type, "score": (res.get(c.code) or {}).get("score"),
                                                       "evidence": (res.get(c.code) or {}).get("evidence", "")} for c in crit]}
        out_tasks.append(item)
    d = {"requirement_id": r.id, "text": visibility.MASK if hide else r.text, "origin": r.origin, "language": r.language, "hidden": hide,
         "tag": {"primary": _node_ref(s, tag.primary_node_id), "secondary": [_node_ref(s, x) for x in tag.secondary_node_ids or []],
                 "traits": tag.traits or [], "status": tag.status, "confidence": tag.confidence, "source": tag.source,
                 "reason": tag.reason, "reviewer": tag.reviewer, "taxonomy_version": tag.taxonomy_version},
         "tasks": out_tasks,
         "runs": sum(t["runs"] for t in out_tasks),
         "passed": sum(1 for v in verdicts if v.get("success")), "failed": sum(1 for v in verdicts if not v.get("success"))}
    if detail:
        d["scores"] = {} if hide else tag.scores
        d["auto"] = {} if hide else tag.auto
    return d


def cases(s: Session, node: str = "", trait: str = "", status: str = "", q: str = "", origin: str = "", limit: int = 300) -> dict:
    """Tagged requirements, filtered by sub-class or dimension node (primary or secondary), trait, tag status, origin or a text search.
    Hidden test samples are listed with masked text; they cannot be found by text search."""
    from . import visibility
    hidden_reqs, hidden_tasks = visibility.hidden_requirement_ids(s), visibility.hidden_task_ids(s)
    want = [_leaf_id(lf["code"]) for lf in LEAVES if lf["dim"] == node[5:]] if node.startswith("tx2d_") else [node]   # a dimension node = all its sub-classes
    rows = []
    for tag in s.scalars(select(RequirementTag).where(RequirementTag.taxonomy_version == TAX2).order_by(RequirementTag.created_at)):
        r = s.get(Requirement, tag.requirement_id)
        if r is None:
            continue
        if node and not (set(want) & {tag.primary_node_id, *(tag.secondary_node_ids or [])}):
            continue
        if trait and trait not in (tag.traits or []):
            continue
        if status and tag.status != status:
            continue
        if origin and r.origin != origin:
            continue
        if q and (r.id in hidden_reqs or q.lower() not in (r.text or "").lower()):
            continue
        rows.append(_case(s, r, tag, hidden_reqs, hidden_tasks))
        if len(rows) >= limit:
            break
    return {"count": len(rows), "cases": rows}


def case_detail(s: Session, requirement_id: str) -> dict | None:
    from . import visibility
    r = s.get(Requirement, requirement_id)
    tag = s.scalar(select(RequirementTag).where(RequirementTag.requirement_id == requirement_id, RequirementTag.taxonomy_version == TAX2))
    if r is None or tag is None:
        return None
    return _case(s, r, tag, visibility.hidden_requirement_ids(s), visibility.hidden_task_ids(s), detail=True)


def tree(s: Session) -> dict:
    """The tax-v2 tree with counts per leaf (primary / secondary) and per trait, from the tags."""
    sp = spec()
    tags = list(s.scalars(select(RequirementTag).where(RequirementTag.taxonomy_version == TAX2)))
    prim, sec = Counter(t.primary_node_id for t in tags), Counter(x for t in tags for x in (t.secondary_node_ids or []))
    tr_c = Counter(x for t in tags for x in (t.traits or []))
    by_leaf_origin: dict[str, Counter] = defaultdict(Counter)
    for t in tags:
        r = s.get(Requirement, t.requirement_id)
        by_leaf_origin[t.primary_node_id][r.origin if r else "?"] += 1
    for lf in sp["leaves"]:
        lf["primary_count"], lf["secondary_count"] = prim.get(lf["id"], 0), sec.get(lf["id"], 0)
        lf["by_origin"] = dict(by_leaf_origin.get(lf["id"], {}))
        lf["needs_review"] = sum(1 for t in tags if t.primary_node_id == lf["id"] and t.status == "needs_review")
    leaf_dim = {lf["id"]: lf["dim"] for lf in sp["leaves"]}
    for d in sp["dimensions"]:
        d["primary_count"] = sum(1 for t in tags if leaf_dim.get(t.primary_node_id) == d["code"])
        d["secondary_count"] = sum(1 for t in tags if any(leaf_dim.get(x) == d["code"] for x in (t.secondary_node_ids or [])))
        d["needs_review"] = sum(1 for t in tags if leaf_dim.get(t.primary_node_id) == d["code"] and t.status == "needs_review")
    for t in sp["traits"]:
        t["count"] = tr_c.get(t["tag"], 0)
    sp["summary"] = {"total": len(tags), "needs_review": sum(1 for t in tags if t.status == "needs_review"),
                     "human": sum(1 for t in tags if t.source == "human")}
    return sp


def brief_tags(s: Session) -> dict[str, dict]:
    """requirement id -> short tag for list views (primary leaf, secondary leaves, status). Tag names are not hidden content."""
    out = {}
    for t in s.scalars(select(RequirementTag).where(RequirementTag.taxonomy_version == TAX2)):
        p = _node_ref(s, t.primary_node_id)
        out[t.requirement_id] = {"primary": p, "secondary": [_node_ref(s, x) for x in t.secondary_node_ids or []],
                                 "status": t.status, "source": t.source}
    return out


# ------------------------------------------------------------------ labeling: AI pre-label, person decides (2026-12-08)
LABEL_QUEUES = [("todo", "All to label", "Every requirement a person has not calibrated yet, low-confidence first"),
                ("needs_review", "Low confidence first", "Only tags the rule marked needs_review"),
                ("calibrated", "Calibrated by a person", "Tags a person confirmed or changed"),
                ("all", "All requirements", "Every tagged requirement")]


def _ai_of(s: Session, r: Requirement, tag: RequirementTag) -> dict:
    """The rule's pre-label: the stored `auto` of a corrected tag, else the tag itself. The reason is the rule's own score line."""
    base = tag.auto if (tag.source == "human" and tag.auto) else {"primary": tag.primary_node_id, "secondary": tag.secondary_node_ids,
                                                                   "traits": tag.traits, "scores": tag.scores}
    live = tag_text(r.text)
    scores = base.get("scores") or {}
    return {"primary": _node_ref(s, base.get("primary", "")), "secondary": [_node_ref(s, x) for x in base.get("secondary") or []],
            "traits": base.get("traits") or [], "scores": scores,
            "reason": live["reason"] if not tag.auto or tag.source != "human" else
            f"{_code_of(base.get('primary', ''))}: rule score {max(scores.values()) if scores else 0:g}",
            "confidence": tag.confidence if tag.source != "human" else live["confidence"],
            "needs_review": (tag.status == "needs_review") if tag.source != "human" else live["status"] == "needs_review"}


def _code_of(nid: str) -> str:
    return nid[4:] if nid.startswith("tx2_") else nid


def _same(ai: dict, tag: RequirementTag) -> dict:
    a_p, a_s, a_t = ai["primary"]["id"], sorted(x["id"] for x in ai["secondary"]), sorted(ai["traits"])
    return {"primary": a_p == tag.primary_node_id, "secondary": a_s == sorted(tag.secondary_node_ids or []), "traits": a_t == sorted(tag.traits or [])}


def label_items(s: Session, queue: str = "todo", q: str = "", limit: int = 500) -> dict:
    """The labeling queue. Hidden test samples never appear: they are excluded, not masked."""
    from . import visibility
    hidden = visibility.hidden_requirement_ids(s)
    rows = []
    for tag in s.scalars(select(RequirementTag).where(RequirementTag.taxonomy_version == TAX2).order_by(RequirementTag.created_at)):
        r = s.get(Requirement, tag.requirement_id)
        if r is None or r.id in hidden:
            continue
        ai = _ai_of(s, r, tag)
        human = tag.source == "human"
        agree = _same(ai, tag) if human else None
        state = "pending" if not human else ("done" if all(agree.values()) else "disputed")
        if human is False and ai["needs_review"]:
            state = "needs_review"
        if queue == "todo" and human or queue == "needs_review" and (human or not ai["needs_review"]) or queue == "calibrated" and not human:
            continue
        if q and q.lower() not in (r.text or "").lower():
            continue
        rows.append({"requirement_id": r.id, "text": r.text, "origin": r.origin, "language": r.language, "state": state, "ai": ai,
                     "current": {"primary": _node_ref(s, tag.primary_node_id), "secondary": [_node_ref(s, x) for x in tag.secondary_node_ids or []],
                                 "traits": tag.traits or [], "source": tag.source, "reviewer": tag.reviewer, "note": tag.reason if human else ""},
                     "agree": agree})
    rank = {"needs_review": 0, "pending": 1, "disputed": 2, "done": 3}
    rows.sort(key=lambda x: (rank[x["state"]], x["ai"]["confidence"] if isinstance(x["ai"]["confidence"], (int, float)) else 0))
    return {"queue": queue, "count": len(rows), "items": rows[:limit]}


def label_queues(s: Session) -> list[dict]:
    out = []
    for key, name, desc in LABEL_QUEUES:
        its = label_items(s, key)["items"]
        st = Counter(i["state"] for i in its)
        out.append({"id": key, "name": name, "description": desc, "total": len(its), "pending": st["pending"] + st["needs_review"],
                    "needs_review": st["needs_review"], "done": st["done"], "disputed": st["disputed"]})
    return out


def label_agreement(s: Session) -> dict:
    """Human vs rule over the tags a person calibrated (hidden samples excluded): primary, secondary set, traits, and all three."""
    from . import visibility
    hidden = visibility.hidden_requirement_ids(s)
    n = p = sec = tr = full = 0
    by: Counter = Counter()
    changed = []
    for tag in s.scalars(select(RequirementTag).where(RequirementTag.taxonomy_version == TAX2, RequirementTag.source == "human")):
        r = s.get(Requirement, tag.requirement_id)
        if r is None or r.id in hidden or not tag.auto:
            continue
        ag = _same(_ai_of(s, r, tag), tag)
        n += 1
        p += ag["primary"]
        sec += ag["secondary"]
        tr += ag["traits"]
        full += all(ag.values())
        by[tag.reviewer] += 1
        if not ag["primary"]:
            changed.append({"requirement_id": r.id, "from": _node_ref(s, (tag.auto or {}).get("primary", ""))["name"], "to": _node_ref(s, tag.primary_node_id)["name"]})
    rate = lambda x: round(x / n, 4) if n else None
    return {"labeled": n, "primary": rate(p), "secondary": rate(sec), "traits": rate(tr), "overall": rate(full),
            "by_labeler": dict(by), "primary_changes": changed[:20]}


def _alternatives(s: Session, ai: dict) -> list[dict]:
    """The runner-up sub-classes a person should consider: first inside the primary's dimension (same decision), then the rest by score."""
    pdim = ai["primary"].get("dim")
    sc = sorted((ai["scores"] or {}).items(), key=lambda kv: -kv[1])
    chosen = {ai["primary"]["id"], *[x["id"] for x in ai["secondary"]]}
    inside = [c for c, v in sc if _LEAF.get(c, {}).get("dim") == pdim and _leaf_id(c) not in chosen]
    rest = [c for c, v in sc if c not in inside and _leaf_id(c) not in chosen]
    return [_node_ref(s, _leaf_id(c)) for c in [*inside, *rest]][:2]


def label_view(s: Session, requirement_id: str | None) -> dict | None:
    """The tax-v2 block of one labeling item (a task sample): the rule's pre-label, the current tag, and whether a person calibrated it.
    Hidden samples never reach a queue, so nothing here needs masking."""
    if not requirement_id:
        return None
    r = s.get(Requirement, requirement_id)
    tag = s.scalar(select(RequirementTag).where(RequirementTag.requirement_id == requirement_id, RequirementTag.taxonomy_version == TAX2))
    if r is None or tag is None:
        return None
    ai = _ai_of(s, r, tag)
    human = tag.source == "human"
    return {"requirement_id": requirement_id, "text": r.text, "origin": r.origin,
            "ai": {**ai, "alternatives": _alternatives(s, ai)},
            "current": {"primary": _node_ref(s, tag.primary_node_id), "secondary": [_node_ref(s, x) for x in tag.secondary_node_ids or []],
                        "traits": tag.traits or [], "source": tag.source, "reviewer": tag.reviewer},
            "human": human, "needs_review": ai["needs_review"] and not human, "agree": _same(ai, tag) if human else None}
