"""video taxonomy Skill (V6.1, tax-video-v1): our own video taxonomy, built the 3DCodeFactory way.

10 domains and 56 leaves with the 3DCodeFactory structure and leaf ids (assets/paper/taxonomy.json, Apache-2.0), named and
described in Chinese for video briefs. A brief maps to one main leaf plus any other leaves it shows (multi-label), and to one
content form (剧情 / 讲解资讯 / 商品推广 / 音乐 MV / 纪实) that decides the narrative part of the rubric.
No database access here; services/v6line.py does the I/O.
"""
from __future__ import annotations

import json
import random
from functools import lru_cache
from pathlib import Path

from ..taxonomy import skill as _tax6

HERE = Path(__file__).resolve().parent
SKILL_VERSION = "video-taxonomy-skill-v1"
TAXONOMY_VERSION = "tax-video-v1"
TARGET_PER_SUB = 2                  # published tasks per leaf before it stops being a gap
MAX_LEAVES = 6                      # leaves kept per brief (3DCodeFactory averages 3.79 domain tags per task)
WEAK = {"D09L01": 0.5}              # 「人类」 cues (老人、女孩…) are in almost every brief: they count half
DUP_JACCARD = _tax6.DUP_JACCARD
AXES = _tax6.AXES
too_close = _tax6.too_close
jaccard = _tax6.jaccard
is_edit = _tax6.is_edit             # edit commands are recognised exactly as before


@lru_cache(maxsize=1)
def load() -> dict:
    return json.loads((HERE / "taxonomy.json").read_text(encoding="utf-8"))


def skill_text() -> str:
    return (HERE / "SKILL.md").read_text(encoding="utf-8")


def domains() -> list[dict]:
    return load()["domains"]


def dims() -> dict:
    """Domain id -> {name, description} (same shape the tax-v6 views used, so pages and APIs keep their fields)."""
    return {d["id"]: {"name": d["name"], "description": d["description"]} for d in domains()}


def subs() -> list[dict]:
    """The 56 leaves; 'dim' is the domain id (same field name as tax-v6 sub-classes)."""
    return [{**x, "dim": x["domain"]} for x in load()["leaves"]]


@lru_cache(maxsize=None)
def _leaf_index() -> dict:
    return {x["id"]: x for x in subs()}


def sub(sid: str) -> dict:
    return _leaf_index()[sid]


def is_leaf(sid: str) -> bool:
    return sid in _leaf_index()


def dim_name(dim: str) -> str:
    return dims().get(dim, {}).get("name", dim)


def leaf_label(sid: str) -> str:
    x = sub(sid)
    return f"{dim_name(x['dim'])}·{x['name']}"


def forms() -> dict:
    return load()["forms"]


def form_name(f: str) -> str:
    return forms().get(f, {}).get("name", "剧情")


def focus_dim(cat: dict) -> str:
    """The rubric focus for the content form (plot / info / object / scene), used by the rubric and annotation Skills."""
    return forms().get(cat.get("form") or "plot", forms()["plot"])["focus_dim"]


def hits(text: str) -> dict[str, list[str]]:
    t = text or ""
    tl = t.lower()
    out = {}
    for s in subs():
        found = [c for c in s["cues"] if (c.lower() in tl if c.isascii() else c in t)]
        if found:
            out[s["id"]] = found
    return out


def form_of(text: str) -> tuple[str, list[str]]:
    t = text or ""
    best, found_best = "plot", []
    for fid, meta in forms().items():
        found = [c for c in meta["cues"] if c in t]
        if len(found) > len(found_best):
            best, found_best = fid, found
    return best, found_best


def classify(text: str) -> dict:
    """Offline mapping: main leaf, other leaves, content form, confidence and a readable reason (the model path is in v6line)."""
    if is_edit(text):
        return {"kind": "edit", "main_dim": "", "main_sub": "", "secondary": [], "form": "", "confidence": 0.0,
                "status": "skipped", "reason": "编辑指令，不是创作需求，不参与分类", "source": "rule"}
    h = hits(text)
    form, fcues = form_of(text)
    if not h:
        return {"kind": "create", "main_dim": "", "main_sub": "", "secondary": [], "form": form, "confidence": 0.0,
                "status": "needs_review", "reason": "没有命中任何叶子的判定线索：信息不足，留给人工确认", "source": "rule"}
    order = [s["id"] for s in subs()]
    score = {sid: len(found) * WEAK.get(sid, 1.0) for sid, found in h.items()}
    ranked = sorted(score, key=lambda sid: (-score[sid], order.index(sid)))
    main = ranked[0]
    rest = ranked[1:MAX_LEAVES]
    top = sorted(score.values(), reverse=True)
    conf = round(top[0] / (top[0] + (top[1] if len(top) > 1 else 0)), 2)
    reason = (f"主叶子「{leaf_label(main)}」：命中 {'、'.join(h[main])}"
              + ("；其他叶子：" + "；".join(f"{leaf_label(x)}（{'、'.join(h[x])}）" for x in rest) if rest else "")
              + f"。内容形式「{form_name(form)}」" + (f"：命中 {'、'.join(fcues)}" if fcues else "：没有明显线索，按剧情处理") + "。")
    return {"kind": "create", "main_dim": sub(main)["dim"], "main_sub": main, "secondary": rest, "form": form,
            "scores": {k: len(v) for k, v in h.items()}, "confidence": conf,
            "status": "auto" if conf >= 0.5 else "needs_review", "reason": reason, "source": "rule"}


def leaf_catalog() -> str:
    lines = []
    for d in domains():
        lines.append(f"{d['id']} {d['name']}：{d['description']}")
        for x in subs():
            if x["dim"] == d["id"]:
                lines.append(f"  {x['id']} {x['name']}：{x['description']}")
    return "\n".join(lines)


def tag_messages(texts: list[str]) -> tuple[str, str]:
    """One model call for a batch of briefs (3DCodeFactory prompt P01, leaf mapping part)."""
    fl = "；".join(f"{k}={v['name']}" for k, v in forms().items())
    system = ("你是视频创作数据团队的分类员，严格按下面的 Skill 给视频需求打标。\n\n" + skill_text() +
              "\n\n## 56 个叶子\n" + leaf_catalog() +
              f"\n\n## 内容形式\n{fl}\n\n只输出 JSON："
              "{\"items\": [{\"i\": 序号, \"main_leaf\": \"叶子编号\", \"leaves\": [\"画面里出现的其他叶子编号\"], "
              "\"form\": \"内容形式 id\", \"confidence\": 0到1, \"reason\": \"一句话依据，引用需求原文\"}]}")
    user = "给下面每条需求打标（编辑指令的 main_leaf 写空字符串）：\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(texts, 1))
    return system, user


def from_model(item: dict, text: str) -> dict:
    """A model answer turned into the same shape as classify(); unknown ids are dropped, an empty answer falls back to rules."""
    main = str(item.get("main_leaf") or "").strip()
    if not is_leaf(main):
        k = classify(text)
        k["reason"] = "模型没有给出有效叶子，按判定线索：" + k["reason"]
        return k
    rest = []
    for x in item.get("leaves") or []:
        x = str(x).strip()
        if is_leaf(x) and x != main and x not in rest:
            rest.append(x)
    form = str(item.get("form") or "plot")
    form = form if form in forms() else "plot"
    conf = item.get("confidence")
    try:
        conf = max(0.0, min(1.0, float(conf)))
    except (TypeError, ValueError):
        conf = 0.7
    return {"kind": "create", "main_dim": sub(main)["dim"], "main_sub": main, "secondary": rest[:MAX_LEAVES - 1], "form": form,
            "confidence": round(conf, 2), "status": "auto" if conf >= 0.5 else "needs_review",
            "reason": f"主叶子「{leaf_label(main)}」，内容形式「{form_name(form)}」：{str(item.get('reason') or '')[:160]}",
            "source": "model"}


def induce(texts: list[str]) -> dict:
    """What the corpus says about each domain and leaf (counts, the cues that fired, examples)."""
    per = {s["id"]: {"count": 0, "cues": {}, "examples": []} for s in subs()}
    used = 0
    for t in texts:
        if is_edit(t):
            continue
        used += 1
        for sid, found in hits(t).items():
            r = per[sid]
            r["count"] += 1
            for c in found:
                r["cues"][c] = r["cues"].get(c, 0) + 1
            if len(r["examples"]) < 3:
                r["examples"].append(t[:60])
    out = []
    for d in domains():
        rows = [{"id": s["id"], "name": s["name"], "description": s["description"], "count": per[s["id"]]["count"],
                 "top_cues": sorted(per[s["id"]]["cues"].items(), key=lambda x: -x[1])[:5], "examples": per[s["id"]]["examples"]}
                for s in subs() if s["dim"] == d["id"]]
        out.append({"dim": d["id"], "name": d["name"], "description": d["description"], "count": sum(r["count"] for r in rows),
                    "subclasses": rows})
    return {"requests_used": used, "dimensions": out}


def template_drafts(sid: str, n: int, existing: list[str], salt: int = 0) -> list[dict]:
    """Offline derivation: the leaf's seed topics crossed with duration / aspect / sound, never close to an existing task."""
    s = sub(sid)
    rnd = random.Random(f"{sid}:{salt}")
    combos = [{"duration": d, "aspect": a, "audio": au} for d in AXES["duration"] for a in AXES["aspect"] for au in AXES["audio"]]
    rnd.shuffle(combos)
    seeds = list(s["seeds"])
    rnd.shuffle(seeds)
    out, pool = [], list(existing)
    for i, seed in enumerate(seeds * 3):
        if len(out) >= n:
            break
        text = _tax6._brief(seed, combos[i % len(combos)])
        dup, sim = too_close(text, pool)
        if dup:
            continue
        out.append({"prompt": text, "seed": seed, "axes": combos[i % len(combos)], "max_similarity": sim, "source": "template"})
        pool.append(text)
    return out


def llm_prompt(sid: str, n: int, existing: list[str]) -> tuple[str, str]:
    s = sub(sid)
    system = ("你是后训练数据团队的任务设计师，严格按下面的 Skill 写视频创作需求。\n\n" + skill_text() +
              "\n\n只输出 JSON：{\"tasks\": [{\"prompt\": \"需求原文\", \"secondary\": [\"其他叶子编号\"], \"why\": \"为什么它补上了这个缺口\"}]}")
    user = (f"缺口叶子：{leaf_label(sid)}（{sid}）：{s['description']}。判定线索：{'、'.join(s['cues'][:10])}。\n"
            f"请写 {n} 条互不雷同的新需求，画面主体必须落在这个叶子上；时长在 30-90 秒之间错开，画幅和声音形式（对白/旁白/只有音乐）错开。\n"
            f"这些已有任务不能雷同：\n" + "\n".join(f"- {t[:60]}" for t in existing[:40]))
    return system, user


def legacy_dim(cat: dict) -> str | None:
    """The tax-v6 dimension this category corresponds to, for the rubric-cat-v6 comparison. None means no counterpart:
    the main leaf has no tax-v6 equivalent (SKILL.md section 4), whatever the content form."""
    main = cat.get("main_sub")
    if not main or not is_leaf(main) or sub(main)["legacy_dim"] is None:
        return None
    f = cat.get("form") or "plot"
    return {"plot": "plot", "info": "info", "mv": "info", "promo": "object"}.get(f) or sub(main)["legacy_dim"]
