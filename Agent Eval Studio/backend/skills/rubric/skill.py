"""rubric Skill (B2): main / secondary category -> what to check, hard and soft items, weights summing to 100, with reasons."""
from __future__ import annotations

import re

SKILL_VERSION = "rubric-skill-v6.1"
GENERATOR = "rubric-cat-v6"

SCOPE_WORKFLOW = "agent_workflow"
SCOPE_FILM = "film"

# (code suffix, dimension label, description, verification, scope, weight, rationale)
DELIVERY = [
    ("PLAY", "交付", "成片可以完整播放，没有黑屏或长时间静帧", "rule:playable", SCOPE_FILM, 6,
     "播放不了或有黑屏的样本对训练没有价值，必须先挡掉"),
    ("DUR", "交付", "成片时长与需求一致（偏差不超过 20%）", "rule:duration", SCOPE_FILM, 6,
     "时长是需求里最明确的约束，偏差大说明 Agent 没按要求规划"),
    ("ASPECT", "交付", "画幅与需求一致", "rule:aspect", SCOPE_FILM, 4,
     "画幅错了不能直接投放，属于交付问题"),
    ("AUDIO", "交付", "成片带原生音轨，有台词的镜头有人声", "rule:audio_track", SCOPE_FILM, 6,
     "V6 的声音由视频模型直接生成，没有音轨就是交付缺失"),
    ("FLOW", "交付", "流程完整走完，没有未处理的工具调用错误", "rule:trajectory", SCOPE_WORKFLOW, 4,
     "流程中断的轨迹不能当作正样本"),
]
DELIVERY_WHY = "交付硬性项预算 26：交付不合格的样本不能用于训练，按影响大小分配（播放、时长、音轨各 6，画幅、流程各 4）"

FOCUS = {
    "object": [
        ("LOOK", "商品外观", "商品外观与参考一致，跨镜头不变形、不变色", "omni:film", SCOPE_FILM, 15,
         "物件类任务的价值在于把这件东西准确地呈现出来，外观走样直接让样本失效"),
        ("SELL", "卖点呈现", "需求里的每个卖点都能在画面里看到或在声音里听到", "omni:film", SCOPE_FILM, 15,
         "卖点漏掉一条，广告就没完成任务"),
        ("CRAFT", "质感特写", "材质、关键部位有特写，光线把质感交代清楚", "omni:film", SCOPE_FILM, 10,
         "质感是这类视频说服人的主要手段，但比外观和卖点次要"),
    ],
    "plot": [
        ("ARC", "情节完整", "开端、冲突、转折、结局都在，故事讲完了", "llm:text", SCOPE_WORKFLOW, 15,
         "剧情类任务的价值在结构，缺了转折或结局就不是一个故事"),
        ("TURN", "转折可见", "转折点在画面里能看出来（动作或揭示），不是只靠旁白说", "omni:film", SCOPE_FILM, 15,
         "转折是剧情片的高潮，必须在成片里成立"),
        ("SUBTX", "对白与动机", "人物动机清楚，对白有潜台词，不直白说出心里话", "llm:text", SCOPE_WORKFLOW, 10,
         "对白写在鼻子上会让剧情廉价，但它是锦上添花，权重低于结构"),
    ],
    "character": [
        ("FACE", "人物一致", "主要人物的长相和服装跨镜头不漂移", "omni:film", SCOPE_FILM, 15,
         "人物类任务最常见的穿帮是换脸、换衣服"),
        ("LIPS", "口型与说话人", "台词由对的人说出，口型和声音对得上", "omni:film", SCOPE_FILM, 15,
         "原生对白的核心风险是错人说话或口型错位"),
        ("ACT", "表演", "表情和动作有表演，不是站桩", "omni:film", SCOPE_FILM, 10,
         "表演决定人物是否可信，但判断更主观，权重略低"),
    ],
    "scene": [
        ("SPACE", "空间一致", "同一场景的空间布局和陈设不突变", "omni:film", SCOPE_FILM, 15,
         "场景类任务卖的是空间感，陈设突变最破坏沉浸"),
        ("AMB", "环境声", "环境声与场景和时间一致（雨夜有雨声、街头有人声）", "omni:film", SCOPE_FILM, 12,
         "原生声音让环境声可以直接检查，声画不符很容易被观众察觉"),
        ("ESTAB", "空间调度", "分镜里有建立空间的镜头，人物在空间里的走位清楚", "llm:text", SCOPE_WORKFLOW, 13,
         "空间要先在分镜里设计好，成片才可能交代清楚"),
    ],
    "info": [
        ("FACT", "信息准确", "信息准确，不编造需求里没有的数据和事实", "llm:text", SCOPE_WORKFLOW, 15,
         "信息类视频错一个事实就有害，必须最高权重"),
        ("VO", "旁白清楚", "旁白清楚可懂，语速合适，没有被音乐盖住", "omni:film", SCOPE_FILM, 15,
         "听不清的讲解等于没有讲"),
        ("STRUCT", "结构与画面", "钩子→要点→总结的结构完整，画面和讲解内容对应", "llm:text", SCOPE_WORKFLOW, 10,
         "结构让信息好记，但它服务于准确和清楚"),
    ],
}
FOCUS_WHY = "主类别重点预算 40（15/15/10 或 15/12/13）：主类别决定这个任务的价值在哪里，所以它是权重最大的部分"

SUB_EXTRA = {
    "pl_twist": ("SETUP", "反转铺垫", "反转之前有铺垫，回头看说得通", "llm:text", SCOPE_WORKFLOW, "没有铺垫的反转只是突兀"),
    "pl_conflict": ("CLASH", "正面交锋", "冲突双方有一场正面交锋，不是只在旁白里说", "omni:film", SCOPE_FILM, "冲突必须被演出来"),
    "pl_warm": ("LAND", "情感落点", "结尾有一个具体的动作或画面承接情感", "omni:film", SCOPE_FILM, "温情片靠一个落点打动人"),
    "pl_mystery": ("CLUE", "线索递进", "线索一步步揭开，每一步都有新信息", "llm:text", SCOPE_WORKFLOW, "悬疑靠递进维持好奇"),
    "ob_product": ("CTA", "使用场景", "出现真实的使用场景或行动号召", "omni:film", SCOPE_FILM, "卖点要落到用户的生活里"),
    "ob_luxury": ("LIGHT", "光线扫过", "有光线或运镜扫过材质的镜头", "omni:film", SCOPE_FILM, "质感展示的标准手法"),
    "ob_prop": ("PROPST", "道具连续", "关键道具的位置和状态跨镜头连贯，不凭空出现或复原", "omni:film", SCOPE_FILM, "道具穿帮是长片最常见的问题"),
    "ob_food": ("FOOD", "食欲感", "有制作过程或入口瞬间的特写", "omni:film", SCOPE_FILM, "美食片靠过程和细节"),
    "ch_lead": ("WANT", "主角目标", "主角想要什么在前 10 秒交代清楚", "llm:text", SCOPE_WORKFLOW, "主角目标不清，观众无法代入"),
    "ch_relation": ("TURNS", "对话正反打", "多人对话拆成正反打，一个镜头一个说话人", "llm:text", SCOPE_WORKFLOW, "对话的可看性来自剪辑"),
    "ch_animal": ("ANIMAL", "动物可信", "动物的动作符合它的习性，外观跨镜一致", "omni:film", SCOPE_FILM, "动物最容易被画成别的品种"),
    "ch_crowd": ("ROLES", "群像分工", "每个人物有可辨认的特征和自己的动作", "omni:film", SCOPE_FILM, "群像容易糊成一团"),
    "sc_city": ("CITY", "城市细节", "有人流、车流或招牌等城市细节（招牌无乱码）", "omni:film", SCOPE_FILM, "城市空间靠细节可信"),
    "sc_interior": ("SET", "室内陈设", "室内陈设有具体物件，前后镜头摆放一致", "omni:film", SCOPE_FILM, "室内戏的穿帮常在陈设"),
    "sc_nature": ("WTHR", "天气光线", "天气和光线在同一场景里连续", "omni:film", SCOPE_FILM, "自然场景的时间感靠光"),
    "sc_fantasy": ("WORLD", "世界观统一", "服装、建筑和画风统一在同一个世界观里，不混入现代物件", "omni:film", SCOPE_FILM, "架空世界最怕串戏"),
    "in_explain": ("ANALOGY", "可视化", "抽象概念有画面化的比喻或示意", "llm:text", SCOPE_WORKFLOW, "讲解靠可视化降低理解成本"),
    "in_news": ("TIMELY", "要素齐全", "时间、地点、影响、建议等新闻要素齐全", "llm:text", SCOPE_WORKFLOW, "资讯缺要素就没法用"),
    "in_app": ("FLOW", "功能演示", "演示了 App 解决问题的那一步操作", "omni:film", SCOPE_FILM, "推广片要让人看懂怎么用"),
    "in_mv": ("BEAT", "踩点剪辑", "剪辑点落在音乐节拍上", "omni:film", SCOPE_FILM, "MV 的节奏来自剪辑与音乐同步"),
}

COMMON_SOFT = [
    ("PACE", "节奏", "平均镜长不超过 3.5 秒，没有超过 4 秒的无声静态镜头", "rule:pace", SCOPE_WORKFLOW, 4,
     "A2 要求镜头短而满，静态镜头是「放幻灯片」的直接证据"),
    ("SLOP", "文本质量", "分镜和片段提示词没有「电影感」「氛围感」这类空泛套话，动作具体可拍", "rule:slop", SCOPE_WORKFLOW, 4,
     "A3 的反 slop 要求；文本空泛会直接导致成片空泛"),
]
COMMON_WHY = "通用软性项预算 8：节奏和文本质量对所有类别都成立，但不决定任务成败"


def _claims(text: str) -> list[tuple[str, str]]:
    """Explicit constraints written in the request: numbers with units, the sound form, a required item."""
    out = []
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(小时|分贝|克|公里|公斤|秒钟?|分钟|款|天)", text or ""):
        unit = m.group(2)
        if unit.startswith("秒") or unit == "分钟":
            continue                                   # the duration is DUR's job
        out.append(("NUM", f"需求里的「{m.group(0)}」在画面或声音里准确出现"))
    if "旁白" in (text or ""):
        out.append(("NARR", "按需求使用旁白讲述"))
    if "不要台词" in (text or "") or "只用音乐" in (text or ""):
        out.append(("MUTE", "按需求没有台词，只有音乐和环境声"))
    return out[:2]


def build(task_text: str, main_dim: str, main_sub: str, secondary: list[str], dim_name, sub_meta) -> list[dict]:
    """Rows of a rubric-cat-v6 rubric. dim_name(dim) and sub_meta(sid) come from the taxonomy Skill."""
    rows: list[dict] = []

    def add(code, dimension, desc, verif, scope, weight, typ, why, src, group):
        rows.append({"code": code, "dimension": dimension, "description": desc, "verification": verif,
                     "evaluation_scope": scope, "weight": float(weight), "type": typ, "rationale": why,
                     "weight_source": src, "group": group})

    for c, d, desc, v, sc, w, why in DELIVERY:
        add(f"H-{c}", d, desc, v, sc, w, "hard", why, DELIVERY_WHY, "交付硬性项")
    for i, (c, desc) in enumerate(_claims(task_text), 1):
        add(f"H-{c}{i}", "显式约束", desc, "omni:film" if c == "NUM" else "llm:text",
            SCOPE_FILM if c == "NUM" else SCOPE_WORKFLOW, 8, "hard",
            "需求原文写明的约束，没做到就是没完成任务", "显式约束每条 8 分，最多两条：用户明说的要求比推断出的重点更重要", "显式约束硬性项")
    focus = FOCUS.get(main_dim) or FOCUS["plot"]
    mname = dim_name(main_dim) if main_dim else "剧情"
    for c, d, desc, v, sc, w, why in focus:
        add(f"S-{c}", d, desc, v, sc, w, "soft", why, f"{FOCUS_WHY}；本任务主类别是「{mname}」", f"主类别重点（{mname}）")
    if main_sub in SUB_EXTRA:
        c, d, desc, v, sc, why = SUB_EXTRA[main_sub]
        add(f"S-{c}", d, desc, v, sc, 6, "soft", why, f"主子类「{sub_meta(main_sub)['name']}」加一项，6 分", f"主类别重点（{mname}）")
    seen_dims = {main_dim}
    for sid in secondary:
        sd = sub_meta(sid)["dim"]
        if sd in seen_dims or len([r for r in rows if r["group"].startswith("辅类别")]) >= 2:
            continue
        seen_dims.add(sd)
        c, d, desc, v, sc, w, why = FOCUS[sd][0]
        add(f"S-{c}", d, desc, v, sc, 6, "soft", f"辅类别「{dim_name(sd)}·{sub_meta(sid)['name']}」：{why}",
            "辅类别每个取所属维度的第一项，6 分，最多两项：辅类别是次要重点", f"辅类别补充（{dim_name(sd)}）")
    for c, d, desc, v, sc, w, why in COMMON_SOFT:
        add(f"S-{c}", d, desc, v, sc, w, "soft", why, COMMON_WHY, "通用软性项")
    # fill to 100 by scaling the main-category rows (they stay the largest part)
    total = sum(r["weight"] for r in rows)
    if total != 100:
        main_rows = [r for r in rows if r["group"].startswith("主类别重点")]
        base = sum(r["weight"] for r in main_rows)
        k = (100 - (total - base)) / base
        for r in main_rows:
            r["weight"] = round(r["weight"] * k, 1)
            r["weight_source"] += f"；按比例放大到合计 100（×{k:.2f}）" if abs(k - 1) > 0.005 else ""
        drift = round(100 - sum(r["weight"] for r in rows), 1)
        main_rows[0]["weight"] = round(main_rows[0]["weight"] + drift, 1)
    return rows


# ====================================================================== rubric-video-v1 (V6.1): from the video taxonomy
GENERATOR_VIDEO = "rubric-video-v2"


def aggregate(code):
    return "any" if code.startswith("H-NUM") or code in ("S-SELL", "S-CTA") else "all"

FORM_FOCUS = {
    "plot": FOCUS["plot"],
    "info": FOCUS["info"],
    "promo": FOCUS["object"],
    "mv": [
        ("BEAT", "踩点剪辑", "剪辑点落在音乐节拍上，段落切换跟着音乐走", "omni:film", SCOPE_FILM, 15, "MV 的节奏来自剪辑与音乐同步"),
        ("MOOD", "画面情绪", "画面情绪和色调随音乐起伏，副歌处有明显的画面高潮", "omni:film", SCOPE_FILM, 15,
         "音乐片的价值在于画面把音乐的情绪放大"),
        ("LYRIC", "词画对应", "唱词或旁白的内容在画面里有对应，不是无关空镜", "llm:text", SCOPE_WORKFLOW, 10, "词画对应让 MV 有内容而不只是氛围"),
    ],
    "doc": [
        ("REAL", "真实感", "画面和声音像真实记录：动作自然、没有明显摆拍和穿帮", "omni:film", SCOPE_FILM, 15, "纪实片的价值在于可信"),
        ("AMB", "环境声", "环境声与场景和时间一致（菜市场有人声、湖边有风声）", "omni:film", SCOPE_FILM, 12, "原生声音让纪实感可以直接检查"),
        ("STRUCT", "观察线索", "有清楚的时间线或观察线索，结尾有落点", "llm:text", SCOPE_WORKFLOW, 13, "纪实也需要结构，否则只是素材堆叠"),
    ],
}
FORM_WHY = "内容形式重点预算 40（15/15/10 或 15/12/13）：内容形式决定这条视频的价值在哪里，所以它是权重最大的部分"

# one check per domain: what goes wrong when this kind of subject is on screen
DOMAIN_CHECK = {
    "D01": ("ITEM", "物品一致", "日常物品的外观、材质和摆放跨镜头一致，不凭空出现或消失", "物件在镜头之间变样是最常见的穿帮"),
    "D02": ("ARCH", "建筑结构", "建筑的结构、比例和立面跨镜头一致，透视合理", "建筑走样会让整个空间失真"),
    "D03": ("NATURE", "自然可信", "动植物和自然物的形态、习性符合常识，跨镜头一致", "动物和植物最容易被画成别的种类或做出不可能的动作"),
    "D04": ("DEVICE", "器械合理", "设备和工具的结构、操作方式合理，操作动作和产生的效果对得上", "器械用错方式会让观众出戏，也可能误导"),
    "D05": ("ROOM", "室内空间", "室内布局和陈设跨镜头一致，人物在空间里的位置清楚", "室内戏的穿帮常在陈设和走位"),
    "D06": ("OUTDR", "室外环境", "室外的地貌、天气和时间光线在同一段里连续", "户外场景的时间感靠光线和天气"),
    "D07": ("REC", "娱乐物件", "玩具、乐器、运动器材的形态和使用方式正确（指法、球的轨迹）", "演奏和运动动作错了一眼就能看出"),
    "D08": ("VEH", "交通工具", "交通工具结构稳定，行驶方向、速度和轨迹连贯合理", "交通工具在镜头之间变形或倒着开是常见问题"),
    "D09": ("CAST", "角色一致", "主要角色的长相、服装和身份跨镜头一致，台词由对的人说出", "换脸、换衣服、错人说话是人物最常见的穿帮"),
    "D10": ("FOOD", "食物呈现", "食物的色泽、形态和制作过程可信，有食欲感的特写", "食物不真实会直接失去吸引力"),
}


def build_video(task_text: str, cat: dict, vt) -> list[dict]:
    """Rows of a rubric-video-v2 rubric. cat comes from the video taxonomy Skill (vt): main leaf, other leaves, content form."""
    rows: list[dict] = []

    def add(code, dimension, desc, verif, scope, weight, typ, why, src, group):
        rows.append({"code": code, "dimension": dimension, "description": desc, "verification": verif,
                     "evaluation_scope": scope, "weight": float(weight), "type": typ, "rationale": why,
                     "weight_source": src, "group": group})

    for c, d, desc, v, sc, w, why in DELIVERY:
        add(f"H-{c}", d, desc, v, sc, w, "hard", why, DELIVERY_WHY, "交付硬性项")
    for i, (c, desc) in enumerate(_claims(task_text), 1):
        add(f"H-{c}{i}", "显式约束", desc, "omni:film" if c == "NUM" else "llm:text",
            SCOPE_FILM if c == "NUM" else SCOPE_WORKFLOW, 8, "hard",
            "需求原文写明的约束，没做到就是没完成任务", "显式约束每条 8 分，最多两条：用户明说的要求比推断出的重点更重要", "显式约束硬性项")
    form = cat.get("form") or "plot"
    fname = vt.form_name(form)
    for c, d, desc, v, sc, w, why in FORM_FOCUS.get(form, FORM_FOCUS["plot"]):
        add(f"S-{c}", d, desc, v, sc, w, "soft", why, f"{FORM_WHY}；本任务内容形式是「{fname}」", f"主类别重点（{fname}）")
    main = cat.get("main_sub") or ""
    used = {r["code"] for r in rows}
    if main and vt.is_leaf(main):
        dom = vt.sub(main)["dim"]
        c, d, desc, why = DOMAIN_CHECK[dom]
        if f"S-{c}" not in used:
            add(f"S-{c}", d, desc, "omni:film", SCOPE_FILM, 8, "soft", f"主叶子「{vt.leaf_label(main)}」：{why}",
                "主叶子所在的域加一项，8 分：画面主体决定最容易出错的地方", f"主体重点（{vt.dim_name(dom)}）")
            used.add(f"S-{c}")
        seen = {dom}
        for sid in cat.get("secondary") or []:
            if not vt.is_leaf(sid):
                continue
            sd = vt.sub(sid)["dim"]
            if sd in seen or len([r for r in rows if r["group"].startswith("辅类别")]) >= 2:
                continue
            seen.add(sd)
            c, d, desc, why = DOMAIN_CHECK[sd]
            if f"S-{c}" in used:
                continue
            used.add(f"S-{c}")
            add(f"S-{c}", d, desc, "omni:film", SCOPE_FILM, 6, "soft", f"其他叶子「{vt.leaf_label(sid)}」：{why}",
                "其他叶子所在的域各取一项，6 分，最多两项：次要主体是次要重点", f"辅类别补充（{vt.dim_name(sd)}）")
    for c, d, desc, v, sc, w, why in COMMON_SOFT:
        add(f"S-{c}", d, desc, v, sc, w, "soft", why, COMMON_WHY, "通用软性项")
    total = sum(r["weight"] for r in rows)
    if total != 100:
        main_rows = [r for r in rows if r["group"].startswith("主类别重点")]
        base = sum(r["weight"] for r in main_rows)
        k = (100 - (total - base)) / base
        for r in main_rows:
            r["weight"] = round(r["weight"] * k, 1)
            r["weight_source"] += f"；按比例调整到合计 100（×{k:.2f}）" if abs(k - 1) > 0.005 else ""
        drift = round(100 - sum(r["weight"] for r in rows), 1)
        main_rows[0]["weight"] = round(main_rows[0]["weight"] + drift, 1)
    for row in rows:
        row["aggregate"] = aggregate(row["code"])
    return rows
