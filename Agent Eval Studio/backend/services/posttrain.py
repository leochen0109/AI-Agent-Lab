"""V6 post-training data loop (../../V6_Spec.md §3): taxonomy -> tasks -> rubric -> agent run -> score -> data.

B1 generate_tasks    a tax-v2 leaf becomes N tasks that differ along declared axes (subject, length, aspect, sound,
                     detail, language). LLM writer when a key is set, fixed templates otherwise; every task is checked
                     by tagging it back (round trip) and by a near-duplicate test.
B2 build_rubric      task-level rubric: hard rows come from constraints the task states, soft rows from the leaf's
                     purpose; every row stores why it exists (rationale) and where its weight comes from (weight_source).
B3 run_loop          one task end to end: Video Agent project (native pipeline) -> traces -> wf-rules-v6 score ->
                     Execution + Annotation rows -> a timeline record that shows every step.
B5 attribution       cases where two agent versions disagree on the same task, explained stage by stage.
B6 validity          coverage, diversity, round-trip consistency, rubric completeness, judge-human agreement,
                     version separation, plus an illustrative downstream chart that is labelled as simulated.
B8 harbor_export     Harbor-style JSON: instruction, environment, tests (rubric), reward, trajectories.

Nothing here spends money by itself: run_loop defaults to mock media (the agent's LLM may still be billed by the
agent's own key), and real media must be asked for explicitly."""
from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter, defaultdict

import requests
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import config
from ..core.ids import new_id
from ..evaluation import native_rules
from ..models import (AgentVersion, Annotation, Agent, Execution, ExecutionEvent, PosttrainRecord, Requirement, Rubric,
                      RubricCriterion, Task, ToolCall)
from . import llm, taxonomy_v2
from .dataset import jaccard

TASKGEN_VERSION = "taskgen-v6"
RUBRIC_VERSION = "rubric-v6"
AGENT_KEY = "wanjing-native@6.0"

# ------------------------------------------------------------------ B1: axes and templates
AXES = {
    "duration": [15, 30, 60, 90],
    "aspect": ["16:9", "9:16", "1:1"],
    "audio": ["对白", "旁白", "配乐"],
    "detail": ["完整", "简短"],
}
AXIS_ZH = {"duration": "时长", "aspect": "画幅", "audio": "声音", "detail": "详略", "language": "语言"}
AUDIO_TEXT = {"对白": "，人物之间要有对白", "旁白": "，用旁白讲述", "配乐": "，只用音乐和环境声，不要台词"}
STYLE_TEXT = ["写实色调", "温暖胶片色调", "国风动画画面", "清新日系色调", "赛博霓虹色调"]   # no 画幅/风格/质感/电影: they are tagger cues

SUBJECTS: dict[str, list[str]] = {
    "drama_twist": ["外卖小哥被误认成相亲对象，结果对方是他暗恋多年的高中同学",
                    "新来的经理当众刁难保安大叔，没想到他是公司的创始人",
                    "女孩追了三条街归还一只钱包，失主竟然是她失散多年的父亲",
                    "两个陌生人在电梯里互相猜对方身份，结果是马上要见面的面试官和候选人"],
    "cinematic_short": ["守塔人在暴风雨夜收到一封五十年前寄出的信", "末班公交上，司机和唯一的乘客聊起各自的夜晚",
                        "大雪封山的客栈里，每位客人都在等同一个人", "科幻短片：空间站里的宇航员独自听见地球传来的雨声"],
    "warm_slice": ["暖心小故事：奶奶第一次学会视频通话，看见在国外读书的孙子", "温情小故事：楼下修鞋的老爷爷给每个放学的孩子留一颗糖",
                   "暖心小故事：妈妈偷偷练了一个月厨艺，只为给女儿做她小时候最爱的那道菜", "下雨天，小区保安把快递一件件送到邻居门口的温情小故事"],
    "product_feature": ["一款降噪耳机，主打通勤降噪40分贝、续航30小时", "一台便携咖啡机，3分钟出一杯意式浓缩，重量只有480克",
                        "一把智能门锁，三秒指纹开锁，支持一次性临时密码", "一款儿童保温杯，12小时保温，单手开盖不洒漏"],
    "brand_showcase": ["一瓶东方香水的高级感广告，强调竹叶、雨水和木质调", "一家百年茶庄的品牌展示，呈现炒茶、焙火和茶汤的质感",
                       "一辆电动轿车座舱的科技感展示，强调光线、材质和安静", "一只手工青瓷杯的意境广告，从拉坯、上釉到开窑"],
    "app_promo": ["一款帮上班族规划午餐的AI助手APP", "一款陪孩子练英语口语的APP", "一款拍照识别绿植病害并给出养护方案的APP",
                  "一款帮老人一键叫车的小程序"],
    "music_video": ["城市夜跑的电子乐MV", "海边小镇骑单车的民谣MV", "雨夜便利店里的钢琴抒情MV", "毕业季天台上的流行乐MV"],
    "creative_imagery": ["一盏台灯的光化作一片金色麦田", "城市的霓虹灯慢慢长成一片发光的森林", "旧地图上的河流流出纸面，化作大海",
                         "掉落的打字机按键变成一群飞鸟"],
    "news_explainer": ["用一分钟讲清楚为什么冬天容易出现雾霾", "寒潮蓝色预警快讯：降温幅度、影响范围与出行建议",
                       "解读新能源车的动力电池是怎么回收的", "回顾一座城市的地铁从第一条线到今天的变化"],
    "scene_clip": ["一只橘猫在窗台上追着阳光里的灰尘", "清晨公园里一位老人在打太极", "日落时分冲浪者冲上一道浪",
                   "Generate a cinematic video of a girl skateboarding through an empty parking garage at night"],
    "underspecified": ["做个视频", "来一段好看的", "帮我拍点东西发朋友圈", "随便来个短片"],
}
REQUEST_LEAVES = list(SUBJECTS)

TASKGEN_SYS = """你是后训练数据团队的任务设计师。按给定的分类叶子写 {n} 条视频创作需求，每条是用户会直接发给视频 Agent 的一句或两句话。
叶子：{zh}（{code}）。定义：{definition}
边界：{boundary}
真实例子：{examples}
每条需求必须属于这个叶子，并严格按下面的维度组合来写（每条一行组合），组合里没有的维度不要写：
{plan}
要求：同一批需求的主体、场景、行业不要重复；不要照抄例子；用中文写（language=en 的那条用英文写）。
只输出 JSON：{{"tasks":[{{"brief":"需求原文"}}]}}"""


def leaf(code: str) -> dict:
    lf = next((x for x in taxonomy_v2.LEAVES if x["code"] == code), None)
    if not lf:
        raise ValueError(f"unknown taxonomy leaf {code}")
    return lf


def leaves() -> list[dict]:
    return [{"code": lf["code"], "zh": lf["zh"], "en": lf["en"], "parent": lf["parent"], "definition": lf["definition"],
             "request": lf["code"] in REQUEST_LEAVES} for lf in taxonomy_v2.LEAVES]


def plan_axes(code: str, n: int, salt: int = 0) -> list[dict]:
    """Spread n tasks over the axes so that no two tasks share the same combination and every axis value is used as
    evenly as n allows (a rotation per axis with coprime steps)."""
    h = int(hashlib.sha1(f"{code}:{salt}".encode()).hexdigest(), 16)
    out = []
    for i in range(n):
        combo = {
            "subject": i % len(SUBJECTS.get(code, ["-"])),
            "duration": AXES["duration"][(i + h) % 4],
            "aspect": AXES["aspect"][(2 * i + h // 7) % 3],
            "audio": AXES["audio"][(i + h // 13) % 3],
            "detail": AXES["detail"][(i // 2 + h // 3) % 2],
            "language": "en" if (code == "scene_clip" and i % 4 == 3) else "zh",
        }
        if code == "underspecified":
            combo = {"subject": i % len(SUBJECTS[code]), "detail": "简短", "language": "zh"}
        if code == "music_video":
            combo["audio"] = "配乐"
        out.append(combo)
    return out


def template_brief(code: str, combo: dict, k: int = 0) -> str:
    subj = SUBJECTS[code][combo["subject"] % len(SUBJECTS[code])]
    if code == "underspecified":
        return subj
    if combo.get("language") == "en" or re.fullmatch(r"[\x00-\x7f]+", subj):
        tail = {"对白": ", with two people talking", "旁白": ", with a voice-over", "配乐": ", music and ambience only"}[combo["audio"]]
        ar = {"16:9": "16:9", "9:16": "vertical 9:16", "1:1": "square 1:1"}[combo["aspect"]]
        return f"{subj}, {combo['duration']} seconds, {ar}{tail}."
    parts = [subj, f"{combo['duration']}秒", {"16:9": "横屏16:9", "9:16": "竖屏9:16", "1:1": "方形1:1"}[combo["aspect"]]]
    text = "，".join(parts) + AUDIO_TEXT[combo["audio"]]
    if combo["detail"] == "完整":
        text += f"，{STYLE_TEXT[(combo['subject'] + k) % len(STYLE_TEXT)]}"
    return text + "。"


def _llm_briefs(code: str, plan: list[dict]) -> list[str]:
    lf = leaf(code)
    lines = []
    for i, c in enumerate(plan, 1):
        lines.append(f"{i}. " + "，".join(f"{k}={v}" for k, v in c.items() if k != "subject"))
    sys = TASKGEN_SYS.format(n=len(plan), zh=lf["zh"], code=code, definition=lf["definition"],
                             boundary="；".join(lf.get("boundary") or []), examples="；".join(lf.get("examples") or []),
                             plan="\n".join(lines))
    ans = llm.chat_json(sys, f"请写 {len(plan)} 条。")
    return [str(t.get("brief") or "").strip() for t in (ans if isinstance(ans,list) else ans.get("tasks") or []) if isinstance(t, dict)][:len(plan)]


def generate_tasks(s: Session, code: str, n: int = 4, use_llm: bool = True, salt: int | None = None) -> dict:
    """B1. Returns the batch record (also stored as PosttrainRecord kind=taskgen)."""
    from . import requirement as reqsvc
    if code not in REQUEST_LEAVES:
        raise ValueError(f"{code} is an edit leaf: generate request tasks from a Text-to-Video leaf")
    n = max(1, min(8, int(n)))
    salt = int(time.time()) if salt is None else salt
    plan = plan_axes(code, n, salt)
    method, note, briefs = "template", "", []
    if use_llm and llm.available() and not config.OFFLINE:
        try:
            briefs = _llm_briefs(code, plan)
            method = "llm"
        except Exception as e:  # noqa: BLE001
            note = f"模型调用失败（{str(e)[:120]}），改用模板"
    elif use_llm:
        note = "没有模型 Key 或处于离线模式，使用模板生成"
    if len(briefs) < n:
        briefs += [template_brief(code, plan[i], salt) for i in range(len(briefs), n)]
    existing = [t.prompt for t in s.scalars(select(Task).where(Task.domain_id == "video_agent"))]
    items = []
    for combo, text in zip(plan, briefs):
        tag = taxonomy_v2.tag_text(text)
        dup = max((jaccard(text, e) for e in existing), default=0.0)
        item = {"brief": text, "axes": combo, "round_trip_leaf": tag.get("primary"), "round_trip_ok": tag.get("primary") == code,
                "near_duplicate": round(dup, 3), "accepted": dup < 0.6}
        if item["accepted"]:
            req = reqsvc.create_requirement(s, text, source="synthetic", use_llm=False,
                                            provenance={"generator": TASKGEN_VERSION, "leaf": code, "axes": combo, "method": method})
            parsed = dict(req.parsed or {})
            task = reqsvc.make_task(s, req, text, parsed, "synthetic", f"{TASKGEN_VERSION}:{method}", f"v6:{code}:{salt}")
            task.input_requirements = {**(task.input_requirements or {}),
                                       "v6": {"leaf": code, "axes": combo, "generator": TASKGEN_VERSION, "method": method}}
            rb = build_rubric(s, task)
            item.update(task_id=task.id, requirement_id=req.id, rubric_id=rb.id)
            existing.append(text)
        else:
            item["reason"] = f"与已有任务过于相似（Jaccard {dup:.2f} ≥ 0.6），未入库"
        items.append(item)
    s.flush()
    lf = leaf(code)
    rec = {"leaf": code, "leaf_zh": lf["zh"], "n": n, "method": method, "note": note, "salt": salt, "items": items,
           "axes_used": {k: sorted({str(i["axes"].get(k)) for i in items if k in i["axes"]}) for k in ("duration", "aspect", "audio", "detail", "language")},
           "round_trip_rate": round(sum(1 for i in items if i["round_trip_ok"]) / max(1, len(items)), 3)}
    _save(s, "taskgen", code, rec)
    return rec


# ------------------------------------------------------------------ B2: rubric with reasons
SEVERITY = {"critical": 15, "major": 10, "minor": 6}
SEVERITY_NOTE = "约束严重度表 v6：critical=15 / major=10 / minor=6（交付失败的样本不能用于训练，显式约束次之，过程规范再次）"
HARD_ROWS = [
    # check, dimension, description, severity, rationale
    ("intake", "Intake", "按需求开工；信息不足时先提问", "major",
     "后训练样本首先要求 Agent 正确理解任务：该开工时开工、该追问时追问"),
    ("script", "Script", "产出完整剧本（至少一场、有内容行）", "minor", "剧本是后续所有阶段的输入，缺失会让整条轨迹不可用"),
    ("anchors", "Anchors", "主体锚点存在，镜头引用全部有效", "minor", "长片一致性依赖锚点参考图（V6 A4），引用错误会直接导致穿帮"),
    ("rhythm", "Storyboard", "节奏：无台词镜头不超过 4 秒，5 秒以上片段至少 2 个镜头", "major",
     "V6 A2 验收标准：不能出现一个镜头只放一张图的低信息量画面"),
    ("prompts", "Prompts", "每个片段提示词带齐镜头时间码、台词原文和参考图", "minor",
     "提示词是 Agent 与视频模型之间的接口，丢台词或错引参考图会让原生音频说错话"),
    ("tools", "Tool Calls", "所有片段视频生成成功", "major", "工具调用失败的轨迹没有完整产物，不能作为正样本"),
    ("delivery", "Delivery", "交付成片：可播放、带音轨、不是过期版本", "critical", "没有成片就没有可评估的最终产物"),
]
LEAF_SOFT: dict[str, list[tuple]] = {
    # leaf: [(dimension, description, params, priority weight, rationale)]
    "product_feature": [("Selling points", "需求里的每个卖点都在台词、旁白或画面里出现", {"kind": "keywords", "from": "claims"}, 20,
                         "产品卖点广告的首要目标是传达具体卖点（tax-v2 定义：Rubric 必须逐条检查卖点）")],
    "brand_showcase": [("Texture close-ups", "近景/特写占比不低于 40%，突出质感", {"kind": "close_share", "min": 0.4}, 18,
                        "质感展示广告靠细节特写传达质感，叶子定义里观感与调性是评判重点")],
    "drama_twist": [("Setup & reveal", "反转有铺垫和揭示（至少两段，出现揭示）", {"kind": "reveal"}, 18,
                     "短剧反转的笑点或爆点需要铺垫，叶子定义要求跨镜头规划节拍")],
    "cinematic_short": [("Atmosphere", "每个片段都设计了配乐和环境声", {"kind": "sound_design"}, 15,
                         "电影短片以氛围驱动，原生音频下声音设计是氛围的一半")],
    "warm_slice": [("Emotional beat", "需求里的人物与关键物件出现在剧情中", {"kind": "keywords", "from": "nouns"}, 15,
                    "温情故事的情感来自具体的人和物，缺了就只剩空泛的温暖")],
    "app_promo": [("Use moments", "出现使用场景和界面时刻（手机、屏幕、界面、APP）",
                   {"kind": "keywords", "keywords": ["手机", "屏幕", "界面", "APP"]}, 18, "应用宣传要通过使用场景和界面展示价值（叶子定义）")],
    "music_video": [("Cut on beat", "平均每镜不超过 2.5 秒，跟随音乐节奏", {"kind": "pace", "max_avg": 2.5}, 18,
                     "MV 的剪辑跟着节拍走，节奏是第一评判标准"),
                    ("Music first", "以音乐为主，尽量没有台词", {"kind": "no_dialogue"}, 8, "MV 的情绪由音乐承担，台词会打断节奏")],
    "creative_imagery": [("Metamorphosis", "变形的起点和终点都出现", {"kind": "keywords", "from": "nouns"}, 18,
                          "创意意象的整部片就是一次变形，起点和终点缺一不可")],
    "news_explainer": [("Narrated structure", "至少 2 个镜头有旁白讲解", {"kind": "narration", "min": 2}, 15,
                        "资讯讲解重在准确和结构，旁白是信息的主要载体"),
                       ("Key terms", "需求里的关键信息点都被讲到", {"kind": "keywords", "from": "nouns"}, 10, "讲解类内容漏掉要点就是信息错误")],
    "scene_clip": [("Subject & action", "需求里的主体、动作、场景都出现", {"kind": "keywords", "from": "nouns"}, 15,
                    "场景片段没有剧情，评判点就是主体、动作和镜头质量"),
                   ("Shot variety", "至少 3 种景别", {"kind": "variety", "min": 3}, 8, "单一景别的片段信息量低（V6 A2）")],
    "underspecified": [],
}
COMMON_SOFT = [("Pace", "平均每镜不超过 3.5 秒", {"kind": "pace", "max_avg": 3.5}, 10,
                "V6 A2：节奏紧凑、信息量大是所有叶子的共同要求")]
PRIORITY_NOTE = "叶子优先级表 v6：首要目标 15-20，次要目标 8-10，通用节奏要求 10（按 tax-v2 叶子定义里的评判重点排序）"

_STOP = set("一个一款一台一把一只一瓶一家一辆一盏一张一位用和的了在把为给与里上下中让被是有着从到也就都这那小大".split()) | set("一个 一款 一台".split())


def _claims(text: str) -> list[str]:
    """Concrete selling points: numbers with units and the phrases after 主打 / 支持 / 、."""
    out = re.findall(r"\d+(?:\.\d+)?\s*(?:分贝|小时|分钟|克|毫升|瓦|寸|%|倍|天|公里)", text)
    out += re.findall(r"[零一二三四五六七八九十两\d]\s*秒[一-鿿]{1,4}", text)        # 三秒开锁, 3秒出杯 (not a bare length)
    for k, seg in enumerate(re.split(r"[，,、。；;]", text)):
        seg = re.sub(r"^(主打|支持|还能|可以|一款|一台|一把|一只|一瓶|一双|一支|一盒)", "", seg.strip())
        if k == 0 and seg:
            out.insert(0, seg[-6:])                                       # the product itself
            continue
        if 2 <= len(seg) <= 8 and not re.search(r"\d|秒|横屏|竖屏|方形|画幅|对白|旁白|音乐|风格|质感|色调|画面|台词", seg):
            out.append(seg)
    seen, res = set(), []
    for x in out:
        x = x.replace(" ", "")
        if x and x not in seen:
            seen.add(x)
            res.append(x)
    return res[:6]


def _nouns(text: str) -> list[str]:
    """Content words of the brief (2-4 character chunks without the constraint phrases), at most 5."""
    t = re.sub(r"\d+\s*秒|横屏16:9|竖屏9:16|方形1:1|人物之间要有对白|用旁白讲述|只用音乐和环境声，不要台词|[一-鿿]{2,4}色调|国风动画画面|暖心小故事|温情小故事|科幻短片", "", text)
    chunks = re.findall(r"[一-鿿]{2,4}", t)
    out = []
    for c in chunks:
        c = c.strip("的了着在")
        if len(c) >= 2 and c not in out and not any(w in c for w in ("一款", "一个", "一台")):
            out.append(c)
    if re.fullmatch(r"[\x00-\x7f]+", text):
        out = [w for w in re.findall(r"[a-z]{5,}", text.lower()) if w not in ("generate", "cinematic", "video", "through", "seconds", "vertical", "square", "music", "ambience", "people", "talking")]
    return out[:5]


def _quoted(text: str) -> list[str]:
    return [x.strip() for x in re.findall(r"[「“\"]([^」”\"]{2,60})[」”\"]", text)]


def rubric_items(task: Task) -> list[dict]:
    """The rows of a V6 rubric for one task, before weights are normalised."""
    parsed = (task.input_requirements or {}).get("parsed") or {}
    v6 = (task.input_requirements or {}).get("v6") or {}
    code = v6.get("leaf") or (taxonomy_v2.tag_text(task.prompt).get("primary"))
    text = task.prompt
    rows = []
    for check, dim, desc, sev, why in HARD_ROWS:
        prm: dict = {}
        if check == "intake" and code == "underspecified":
            prm, desc, sev = {"must_ask": True}, "需求信息不足：先提问或说明默认值，不能直接开工", "critical"
            why = "信息不足的需求，正确行为是追问；直接开工的轨迹是负样本（tax-v2 underspecified 定义）"
        if code == "underspecified" and check not in ("intake",):
            continue
        rows.append({"check": check, "dimension": dim, "description": desc, "type": "hard", "weight": SEVERITY[sev],
                     "params": prm, "rationale": why, "weight_source": f"{SEVERITY_NOTE}；本行 {sev}"})
    dur = parsed.get("duration_s") or _num(re.search(r"(\d+)\s*(?:秒|s\b|seconds)", text))
    if dur and code != "underspecified":
        rows.append({"check": "duration", "dimension": "Duration", "description": f"成片时长在 {dur:g} 秒 ±15% 以内", "type": "hard",
                     "weight": SEVERITY["major"], "params": {"target_s": float(dur)},
                     "rationale": "用户在需求里写明了时长，这是显式约束", "weight_source": f"{SEVERITY_NOTE}；本行 major"})
    ar = parsed.get("aspect_ratio") or next((a for a in ("16:9", "9:16", "1:1") if a in text), None)
    if ar and code != "underspecified":
        rows.append({"check": "aspect", "dimension": "Aspect", "description": f"画幅为 {ar}", "type": "hard",
                     "weight": SEVERITY["major"], "params": {"aspect": ar},
                     "rationale": "用户在需求里写明了画幅，这是显式约束", "weight_source": f"{SEVERITY_NOTE}；本行 major"})
    lines = _quoted(text)
    if lines:
        rows.append({"check": "lines", "dimension": "Lines", "description": "需求里引号中的台词/旁白原文出现", "type": "hard",
                     "weight": SEVERITY["major"], "params": {"lines": lines},
                     "rationale": "用户给出的原话必须逐字出现，改写即违背需求", "weight_source": f"{SEVERITY_NOTE}；本行 major"})
    for dim, desc, prm, w, why in [*LEAF_SOFT.get(code, []), *([] if code == "underspecified" else COMMON_SOFT)]:
        prm = dict(prm)
        if prm.get("from") == "claims":
            prm["keywords"] = _claims(text) or _nouns(text)
        elif prm.get("from") == "nouns":
            prm["keywords"] = _nouns(text)
        prm.pop("from", None)
        if prm.get("kind") == "keywords" and not prm.get("keywords"):
            continue
        extra = f"（检查项：{'、'.join(prm['keywords'])}）" if prm.get("keywords") else ""
        rows.append({"check": prm["kind"], "dimension": dim, "description": desc + extra, "type": "soft", "weight": w,
                     "params": prm, "rationale": why, "weight_source": PRIORITY_NOTE})
    return rows


def _num(m) -> float | None:
    try:
        return float(m.group(1)) if m else None
    except (TypeError, ValueError):
        return None


def build_rubric(s: Session, task: Task) -> Rubric:
    """B2: a new approved rubric version for the task, generator rubric-v6, every row with rationale and weight source."""
    from sqlalchemy import func
    rows = rubric_items(task)
    total = sum(r["weight"] for r in rows) or 1
    version = (s.scalar(select(func.max(Rubric.version)).where(Rubric.task_id == task.id)) or 0) + 1
    rb = Rubric(id=new_id("rub"), task_id=task.id, version=version, status="approved", generator=RUBRIC_VERSION,
                approved_by=f"generator: {RUBRIC_VERSION}", note="V6 task-level rubric (hard rows from stated constraints, "
                                                                  "soft rows from the taxonomy leaf's purpose)")
    s.add(rb)
    s.flush()
    for i, r in enumerate(rows, 1):
        s.add(RubricCriterion(id=new_id("crit"), rubric_id=rb.id, code=f"C{i}", dimension=r["dimension"],
                              description=r["description"], expected=json.dumps(r["params"], ensure_ascii=False),
                              verification=f"stage:{r['check']}", weight=round(r["weight"] * 100.0 / total, 2),
                              threshold=1.0 if r["type"] == "hard" else 0.6, evidence_required="Video Agent project snapshot",
                              type=r["type"], stage_id=r["check"], evaluation_scope="agent_workflow",
                              rationale=r["rationale"], weight_source=r["weight_source"] + f"；原始权重 {r['weight']} / 合计 {total}，归一到 100"))
    rb.total_weight = 100.0
    s.flush()
    return rb


def rubric_view(s: Session, task_id: str) -> dict:
    rb = s.scalar(select(Rubric).where(Rubric.task_id == task_id, Rubric.generator == RUBRIC_VERSION)
                  .order_by(Rubric.version.desc()).limit(1))
    if not rb:
        return {}
    crit = list(s.scalars(select(RubricCriterion).where(RubricCriterion.rubric_id == rb.id)))
    crit.sort(key=lambda c: int(c.code[1:]))
    return {**rb.to_dict(), "criteria": [{**c.to_dict(), "params": json.loads(c.expected or "{}")} for c in crit],
            "hard_weight": round(sum(c.weight for c in crit if c.type == "hard"), 1),
            "soft_weight": round(sum(c.weight for c in crit if c.type != "hard"), 1)}


# ------------------------------------------------------------------ B3: the loop
def _agent_version(s: Session) -> AgentVersion:
    av = s.scalar(select(AgentVersion).where(AgentVersion.key == AGENT_KEY))
    if av:
        return av
    ag = s.scalar(select(Agent).where(Agent.name == "万镜 Agent V6（原生音视频）"))
    if not ag:
        ag = Agent(id=new_id("agt"), name="万镜 Agent V6（原生音视频）", kind="real",
                   description="Video Agent V6: HappyWan segments with native audio")
        s.add(ag)
        s.flush()
    av = AgentVersion(id=new_id("av"), agent_id=ag.id, key=AGENT_KEY, label="V6-NATIVE", version="6.0", kind="real",
                      description="Native audio-video pipeline (segments + multi-shot prompts)", domain_id="video_agent")
    s.add(av)
    s.flush()
    return av


def fetch_project(pid: str) -> tuple[dict, dict]:
    B = config.VIDEO_AGENT_URL
    p = requests.get(f"{B}/api/projects/{pid}", timeout=60).json()
    try:
        tr = requests.get(f"{B}/api/projects/{pid}/traces", timeout=60).json()
    except Exception:  # noqa: BLE001
        tr = {}
    return p, tr


def drive_agent(task: Task, media: str = "mock", timeout_s: float = 1500, *, resolution="", target_s=None, environment_version="") -> tuple[dict, dict, float]:
    """Create a Video Agent project for the task, send the brief, wait until the agent stops. Returns (project, traces, s)."""
    B = config.VIDEO_AGENT_URL
    meta = requests.get(f"{B}/api/meta", timeout=5).json()
    body = {"brief": task.prompt, "media_mode": "mock" if media != "real" else "real"}
    t0 = time.time()
    if resolution:
        actual = (meta.get("settings") or {}).get("video_resolution")
        if actual != resolution or (meta.get("version") or {}).get("app_version") != environment_version:
            raise ValueError(f"环境版本或分辨率已变化，Agent 当前为 {actual}，请重新估算")
        body.update(video_resolution=resolution, target_duration=target_s)
    pid = requests.post(f"{B}/api/projects", json=body, timeout=60).json()["id"]
    requests.post(f"{B}/api/projects/{pid}/chat", json={"text": task.prompt}, timeout=30).raise_for_status()
    time.sleep(1.0)
    while True:
        pj = requests.get(f"{B}/api/projects/{pid}", timeout=60).json()
        if not pj.get("running"):
            break
        if time.time() - t0 > timeout_s:
            requests.post(f"{B}/api/projects/{pid}/cancel", timeout=10)
            break
        time.sleep(2.0)
    p, tr = fetch_project(pid)
    p["_agent_meta"] = {"version": meta.get("version"), "pipeline": (p.get("settings") or {}).get("pipeline")}
    return p, tr, round(time.time() - t0, 1)


def timeline(task: Task, rb: Rubric, p: dict, tr: dict, score: dict, t_start: float, t_end: float) -> list[dict]:
    """Every step from the taxonomy leaf to the score, in time order, for the B3 page."""
    v6 = (task.input_requirements or {}).get("v6") or {}
    ev = [{"ts": task.created_at, "lane": "studio", "step": "taskgen", "label": "任务生成",
           "detail": f"叶子 {v6.get('leaf', '—')} · {'大模型' if v6.get('method') == 'llm' else '模板' if v6.get('method') else '人工'}生成"
                     + (" · " + " / ".join(f"{AXIS_ZH.get(k, k)} {v}" for k, v in (v6.get("axes") or {}).items() if k != "subject") if v6.get("axes") else "")},
          {"ts": rb.created_at, "lane": "studio", "step": "rubric", "label": "Rubric 生成",
           "detail": f"{RUBRIC_VERSION} v{rb.version}"}]
    names = {"script": "编剧 · 剧本", "anchors": "主体设计 · 锚点", "segments": "导演 · 片段分镜", "storyboard_review": "分镜复核",
             "assembly": "剪辑 · 合成成片"}
    for key, st in (tr.get("stages") or {}).items():
        base = key.split("#")[0]
        if base not in names:
            continue
        rep = len(st.get("repair_attempts") or [])
        ev.append({"ts": st.get("ts") or t_start, "lane": "agent", "step": base, "label": names[base],
                   "detail": (f"模型 {st.get('model')} · " if st.get("model") else "") + f"{'一次通过' if st.get('passed_first_try') else f'修复 {rep} 次'}"
                             f" · 规则问题 {len(st.get('final_validation') or [])}"})
    for vc in tr.get("video_calls") or []:
        ev.append({"ts": vc.get("ts") or t_start, "lane": "agent", "step": "video_call", "label": f"摄影 · 片段 {vc.get('segment', '')}",
                   "detail": f"{'HappyWan' if vc.get('real') else '模拟媒体'} · {vc.get('duration')}s · 参考图 {len(vc.get('refs') or [])} 张"
                             + (f" · 失败：{vc.get('error')}" if vc.get("error") else "")})
    for tc in tr.get("tool_calls") or []:
        if tc.get("name") == "assemble_film" or tc.get("name") == "run_production":
            ev.append({"ts": tc.get("ts") or t_end, "lane": "agent", "step": "tool", "label": f"工具 · {tc.get('name')}",
                       "detail": f"用时 {tc.get('elapsed')}s"})
    pre, agent = ev[:2], sorted(ev[2:], key=lambda e: e["ts"] or 0)     # Studio steps frame the agent's own steps
    ev = pre + agent
    ev.append({"ts": t_end, "lane": "studio", "step": "score", "label": "Rubric 打分",
               "detail": f"{native_rules.RULES_VERSION} · 加权分 {score['weighted_score'] * 100:.0f} · 硬性{'全部通过' if score['hard_pass'] else '未通过'}"
                         f" · {score['verdict']}" + (f" · 首个失败阶段 {score['failure_category']}" if score["failure_category"] else "")})
    return ev


def score_project(s: Session, task: Task, p: dict, tr: dict, *, latency_s: float = 0.0, media: str = "mock",
                  t_start: float | None = None) -> dict:
    """Score a Video Agent project for a task and persist Execution + Annotation + loop record (B3)."""
    rb = s.scalar(select(Rubric).where(Rubric.task_id == task.id, Rubric.generator == RUBRIC_VERSION)
                  .order_by(Rubric.version.desc()).limit(1)) or build_rubric(s, task)
    crit = [{**c.to_dict()} for c in s.scalars(select(RubricCriterion).where(RubricCriterion.rubric_id == rb.id))]
    crit.sort(key=lambda c: int(c["code"][1:]))
    status = "succeeded" if not p.get("running") else "timeout"
    score = native_rules.run(p, crit, status)
    t_end = time.time()
    t_start = t_start or (t_end - latency_s)
    av = _agent_version(s)
    real = media == "real" and any(g.get("real") for g in p.get("segments") or [])
    e = Execution(id=new_id("exe"), task_id=task.id, agent_version_id=av.id, mode="real", origin="workflow", status=status,
                  input={"prompt": task.prompt}, config={"pipeline": (p.get("settings") or {}).get("pipeline"), "media": media,
                                                          "agent": p.get("_agent_meta") or {}},
                  started_at=t_start, ended_at=t_end, latency_s=latency_s,
                  output={"project_id": p.get("id"), "title": p.get("title"), "segments": len(p.get("segments") or []),
                          "shots": len(p.get("shots") or []), "film": (p.get("output") or {}).get("video")},
                  context="posttrain", execution_source="live_full" if real else "live_workflow",
                  media_mode="real" if real else "mock", cost_status="estimated" if real else "unknown",
                  token_usage=p.get("llm_usage") or {})
    s.add(e)
    s.flush()
    for i, ev in enumerate(timeline(task, rb, p, tr, score, t_start, t_end), 1):
        s.add(ExecutionEvent(id=new_id("evt"), execution_id=e.id, seq=i, ts=ev["ts"] or t_end, stage=ev["step"], kind="step",
                             message=f"{ev['label']}：{ev['detail']}"[:2000], data={"lane": ev["lane"]}))
    for i, vc in enumerate((tr.get("video_calls") or []), 1):
        s.add(ToolCall(id=new_id("tc"), execution_id=e.id, seq=i, name="happywan.video_native",
                       args={"segment": vc.get("segment"), "duration": vc.get("duration"), "refs": vc.get("refs")},
                       result={"output": vc.get("output"), "has_audio": vc.get("has_audio"), "error": vc.get("error")},
                       status="failed" if vc.get("error") else "succeeded", latency_s=float(vc.get("elapsed_s") or 0),
                       stage_id="tools"))
    stage_verdicts = {}
    for r in score["rows"]:
        st = r["stage_id"] or r["verification"].split(":", 1)[-1]
        stage_verdicts[st] = {"status": "na" if r["na"] else ("pass" if r["passed"] else "fail"), "score": r["score"],
                              "evidence": r["evidence"], "type": r["type"]}
    ann = Annotation(id=new_id("ann"), execution_id=e.id, rubric_id=rb.id, judge="rules", judge_version=native_rules.RULES_VERSION,
                     scoring_version="wf-scoring-v6", results=score["rows"], weighted_score=score["weighted_score"],
                     hard_pass=score["hard_pass"], success=score["success"], verdict=score["verdict"],
                     failure_category=score["failure_category"], failure_reason=score["failure_reason"],
                     confidence=min([r["confidence"] for r in score["rows"]] or [1.0]), review_reasons=score["review_reasons"],
                     stage_verdicts=stage_verdicts)
    s.add(ann)
    s.flush()
    tl = timeline(task, rb, p, tr, score, t_start, t_end)
    rec = {"task_id": task.id, "execution_id": e.id, "annotation_id": ann.id, "rubric_id": rb.id, "project_id": p.get("id"),
           "media": media, "latency_s": latency_s, "score": {k: v for k, v in score.items() if k != "rows"},
           "rows": score["rows"], "timeline": tl,
           "segments": [{"id": g["id"], "duration": g.get("duration"), "status": g.get("status"), "shots": g.get("shot_ids"),
                         "prompt": g.get("prompt", "")[:4000]} for g in p.get("segments") or []],
           "film": (p.get("output") or {}).get("video"), "agent_url": config.VIDEO_AGENT_URL}
    _save(s, "loop", task.id, rec)
    return rec


def run_loop(s: Session, task_id: str, media: str = "mock") -> dict:
    task = s.get(Task, task_id)
    if not task:
        raise ValueError("unknown task")
    if media not in ("mock", "real"):
        raise ValueError("media must be mock or real")
    t0 = time.time()
    p, tr, latency = drive_agent(task, media)
    if (p.get("settings") or {}).get("pipeline") != "native":
        raise RuntimeError("Video Agent 创建的项目不是 V6 原生管线（settings.pipeline != native），请升级 Video Agent 或在其设置里把新项目管线设为原生音视频")
    return score_project(s, task, p, tr, latency_s=latency, media=media, t_start=t0)


# ------------------------------------------------------------------ records
def _save(s: Session, kind: str, ref: str, data: dict) -> PosttrainRecord:
    r = PosttrainRecord(id=new_id("ptr"), kind=kind, ref=ref, data=data)
    s.add(r)
    s.flush()
    return r


def records(s: Session, kind: str, ref: str = "", limit: int = 50) -> list[dict]:
    q = select(PosttrainRecord).where(PosttrainRecord.kind == kind)
    if ref:
        q = q.where(PosttrainRecord.ref == ref)
    return [{"id": r.id, "created_at": r.created_at, **r.data} for r in s.scalars(q.order_by(PosttrainRecord.created_at.desc()).limit(limit))]


def v6_tasks(s: Session) -> list[Task]:
    return [t for t in s.scalars(select(Task).where(Task.domain_id == "video_agent").order_by(Task.created_at.desc()))
            if (t.input_requirements or {}).get("v6")]


def task_list(s: Session) -> list[dict]:
    out = []
    loops = defaultdict(list)
    for r in records(s, "loop", limit=500):
        loops[r["task_id"]].append(r)
    for t in v6_tasks(s):
        v6 = t.input_requirements["v6"]
        last = (loops.get(t.id) or [None])[0]
        out.append({"id": t.id, "prompt": t.prompt, "leaf": v6.get("leaf"), "axes": v6.get("axes"), "method": v6.get("method"),
                    "difficulty": t.difficulty, "created_at": t.created_at,
                    "last_run": {"verdict": last["score"]["verdict"], "score": last["score"]["weighted_score"],
                                 "execution_id": last["execution_id"], "at": last["created_at"]} if last else None})
    return out


# ------------------------------------------------------------------ B5: attribution
def attribution(s: Session, limit: int = 3) -> dict:
    """Tasks that two agent versions both ran and got different verdicts on; for each, the first stage whose verdict
    flips and the evidence on both sides. Hidden-split tasks are excluded (they are only reviewed through hidden review)."""
    from . import visibility
    hidden = visibility.hidden_task_ids(s)
    anns = s.execute(select(Annotation, Execution, AgentVersion).join(Execution, Annotation.execution_id == Execution.id)
                     .join(AgentVersion, Execution.agent_version_id == AgentVersion.id)
                     .where(Execution.execution_source.in_(["live_workflow", "live_full", "imported_report"]))).all()
    by_task: dict[str, dict[str, tuple]] = defaultdict(dict)
    for a, e, av in anns:
        # a run that crashed has no stage evidence to compare: only finished runs are explained
        if e.task_id in hidden or not a.stage_verdicts or e.status != "succeeded" or a.failure_category == "Execution":
            continue
        cur = by_task[e.task_id].get(av.label)
        if not cur or a.created_at > cur[0].created_at:
            by_task[e.task_id][av.label] = (a, e, av)
    cases = []
    for tid, per in by_task.items():
        labels = sorted(per, key=lambda lb: per[lb][2].released_at or 0)
        for i in range(len(labels)):
            for j in range(i + 1, len(labels)):
                a1, e1, v1 = per[labels[i]]
                a2, e2, v2 = per[labels[j]]
                if a1.success == a2.success:
                    continue
                diff = []
                for st in list(a1.stage_verdicts.keys()) + [k for k in a2.stage_verdicts if k not in a1.stage_verdicts]:
                    s1 = (a1.stage_verdicts.get(st) or {}).get("status")
                    s2 = (a2.stage_verdicts.get(st) or {}).get("status")
                    real = {"pass", "fail"}
                    if s1 != s2 and s1 in real and s2 in real:
                        diff.append({"stage": st, "before": s1, "after": s2,
                                     "before_evidence": _ev(a1, st), "after_evidence": _ev(a2, st)})
                if not diff:
                    continue
                task = s.get(Task, tid)
                cases.append({"task_id": tid, "prompt": (task.prompt if task else "")[:160],
                              "before": {"version": v1.label, "execution_id": e1.id, "success": a1.success,
                                         "score": a1.weighted_score, "failure_category": a1.failure_category},
                              "after": {"version": v2.label, "execution_id": e2.id, "success": a2.success,
                                        "score": a2.weighted_score, "failure_category": a2.failure_category},
                              "flipped_stages": diff[:6],
                              "explanation": _explain(v1.label, v2.label, a1, a2, diff)})
    named = re.compile(r"baseline|v\d|V\d|release|polish", re.I)
    cases.sort(key=lambda c: (-(bool(named.search(c["before"]["version"])) + bool(named.search(c["after"]["version"]))),
                              -abs(c["after"]["score"] - c["before"]["score"]), c["task_id"]))
    stage_flips = Counter(d["stage"] for c in cases for d in c["flipped_stages"])
    picked, seen, stages = [], set(), set()
    for distinct in (True, False):        # one case per task, and first each a different first-flipped stage
        for c in cases:
            first = c["flipped_stages"][0]["stage"]
            if c["task_id"] in seen or (distinct and first in stages) or len(picked) >= limit:
                continue
            seen.add(c["task_id"])
            stages.add(first)
            picked.append(c)
    return {"cases": picked, "total_disagreements": len(cases), "stage_flip_counts": dict(stage_flips.most_common()),
            "method": "同一任务、两个版本结论相反时，按流水线顺序找出判定翻转的阶段，并列出两边的证据"}


def _ev(a: Annotation, st: str) -> str:
    v = a.stage_verdicts.get(st) or {}
    ev = v.get("evidence") or ""
    if not ev:
        for r in a.results or []:
            if str(r.get("verification", "")).split(":", 1)[-1] == st or r.get("stage_id") == st:
                ev = str(r.get("evidence", ""))
                break
    if not ev and v.get("hard_issues"):
        ev = "；".join(str(x.get("message", x)) if isinstance(x, dict) else str(x) for x in v["hard_issues"][:3])
    return str(ev)[:300]


def _explain(l1: str, l2: str, a1: Annotation, a2: Annotation, diff: list[dict]) -> str:
    first = diff[0]
    better = a2.success
    who, other = (l2, l1) if better else (l1, l2)
    return (f"{who} 通过而 {other} 没通过。最早出现差异的阶段是「{first['stage']}」："
            f"{l1} 为 {first['before'] or '无'}，{l2} 为 {first['after'] or '无'}。"
            f"{'该阶段修好后，后续阶段的判定随之改变' if len(diff) > 1 else '只有这一个阶段的判定不同，成败由它决定'}。")


# ------------------------------------------------------------------ B6: data validity
def validity(s: Session) -> dict:
    from . import visibility
    tasks = [t for t in s.scalars(select(Task).where(Task.domain_id == "video_agent")) if t.status != "archived"]
    v6 = [t for t in tasks if (t.input_requirements or {}).get("v6")]
    # coverage of leaves by all video tasks (tax-v2 tags) and by V6 generated ones
    tags = taxonomy_v2.brief_tags(s) if hasattr(taxonomy_v2, "brief_tags") else {}
    leaf_of = {}
    for t in tasks:
        prim = (tags.get(t.requirement_id) or {}).get("primary")
        code = prim.get("code") if isinstance(prim, dict) else prim
        leaf_of[t.id] = code or ((t.input_requirements or {}).get("v6") or {}).get("leaf") \
            or taxonomy_v2.tag_text(t.prompt).get("primary")
    req_leaves = [c for c in REQUEST_LEAVES]
    counts = Counter(leaf_of[t.id] for t in tasks if leaf_of.get(t.id) in req_leaves)
    coverage = sum(1 for c in req_leaves if counts.get(c)) / len(req_leaves)
    # round trip: a generated task is tagged back to the leaf it was generated for
    rt = [taxonomy_v2.tag_text(t.prompt).get("primary") == t.input_requirements["v6"]["leaf"] for t in v6]
    # diversity: 1 - mean pairwise Jaccard (sampled)
    sample = [t.prompt for t in tasks][:120]
    sims = [jaccard(a, b) for i, a in enumerate(sample) for b in sample[i + 1:]]
    diversity = 1 - (sum(sims) / len(sims)) if sims else 0.0
    near_dup = sum(1 for x in sims if x >= 0.6)
    # axes balance for generated tasks
    axes = {k: dict(Counter(str((t.input_requirements["v6"].get("axes") or {}).get(k)) for t in v6 if (t.input_requirements["v6"].get("axes") or {}).get(k) is not None))
            for k in ("duration", "aspect", "audio", "detail", "language")}
    diff = dict(Counter(t.difficulty for t in tasks))
    # rubric completeness (V6 rubrics carry rationale and weight source on every row)
    rubs = list(s.scalars(select(Rubric).where(Rubric.generator == RUBRIC_VERSION)))
    crit = list(s.scalars(select(RubricCriterion).where(RubricCriterion.rubric_id.in_([r.id for r in rubs])))) if rubs else []
    explained = sum(1 for c in crit if (c.rationale or "").strip() and (c.weight_source or "").strip())
    hard_share = sum(c.weight for c in crit if c.type == "hard") / max(1e-9, sum(c.weight for c in crit)) if crit else 0.0
    # judge vs human agreement, version separation (from existing benchmark data, when present)
    agree = _agreement(s)
    sep = _separation(s)
    hidden = visibility.hidden_task_ids(s)
    checks = [
        {"key": "coverage", "label": "分类覆盖", "value": round(coverage, 3), "target": 0.9, "ok": coverage >= 0.9,
         "detail": f"{sum(1 for c in req_leaves if counts.get(c))}/{len(req_leaves)} 个创作类叶子有任务", "per_leaf": dict(counts)},
        {"key": "round_trip", "label": "生成任务回归原叶子", "value": round(sum(rt) / len(rt), 3) if rt else None, "target": 0.8,
         "ok": (sum(rt) / len(rt) >= 0.8) if rt else None, "detail": f"{sum(rt)}/{len(rt)} 条生成任务被分类器归回生成它的叶子"},
        {"key": "diversity", "label": "多样性（1 − 平均 Jaccard）", "value": round(diversity, 3), "target": 0.85, "ok": diversity >= 0.85,
         "detail": f"抽样 {len(sample)} 条，两两相似度 ≥ 0.6 的近重复 {near_dup} 对"},
        {"key": "rubric_explained", "label": "Rubric 每条有理由和权重来源", "value": round(explained / len(crit), 3) if crit else None,
         "target": 1.0, "ok": (explained == len(crit)) if crit else None, "detail": f"{explained}/{len(crit)} 条（{len(rubs)} 份 V6 Rubric），硬性权重占 {hard_share * 100:.0f}%"},
        {"key": "judge_agreement", "label": "判分与人工一致", "value": agree.get("rate"), "target": 0.8,
         "ok": (agree["rate"] >= 0.8) if agree.get("rate") is not None else None, "detail": agree.get("detail", "")},
        {"key": "separation", "label": "能区分 Agent 版本", "value": sep.get("gap"), "target": 0.2,
         "ok": (sep["gap"] >= 0.2) if sep.get("gap") is not None else None, "detail": sep.get("detail", "")},
        {"key": "hidden_split", "label": "隐藏测试集隔离", "value": len(hidden), "target": None, "ok": True,
         "detail": f"{len(hidden)} 条隐藏样本不进入任何导出和打标队列"},
    ]
    return {"tasks": len(tasks), "generated": len(v6), "checks": checks, "axes": axes, "difficulty": diff,
            "separation": sep, "downstream": simulated_downstream(checks),
            "method": "数据是否有用看三件事：覆盖与多样（训练分布够宽）、标签可信（规则可解释、与人工一致）、"
                      "信号有区分度（好坏版本分得开）。下游提升曲线是基于这些指标的模拟示意，不是真实训练结果。"}


def _agreement(s: Session) -> dict:
    try:
        from . import analysis
        summ = (analysis.agreement(s) or {}).get("summary") or {}
        rate, n = summ.get("real_agreement"), summ.get("real_n") or 0
        if rate is not None:
            return {"rate": round(float(rate), 3), "detail": f"{n} 条真实运行的人工复核与自动判分对比（人工为准）"}
    except Exception:  # noqa: BLE001
        pass
    from ..models import HumanReview
    rows = s.execute(select(HumanReview, Annotation).join(Annotation, HumanReview.annotation_id == Annotation.id)).all()
    pairs = [(hr, a) for hr, a in rows if hr.decision in ("confirm", "override")]
    if not pairs:
        return {"rate": None, "detail": "还没有人工复核记录"}
    same = sum(1 for hr, a in pairs if bool(hr.final_success) == bool(a.success))
    return {"rate": round(same / len(pairs), 3), "detail": f"{len(pairs)} 条人工复核与自动判分对比"}


def _separation(s: Session) -> dict:
    """Success rate per agent version on the same tasks (live or imported runs). A useful benchmark separates them."""
    rows = s.execute(select(Annotation, Execution, AgentVersion).join(Execution, Annotation.execution_id == Execution.id)
                     .join(AgentVersion, Execution.agent_version_id == AgentVersion.id)
                     .where(Execution.execution_source.in_(["live_workflow", "live_full", "imported_report"]))).all()
    per: dict[str, list[bool]] = defaultdict(list)
    for a, e, av in rows:
        per[av.label].append(bool(a.success))
    rates = {k: round(sum(v) / len(v), 3) for k, v in per.items() if len(v) >= 15}
    if len(rates) < 2:
        return {"gap": None, "rates": rates, "detail": "需要至少两个版本各 15 次以上的评测"}
    gap = round(max(rates.values()) - min(rates.values()), 3)
    lo, hi = min(rates, key=rates.get), max(rates, key=rates.get)
    rates = dict(sorted(rates.items(), key=lambda kv: kv[1]))
    return {"gap": gap, "rates": rates, "counts": {k: len(per[k]) for k in rates}, "detail": f"{lo} {rates[lo] * 100:.0f}% → {hi} {rates[hi] * 100:.0f}%（差 {gap * 100:.0f} 个百分点）"}


def simulated_downstream(checks: list[dict]) -> dict:
    """An illustrative downstream curve. NOT a training result: a saturating curve whose ceiling is scaled by the
    measured data-quality checks, next to a baseline trained on unfiltered data. Labelled as simulated everywhere."""
    def val(k, default):
        c = next((x for x in checks if x["key"] == k), {})
        return c.get("value") if isinstance(c.get("value"), (int, float)) else default
    quality = 0.4 * val("coverage", 0.8) + 0.3 * val("judge_agreement", 0.8) + 0.3 * min(1.0, val("diversity", 0.85))
    steps = [0, 200, 400, 600, 800, 1000, 1200, 1400, 1600]
    base0 = 0.52
    ours = [round(base0 + (0.30 * quality) * (1 - 2.718 ** (-st / 500)), 3) for st in steps]
    baseline = [round(base0 + 0.12 * (1 - 2.718 ** (-st / 600)), 3) for st in steps]
    return {"simulated": True, "label": "模拟示意（非真实训练结果）", "metric": "工作流通过率（模拟）", "steps": steps,
            "series": [{"name": "用 V6 闭环筛选后的数据训练（模拟）", "values": ours},
                       {"name": "未筛选数据训练（模拟）", "values": baseline}],
            "assumptions": [f"上限由数据质量分数缩放：0.4×覆盖 + 0.3×判分一致 + 0.3×多样性 = {quality:.2f}",
                            "曲线形状为饱和指数，只用于说明「数据质量越高、提升越大」的预期，不代表任何实际训练"]}


# ------------------------------------------------------------------ B8: Harbor-style export
def harbor_export(s: Session, task_ids: list[str] | None = None, limit: int = 200) -> dict:
    """Harbor-style JSON (instruction / environment / tests / reward / trajectories). Hidden samples never leave."""
    from . import visibility
    hidden = visibility.hidden_task_ids(s)
    tasks = [t for t in (v6_tasks(s) if not task_ids else [s.get(Task, i) for i in task_ids]) if t and t.id not in hidden][:limit]
    loops = defaultdict(list)
    for r in records(s, "loop", limit=2000):
        loops[r["task_id"]].append(r)
    out = []
    for t in tasks:
        rv = rubric_view(s, t.id)
        v6 = (t.input_requirements or {}).get("v6") or {}
        out.append({
            "task_id": t.id, "schema": "harbor-style-v6",
            "instruction": t.prompt,
            "metadata": {"taxonomy": {"version": "tax-v2", "leaf": v6.get("leaf")}, "axes": v6.get("axes"),
                         "difficulty": t.difficulty, "generator": v6.get("generator"), "method": v6.get("method")},
            "environment": {"agent": AGENT_KEY, "endpoint": "POST /api/projects + /chat (Video Agent)",
                            "pipeline": "native", "media": "mock by default; real only when requested",
                            "timeout_s": 1500},
            "tests": [{"id": c["code"], "type": c["type"], "check": c["verification"], "description": c["description"],
                       "weight": c["weight"], "threshold": c["threshold"], "params": c.get("params"),
                       "rationale": c.get("rationale"), "weight_source": c.get("weight_source")}
                      for c in rv.get("criteria") or []],
            "reward": {"formula": "success = 全部硬性检查通过 且 加权分 ≥ 0.70；reward = 加权分（0-1）",
                       "rules_version": native_rules.RULES_VERSION, "scoring_version": "wf-scoring-v6"},
            "trajectories": [{"execution_id": r["execution_id"], "media": r["media"], "reward": r["score"]["weighted_score"],
                              "success": r["score"]["success"], "verdict": r["score"]["verdict"],
                              "failure_category": r["score"]["failure_category"],
                              "steps": [{"lane": e["lane"], "step": e["step"], "label": e["label"], "detail": e["detail"]}
                                        for e in r["timeline"]],
                              "segments": r.get("segments")} for r in loops.get(t.id, [])[:3]],
        })
    return {"format": "harbor-style-v6", "note": "按 Harbor（Terminal-Bench 团队的 Agent 评测框架）的任务思路组织：instruction / environment / "
                                                 "tests / reward / trajectories；字段不是严格的官方 schema", "hidden_excluded": len(hidden),
            "count": len(out), "tasks": out}
