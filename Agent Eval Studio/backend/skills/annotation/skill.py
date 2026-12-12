"""annotation Skill (B3): the three-layer funnel's per-item logic. services/v6line.py gathers the facts and calls models."""
from __future__ import annotations

import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL_VERSION = "annotation-skill-v6.3"
PASS_LINE = 70.0
BORDER = 5.0
CONF_REVIEW = 0.7
SLICE_S = 18.0                     # 15-20 s slices with audio for the omni model

STAGES = ("剧本", "主体设计", "分镜", "片段提示词", "视频生成", "合成交付", "流程")
AGENT_STAGES = {"剧本", "主体设计", "分镜", "片段提示词", "合成交付", "流程"}
import json as _json
from pathlib import Path as _Path
_vocab = _Path(__file__).resolve().parents[4] / "Shared/slop.json"
SLOP = tuple(_json.loads(_vocab.read_text("utf8"))) if _vocab.exists() else ('氛围感', '电影感', '有张力', '张力十足', '唯美', '震撼', '高级感', '情绪饱满', '史诗感', '质感拉满', '充满故事感', '意境深远', '美轮美奂', '大片感')
DIRECT_FEELING = re.compile(r"我(很|好|真的)?(难过|伤心|开心|生气|害怕|爱你|恨你|想你)")

DIM_SECTION = {"object": "### 物件", "plot": "### 剧情", "character": "### 人物", "scene": "### 场景", "info": "### 信息"}


def skill_text() -> str:
    return (HERE / "SKILL.md").read_text(encoding="utf-8")


def base_text() -> str:
    t = skill_text()
    return t[t.index("## 一、通用底座"):t.index("## 二、按主类别的子 Skill")].strip()


def sub_skill(main_dim: str) -> str:
    t = skill_text()
    head = DIM_SECTION.get(main_dim, "### 剧情")
    i = t.index(head)
    j = t.find("\n### ", i + 4)
    return t[i:j if j > 0 else None].strip()


def owner(stage: str) -> str:
    return "agent" if stage in AGENT_STAGES else ("model" if stage == "视频生成" else "")


def res(code: str, verdict: str, reason: str, *, stage: str = "", evidence: list[str] | None = None, conf: float = 1.0,
        layer: int = 2, source: str = "rule") -> dict:
    return {"code": code, "verdict": verdict, "reason": reason, "evidence": list(evidence or []),
            "failure_stage": stage if verdict != "pass" else "", "failure_owner": owner(stage) if verdict != "pass" else "",
            "confidence": round(float(conf), 2), "layer": layer, "source": source,
            "score": 1.0 if verdict == "pass" else (0.5 if verdict == "uncertain" else 0.0)}


def ts(sec: float) -> str:
    sec = max(0, int(round(sec)))
    return f"{sec // 60:02d}:{sec % 60:02d}"


# ------------------------------------------------------------------ layer 1: deterministic rules
def layer1(row: dict, f: dict) -> dict | None:
    """Rule rows (verification rule:*). f: facts gathered by the service (film probe, trajectory, storyboard)."""
    v = row["verification"]
    code = row["code"]
    film = f.get("film") or {}
    if v == "rule:playable":
        if not film.get("exists"):
            return res(code, "fail", "没有成片文件", stage="合成交付", layer=1)
        if not film.get("decodable"):
            return res(code, "fail", f"成片无法解码：{film.get('decode_error', '')[:80]}", stage="合成交付", layer=1)
        bad = [f"{ts(a)}-{ts(b)} 黑屏" for a, b in film.get("black") or []] + [f"{ts(a)}-{ts(b)} 静帧" for a, b in film.get("freeze") or []]
        if bad:
            return res(code, "fail", "检测到" + "、".join(bad[:4]), stage="视频生成", evidence=bad[:6], layer=1)
        return res(code, "pass", f"成片 {film.get('duration_s', 0):.1f} 秒完整解码，未检测到超过 1 秒的黑屏或 3 秒以上的静帧", layer=1)
    if v == "rule:duration":
        d, want = film.get("duration_s") or 0, f.get("target_duration") or 0
        if not want:
            return res(code, "pass", f"需求没有写时长，成片 {d:.1f} 秒", layer=1, conf=0.9)
        dev = abs(d - want) / want
        ok = dev <= 0.2
        return res(code, "pass" if ok else "fail", f"成片 {d:.1f} 秒，需求 {want:g} 秒，偏差 {dev:.0%}", stage="分镜", layer=1,
                   evidence=[f"00:00-{ts(d)}"])
    if v == "rule:aspect":
        w, h = film.get("width") or 0, film.get("height") or 0
        want = f.get("aspect") or ""
        got = "16:9" if w > h else ("9:16" if h > w else "1:1")
        if not want:
            return res(code, "pass", f"需求没有写画幅，成片 {w}x{h}", layer=1, conf=0.9)
        return res(code, "pass" if got == want else "fail", f"成片 {w}x{h}（{got}），需求 {want}", stage="合成交付", layer=1)
    if v == "rule:audio_track":
        if not film.get("has_audio"):
            return res(code, "fail", "成片没有音轨", stage="视频生成", layer=1)
        silent = f.get("silent_dialogue_segments") or []
        if silent:
            return res(code, "fail", f"有台词的片段没有声音：{'、'.join(silent)}", stage="视频生成", evidence=silent, layer=1)
        return res(code, "pass", f"成片有音轨；{f.get('dialogue_shots', 0)} 个有台词的镜头所在片段都有声音（视频模型原生生成）", layer=1)
    if v == "rule:trajectory":
        errs = f.get("tool_errors") or []
        if not f.get("completed", True):
            return res(code, "fail", "流程没有走完", stage="流程", layer=1)
        if errs:
            return res(code, "fail", f"有未处理的工具调用错误：{'；'.join(errs[:2])}", stage="流程", evidence=errs[:4], layer=1)
        return res(code, "pass", f"流程走完，{f.get('tool_calls', 0)} 次调用没有未处理的错误", layer=1)
    if v == "rule:pace":
        shots = f.get("shots") or []
        if not shots:
            return res(code, "uncertain", "没有分镜数据", stage="分镜", layer=1, conf=0.5)
        avg = sum(float(s.get("duration") or 0) for s in shots) / len(shots)
        static = [s["id"] for s in shots if float(s.get("duration") or 0) > 4 and not s.get("dialogue") and not s.get("narration")]
        ok = avg <= 3.5 and not static
        why = f"{len(shots)} 个镜头，平均 {avg:.1f} 秒" + (f"；无台词超过 4 秒的镜头：{'、'.join(static[:5])}" if static else "")
        return res(code, "pass" if ok else "fail", why, stage="分镜", evidence=static[:5], layer=1)
    if v == "rule:slop":
        by_word: dict[str, list[str]] = {}
        for s in f.get("shots") or []:
            for w in SLOP:
                if w in (s.get("action") or ""):
                    by_word.setdefault(f"分镜「{w}」", []).append(s["id"])
        for i, p in enumerate(f.get("prompts") or [], 1):
            for w in SLOP:
                if w in p:
                    by_word.setdefault(f"片段提示词「{w}」", []).append(f"G{i:02d}")
        def span(ids):
            return ids[0] if len(ids) == 1 else f"{ids[0]}-{ids[-1]}（{len(ids)} 处）"
        hits = [f"{span(ids)} {k}" for k, ids in by_word.items()]
        return res(code, "fail" if hits else "pass", ("出现空泛词：" + "；".join(hits[:4])) if hits else "分镜和片段提示词里没有空泛套话",
                   stage="片段提示词" if any("提示词" in k for k in by_word) else "分镜", evidence=[span(v) for v in by_word.values()][:4], layer=1)
    return None


def board_fields(f: dict) -> dict:
    """A2 invariant check, reported with the layer-1 results (not a rubric row): one event per shot with start/end state."""
    shots = f.get("shots") or []
    if not shots:
        return {"ok": False, "reason": "没有分镜", "missing": []}
    if not any("start_state" in s for s in shots):
        return {"ok": None, "reason": "这条成片生成于分镜字段（起止状态、动作数量）接入之前，字段缺失不计为失败", "missing": []}
    miss = [s["id"] for s in shots if not s.get("start_state") or not s.get("end_state") or int(s.get("action_count") or 0) != 1]
    return {"ok": not miss, "reason": "每个镜头一个事件、写明起止状态" if not miss else f"字段不全：{'、'.join(miss[:6])}", "missing": miss}


# ------------------------------------------------------------------ layer 2: prompts for the models
FOUR = ('只输出 JSON：{"items":[{"code":"评分项代码","verdict":"pass|fail|uncertain","reason":"看到/听到了什么，一句话",'
        '"evidence":["S03 或 00:18-00:24"],"failure_stage":"剧本|主体设计|分镜|片段提示词|视频生成|合成交付|流程|空",'
        '"confidence":0.0}]}')


def text_messages(rows: list[dict], main_dim: str, ctx: str) -> tuple[str, str]:
    system = ("你是后训练数据团队的标注员，严格按下面的标注 SOP 给一条视频 Agent 的执行打标注。只根据给你的文字材料判断。\n\n"
              + base_text() + "\n\n" + sub_skill(main_dim) + "\n\n" + FOUR)
    items = "\n".join(f"- {r['code']}：{r['description']}（{r['rationale']}）" for r in rows)
    return system, f"要标注的评分项：\n{items}\n\n材料：\n{ctx}"


def film_prompt(rows: list[dict], main_dim: str, start: float, end: float, ctx: str) -> str:
    items = "\n".join(f"- {r['code']}：{r['description']}" +
                      ("（只判断本片段是否出现，出现即通过）" if r.get("aggregate") == "any" else "") for r in rows)
    return ("你是后训练数据团队的标注员，看这段视频的画面、听它的声音，按标注 SOP 逐项判断。"
            f"这段是整片的 {ts(start)}-{ts(end)}，证据里的时间戳请写整片时间（片内时间加 {start:.0f} 秒）。\n\n"
            + sub_skill(main_dim) + f"\n\n评分项：\n{items}\n\n分镜参考（镜头号与时间）：\n{ctx}\n\n" + FOUR)


def merge_slices(code: str, parts: list[dict], aggregate: str = "all") -> dict:
    """Presence checks select a passing slice. Continuity checks require every slice."""
    parts = [p for p in parts if p]
    if not parts:
        return res(code, "uncertain", "没有拿到模型结论", stage="", conf=0.3, source="qwen3.8-omni-flash")
    if aggregate == "any":
        for verdict in ("pass", "uncertain", "fail"):
            matches = [p for p in parts if p.get("verdict") == verdict]
            if matches:
                return dict(max(matches, key=lambda p: p.get("confidence") or 0))
    fails = [p for p in parts if p.get("verdict") == "fail"]
    pick = fails or [p for p in parts if p.get("verdict") == "uncertain"] or parts
    ev = [e for p in pick for e in p.get("evidence") or []]
    conf = min(float(p.get("confidence") or 0.5) for p in pick)
    verdict = "fail" if fails else ("uncertain" if pick[0].get("verdict") == "uncertain" else "pass")
    reason = "；".join(dict.fromkeys(p.get("reason", "") for p in pick if p.get("reason")))[:300]
    return res(code, verdict, reason or "各切片均通过", stage=(fails[0].get("failure_stage") if fails else "") or "",
               evidence=ev[:6], conf=conf, source="qwen3.8-omni-flash")


# ------------------------------------------------------------------ offline fallback (no model call; marked as such)
def offline(row: dict, f: dict) -> dict:
    code, v = row["code"], row["verification"]
    shots = f.get("shots") or []
    film = f.get("film") or {}
    tag = "离线规则标注（未调用模型）："
    if v == "llm:text":
        if code.endswith("SUBTX"):
            direct = [s["id"] for s in shots if DIRECT_FEELING.search(s.get("dialogue") or "")]
            return res(code, "fail" if direct else "pass", tag + (f"直白说出情绪的台词：{'、'.join(direct)}" if direct else "台词里没有直白说出情绪"),
                       stage="剧本", evidence=direct, conf=0.6, source="offline")
        if code.endswith("TURNS"):
            multi = [s["id"] for s in shots if len([c for c in (s.get("characters") or []) if c]) > 2 and s.get("dialogue")]
            return res(code, "pass" if not multi else "uncertain", tag + "对白镜头每镜一个说话人", stage="分镜", evidence=multi, conf=0.6, source="offline")
        if code.endswith("ESTAB"):
            firsts = f.get("segment_first_sizes") or []
            wide = sum(1 for z in firsts if z in ("大远景", "远景", "全景"))
            return res(code, "pass" if wide else "fail", tag + f"{len(firsts)} 个片段中 {wide} 个以远景/全景开场", stage="分镜", conf=0.6, source="offline")
        if code.endswith("FACT"):
            extra = f.get("unsupported_numbers") or []
            return res(code, "fail" if extra else "uncertain", tag + (f"旁白里出现需求没有的数字：{'、'.join(extra)}" if extra else "没有发现编造的数字，但事实准确性需要模型核对"),
                       stage="剧本", evidence=extra, conf=0.55, source="offline")
        if code.endswith("ARC"):
            n = f.get("script_scenes") or 0
            return res(code, "uncertain", tag + f"剧本 {n} 场，结构完整性需要模型判断", stage="剧本", conf=0.5, source="offline")
        return res(code, "uncertain", tag + "这一项需要 qwen4-max 读材料判断", conf=0.5, source="offline")
    if v == "omni:film":
        if not film.get("exists"):
            return res(code, "uncertain", tag + "没有真实成片（演示数据），无法看画面", conf=0.4, source="offline")
        if code.endswith(("LIPS", "VO")) and not film.get("has_audio"):
            return res(code, "fail", tag + "成片没有音轨", stage="视频生成", conf=0.9, source="offline")
        return res(code, "uncertain", tag + "画面和声音需要 qwen3.8-omni-flash 判断", conf=0.45, source="offline")
    return res(code, "uncertain", tag + "未知的检查方式", conf=0.3, source="offline")


# ------------------------------------------------------------------ combine
def combine(rows: list[dict], results: dict[str, dict]) -> dict:
    total = sum(r["weight"] for r in rows) or 100
    score = sum(r["weight"] * results[r["code"]]["score"] for r in rows if r["code"] in results) * 100 / total
    hard_fail = [r["code"] for r in rows if r["type"] == "hard" and results.get(r["code"], {}).get("verdict") == "fail"]
    reasons = []
    low = [c for c, x in results.items() if x["confidence"] < CONF_REVIEW]
    if low:
        reasons.append(f"置信度低于 {CONF_REVIEW}：{'、'.join(low)}")
    rule = {c: x for c, x in results.items() if x["layer"] == 1}
    model = {c: x for c, x in results.items() if x["layer"] == 2 and x["source"] not in ("offline",)}
    conflict = []
    if rule.get("H-AUDIO", {}).get("verdict") == "fail":
        conflict += [c for c, x in model.items() if c.endswith(("LIPS", "VO")) and x["verdict"] == "pass"]
    if rule.get("H-PLAY", {}).get("verdict") == "fail":
        conflict += [c for c, x in model.items() if x["verdict"] == "pass" and c.endswith(("LOOK", "FACE", "SPACE"))]
    if conflict:
        reasons.append(f"规则与模型结论冲突：{'、'.join(conflict)}")
    if not hard_fail and abs(score - PASS_LINE) <= BORDER:
        reasons.append(f"加权分 {score:.1f} 落在及格线 {PASS_LINE:g}±{BORDER:g} 内")
    verdict = "fail" if hard_fail else ("pass" if score >= PASS_LINE else "fail")
    fails = [results[c] for c in results if results[c]["verdict"] == "fail"]
    stages = {}
    for x in fails:
        if x["failure_stage"]:
            stages[x["failure_stage"]] = stages.get(x["failure_stage"], 0) + 1
    main_stage = max(stages, key=stages.get) if stages else ""
    return {"score": round(score, 1), "hard_pass": not hard_fail, "hard_fail": hard_fail, "verdict": verdict,
            "needs_review": bool(reasons), "review_reasons": reasons, "failure_stage": main_stage,
            "failure_owner": owner(main_stage), "confidence": round(min((x["confidence"] for x in results.values()), default=1.0), 2)}
