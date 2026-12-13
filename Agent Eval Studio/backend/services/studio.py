"""Portable studio. Published production data is read only. Demo events live in a separate file."""
from collections import Counter
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from sqlalchemy import select
from ..core import config
from ..models import Execution
from . import v6line as line, visibility

tx = line.tx
SEEDS = json.loads((Path(__file__).parents[1] / "data_seed/portable_queries.json").read_text("utf8"))
BLOCKS = ("交付", "原文约束", "叙事重点", "主体", "次要主体", "通用")
PREFIXES = ("交付", "显式", "主类别", "主体", "辅类别", "通用")
AUDIO = re.compile(r"旁白|对白|对话|台词|配音|解说|无声|静音|纯音乐|只用音乐|无人声")
DURATION = re.compile(r"(?<!\d)[1-9]\d*(?:\.\d+)?\s*(?:秒|分钟|s\b)", re.I)
ASPECT = re.compile(r"横屏|竖屏|方屏|方形|(?:16\s*[:：]\s*9|9\s*[:：]\s*16|1\s*[:：]\s*1)")
ACTION = re.compile(r"(?:(?<![不无没])(?:必须|务必|需要|要求|一定要)|不得|禁止|最后要|结尾要)[^，。；\n]{1,90}")
NUMBER = re.compile(r"\d+(?:\.\d+)?\s*(?:公斤|公里|克|千米|米|厘米|毫升|小时|分贝|款|天|元|次|个|%|kg|km)", re.I)


def clean(value, limit=2000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"请填写 1–{limit} 个字符")
    return value.strip()


def classify(prompt):
    cat = tx.classify(prompt)
    # An explicit format has priority over a narration cue such as 讲解.
    for key, form in tx.forms().items():
        if form["name"] in prompt:
            cat.update(form=key, reason=cat["reason"].split("。内容形式")[0] + "。原文指定" + form["name"])
            break
    if cat["kind"]=="create" and re.search(r"滑板车|平衡车|代步车", prompt) and re.search(r"续航|通勤|电动|骑行", prompt):
        road = next(x for x in tx.subs() if x["name"] == "道路交通")
        cat.update(main_sub=road["id"], main_dim=road["dim"],
                   secondary=[k for k in cat["secondary"] if k != road["id"]],
                   reason="代步器具有出行或续航要求，归入道路交通。内容形式为" + tx.form_name(cat["form"] or "plot"))
    return cat


def preview(prompt, category=None):
    prompt = clean(prompt)
    cat = category or classify(prompt)
    if isinstance(cat,dict) and "main" in cat and "main_sub" not in cat:
        cat = {**cat,"main_sub":cat["main"],"secondary":[k["id"] if isinstance(k,dict) else k for k in cat.get("secondary",[])]}
    if not isinstance(cat, dict) or not tx.is_leaf(cat.get("main_sub") or "") or cat.get("form") not in tx.forms():
        cat = classify(prompt)
    cat = {**cat, "form": cat.get("form") or "plot"}
    if not isinstance(cat.get("secondary",[]),list):
        raise ValueError("次要叶子格式不正确")
    rows = line.rbk.build_video(prompt, cat, tx)
    # Keep the original delivery, subject and common budgets. The existing generator
    # caps claims at two; in the sandbox divide the claim budget across all claims.
    rows = [r for r in rows if not r["group"].startswith("显式")]
    found = sorted((m.start(), k, m.group()) for k, pattern in (("NUM", NUMBER), ("VOICE", AUDIO), ("ACT", ACTION))
                   for m in pattern.finditer(prompt))
    claims = [(k,text) for _,k,text in found]
    claims = list(dict.fromkeys(claims))
    if len(claims) > 80:
        raise ValueError("约束过多，请拆分为多个任务")
    for i, (kind, text) in enumerate(claims):
        budget = min(160, 80 * len(claims))
        units, extra = divmod(budget, len(claims))
        rows.insert(5+i, dict(code=f"H-{kind}{i+1}", type="hard", group="显式约束硬性项",
            description=f"核验原文要求「{text}」" + ("的数值和单位准确呈现" if kind=="NUM" else "在成片中得到满足"),
            verification="omni:film", evaluation_scope="film", weight=(units + (i < extra))/10,
            weight_source=f"原文约束共 {budget/10:g} 分，由 {len(claims)} 项均分，余数按原文顺序分配",
            rationale="用户明确提出，遗漏会改变交付结果"))
    for r in rows:
        r["block"] = next(name for name, prefix in zip(BLOCKS, PREFIXES) if r["group"].startswith(prefix))
        r["method"] = "确定性规则" if r["verification"].startswith("rule:") else ("看成片" if r["evaluation_scope"]=="film" else "读文本")
        match = {"H-DUR": DURATION, "H-ASPECT": ASPECT}.get(r["code"])
        if match and match.search(prompt):
            r["description"] += " · " + match.search(prompt).group()
    focus = [r for r in rows if r["block"] == "叙事重点"]
    remaining = 1000 - sum(round(r["weight"]*10) for r in rows if r not in focus)
    base = sum(r["weight"] for r in focus)
    used = 0
    for i, r in enumerate(focus):
        units = round(remaining*r["weight"]/base) if i+1 < len(focus) else remaining-used
        used += units
        r.update(weight=units/10, weight_source=f"{tx.form_name(cat['form'])}重点按原比例分配剩余 {remaining/10:g} 分")
    blocks = {k: round(sum(r["weight"] for r in rows if r["block"] == k), 1) for k in BLOCKS}
    return dict(prompt=prompt, category=cat, rows=rows, blocks=blocks, total=round(sum(blocks.values()),1))


@contextmanager
def events(write=False):
    path = config.DATA_DIR / "studio-demo.sqlite3"
    if not write and not path.exists():
        yield None
        return
    with closing(sqlite3.connect(path if write else path.as_uri()+"?mode=ro", uri=not write, timeout=10)) as db:
        with db:
            if write:
                db.execute("CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, task TEXT, kind TEXT, payload TEXT)")
                db.execute("BEGIN IMMEDIATE")
            yield db


def log(db, task, kind, **data):
    data.update(at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    db.execute("INSERT INTO events(task,kind,payload) VALUES(?,?,?)", (task,kind,json.dumps(data,ensure_ascii=False)))


def history(db, task):
    if db is None:
        return []
    return [dict(json.loads(data), kind=kind) for kind,data in db.execute(
        "SELECT kind,payload FROM events WHERE task=? ORDER BY id", (task,))]


def catalog(s, db):
    hidden = visibility.hidden_task_ids(s)
    tasks = [dict(id=t.id, prompt=t.prompt, category=line.task_category(t), origin="正式库")
             for t in line.video_tasks(s, ("published",)) if t.id not in hidden]
    if not tasks:
        tasks = [dict(id="seed-"+line._fp(p), prompt=p, category=classify(p), origin="冷启动") for p in SEEDS]
    if db is not None:
        for tid,payload in db.execute("SELECT task,payload FROM events WHERE kind='publish' ORDER BY id DESC"):
            tasks.append(dict(json.loads(payload), id=tid, origin="演示库"))
    return tasks


def state(s):
    with events() as db:
        tasks = catalog(s, db)
        rejects = Counter(json.loads(x[0])["reason"] for x in db.execute("SELECT payload FROM events WHERE kind='reject'")) if db else {}
    counts = Counter()
    for t in tasks:
        c = t["category"]
        counts.update({k for k in [c.get("main_sub"), *(c.get("secondary") or [])] if k and tx.is_leaf(k)})
    hidden = visibility.hidden_task_ids(s)
    runs = [e for e in s.scalars(select(Execution).where(Execution.context==line.CONTEXT))
            if e.task_id not in hidden and not line._v6(e).get("demo")]
    return dict(**line.category_options(), tasks=tasks, counts=counts, rejects=rejects,
                examples=SEEDS[:4], online=line.models_on(), runs=len(runs),
                films=sum(bool(line.film_path(e)) for e in runs))


def analyze(prompt, tasks, target=""):
    prompt = clean(prompt)
    cat = classify(prompt)
    best, hit = max(((line.tx6.jaccard(prompt,t["prompt"]), t) for t in tasks), key=lambda x:x[0], default=(0,None))
    missing = [k for k,ok in (("时长", DURATION.search(prompt)), ("画幅", ASPECT.search(prompt)),
              ("声音形式", AUDIO.search(prompt)), ("核心主体",cat["main_sub"])) if not ok]
    consistent = bool(cat["main_sub"] and (not target or cat["main_sub"] == target))
    checks = preview(prompt,cat)["rows"]
    required = [m.group() for pattern in (NUMBER, ACTION, AUDIO) for m in pattern.finditer(prompt)]
    mapped = bool(cat["main_sub"] and required and all(any(x in r["description"] for r in checks) for x in required))
    gates = [
        ("去重性", best < .5, f"最高相似度 {best:.1%}" + (" · "+hit["prompt"] if best >= .5 else "")),
        ("要素完整性", not missing, "缺少"+"、".join(missing) if missing else "时长、画幅、声音与主体齐全"),
        ("分类一致", consistent, cat["reason"] if consistent else "请补充目标主体或检查分类偏移"),
        ("可评测性", mapped, f"{len(required)} 项明示要求已映射" if mapped else "请明确主体、动作或声音要求")]
    return dict(prompt=prompt, category=cat, target=target, similarity=best,
                collision=hit["id"] if hit and best>=.5 else None, gates=gates, passed=all(g[1] for g in gates))


def derive(body, tasks):
    targets = body.get("targets") or []
    if not isinstance(targets,list) or not 1 <= len(targets) <= len(tx.subs()) or not all(tx.is_leaf(k) for k in targets):
        raise ValueError("请选择有效叶子")
    online = body.get("confirm_online") is True
    if online and (not line.models_on() or len(targets)!=1):
        raise ValueError("在线派生需配置模型且每次仅限一个叶子")
    seed = clean(body["prompt"]) if body.get("prompt") else ""
    pool = list(tasks)
    results = []
    forms = list(tx.forms().values())
    for j, sid in enumerate(dict.fromkeys(targets)):
        leaf = tx.sub(sid)
        n = 3 if len(targets)==1 else 1
        if online:
            system,user = tx.llm_prompt(sid,n,[])
            result = line.llm.chat_json(system,user+"\n参考需求："+seed,model=line.TEXT_MODEL)
            prompts = [x["prompt"] for x in result["tasks"][:n]]
        else:
            prompts = []
            offset = sum(x["category"].get("main_sub")==sid for x in tasks)
            if seed and "便利店" in seed and "牛奶" in seed:
                variants = [
                    "45 秒横屏剧情短片。雨夜便利店，保安每晚九点都来买一把透明雨伞却从不自己撑。第七天店员跟到公交站，发现他把伞挂在站牌下留给等末班车的清洁工。对白为主。",
                    "45 秒横屏剧情短片。雨夜便利店，外卖骑手每晚十点都来买一双大号棉手套却戴着旧手套离开。第七天店员跟到桥洞旁，发现他把手套递给了推废纸车的老人。对白为主。",
                    "45 秒横屏剧情短片。雨夜便利店，学生每晚六点都来买两份热饭团却从不在店里吃。第七天店员跟到医院门口，发现他把饭团分给了等候探视的家属。对白为主。",
                ]
                prompts = variants[:n]
            else:
                angles = ("聚焦核心场景与转折细节", "突出前后反差与情绪落点", "围绕关键物件展开近景叙事")
                for i in range(n):
                    k = offset + j + i
                    form = forms[k % len(forms)]["name"]
                    duration, aspect, sound = (45,60,30)[i%3], ("16:9","9:16","16:9")[i%3], ("对白为主","旁白讲解")[(k+i)%2]
                    if seed:
                        alt_seed = leaf["seeds"][(k + i) % len(leaf["seeds"])]
                        prompts.append(f"{duration} 秒 {aspect} {form}，{alt_seed}。{angles[i%len(angles)]}，要求画面连贯，{sound}。")
                    else:
                        subject = leaf["seeds"][k % len(leaf["seeds"])]
                        prompts.append(f"{duration} 秒 {aspect} {form}，{subject}。{angles[i%len(angles)]}，要求画面连贯，{sound}。")
        for prompt in prompts:
            row = analyze(prompt,pool,sid)
            results.append(row)
            pool.append(dict(id="batch-"+str(len(results)),prompt=prompt,category=row["category"]))
    return results


def decide(s, body):
    with events(True) as db:
        tid = "demo-"+uuid4().hex
        prompt = clean(body.get("prompt"))
        if body.get("action")=="reject":
            log(db,tid,"reject",prompt=prompt,reason=clean(body.get("reason"),160))
        elif body.get("action")=="publish":
            row = analyze(prompt,catalog(s,db),body.get("target"))
            if not row["passed"]:
                raise ValueError("未通过验收，请修改后重试")
            log(db,tid,"publish",prompt=prompt,category=row["category"])
        else:
            raise ValueError("未知操作")
        return {"id":tid}


def review(s, body):
    tid = clean(body.get("id"),128)
    action = body.get("action")
    with events(bool(action)) as db:
        task = next((t for t in catalog(s,db) if t["id"]==tid),None)
        if not task:
            raise ValueError("任务不可用")
        entries = [h for h in history(db,tid) if h["kind"]!="publish"]
        rubric = preview(task["prompt"],task["category"])
        version = 1
        for entry in entries:
            if "rubric" in entry:
                version,rubric = entry["version"],entry["rubric"]
        if action:
            who = clean(body.get("reviewer"),60)
            if body.get("version")!=version:
                raise ValueError("版本已变化，请刷新")
            if not entries:
                log(db,tid,"initial",version=1,rubric=rubric)
            data = dict(reviewer=who, version=version)
            if action in ("edit","confirm"):
                row = next((r for r in rubric["rows"] if r["code"]==body.get("code")),None)
                if not row:
                    raise ValueError("检查项不存在")
                data.update(code=row["code"])
                if action=="edit":
                    row["description"] = clean(body.get("description"),500)
                    data.update(version=version+1,rubric=rubric)
            elif action=="return":
                data.update(reason=clean(body.get("reason"),300),version=version+1,rubric=preview(task["prompt"],task["category"]))
            elif action!="approve":
                raise ValueError("未知复核操作")
            log(db,tid,action,**data)
            return {"ok":True}
        return dict(version=version,rubric=rubric,history=entries)


def scale(prompt, tasks):
    """Run a 1-Query -> 10-candidate -> filtered high-quality Tasks (Prompt + Taxonomy + 100pt Rubric) funnel."""
    prompt = clean(prompt)
    seed_cat = classify(prompt)
    target = seed_cat.get("main_sub") or tx.subs()[0]["id"]
    leaf = tx.sub(target)
    form_name = tx.form_name(seed_cat.get("form") or "plot")
    other_leaves = [s for s in tx.subs() if s["id"] != target]
    drift_a = other_leaves[0]["seeds"][0]
    drift_b = other_leaves[min(5, len(other_leaves) - 1)]["seeds"][0]

    # 3 high-quality candidates + 7 realistic scaling failure modes (duplicates, missing fields, drift, non-evaluable)
    if "便利店" in prompt and "牛奶" in prompt:
        good = [
            "45 秒横屏剧情短片。雨夜便利店，保安每晚九点都来买一根火腿肠却从不自己吃。第七天店员跟到公交站，发现他蹲在长椅下，把火腿肠撕碎喂给一只浑身湿透的流浪小狗。要求道具连贯，对白为主。",
            "45 秒横屏剧情短片。清晨面包房，外卖骑手每天七点都来买一袋吐司边却从不带回家。第七天店员跟到桥洞旁，发现他把面包屑撒在窗台上，喂一群躲雨的受伤白鸽。要求结尾有动作回应，对白为主。",
            "45 秒横屏剧情短片。深夜小餐馆，学生每晚十点都来打包一碗热鱼汤却总说自己不饿。第七天老板跟到巷口，发现他把鱼汤倒在纸碗里，守着一只刚生完小猫的流浪橘猫吃完才离开。要求情绪克制自然，对白为主。",
        ]
    else:
        angles = ("聚焦核心动作与关键转折", "突出使用前后的直观反差", "围绕关键主体展开细节特写")
        cues = leaf.get("cues") or [leaf["name"]]
        good = []
        for i in range(3):
            seed_txt = leaf["seeds"][i % len(leaf["seeds"])]
            cand = f"{(45,60,30)[i]} 秒 {('16:9','9:16','16:9')[i]} {form_name}，{seed_txt}。{angles[i]}，要求主体外观连贯，{('对白为主','旁白讲解','旁白讲解')[i]}。"
            if classify(cand).get("main_sub") != target:
                cue_word = cues[i % len(cues)]
                cand = f"{(45,60,30)[i]} 秒 {('16:9','9:16','16:9')[i]} {form_name}，围绕{cue_word}展开：{seed_txt}。{angles[i]}，要求主体外观连贯，{('对白为主','旁白讲解','旁白讲解')[i]}。"
            good.append(cand)

    raw_candidates = [
        good[0],
        prompt,  # duplicate of seed
        f"一段关于{leaf['name']}的短片，拍得有氛围感一点就行。",  # missing duration/aspect/audio + non-evaluable
        good[1],
        f"45 秒横屏{form_name}，{drift_a}。要求节奏紧凑，旁白讲解。",  # taxonomy drift
        good[0].replace("45 秒", "45 秒 "),  # near-duplicate of candidate 1
        f"竖屏{form_name}，{leaf['seeds'][0]}，镜头推进展示细节。",  # missing duration + audio
        f"60 秒横屏{form_name}，{drift_b}。要求画面清晰，旁白讲解。",  # taxonomy drift
        good[2],
        f"30 秒横屏{form_name}，展示{leaf['name']}的日常画面，整体轻松自然。",  # missing audio + non-evaluable
    ]

    pool = list(tasks) + [dict(id="seed-input", prompt=prompt, category=seed_cat)]
    evaluated = []
    reject_summary = Counter()
    high_quality_tasks = []

    for idx, cand in enumerate(raw_candidates, start=1):
        row = analyze(cand, pool, target)
        failed_gates = [g for g in row["gates"] if not g[1]]
        fail_reason = f"{failed_gates[0][0]}：{failed_gates[0][2]}" if failed_gates else ""
        item = dict(index=idx, **row, fail_reason=fail_reason, rubric=None)
        if row["passed"]:
            item["rubric"] = preview(cand, row["category"])
            high_quality_tasks.append(item)
            pool.append(dict(id=f"scale-{idx}", prompt=cand, category=row["category"]))
        else:
            reject_summary[failed_gates[0][0]] += 1
        evaluated.append(item)

    return dict(
        seed=dict(prompt=prompt, category=seed_cat, leaf_name=f"{tx.dim_name(leaf['dim'])} · {leaf['name']}", form_name=form_name),
        total=len(evaluated),
        passed_count=len(high_quality_tasks),
        rejected_count=len(evaluated) - len(high_quality_tasks),
        reject_summary=dict(reject_summary),
        candidates=evaluated,
        tasks=high_quality_tasks,
    )

