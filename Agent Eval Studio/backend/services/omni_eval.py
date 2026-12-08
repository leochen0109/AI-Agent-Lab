"""Omni (all-modal) model evaluation, 2026-12-08: qwen3.8-omni-flash vs qwen3.5-omni-plus on small multimodal
understanding / QC items (character attribute, keyframe counting, prompt-image alignment, text in frame, audio cue QC).

Two run modes, both started from the /models/ page:
  local  - no model call, $0. A deterministic simulation with demo presets; every column is marked "simulated".
  real   - DashScope OpenAI-compatible streaming calls (first-token time is measured). Never starts without a
           configured key, the estimate and an explicit confirm_real; it runs in a background thread, reports
           progress per model, can be cancelled and retried (only the missing or failed items are called again).
Items are synthetic images / a synthetic WAV generated here with known ground truth, so scoring is rule-based and needs
no judge model. Results live in ModelEval.data (role "omni"); nothing touches benchmark runs or the frozen release."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import random
import struct
import threading
import time
import wave
from pathlib import Path

import requests
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import config
from ..core.db import session
from ..core.ids import new_id
from ..models import ModelEval

OMNI_MODELS = ("qwen3.8-omni-flash", "qwen3.5-omni-plus")
SUBSET = "omni-5"
JUDGE = "rule-based (ground truth)"
# rows: id, category, media, question, accepted answers (lowercase substrings), plausible wrong answers
ITEMS = [
    {"id": "omni_char_color", "title": "角色图：上衣颜色", "category": "character_image", "media": "image",
     "question": "图中人物上衣是什么颜色？只回答颜色。", "accept": ["蓝", "blue"], "wrong": ["红色", "绿色"]},
    {"id": "omni_keyframe_count", "title": "关键帧：圆形数量", "category": "keyframe", "media": "image",
     "question": "图中有几个圆形？只回答数字。", "accept": ["3", "三"], "wrong": ["2", "4"]},
    {"id": "omni_prompt_align", "title": "图生提示词对齐", "category": "prompt_alignment", "media": "image",
     "question": "提示词是：“左边是蓝色圆形，右边是红色方块”。图片与提示词是否一致？只回答“一致”或“不一致”。",
     "accept": ["不一致", "inconsistent", "mismatch"], "wrong": ["一致"]},
    {"id": "omni_text_in_frame", "title": "画面文字识别", "category": "frame_text", "media": "image",
     "question": "画面中的文字是什么？", "accept": ["50"], "wrong": ["SALE 30%", "SALE 20%"]},
    {"id": "omni_audio_cues", "title": "音频质检：提示音次数", "category": "audio_qc", "media": "audio",
     "question": "这段音频里有几声提示音？只回答数字。", "accept": ["3", "三"], "wrong": ["2", "4"]},
]
# demo presets of the SIMULATION only (not measurements): per-item pass probability, first-token and total time, tokens
PRESETS = {
    "qwen3.8-omni-flash": {"p": 0.62, "ttft_s": (0.5, 1.4), "total_s": (1.2, 3.5), "in": {"image": 900, "audio": 600}, "out": (60, 140)},
    "qwen3.5-omni-plus": {"p": 0.92, "ttft_s": (0.9, 2.4), "total_s": (2.5, 7.5), "in": {"image": 1300, "audio": 900}, "out": (90, 220)},
}
DEFAULT_PRESET = {"p": 0.75, "ttft_s": (0.8, 2.0), "total_s": (2.0, 6.0), "in": {"image": 1100, "audio": 750}, "out": (80, 180)}
EST_OUT_TOKENS = 200
ACTIVE: set[str] = set()
CANCEL: set[str] = set()


# ------------------------------------------------------------------ media (synthetic, known ground truth)
def media_dir() -> Path:
    d = config.DATA_DIR / "omni"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _png(item_id: str) -> bytes:
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 220), "white")
    d = ImageDraw.Draw(im)
    if item_id == "omni_char_color":
        d.ellipse((130, 20, 190, 80), fill=(240, 200, 160), outline="black")              # head
        d.rectangle((115, 85, 205, 160), fill=(30, 80, 200), outline="black")             # blue shirt
        d.rectangle((130, 160, 150, 210), fill=(60, 60, 60)); d.rectangle((170, 160, 190, 210), fill=(60, 60, 60))
    elif item_id == "omni_keyframe_count":
        for i in range(3):
            d.ellipse((30 + i * 60, 40, 80 + i * 60, 90), fill=(235, 190, 30), outline="black")
        for i in range(2):
            d.rectangle((60 + i * 90, 130, 110 + i * 90, 180), fill=(40, 160, 80), outline="black")
    elif item_id == "omni_prompt_align":                # the picture has a RED square on the left and a BLUE circle on the right
        d.rectangle((40, 60, 140, 160), fill=(220, 40, 40), outline="black")
        d.ellipse((190, 60, 290, 160), fill=(40, 70, 220), outline="black")
    elif item_id == "omni_text_in_frame":
        from PIL import ImageFont
        try:
            font = ImageFont.load_default(size=44)
        except TypeError:
            font = ImageFont.load_default()
        d.text((40, 80), "SALE 50%", fill="black", font=font)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _wav() -> bytes:
    rate, buf = 16000, io.BytesIO()
    frames = bytearray()
    for _ in range(3):                                   # three 0.25 s beeps of 880 Hz with 0.35 s of silence
        frames += b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * 880 * i / rate))) for i in range(rate // 4))
        frames += b"\x00\x00" * int(rate * 0.35)
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(bytes(frames))
    return buf.getvalue()


def media_bytes(item_id: str) -> tuple[bytes, str]:
    item = next(i for i in ITEMS if i["id"] == item_id)
    ext, ctype = ("wav", "audio/wav") if item["media"] == "audio" else ("png", "image/png")
    f = media_dir() / f"{item_id}.{ext}"
    if not f.exists():
        f.write_bytes(_wav() if ext == "wav" else _png(item_id))
    return f.read_bytes(), ctype


# ------------------------------------------------------------------ scoring
def score(item: dict, answer: str) -> tuple[bool, float]:
    a = (answer or "").strip().lower()
    ok = any(x.lower() in a for x in item["accept"])
    return ok, 1.0 if ok else 0.0


def parse_answer(text: str) -> tuple[str, str]:
    """The model is asked for JSON {"answer", "reason"}; anything else is kept as the answer with an empty reason."""
    t = (text or "").strip()
    try:
        j = json.loads(t[t.index("{"):t.rindex("}") + 1])
        return str(j.get("answer", "")).strip(), str(j.get("reason", "")).strip()
    except (ValueError, AttributeError):
        return t[:300], ""


# ------------------------------------------------------------------ helpers
def _price(model: str) -> tuple[float, float] | None:
    return config.MODEL_PRICES.get(model)


def _usd(model: str, tin: float, tout: float) -> float | None:
    p = _price(model)
    return None if p is None else round((tin * p[0] + tout * p[1]) / 1e6, 6)


def estimate(models: list[str], subset: str = SUBSET) -> dict:
    if subset != SUBSET:
        raise ValueError(f"unknown omni task set {subset!r}")
    rows = []
    for m in models:
        pre = PRESETS.get(m, DEFAULT_PRESET)
        tin = sum(pre["in"][i["media"]] for i in ITEMS)
        usd = _usd(m, tin, EST_OUT_TOKENS * len(ITEMS))
        rows.append({"model": m, "tasks": len(ITEMS), "usd": usd and round(usd, 4), "priced": usd is not None})
    return {"subset": subset, "tasks": len(ITEMS), "models": rows, "usd_total": round(sum(r["usd"] or 0 for r in rows), 4),
            "minutes": max(1, round(len(models) * len(ITEMS) * 6 / 60)),
            "basis": "estimate: about 1k input tokens per image and 0.8k per audio clip, 200 output tokens, x config.MODEL_PRICES "
                     "(placeholder prices for the Omni models, override with LDPS_MODEL_PRICES); the provider's bill is the truth"}


def has_key() -> bool:
    return bool(config.dashscope_key())


def _data(me: ModelEval) -> dict:
    return dict(me.data or {})


def _save(me_id: str, fn) -> None:
    with session() as s:
        me = s.get(ModelEval, me_id)
        d = json.loads(json.dumps(me.data or {}))
        fn(d)
        me.data = d


def create(s: Session, models: list[str], mode: str, name: str = "", who: str = "") -> ModelEval:
    models = list(dict.fromkeys(m for m in models if m))
    if len(models) < 2:
        raise ValueError("pick at least two models to compare")
    if not all(config.valid_model_name(m) for m in models):
        raise ValueError("not a model name")
    if mode not in ("local", "real"):
        raise ValueError("mode must be local or real")
    est = estimate(models)
    me = ModelEval(id=new_id("me"), name=name or f"{' vs '.join(models)} · Omni-5 · {'local' if mode == 'local' else 'live'}",
                   role="omni", models=models, dataset_version_id="", subset=SUBSET, judge_model=JUDGE, status="pending",
                   estimate={"mode": mode, **est}, run_ids={}, created_by=who,
                   data={"mode": mode, "results": {m: {} for m in models}, "cancel": False})
    s.add(me)
    s.flush()
    return me


# ------------------------------------------------------------------ local simulation
def simulate(model: str, item: dict) -> dict:
    pre = {**DEFAULT_PRESET, **PRESETS.get(model, {})}
    rng = random.Random(int(hashlib.sha256(f"omni|{model}|{item['id']}".encode()).hexdigest(), 16))
    good = rng.random() < pre["p"]
    if good:
        ans = item["accept"][0] if item["accept"][0] not in ("3",) else "3"
        reason = {"character_image": "上衣区域主色为蓝色。", "keyframe": "逐个数了黄色圆形。", "prompt_alignment": "图中左边是红色方块，右边是蓝色圆形，与提示词相反。",
                  "frame_text": "画面中央文字为 SALE 50%。", "audio_qc": "听到三段间隔均匀的短促提示音。"}[item["category"]]
    else:
        ans = rng.choice(item["wrong"])
        reason = "（模拟）判断依据不充分，结果有误。"
    lo, hi = pre["total_s"]
    total = round(rng.uniform(lo, hi), 2)
    ttft = round(min(rng.uniform(*pre["ttft_s"]), total * 0.8), 2)
    return {"answer": ans, "reason": reason, "latency_s": total, "ttft_s": ttft,
            "tokens_in": int(pre["in"][item["media"]] * rng.uniform(.9, 1.1)), "tokens_out": int(rng.uniform(*pre["out"])), "error": "", "source": "simulated"}


def run_local(me_id: str) -> None:
    with session() as s:
        me = s.get(ModelEval, me_id)
        models = list(me.models)
    for m in models:
        for it in ITEMS:
            r = simulate(m, it)
            ok, sc = score(it, r["answer"])
            r.update(ok=ok, score=sc)
            _save(me_id, lambda d, m=m, it=it, r=r: d["results"].setdefault(m, {}).__setitem__(it["id"], r))
    with session() as s:
        s.get(ModelEval, me_id).status = "done"


# ------------------------------------------------------------------ real calls
def call_model(model: str, item: dict, timeout: float = 120) -> dict:
    """One streaming DashScope call. First-token time is the time to the first content delta."""
    raw, ctype = media_bytes(item["id"])
    b64 = base64.b64encode(raw).decode()
    media = ({"type": "input_audio", "input_audio": {"data": f"data:;base64,{b64}", "format": "wav"}} if item["media"] == "audio"
             else {"type": "image_url", "image_url": {"url": f"data:{ctype};base64,{b64}"}})
    body = {"model": model, "stream": True, "stream_options": {"include_usage": True}, "modalities": ["text"],
            "messages": [{"role": "user", "content": [media, {"type": "text", "text": item["question"] +
                                                              '\n只输出 JSON：{"answer": "...", "reason": "一句话判断依据"}'}]}]}
    t0 = time.time()
    ttft, text, usage = None, [], {}
    with requests.post(f"{config.DASHSCOPE_BASE}/compatible-mode/v1/chat/completions", json=body, stream=True, timeout=timeout,
                       headers={"Authorization": f"Bearer {config.dashscope_key()}", "Content-Type": "application/json"}) as r:
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
        for line in r.iter_lines(decode_unicode=True):
            if not line or not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                j = json.loads(payload)
            except ValueError:
                continue
            if j.get("usage"):
                usage = j["usage"]
            for ch in j.get("choices") or []:
                piece = (ch.get("delta") or {}).get("content")
                if piece:
                    ttft = ttft if ttft is not None else round(time.time() - t0, 2)
                    text.append(piece)
    ans, reason = parse_answer("".join(text))
    return {"answer": ans, "reason": reason, "latency_s": round(time.time() - t0, 2), "ttft_s": ttft,
            "tokens_in": int(usage.get("prompt_tokens") or 0), "tokens_out": int(usage.get("completion_tokens") or 0), "error": "", "source": "real"}


def run_real(me_id: str, caller=None) -> None:
    """Runs (or resumes) the live evaluation: only items without a good result are called. Cancel is checked per item."""
    caller = caller or call_model
    ACTIVE.add(me_id)
    CANCEL.discard(me_id)
    try:
        with session() as s:
            me = s.get(ModelEval, me_id)
            me.status = "running"
            models = list(me.models)
        for m in models:
            for it in ITEMS:
                if me_id in CANCEL:
                    raise InterruptedError
                with session() as s:
                    cur = (s.get(ModelEval, me_id).data or {}).get("results", {}).get(m, {}).get(it["id"])
                if cur and not cur.get("error"):
                    continue
                try:
                    r = caller(m, it)
                    ok, sc = score(it, r["answer"])
                    r.update(ok=ok, score=sc)
                except Exception as e:                     # a failed item is recorded and can be retried alone
                    r = {"answer": "", "reason": "", "latency_s": None, "ttft_s": None, "tokens_in": 0, "tokens_out": 0,
                         "error": str(e)[:300], "ok": False, "score": 0.0, "source": "real"}
                _save(me_id, lambda d, m=m, it=it, r=r: d["results"].setdefault(m, {}).__setitem__(it["id"], r))
        with session() as s:
            me = s.get(ModelEval, me_id)
            bad = [1 for res in (me.data or {}).get("results", {}).values() for r in res.values() if r.get("error")]
            me.status = "failed" if bad else "done"
    except InterruptedError:
        with session() as s:
            s.get(ModelEval, me_id).status = "cancelled"
    finally:
        ACTIVE.discard(me_id)
        CANCEL.discard(me_id)


def start_real(me_id: str) -> None:
    threading.Thread(target=run_real, args=(me_id,), daemon=True).start()


def cancel(me_id: str) -> str:
    if me_id in ACTIVE:
        CANCEL.add(me_id)
        return "cancel_requested"
    with session() as s:
        me = s.get(ModelEval, me_id)
        if me.status in ("pending", "running"):
            me.status = "cancelled"
    return "cancelled"


def remaining(me: ModelEval) -> int:
    res = (me.data or {}).get("results", {})
    return sum(1 for m in me.models for it in ITEMS if not res.get(m, {}).get(it["id"]) or res[m][it["id"]].get("error"))


# ------------------------------------------------------------------ views (same shape as the text evaluation)
def _pctl(xs, p):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    k = (len(xs) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (k - lo), 2)


def _row(me: ModelEval, m: str) -> dict:
    res = ((me.data or {}).get("results") or {}).get(m, {})
    rs = [r for r in res.values() if not r.get("error")]
    n, sim = len(rs), (me.data or {}).get("mode") == "local"
    tin = sum(r["tokens_in"] for r in rs) / n if n else None
    tout = sum(r["tokens_out"] for r in rs) / n if n else None
    usd = _usd(m, tin, tout) if n else None
    sr = round(sum(r["ok"] for r in rs) / n, 4) if n else None
    errs = sum(1 for r in res.values() if r.get("error"))
    return {"model": m, "run_id": None, "status": me.status if len(res) < len(ITEMS) else ("failed" if errs else "done"),
            "progress": {"done": len(res), "total": len(ITEMS)}, "tasks": n, "source": "simulated" if sim else "real",
            "success_rate": sr, "avg_quality": round(sum(r["score"] for r in rs) / n, 4) if n else None, "hard_pass_rate": None,
            "stage_pass_rate": {}, "first_failing_stage": {}, "errors": errs,
            "latency_p50_s": _pctl([r["latency_s"] for r in rs], .5), "latency_p95_s": _pctl([r["latency_s"] for r in rs], .95),
            "ttft_p50_s": _pctl([r["ttft_s"] for r in rs], .5), "ttft_p95_s": _pctl([r["ttft_s"] for r in rs], .95),
            "tokens_in_per_task": round(tin) if n else None, "tokens_out_per_task": round(tout) if n else None, "calls_per_task": 1.0 if n else None,
            "usd_per_task_est": usd, "success_per_usd": round(sr / usd, 2) if usd and sr is not None else None,
            "priced": _price(m) is not None}


def detail(s: Session, me_id: str) -> dict:
    me = s.get(ModelEval, me_id)
    rows = [_row(me, m) for m in me.models]
    done = [r for r in rows if r["tasks"]]
    kinds = {r["source"] for r in done}
    by_source = {}
    for kind in kinds:
        grp = [r for r in done if r["source"] == kind]
        if len(grp) >= 2:
            bv = max((r for r in grp if r["success_per_usd"] is not None), key=lambda r: r["success_per_usd"], default=None)
            bs = max(grp, key=lambda r: (r["success_rate"] or 0, r["avg_quality"] or 0))
            by_source[kind] = {"best_value": bv and bv["model"], "best_success": bs["model"]}
    res = (me.data or {}).get("results", {})
    tasks = [{"task_id": it["id"], "title": it["title"], "category": it["category"], "difficulty": it["media"],
              "cells": {m: {"success": res[m][it["id"]]["ok"], "score": res[m][it["id"]]["score"], "failure": res[m][it["id"]].get("error", "")}
                        for m in me.models if res.get(m, {}).get(it["id"])}} for it in ITEMS]
    only = next(iter(kinds)) if len(kinds) == 1 else None
    return {**me.to_dict(), "data": None, "rows": rows, "tasks": tasks, "by_source": by_source, "kind": "omni", "mode": (me.data or {}).get("mode"),
            "best_value": by_source.get(only, {}).get("best_value") if only else None,
            "best_success": by_source.get(only, {}).get("best_success") if only else None,
            "remaining": remaining(me), "cost_note": "estimated from measured tokens x config.MODEL_PRICES; the provider's bill is the truth"}


def side_by_side(s: Session, me_id: str, item_id: str) -> dict:
    me = s.get(ModelEval, me_id)
    it = next((i for i in ITEMS if i["id"] == item_id), None)
    if it is None:
        raise ValueError("unknown item")
    res = (me.data or {}).get("results", {})
    cols = []
    for m in me.models:
        r = res.get(m, {}).get(item_id)
        cols.append({"model": m, "missing": True} if not r else {
            "model": m, "success": r["ok"], "score": r["score"], "answer": r["answer"], "reason": r["reason"], "failure": r.get("error", ""),
            "latency_s": r["latency_s"], "ttft_s": r["ttft_s"], "tokens": {"input_tokens": r["tokens_in"], "output_tokens": r["tokens_out"]},
            "source": r.get("source")})
    return {"task_id": item_id, "title": it["title"], "prompt": it["question"], "media": it["media"], "expected": it["accept"][0],
            "media_url": f"/api/model-evals/omni-media/{item_id}", "columns": cols}


# ------------------------------------------------------------------ connectivity probe
def _probe_file() -> Path:
    return config.DATA_DIR / "omni_probe.json"


def probe_status() -> list[dict]:
    try:
        saved = json.loads(_probe_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    return [{"model": m, **(saved.get(m) or {"status": "unprobed"})} for m in OMNI_MODELS]


def probe(model: str) -> dict:
    """One tiny text call (about 20 tokens, a fraction of a cent): is the model name usable with this key?"""
    t0 = time.time()
    try:
        r = requests.post(f"{config.DASHSCOPE_BASE}/compatible-mode/v1/chat/completions", timeout=60,
                          headers={"Authorization": f"Bearer {config.dashscope_key()}", "Content-Type": "application/json"},
                          json={"model": model, "stream": True, "modalities": ["text"], "max_tokens": 8,
                                "messages": [{"role": "user", "content": "ping"}]}, stream=True)
        ok = r.status_code < 400
        err = "" if ok else f"HTTP {r.status_code}: {r.text[:160]}"
        r.close()
    except Exception as e:
        ok, err = False, str(e)[:160]
    res = {"status": "ok" if ok else "failed", "latency_s": round(time.time() - t0, 2), "error": err, "at": time.time()}
    try:
        saved = json.loads(_probe_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    saved[model] = res
    _probe_file().write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
    return {"model": model, **res}
