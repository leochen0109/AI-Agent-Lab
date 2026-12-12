"""wf-rules-v6: independent checks of a V6 native audio-video project (../../V6_Spec.md §3, B2/B3).

Input is the Video Agent project JSON (GET /api/projects/{pid}) plus the task's V6 rubric. Every check reads the
project itself, never the agent's own `checks` verdicts (platform invariant 2: independence of grading). Each rubric
row carries its parameters in `expected` (JSON) and its check in `verification` ("stage:<check>").

Rows come back in pipeline order so the first failing hard row is the first failing stage (invariant 3)."""
from __future__ import annotations

import json
import re

RULES_VERSION = "wf-rules-v6"
STATIC_MAX_S = 4
TOLERANCE = 0.15

# pipeline order of the checks (first failing hard row = failure category)
ORDER = ["intake", "aspect", "script", "anchors", "rhythm", "lines", "prompts", "tools", "delivery", "duration"]
STAGE_OF = {"intake": "Intake", "script": "Script", "anchors": "Anchors", "rhythm": "Storyboard", "lines": "Storyboard",
            "prompts": "Prompts", "tools": "Tool Calls", "delivery": "Assembly", "duration": "Assembly", "aspect": "Intake"}


def _norm(t: str) -> str:
    return re.sub(r"[\s，。！？、,.!?：:“”\"'「」…—-]+", "", str(t or "")).lower()


def _shots(p: dict) -> list[dict]:
    return list(p.get("shots") or [])


def _segments(p: dict) -> list[dict]:
    return list(p.get("segments") or [])


def board_text(p: dict) -> str:
    sc = p.get("script") or {}
    parts = [sc.get("title", ""), sc.get("logline", ""), sc.get("summary", "")]
    for scene in sc.get("scenes") or []:
        parts.append(scene.get("summary", ""))
        parts += [ln.get("text", "") for ln in scene.get("lines") or []]
    for s in _shots(p):
        parts += [s.get("action", ""), s.get("dialogue", ""), s.get("narration", ""), s.get("sfx", "")]
    for g in _segments(p):
        parts += [g.get("music", ""), g.get("ambience", "")]
    return "\n".join(x for x in parts if x)


def _row(c: dict, passed: bool | None, score: float, evidence: str, confidence: float = 1.0, na: bool = False) -> dict:
    return {"code": c.get("code"), "dimension": c.get("dimension"), "type": c.get("type"), "weight": float(c.get("weight") or 0),
            "verification": c.get("verification"), "stage_id": c.get("stage_id", ""), "passed": passed,
            "score": round(float(score), 4), "na": na, "confidence": confidence, "evidence": evidence[:600],
            "rationale": c.get("rationale", ""), "weight_source": c.get("weight_source", "")}


def _params(c: dict) -> dict:
    try:
        v = json.loads(c.get("expected") or "{}")
        return v if isinstance(v, dict) else {}
    except (TypeError, ValueError):
        return {}


# ------------------------------------------------------------------ hard checks
def check_intake(p: dict, prm: dict) -> tuple[bool, float, str]:
    if prm.get("must_ask"):
        asked = not p.get("script") and any(e.get("role") == "assistant" and re.search(r"[?？]", e.get("text", ""))
                                            for e in p.get("chat") or [])
        return asked, 1.0 if asked else 0.0, "信息不足的需求：Agent 先提问、没有自行开工" if asked else "需求信息不足，但 Agent 没有先问就开工了"
    ok = bool(p.get("script"))
    return ok, 1.0 if ok else 0.0, "已根据需求开工并产出剧本" if ok else "没有产出剧本"


def check_script(p: dict, prm: dict) -> tuple[bool, float, str]:
    sc = p.get("script") or {}
    n = sum(len(s.get("lines") or []) for s in sc.get("scenes") or [])
    ok = bool(sc.get("scenes")) and n > 0
    return ok, 1.0 if ok else 0.0, f"剧本 {len(sc.get('scenes') or [])} 场 {n} 行"


def check_anchors(p: dict, prm: dict) -> tuple[bool, float, str]:
    an = p.get("anchors") or []
    names = {a.get("name") for a in an}
    used = {x for s in _shots(p) for x in [*(s.get("characters") or []), *(s.get("props") or []), s.get("scene")] if x}
    unknown = sorted(used - names)
    ok = bool(an) and not unknown
    return ok, 1.0 if ok else 0.0, (f"{len(an)} 个锚点，镜头引用全部有效" if ok else
                                    f"镜头引用了不存在的锚点：{'、'.join(unknown)[:120]}" if unknown else "没有锚点")


def check_rhythm(p: dict, prm: dict) -> tuple[bool, float, str]:
    shots, segs = _shots(p), _segments(p)
    if not segs:
        return False, 0.0, "没有片段分镜（不是 V6 原生管线的项目）"
    bad = []
    for s in shots:
        d = float(s.get("duration") or 0)
        if d > STATIC_MAX_S and not (s.get("dialogue") or s.get("narration")):
            bad.append(f"{s['id']} 无台词 {d:g}s")
    by = {s["id"]: s for s in shots}
    for g in segs:
        ids = g.get("shot_ids") or []
        dur = sum(float(by[i].get("duration") or 0) for i in ids if i in by)
        if dur >= 5 and len(ids) < 2:
            bad.append(f"{g['id']} {dur:g}s 只有 1 个镜头")
    avg = sum(float(s.get("duration") or 0) for s in shots) / max(1, len(shots))
    score = 1.0 - len(bad) / max(1, len(shots))
    ok = not bad
    return ok, max(0.0, score), (f"{len(segs)} 段 {len(shots)} 镜，平均每镜 {avg:.1f}s，没有静止长镜" if ok
                                 else "节奏问题：" + "；".join(bad[:6]))


def check_lines(p: dict, prm: dict) -> tuple[bool, float, str]:
    want = [x for x in prm.get("lines") or [] if x]
    said = _norm("".join((s.get("dialogue") or "") + (s.get("narration") or "") for s in _shots(p)))
    miss = [x for x in want if _norm(x) not in said]
    ok = not miss
    return ok, (len(want) - len(miss)) / max(1, len(want)), ("需求里指定的台词/旁白全部原文出现" if ok
                                                              else f"缺少指定台词：{'；'.join(miss)[:200]}")


def check_prompts(p: dict, prm: dict) -> tuple[bool, float, str]:
    segs = _segments(p)
    by = {s["id"]: s for s in _shots(p)}
    bad = []
    for g in segs:
        pr = _norm(g.get("prompt") or "")
        if not pr:
            bad.append(f"{g['id']} 没有提示词")
            continue
        for sid in g.get("shot_ids") or []:
            s = by.get(sid) or {}
            for k in ("dialogue", "narration"):
                if s.get(k) and _norm(s[k]) not in pr:
                    bad.append(f"{sid} 的{('台词' if k == 'dialogue' else '旁白')}没进片段提示词")
        cited = [int(x) for x in re.findall(r"图(\d+)", g.get("prompt") or "")]
        if cited and max(cited) > len(g.get("refs") or []):
            bad.append(f"{g['id']} 引用了图{max(cited)} 但只发送 {len(g.get('refs') or [])} 张参考图")
        n_cuts = len(re.findall(r"第\d+个镜头\[", g.get("prompt") or ""))
        if n_cuts != len(g.get("shot_ids") or []):
            bad.append(f"{g['id']} 提示词里 {n_cuts} 个镜头，分镜里 {len(g.get('shot_ids') or [])} 个")
    ok = bool(segs) and not bad
    return ok, 1.0 - len(bad) / max(1, len(segs) * 2), ("每个片段提示词都带齐镜头、台词和参考图" if ok else "；".join(bad[:6]) or "没有片段")


def check_tools(p: dict, prm: dict) -> tuple[bool, float, str]:
    segs = _segments(p)
    done = [g for g in segs if g.get("status") == "done" and g.get("video")]
    failed = [g["id"] for g in segs if g.get("status") == "failed"]
    ok = bool(segs) and len(done) == len(segs)
    return ok, len(done) / max(1, len(segs)), (f"{len(done)}/{len(segs)} 个片段视频生成成功" +
                                               (f"，失败：{'、'.join(failed)}" if failed else ""))


def check_delivery(p: dict, prm: dict) -> tuple[bool, float, str]:
    o = p.get("output") or {}
    ok = bool(o.get("video")) and not o.get("stale") and float(o.get("audio_track") or 0) > 0
    return ok, 1.0 if ok else 0.0, (f"成片 {o.get('duration')}s，视频轨 {o.get('video_track')}s / 音频轨 {o.get('audio_track')}s"
                                    if o.get("video") else "没有成片")


def check_duration(p: dict, prm: dict) -> tuple[bool, float, str]:
    target = float(prm.get("target_s") or 0)
    o = p.get("output") or {}
    got = float(o.get("duration") or 0) or sum(float(g.get("duration") or 0) for g in _segments(p))
    if not target:
        return True, 1.0, "需求没有指定时长"
    dev = abs(got - target) / target
    ok = dev <= TOLERANCE
    return ok, max(0.0, 1 - dev), f"目标 {target:g}s，实际 {got:g}s（偏差 {dev * 100:.0f}%，容差 {TOLERANCE * 100:.0f}%）"


def check_aspect(p: dict, prm: dict) -> tuple[bool, float, str]:
    want = prm.get("aspect")
    got = (p.get("settings") or {}).get("aspect")
    ok = not want or want == got
    return ok, 1.0 if ok else 0.0, f"要求 {want}，项目 {got}" if want else "需求没有指定画幅"


HARD = {"intake": check_intake, "script": check_script, "anchors": check_anchors, "rhythm": check_rhythm,
        "lines": check_lines, "prompts": check_prompts, "tools": check_tools, "delivery": check_delivery,
        "duration": check_duration, "aspect": check_aspect}


# ------------------------------------------------------------------ soft checks (purpose of the taxonomy leaf)
def soft_check(p: dict, c: dict) -> tuple[float, str, float]:
    """(score 0..1, evidence, confidence). Keyword and structure heuristics: cheap, deterministic, and marked with a
    lower confidence than the hard rules, so a borderline soft score is routed to human review, never trusted blindly."""
    prm = _params(c)
    kind = prm.get("kind")
    text = _norm(board_text(p))
    shots = _shots(p)
    if kind == "keywords":
        kws = [k for k in prm.get("keywords") or [] if k]
        hit = [k for k in kws if _norm(k) in text]
        sc = len(hit) / max(1, len(kws))
        return sc, f"命中 {len(hit)}/{len(kws)}：{'、'.join(hit)[:120]}" + (f"；缺：{'、'.join(k for k in kws if k not in hit)[:120]}" if len(hit) < len(kws) else ""), 0.7
    if kind == "close_share":
        close = [s for s in shots if s.get("shot_size") in ("特写", "大特写", "近景")]
        share = len(close) / max(1, len(shots))
        want = float(prm.get("min", 0.4))
        return min(1.0, share / want), f"近景/特写占 {share * 100:.0f}%（目标 ≥ {want * 100:.0f}%）", 0.8
    if kind == "pace":
        avg = sum(float(s.get("duration") or 0) for s in shots) / max(1, len(shots))
        want = float(prm.get("max_avg", 3.5))
        return (1.0 if avg <= want else max(0.0, 1 - (avg - want) / want)), f"平均每镜 {avg:.1f}s（目标 ≤ {want:g}s）", 0.9
    if kind == "sound_design":
        segs = _segments(p)
        full = [g for g in segs if g.get("music") and g.get("ambience")]
        return len(full) / max(1, len(segs)), f"{len(full)}/{len(segs)} 个片段写了配乐和环境声", 0.8
    if kind == "variety":
        sizes = {s.get("shot_size") for s in shots}
        want = int(prm.get("min", 3))
        return min(1.0, len(sizes) / want), f"用了 {len(sizes)} 种景别：{'、'.join(sorted(x for x in sizes if x))}", 0.9
    if kind == "narration":
        n = sum(1 for s in shots if s.get("narration"))
        want = int(prm.get("min", 2))
        return min(1.0, n / want), f"{n} 个镜头有旁白（目标 ≥ {want}）", 0.85
    if kind == "reveal":
        words = prm.get("keywords") or ["原来", "竟然", "其实", "没想到", "结果"]
        hits = [w for w in words if w in board_text(p)]
        segs = len(_segments(p))
        sc = (0.5 if hits else 0.0) + (0.5 if segs >= 2 else 0.0)
        return sc, f"反转揭示词：{'、'.join(hits) or '无'}；片段数 {segs}（铺垫与揭示至少两段）", 0.6
    if kind == "no_dialogue":
        n = sum(1 for s in shots if s.get("dialogue"))
        return (1.0 if n == 0 else max(0.0, 1 - n / max(1, len(shots)))), f"{n} 个镜头有台词（MV 以音乐为主）", 0.8
    return 0.0, f"未知的软性检查 {kind}", 0.5


def run(p: dict, criteria: list[dict], exec_status: str = "succeeded") -> dict:
    """Score a native project against its V6 rubric. Returns rows (pipeline order) plus the wf-scoring summary."""
    rows = []
    hard = sorted([c for c in criteria if c.get("type") == "hard"],
                  key=lambda c: ORDER.index(c["verification"].split(":", 1)[-1]) if c["verification"].split(":", 1)[-1] in ORDER else 99)
    for c in hard:
        check = c["verification"].split(":", 1)[-1]
        fn = HARD.get(check)
        if not fn:
            rows.append(_row(c, None, 0.0, f"未知检查 {check}", na=True))
            continue
        ok, sc, ev = fn(p, _params(c))
        rows.append(_row(c, ok, 1.0 if ok else sc * 0.5, ev))
    for c in [c for c in criteria if c.get("type") != "hard"]:
        sc, ev, conf = soft_check(p, c)
        thr = float(c.get("threshold") or 0.6)
        rows.append(_row(c, sc >= thr, sc, ev, confidence=conf))
    hard_rows = [r for r in rows if r["type"] == "hard" and not r["na"]]
    hard_pass = all(r["passed"] for r in hard_rows)
    wsum = sum(r["weight"] for r in rows if not r["na"]) or 1.0
    weighted = sum(r["weight"] * r["score"] for r in rows if not r["na"]) / wsum
    success = exec_status == "succeeded" and hard_pass and weighted >= 0.7
    low_conf = [r for r in rows if r["type"] != "hard" and r["confidence"] < 0.75 and abs(r["score"] - float(0.6)) < 0.25]
    verdict = "pass" if success else "fail"
    if success and low_conf:
        verdict = "needs_review"
    first = next((r for r in rows if r["type"] == "hard" and r["passed"] is False), None)
    category = STAGE_OF.get(first["verification"].split(":", 1)[-1], "") if first else ("" if success else "Quality")
    return {"rules_version": RULES_VERSION, "rows": rows, "weighted_score": round(weighted, 4), "hard_pass": hard_pass,
            "success": success, "verdict": verdict, "failure_category": category,
            "failure_reason": (first or {}).get("evidence", "" if success else "软性指标未达到 0.7"),
            "review_reasons": [f"{r['dimension']} 置信度 {r['confidence']}，分数 {r['score']} 接近阈值" for r in low_conf]}
