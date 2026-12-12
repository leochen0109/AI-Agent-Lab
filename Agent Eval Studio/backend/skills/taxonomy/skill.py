"""taxonomy Skill (B1): deterministic logic behind SKILL.md. No database access here; services/v6line.py does the I/O."""
from __future__ import annotations

import json
import random
import re
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL_VERSION = "taxonomy-skill-v6.1"
TAXONOMY_VERSION = "tax-v6"
DUP_JACCARD = 0.5
TARGET_PER_SUB = 2

# structure words (结果/原来/反对…) say what the brief is about more than setting words do; see SKILL.md 2.1
DIM_WEIGHT = {"plot": 1.5}

AXES = {
    "duration": [30, 45, 60, 90],
    "aspect": ["9:16", "16:9"],
    "audio": ["对白", "旁白", "只有音乐和环境声"],
}


@lru_cache(maxsize=1)
def load() -> dict:
    return json.loads((HERE / "taxonomy.json").read_text(encoding="utf-8"))


def skill_text() -> str:
    return (HERE / "SKILL.md").read_text(encoding="utf-8")


def dims() -> dict:
    return load()["dimensions"]


def subs() -> list[dict]:
    return load()["subclasses"]


def sub(sid: str) -> dict:
    return next(s for s in subs() if s["id"] == sid)


def dim_name(dim: str) -> str:
    return dims().get(dim, {}).get("name", dim)


def is_edit(text: str) -> bool:
    t = text or ""
    return any(c in t for c in load()["edit_cues"]) and len(t) < 60


def hits(text: str) -> dict[str, list[str]]:
    t = text or ""
    tl = t.lower()
    out = {}
    for s in subs():
        found = [c for c in s["cues"] if (c.lower() in tl if c.isascii() else c in t)]
        if found:
            out[s["id"]] = found
    return out


def classify(text: str) -> dict:
    """Main category (dimension + sub-class), secondary sub-classes, confidence and a readable reason."""
    if is_edit(text):
        return {"kind": "edit", "main_dim": "", "main_sub": "", "secondary": [], "scores": {}, "confidence": 0.0,
                "status": "skipped", "reason": "编辑指令，不是创作需求，不参与分类"}
    h = hits(text)
    if not h:
        return {"kind": "create", "main_dim": "", "main_sub": "", "secondary": [], "scores": {}, "confidence": 0.0,
                "status": "needs_review", "reason": "没有命中任何判定线索：信息不足，留给人工确认"}
    order = load()["dimension_order"]
    dim_score: dict[str, float] = {}
    for sid, found in h.items():
        d = sub(sid)["dim"]
        dim_score[d] = dim_score.get(d, 0) + len(found) * DIM_WEIGHT.get(d, 1.0)
    main_dim = sorted(dim_score, key=lambda d: (-dim_score[d], order.index(d)))[0]
    in_dim = [sid for sid in h if sub(sid)["dim"] == main_dim]
    main_sub = sorted(in_dim, key=lambda sid: (-len(h[sid]), [s["id"] for s in subs()].index(sid)))[0]
    rest = sorted((sid for sid in h if sid != main_sub), key=lambda sid: -len(h[sid]))[:3]
    ranked = sorted(dim_score.values(), reverse=True)
    conf = round(ranked[0] / (ranked[0] + (ranked[1] if len(ranked) > 1 else 0)), 2)
    reason = (f"主类别「{dim_name(main_dim)}·{sub(main_sub)['name']}」：命中 {'、'.join(h[main_sub])}"
              + (f"；辅类别：" + "；".join(f"{dim_name(sub(x)['dim'])}·{sub(x)['name']}（{'、'.join(h[x])}）" for x in rest) if rest else "")
              + f"。维度得分 {', '.join(f'{dim_name(d)} {v:g}' for d, v in sorted(dim_score.items(), key=lambda x: -x[1]))}。")
    return {"kind": "create", "main_dim": main_dim, "main_sub": main_sub, "secondary": rest,
            "scores": {k: len(v) for k, v in h.items()}, "dim_scores": dim_score, "confidence": conf,
            "status": "auto" if conf >= 0.5 else "needs_review", "reason": reason}


def induce(texts: list[str]) -> dict:
    """Step 2 of the demo: what the corpus says about each dimension and sub-class (counts, the cues that fired, examples)."""
    per_sub = {s["id"]: {"count": 0, "cues": {}, "examples": []} for s in subs()}
    used = 0
    for t in texts:
        if is_edit(t):
            continue
        used += 1
        for sid, found in hits(t).items():
            r = per_sub[sid]
            r["count"] += 1
            for c in found:
                r["cues"][c] = r["cues"].get(c, 0) + 1
            if len(r["examples"]) < 3:
                r["examples"].append(t[:60])
    out = []
    for dim, meta in dims().items():
        rows = [{"id": s["id"], "name": s["name"], "description": s["description"], "count": per_sub[s["id"]]["count"],
                 "top_cues": sorted(per_sub[s["id"]]["cues"].items(), key=lambda x: -x[1])[:5],
                 "examples": per_sub[s["id"]]["examples"]} for s in subs() if s["dim"] == dim]
        out.append({"dim": dim, "name": meta["name"], "description": meta["description"],
                    "count": sum(r["count"] for r in rows), "subclasses": rows})
    return {"requests_used": used, "dimensions": out}


def grams(text: str) -> set[str]:
    t = re.sub(r"\s+", "", text or "")
    return {t[i:i + 2] for i in range(len(t) - 1)} or {t}


def jaccard(a: str, b: str) -> float:
    x, y = grams(a), grams(b)
    return len(x & y) / max(1, len(x | y))


def too_close(text: str, others: list[str]) -> tuple[bool, float]:
    best = max((jaccard(text, o) for o in others), default=0.0)
    return best >= DUP_JACCARD, round(best, 2)


def _brief(seed: str, combo: dict) -> str:
    audio = {"对白": "，人物之间要有对白", "旁白": "，用旁白讲述", "只有音乐和环境声": "，不要台词，只用音乐和环境声"}[combo["audio"]]
    shape = "竖屏" if combo["aspect"] == "9:16" else "横屏"
    return f"{combo['duration']} 秒{shape}（{combo['aspect']}）短片：{seed}{audio}。"


def template_drafts(sid: str, n: int, existing: list[str], salt: int = 0) -> list[dict]:
    """Offline derivation: the sub-class's seed topics crossed with the axes, never close to an existing or sibling task."""
    s = sub(sid)
    rnd = random.Random(f"{sid}:{salt}")
    combos = [{"duration": d, "aspect": a, "audio": au} for d in AXES["duration"] for a in AXES["aspect"] for au in AXES["audio"]]
    rnd.shuffle(combos)
    seeds = list(s["seeds"])
    rnd.shuffle(seeds)
    out, pool = [], list(existing)
    for i, seed in enumerate(seeds * 2):
        if len(out) >= n:
            break
        text = _brief(seed, combos[i % len(combos)])
        dup, sim = too_close(text, pool)
        if dup:
            continue
        out.append({"prompt": text, "seed": seed, "axes": combos[i % len(combos)], "max_similarity": sim, "source": "template"})
        pool.append(text)
    return out


def llm_prompt(sid: str, n: int, existing: list[str]) -> tuple[str, str]:
    s = sub(sid)
    system = ("你是后训练数据团队的任务设计师，严格按下面的 Skill 写视频创作需求。\n\n" + skill_text() +
              "\n\n只输出 JSON：{\"tasks\": [{\"prompt\": \"需求原文\", \"secondary\": [\"辅类别子类 id\"], \"why\": \"为什么它补上了这个缺口\"}]}")
    user = (f"缺口子类：{dim_name(s['dim'])}·{s['name']}（{s['id']}）：{s['description']}。判定线索：{'、'.join(s['cues'][:10])}。\n"
            f"请写 {n} 条互不雷同的新需求，时长在 30-90 秒之间错开，画幅和声音形式（对白/旁白/只有音乐）错开。\n"
            f"这些已有任务不能雷同：\n" + "\n".join(f"- {t[:60]}" for t in existing[:40]))
    return system, user
