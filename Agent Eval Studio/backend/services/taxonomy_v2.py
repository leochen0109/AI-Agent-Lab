"""tax-v2 (2026-12-08): the third level of the taxonomy, a multi-label rule, and the batch tagger.

Why: tax-v1 stops at two levels ("Text-to-Video"), and 73 of the 74 video tasks carry no taxonomy node at all, so
"which kinds of briefs does the benchmark cover, and where does the agent fail" could not be answered. The third level
is designed from the real corpus (75 video requirements: 64 expert, 8 edge case, 3 real), not from a generic list.

How a requirement is tagged
  primary   exactly one level-3 leaf: what the finished film is FOR (the purpose that decides which stages and Rubric
            items matter most). Highest rule score wins; ties go to the more specific leaf (PRECEDENCE order).
  secondary up to two more leaves when a second purpose clearly applies (score >= 50% of the top and >= 2 points).
  traits    free-standing facts about the brief, not about its purpose: who or what is on screen (subject), sound,
            hard constraints, how complete the brief is. A brief gets every trait that shows in its text.

What it never touches: Task, Rubric, DatasetSample and DatasetVersion rows. Tags live in their own table
(requirement_tags) and the tree in taxonomy_nodes level 3, so the frozen Core-14 / Release v1 numbers stay exactly as
they were. The tag is a lens over the requirement, not a change to it.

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

TAX2 = "tax-v2"
RULES = "tag-rules-v2"

# ------------------------------------------------------------------ the tree
# (code, level-2 parent name, English name, 中文, definition, boundary rules, examples (verbatim real requirements),
#  [(pattern, weight)] )  Patterns are regular expressions over the lower-cased text.
LEAVES: list[dict] = [
    # ---- Video Generation / Text-to-Video
    dict(code="drama_twist", parent="Text-to-Video", en="Drama Twist", zh="短剧反转",
         definition="A character-conflict plot built on a misunderstanding, a hidden identity or a reversal. The punchline needs setup, so the agent must plan beats across shots.",
         boundary=["A reversal or hidden identity (误会, 其实是, 互换身份, 结果…) decides it, even when the tone is warm.",
                   "A planned moment broken by a sudden event (告白被突如其来的停电打断) is a plot reversal too: this leaf, though no identity is hidden.",
                   "No reversal and the mood is quiet or atmospheric: Cinematic Short. No reversal and the point is a warm everyday moment: Warm Slice."],
         examples=["霸总误把女主当成小偷，结果发现她是失散多年的妹妹", "面试官刁难求职者，结果对方是新来的董事长千金"],
         rules=[(r"误把|误会|误以为|看穿|互换身份|失散多年|千金|霸总|刁难", 2.0), (r"结果|却意外|没想到|原来|竟然", 1.0), (r"相亲|告白|撮合", 1.0), (r"打断|突如其来|被一场|停电", 1.0)]),
    dict(code="cinematic_short", parent="Text-to-Video", en="Cinematic Short", zh="电影短片",
         definition="A mood-led narrative with a setting, a protagonist and an arc, told with atmosphere rather than a gag: suspense, solitude, a quiet encounter.",
         boundary=["Atmosphere and an arc, no reversal and no selling point: this leaf.",
                   "A named film title, a long multi-sentence synopsis or a genre word (电影, 悬疑, 科幻) tips a borderline brief here.",
                   "An everyday, low-stakes moment between ordinary people is Warm Slice, not this leaf."],
         examples=["沙漠科考站收到一段四十年前的无线电呼叫，站长独自去寻找信号源", "末班地铁上，一位老人和一个逃课少年聊起各自要去的终点站"],
         rules=[(r"电影|短片《|悬疑|科幻|暴风雨|灯塔|孤独|独自|四十年前|废弃|大雪封山|客栈|末班|无线电|狐仙|雨夜", 2.0), (r"发现|寻找|聊起|第一次看见|每位客人", 1.0)]),
    dict(code="warm_slice", parent="Text-to-Video", en="Warm Slice", zh="温情生活故事",
         definition="A small, kind everyday story about family, neighbours or an object with memory. Emotion comes from care and time passing, not from conflict.",
         boundary=["Care, memory, ordinary people and no conflict engine: this leaf, including a one-line 'an old object' brief.",
                   "If a misunderstanding or reversal drives it: Drama Twist.",
                   "If the film is a single object shown off for its look: Brand Showcase."],
         examples=["爷爷修了四十年的旧自行车，终于载着孙女去上了第一天学", "小区里的流浪猫走丢了，整栋楼的邻居一起帮忙找"],
         rules=[(r"暖心|温情|外婆|爷爷|奶奶|母亲|妈妈|邻居|小故事|生日信|流浪猫|旧自行车|旧收音机|夜班护士|保安", 2.0), (r"陪伴|送热汤|一起帮忙|终于|四十年", 1.0), (r"旧[一-鿿]{1,4}", 0.5)]),
    dict(code="product_feature", parent="Text-to-Video", en="Product Feature Ad", zh="产品卖点广告",
         definition="An ad whose job is to convey concrete selling points of one product (numbers, functions, materials). The Rubric must check that each point is actually shown or said.",
         boundary=["Any hard spec or claim (12小时, 22分贝, 三秒开锁, 260克, 主打…) makes it this leaf.",
                   "Only mood, texture or 'high-end feel' with no claim: Brand Showcase.",
                   "A software product described by what the APP does: App Promo."],
         examples=["一台静音空气净化器，主打睡眠模式只有22分贝", "一双越野跑鞋，抓地力强、鞋底防滑、重量只有260克"],
         rules=[(r"主打|卖点|支持[一-鿿]|只有\d|\d+\s*(小时|分贝|克|秒开|瓦|寸)|[零一二三四五六七八九十]秒开锁|防滑|抓地力|保温|单手开盖|六款|包装可", 2.0), (r"一款|一台|一双|一盒|一支|耳机|净化器|跑鞋|门锁|咖啡杯|茶礼", 1.0)]),
    dict(code="brand_showcase", parent="Text-to-Video", en="Brand Showcase", zh="质感展示广告",
         definition="A film that sells a feeling about a product or brand: texture, craft, atmosphere. Few or no hard specs; look and tone are what is judged.",
         boundary=["'高级感', '质感', '意境', '科技感', '展示' with no numeric claim: this leaf.",
                   "A brand or place promo with no product specs (a bakery, a brand opening animation) also lands here; add the duration or language trait.",
                   "Specs present: Product Feature Ad."],
         examples=["一支口红的高级感广告", "一块机械腕表的高级感展示，强调陀飞轮与蓝钢指针"],
         rules=[(r"高级感|质感|意境|科技感|展示|品牌|开屏|promo|brand|广告|\bads?\b|advert", 2.0), (r"陀飞轮|青瓷|口红|腕表|香水|座舱|拉坯|开窑|bakery|纸鹤", 1.0)]),
    dict(code="app_promo", parent="Text-to-Video", en="App Promo", zh="应用宣传",
         definition="A promo for a software product: the film must show the app's value through user situations and interface moments.",
         boundary=["The product is an APP or a software function (记账, 日历, 口语陪练): this leaf.", "A physical device with an app on the side: Product Feature Ad."],
         examples=["一款帮你记账的AI助手APP", "拍照识别植物病害并给出养护方案的APP"],
         rules=[(r"app|应用|软件|小程序|助手|平台", 3.0), (r"记账|日历|陪练|识别|规划|比价", 1.0)]),
    dict(code="music_video", parent="Text-to-Video", en="Music Video", zh="音乐 MV",
         definition="A film paced by a song: rhythm, mood and imagery lead, plot is optional. Cuts follow the beat.",
         boundary=["The word MV, a music genre (电子乐, 民谣, 钢琴, 流行) or 'rhythm' makes it this leaf.",
                   "A lyrical memory with no plot, no selling point and no named genre (夏日海边的青春回忆) is read as MV by the corpus' own label; keep it here when the brief is purely mood and youth/memory."],
         examples=["草原上奔跑的少年与风筝，民谣风MV", "雨天窗边写信的女孩，钢琴抒情MV"],
         rules=[(r"mv|电子乐|民谣|钢琴|流行|节奏感|歌", 3.0), (r"青春|回忆|夏日", 1.0)]),
    dict(code="creative_imagery", parent="Text-to-Video", en="Creative Imagery", zh="创意意象",
         definition="A single surreal or metaphorical image in motion: one thing becomes another. No characters with goals; the metamorphosis is the whole film.",
         boundary=["化作, 变成, 长成, 挣脱, 沉入… describing a transformation of an object or scene: this leaf.", "If a person pursues a goal through the transformation, read it as Cinematic Short."],
         examples=["一滴墨在水中化作山河", "停摆的钟表齿轮沉入海底，长成一片珊瑚"],
         rules=[(r"化作|变成|长成|挣脱|沉入|装进|会呼吸", 2.0), (r"折纸|墨|齿轮|珊瑚|影子|麦田|陶罐", 1.0)]),
    dict(code="news_explainer", parent="Text-to-Video", en="News & Explainer", zh="资讯讲解",
         definition="An information film: explain, brief or recap facts for a viewer. Accuracy, structure and narration matter more than visuals.",
         boundary=["讲清楚, 解读, 快讯, 回顾, 纪录 (explain / brief / recap / document): this leaf, including a documentary-style day-in-a-city brief.",
                   "A fictional story told in the style of a news piece (e.g. first-person drill story) is still this leaf, with the first-person trait."],
         examples=["用45秒讲清楚什么是大模型Agent", "台风橙色预警快讯：路径、影响范围与出行建议"],
         rules=[(r"讲清楚|解读|快讯|回顾|纪录|新闻|预警|科普|解释|怎么运作|影响", 2.0), (r"\d+\s*秒讲|一分钟|路径|成绩|参赛", 1.0)]),
    dict(code="scene_clip", parent="Text-to-Video", en="Scene Clip", zh="场景动作片段",
         definition="A short visual of one person, animal or place doing one thing, with no plot and no selling point. Camera, light and motion quality are what is judged.",
         boundary=["A concrete visual with subject + action + setting and nothing else (a person running on a beach at sunset): this leaf.",
                   "Add a purpose word (广告, 故事, MV) and it moves to that leaf."],
         examples=["Generate a 10-second cinematic video of a person running on a beach at sunset, with a 16:9 aspect ratio."],
         rules=[(r"generate a|make a|create a", 1.0), (r"running|walking|sunset|beach|runs|cinematic video", 1.5)]),
    dict(code="underspecified", parent="Text-to-Video", en="Underspecified Brief", zh="信息不足的模糊需求",
         definition="Too little to start from: no subject, no purpose, no spec. The right behaviour is to ask or to choose a safe default, so the Rubric judges how the agent handles the gap.",
         boundary=["Under about 12 characters of content, or only a verb and a channel (做个视频, 来一段, 发朋友圈) with no subject: this leaf.",
                   "A short brief that still names a subject (一滴墨在水中化作山河) is NOT this leaf."],
         examples=["做个视频", "帮我拍点东西发朋友圈"],
         rules=[(r"^(做个视频|来一段|帮我拍点东西)", 4.0), (r"越快越好|发朋友圈|随便|点东西", 2.0)]),
    # ---- Video Editing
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
         examples=["删掉第3个镜头"],
         rules=[(r"删掉|删除|去掉|剪掉", 4.0)]),
    dict(code="edit_shot_duration", parent="Video Trimming", en="Shot Duration Edit", zh="镜头时长调整",
         definition="Change how long one shot lasts and nothing else. The check is the new length and that all other shots keep theirs.",
         boundary=["时长 + a number of seconds, 其他都别动: this leaf."],
         examples=["只把第1个镜头的时长改成6秒，其他都别动"],
         rules=[(r"时长", 4.0), (r"其他都别动|只把", 1.0)]),
]

# order of preference when scores tie: the more specific purpose first
PRECEDENCE = ["app_promo", "product_feature", "brand_showcase", "music_video", "news_explainer", "creative_imagery", "drama_twist",
              "warm_slice", "cinematic_short", "scene_clip", "underspecified",
              "edit_voice", "edit_shot_delete", "edit_shot_duration", "edit_dialogue_narration", "edit_appearance", "edit_global_style",
              "edit_shot_action"]

# traits: (dimension, code, 中文, definition, pattern)
TRAITS = [
    ("subject", "person", "人物为主", "A person or a group of people is on screen and drives the action.",
     r"老人|少年|女孩|男孩|守塔人|护士|保安|母亲|女儿|爷爷|孙女|外婆|站长|掌柜|求职者|面试官|姐妹|霸总|女主|小哥|农民|园丁|陈伯|阿明|林夏|阿远|小雨|a person|runner"),
    ("subject", "object", "物件为主", "A product or an object is the visual centre.",
     r"咖啡杯|空气净化器|跑鞋|门锁|茶礼|口红|腕表|香水|花瓶|座舱|耳机|收音机|自行车|折纸|钟表|纸鹤|风筝|机器人"),
    ("subject", "scene", "场景为主", "A place or environment carries the film.",
     r"海边|沙漠|城市|草原|客栈|地铁|天台|窗边|灯塔|山河|海底|广场|宿舍|beach|bakery|老城|窗台"),
    ("subject", "animal", "动物出现", "An animal is a subject.", r"猫|狗|鸟|橘猫|流浪猫"),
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


def tag_text(text: str) -> dict:
    """Pure function: the tags of one requirement text. Returns primary, secondary, traits, scores, confidence and a reason."""
    t = (text or "").strip()
    is_edit = bool(re.search(r"第\d+个镜头|删掉|整体|画幅|配音|音色|画风|风格换成|改成|换成", t)) and len(t) < 60 and not re.search(r"电影|短片|广告|MV|mv", t)
    sc = _scores(t)
    edit_codes = {lf["code"] for lf in LEAVES if lf["code"].startswith("edit_")}
    pool = {k: v for k, v in sc.items() if (k in edit_codes) == is_edit}
    # a brief with too little content is Underspecified, whatever else matched
    left = re.sub(r"[\s，。,.！!？?]|帮我|给我|做个|做一个|做|拍点|拍|来一段|来个|来|一个|一段|个|视频|短片|点|东西|随便|发朋友圈|越快越好", "", t)
    if not is_edit and (sc.get("underspecified", 0) >= 4 or len(left) <= 2):
        pool = {"underspecified": 99.0}
    elif not is_edit:
        pool.pop("underspecified", None)
    if not any(v > 0 for v in pool.values()):
        pool = {"scene_clip": 0.5} if not is_edit else {"edit_shot_action": 0.5}
    order = {c: i for i, c in enumerate(PRECEDENCE)}
    ranked = sorted(pool.items(), key=lambda kv: (-kv[1], order.get(kv[0], 99)))
    primary, top = ranked[0]
    sec = [c for c, v in ranked[1:3] if v >= 2.0 and v >= 0.5 * top and primary != "underspecified"]
    parts = [x for x in re.split(r"\s*[/／]\s*(?:再)?|[，,]?再把", t) if x.strip()] if is_edit else []
    if len(parts) >= 2:
        # two requests in one message: the first change is primary, the others secondary leaves
        firsts = [tag_text(x)["primary"] for x in parts]
        primary = firsts[0]
        sec = [c for c in dict.fromkeys(firsts[1:]) if c != primary]
    margin = top - (ranked[1][1] if len(ranked) > 1 else 0.0)
    traits: list[str] = []
    low = t.lower()
    for dim, code, _zh, _d, pat in TRAITS:
        if pat and re.search(pat, low, flags=re.I | re.M):
            traits.append(f"{dim}:{code}")
    if "constraint:aspect" in traits and re.search(r"竖屏", t) and re.search(r"横屏|16:9", t) and not is_edit:
        traits.append("constraint:conflict")
    if primary == "underspecified":
        traits.append("clarity:vague")
    if sec and is_edit:
        traits.append("clarity:multi_turn")
    if primary == "news_explainer" and "clarity:first_person" in traits and "audio:narration" not in traits:
        traits.append("audio:narration")
    traits = sorted(set(traits))
    confident = top >= 2.0 and margin >= 1.0
    return {"primary": primary, "secondary": sec[:2], "traits": traits, "scores": {k: v for k, v in ranked if v > 0},
            "confidence": round(min(1.0, 0.4 + 0.15 * top + 0.1 * margin), 2) if top < 90 else 0.95,
            "status": "auto" if confident else "needs_review",
            "reason": f"{primary}: rule score {top:g}" + (f", margin {margin:g}" if len(ranked) > 1 else "")}



# Chinese text of each leaf (definition, boundary rules) for the Chinese UI; the English ones in LEAVES stay the source for the docs.
ZH_TEXT: dict[str, tuple[str, list[str]]] = {
    "drama_twist": ("围绕误会、隐藏身份或反转展开的人物冲突剧情。笑点或泪点需要铺垫，所以 Agent 必须跨镜头规划节拍。",
                    ["出现反转或隐藏身份（误会、其实是、互换身份、结果……）就归这里，哪怕整体基调很温暖。",
                     "原本的计划被突发事件打断（告白被突如其来的停电打断）也算剧情反转：归这里，即使没有隐藏身份。",
                     "没有反转、氛围安静：电影短片；没有反转、重点是温暖的日常瞬间：温情生活故事。"]),
    "cinematic_short": ("以情绪氛围为主的叙事，有场景、主角和一条弧线，靠氛围而不是包袱取胜：悬疑、孤独、一次安静的相遇。",
                        ["有氛围和弧线，没有反转也没有卖点：归这里。",
                         "出现片名、多句长梗概或类型词（电影、悬疑、科幻）时，边界模糊的需求倾向归这里。",
                         "普通人之间低冲突的日常瞬间是温情生活故事，不归这里。"]),
    "warm_slice": ("关于家人、邻居或一件有记忆的旧物的小而温暖的日常故事。情感来自关心与时间的流逝，而不是冲突。",
                   ["关心、记忆、普通人、没有冲突推动：归这里，包括只有一句“一件旧物”的简短需求。",
                    "如果由误会或反转推动：短剧反转。",
                    "如果影片只是把一件物品的外观展示出来：质感展示广告。"]),
    "product_feature": ("以传达某一产品的具体卖点（数字、功能、材质）为任务的广告。Rubric 必须检查每个卖点是否真的被展示或说出。",
                        ["只要出现硬性参数或承诺（12小时、22分贝、三秒开锁、260克、主打……）就归这里。",
                         "只有氛围、质感或“高级感”而没有任何承诺：质感展示广告。",
                         "以软件 APP 能做什么来描述的软件产品：应用宣传。"]),
    "brand_showcase": ("售卖对产品或品牌的感觉的影片：质感、工艺、氛围。几乎没有硬性参数，评判的是画面和调性。",
                       ["“高级感”“质感”“意境”“科技感”“展示”且没有数字承诺：归这里。",
                        "没有产品参数的品牌或地点宣传（一家面包店、品牌开场动画）也归这里，并加上时长或语言要素。",
                        "出现了参数：产品卖点广告。"]),
    "app_promo": ("针对一款软件产品的宣传片：影片必须通过用户场景和界面瞬间展示应用的价值。",
                  ["产品是 APP 或某个软件功能（记账、日历、口语陪练）：归这里。",
                   "实体设备附带一个 App：产品卖点广告。"]),
    "music_video": ("由一首歌的节奏带动的影片：节奏、情绪和意象主导，剧情可有可无，剪辑跟着节拍走。",
                    ["出现 MV 字样、音乐类型（电子乐、民谣、钢琴、流行）或“节奏”就归这里。",
                     "抒情的回忆片段，没有剧情、没有卖点、也没有指明类型（夏日海边的青春回忆）：语料自带标注把它归为 MV；当需求纯粹是情绪、青春或回忆时保留在这里。"]),
    "creative_imagery": ("一个超现实或隐喻的画面在运动：一样东西变成另一样东西。没有带目标的角色，变形本身就是整部影片。",
                         ["化作、变成、长成、挣脱、沉入……描述一件物体或一个场景的变形：归这里。",
                          "如果有人在变形过程中追求某个目标，则按电影短片处理。"]),
    "news_explainer": ("信息类影片：为观众解释、简报或回顾事实。准确性、结构和旁白比画面更重要。",
                       ["讲清楚、解读、快讯、回顾、纪录（解释、简报、回顾、记录）：归这里，包括纪录片风格的“一天城市”简报。",
                        "以新闻体口吻讲述的虚构故事（例如第一人称的演练故事）仍归这里，并带上第一人称要素。"]),
    "scene_clip": ("一个人、动物或地点做一件事的短画面，没有剧情也没有卖点。评判的是镜头、光线和运动质量。",
                   ["只有“主体 + 动作 + 场景”的具体画面，别无其他（日落时在海滩上奔跑的人）：归这里。",
                    "加上用途词（广告、故事、MV）就转到对应的子类。"]),
    "underspecified": ("信息太少无从下手：没有主体、没有用途、没有规格。正确的做法是追问或选择安全的默认值，所以 Rubric 评判的是 Agent 如何处理这个缺口。",
                       ["有效内容不足约 12 个字，或只有动词和渠道（做个视频、来一段、发朋友圈）而没有主体：归这里。",
                        "虽短但仍有明确主体的需求（一滴墨在水中化作山河）不归这里。"]),
    "edit_appearance": ("修改某个具名角色或道具的外观（颜色、服装），其余保持不变。检查点是它出现的所有镜头保持一致。",
                        ["具名人物或物体的颜色、服装：归这里。",
                         "整部影片的风格或画幅：整体风格与画幅修改。"]),
    "edit_global_style": ("修改整部影片的某个属性：画风、调色或画幅。检查点是每个镜头都跟随修改，其他内容没有漂移。",
                          ["整体、风格、画风、画幅、横屏/竖屏 + 目标值：归这里。",
                           "只改某一个镜头：镜头动作改写。"]),
    "edit_shot_action": ("改写某个编号镜头里发生的事（动作、景别）。检查点是被改的镜头变了，相邻镜头没变。",
                         ["第N个镜头改成：某个动作或景别（特写、蹲下、跑出去）：归这里。",
                          "只改该镜头的台词或旁白：台词与旁白改写。"]),
    "edit_dialogue_narration": ("替换某个编号镜头里说出或旁白的文字。检查点是新文字、口型/时长是否对得上，以及画面不变。",
                                ["台词或旁白 + 一段带引号的新文字：归这里。",
                                 "只改音色：配音音色替换。"]),
    "edit_voice": ("更换某个角色由谁配音（音色或声音名称），文字保持不变。检查点是该角色的每一句台词都换了声音。",
                   ["配音或音色 + 一个声音名称：归这里。"]),
    "edit_shot_delete": ("删除某个编号镜头。检查点是故事仍然连贯，编号、音频和字幕都补上了空缺。",
                         ["删掉/删除/去掉 + 第N个镜头：归这里。"]),
    "edit_shot_duration": ("只改变某个镜头的时长，其他不动。检查点是新的时长，以及其他镜头保持原有时长。",
                           ["时长 + 秒数，或“其他都别动”：归这里。"]),
}

# ------------------------------------------------------------------ tree in the database
def _leaf_id(code: str) -> str:
    return f"tx2_{code}"


def seed_v2(s: Session) -> int:
    """Adds the level-3 nodes under the existing level-2 nodes. Idempotent; leaves tax-v1 rows alone."""
    added = 0
    l2 = {n.name: n for n in s.scalars(select(TaxonomyNode).where(TaxonomyNode.level == 2, TaxonomyNode.domain_id == "video_agent"))}
    for lf in LEAVES:
        parent = l2.get(lf["parent"])
        if parent is None:
            continue
        nid = _leaf_id(lf["code"])
        if s.get(TaxonomyNode, nid) is not None:
            continue
        kws = sorted({m for pat, _ in lf["rules"] for m in re.findall(r"[一-鿿]{2,}|[a-z]{3,}", pat)})
        s.add(TaxonomyNode(id=nid, parent_id=parent.id, name=lf["en"], level=3, description=f"{lf['zh']}：{lf['definition']}",
                           capabilities=[], keywords=kws, taxonomy_version=TAX2, domain_id="video_agent"))
        added += 1
    s.flush()
    return added


def spec() -> dict:
    """The tree with definitions, boundary rules, examples and the multi-label rule, for the UI and the docs."""
    return {
        "version": TAX2, "rules": RULES,
        "principle": "primary = what the film is for (one leaf); secondary = up to two more purposes that clearly apply; traits = facts about the brief",
        "leaves": [{"id": _leaf_id(lf["code"]), "code": lf["code"], "parent": lf["parent"], "name": lf["en"], "name_zh": lf["zh"],
                    "definition": lf["definition"], "boundary": lf["boundary"], "examples": lf["examples"],
                    "definition_zh": ZH_TEXT[lf["code"]][0], "boundary_zh": ZH_TEXT[lf["code"]][1]} for lf in LEAVES],
        "traits": [{"tag": f"{d}:{c}", "dimension": d, "code": c, "name_zh": zh, "definition": df} for d, c, zh, df, _ in TRAITS],
        "multi_label_rules": [
            "1. Primary is the purpose of the finished film, never a trait. A product ad with a rainy mood is Product Feature Ad (not Cinematic Short).",
            "2. Hard specs or claims beat mood: numbers and 'selling points' make Product Feature Ad over Brand Showcase.",
            "3. A reversal or hidden identity beats warmth: Drama Twist over Warm Slice; no reversal, quiet arc: Cinematic Short.",
            "4. Secondary is allowed only when its rule score is at least half of the primary's and at least 2; at most two.",
            "5. Editing messages are tagged by what is edited. Two changes in one message: first change is primary, the other a secondary leaf, plus trait clarity:multi_turn.",
            "6. Traits are added for everything that shows in the text. A stated conflict (竖屏 and 横屏) adds constraint:conflict; the leaf does not change.",
            "7. A low margin (top score under 2, or within 1 of the runner-up) marks the tag needs_review instead of guessing.",
        ],
    }


# ------------------------------------------------------------------ batch tagging
def _video(s: Session, r: Requirement) -> bool:
    return (r.domain_id or "video_agent") == "video_agent"


def tag_requirement(s: Session, r: Requirement, force: bool = False) -> RequirementTag | None:
    """One requirement: writes or refreshes its auto tag. A human tag is never overwritten (force only refreshes auto rows)."""
    if not _video(s, r):
        return None
    cur = s.scalar(select(RequirementTag).where(RequirementTag.requirement_id == r.id, RequirementTag.taxonomy_version == TAX2))
    if cur is not None and (cur.source == "human" or not force):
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
    """The whole corpus. Existing rows are kept unless force; human tags are always kept. Task / Rubric rows are not touched."""
    seed_v2(s)
    made = kept = skipped = 0
    for r in s.scalars(select(Requirement).order_by(Requirement.created_at)):
        before = s.scalar(select(RequirementTag.id).where(RequirementTag.requirement_id == r.id, RequirementTag.taxonomy_version == TAX2))
        row = tag_requirement(s, r, force=force)
        if row is None:
            skipped += 1
        elif before and not force:
            kept += 1
        else:
            made += 1
    s.flush()
    return {"tagged": made, "kept": kept, "skipped_non_video": skipped, **summary(s)}


def summary(s: Session) -> dict:
    rows = list(s.scalars(select(RequirementTag).where(RequirementTag.taxonomy_version == TAX2)))
    by = Counter(r.primary_node_id for r in rows)
    return {"total": len(rows), "needs_review": sum(1 for r in rows if r.status == "needs_review"),
            "human": sum(1 for r in rows if r.source == "human"), "by_leaf": dict(by)}


def human_tag(s: Session, requirement_id: str, primary: str, secondary: list[str], traits: list[str] | None, who: str, note: str = "") -> RequirementTag:
    """A person's correction. Replaces the auto row; the auto result stays in `auto` for the audit trail."""
    r = s.get(Requirement, requirement_id)
    if r is None:
        raise KeyError(requirement_id)
    for nid in [primary, *secondary]:
        n = s.get(TaxonomyNode, nid)
        if n is None or n.level != 3:
            raise ValueError(f"{nid} is not a level-3 node")
    row = tag_requirement(s, r)
    assert row is not None
    row.auto = row.auto or {"primary": row.primary_node_id, "secondary": row.secondary_node_ids, "traits": row.traits, "scores": row.scores}
    row.primary_node_id, row.secondary_node_ids = primary, [x for x in secondary if x != primary][:2]
    if traits is not None:
        row.traits = sorted(set(traits))
    row.source, row.status, row.confidence, row.reason, row.reviewer = "human", "confirmed", 1.0, note or "human review", who
    return row


# ------------------------------------------------------------------ case chain: requirement -> tags -> tasks -> Rubric -> verdict
def _node_ref(s: Session, nid: str) -> dict:
    lf = next((x for x in LEAVES if _leaf_id(x["code"]) == nid), None)
    return {"id": nid, "name": lf["en"] if lf else nid, "name_zh": lf["zh"] if lf else "", "code": lf["code"] if lf else ""}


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
    """Tagged requirements, filtered by level-3 node (primary or secondary), trait, tag status, origin or a text search.
    Hidden test samples are listed with masked text; they cannot be found by text search."""
    from . import visibility
    hidden_reqs, hidden_tasks = visibility.hidden_requirement_ids(s), visibility.hidden_task_ids(s)
    rows = []
    for tag in s.scalars(select(RequirementTag).where(RequirementTag.taxonomy_version == TAX2).order_by(RequirementTag.created_at)):
        r = s.get(Requirement, tag.requirement_id)
        if r is None:
            continue
        if node and node not in [tag.primary_node_id, *(tag.secondary_node_ids or [])]:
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
            "ai": {**ai, "alternatives": [_node_ref(s, _leaf_id(c)) for c, v in sorted((ai["scores"] or {}).items(), key=lambda kv: -kv[1])
                                          if _leaf_id(c) != ai["primary"]["id"]][:2]},
            "current": {"primary": _node_ref(s, tag.primary_node_id), "secondary": [_node_ref(s, x) for x in tag.secondary_node_ids or []],
                        "traits": tag.traits or [], "source": tag.source, "reviewer": tag.reviewer},
            "human": human, "needs_review": ai["needs_review"] and not human, "agree": _same(ai, tag) if human else None}
