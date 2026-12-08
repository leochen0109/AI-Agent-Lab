"""Model catalog and connectivity probe (Studio model upgrade, 2026-12-07).

The catalog is the verified static list (config.MODEL_CATALOG) merged with what DashScope lists live when a key is set.
The key is only ever sent in the Authorization header; it is never returned, logged or put into an error message.
Nothing here chooses a model: the user picks one explicitly (POST /api/models)."""
from __future__ import annotations

import re
import time

import requests

from ..core import config

LIVE_TIMEOUT_S = 3


def _redact(text: str) -> str:
    key = config.dashscope_key()
    return text.replace(key, "***") if key else text


def live_models() -> dict:
    """{"ok", "models": [ids], "error"}; ok False offline or without a key (no network call then)."""
    if config.OFFLINE or not config.dashscope_key():
        return {"ok": False, "models": [], "error": "offline" if config.OFFLINE else "no DashScope key"}
    try:
        r = requests.get(f"{config.DASHSCOPE_BASE}/compatible-mode/v1/models", timeout=LIVE_TIMEOUT_S,
                         headers={"Authorization": f"Bearer {config.dashscope_key()}"})
        if r.status_code != 200:
            return {"ok": False, "models": [], "error": f"HTTP {r.status_code}"}
        data = r.json().get("data") or []
        return {"ok": True, "models": sorted({str(m.get("id")) for m in data if m.get("id")}), "error": None}
    except Exception as e:  # noqa: BLE001 (any network failure just means "no live list")
        return {"ok": False, "models": [], "error": _redact(type(e).__name__)}


# What each role needs. The text roles send chat + JSON; the vision judge needs image input (only the vision tier).
ROLE_TIERS = {r: ("flagship", "plus_flash", "reasoning", "third_party") for r in ("llm_model", "text_judge_model", "improver_model")}
ROLE_TIERS["vlm_model"] = ("vision",)
# DashScope's live list also carries embedding, speech, image and video models that can never answer a chat call.
_NON_CHAT = re.compile(r"embed|rerank|tts|asr|sambert|paraformer|cosyvoice|sensevoice|gummy|wanx|(^|[-_])wan\d|image|flux|"
                       r"stable-diffusion|ocr|realtime|livetranslate|audio|video|moderation", re.I)
_VISION_NAME = re.compile(r"(^|[-_])(vl|vision|omni)([-_.]|$)", re.I)


def catalog(role: str | None = None) -> dict:
    if role is not None and role not in ROLE_TIERS:
        raise ValueError(f"unknown model role {role!r}")
    live = live_models()
    listed = set(live["models"])
    groups, seen = [], set()
    for g in config.MODEL_CATALOG:
        if role and g["tier"] not in ROLE_TIERS[role]:
            continue
        ms = [m for m in g["models"] if not role or m["id"] not in seen]       # per role: each model once
        seen.update(m["id"] for m in ms)
        groups.append({**g, "models": [{**m, "live": (m["id"] in listed) if live["ok"] else None} for m in ms]})
    known = {m["id"] for g in config.MODEL_CATALOG for m in g["models"]}
    if live["ok"]:
        keep = (lambda m: not _NON_CHAT.search(m) and (role != "vlm_model" or _VISION_NAME.search(m))) if role else (lambda m: True)
        extra = [{"id": m, "live": True} for m in live["models"] if m not in known and keep(m)]
        if extra:
            groups.append({"tier": "live_other", "label": "Other (listed live)", "models": extra})
    # the short primary list (2026-12-08 cleanup): only the presets this role can use, e.g. the vision judge keeps the
    # two multimodal ones; "groups" stays the complete catalog for the collapsed "More models" list
    usable = {m["id"] for g in config.MODEL_CATALOG if not role or g["tier"] in ROLE_TIERS[role] for m in g["models"]}
    primary = [{**p, "live": (p["id"] in listed) if live["ok"] else None} for p in config.PRIMARY_MODELS if p["id"] in usable]
    return {"verified": config.CATALOG_VERIFIED, "primary": primary, "groups": groups,
            "live": {"ok": live["ok"], "error": live["error"], "count": len(live["models"])},
            "defaults": config.default_models(), "sut_model": config.SUT_MODEL, "role": role}


def probe(model: str) -> dict:
    """A 1-token chat call to see whether this exact model answers. Never switches models; never returns the key."""
    if not config.valid_model_name(model):
        raise ValueError(f"{model!r} is not a model name")
    if config.OFFLINE or not config.dashscope_key():
        return {"ok": False, "status": None, "latency_ms": None, "model": model,
                "error": "offline mode: no call made" if config.OFFLINE else "no DashScope key: no call made"}
    body = {"model": model, "max_tokens": 1, "temperature": 0, "enable_thinking": False,
            "messages": [{"role": "user", "content": "ping"}]}
    if str(model).lower().startswith("kimi-k3"):
        body.pop("temperature", None)
    t0 = time.time()
    try:
        r = requests.post(f"{config.DASHSCOPE_BASE}/compatible-mode/v1/chat/completions", json=body, timeout=15,
                          headers={"Authorization": f"Bearer {config.dashscope_key()}", "Content-Type": "application/json"})
        if r.status_code == 400 and "enable_thinking" in r.text:          # thinking-only: same model, thinking on
            r = requests.post(f"{config.DASHSCOPE_BASE}/compatible-mode/v1/chat/completions",
                              json={**body, "enable_thinking": True}, timeout=15,
                              headers={"Authorization": f"Bearer {config.dashscope_key()}", "Content-Type": "application/json"})
        if r.status_code == 400 and "temperature" in r.text.lower() and "temperature" in body:   # not supported: same model, without it
            body.pop("temperature", None)
            r = requests.post(f"{config.DASHSCOPE_BASE}/compatible-mode/v1/chat/completions", json=body, timeout=15,
                              headers={"Authorization": f"Bearer {config.dashscope_key()}", "Content-Type": "application/json"})
        for wait in (1, 2, 4):                                                   # throttled: same model, back off, ask again
            if r.status_code != 429:
                break
            time.sleep(wait)
            r = requests.post(f"{config.DASHSCOPE_BASE}/compatible-mode/v1/chat/completions", json=body, timeout=15,
                              headers={"Authorization": f"Bearer {config.dashscope_key()}", "Content-Type": "application/json"})
        ms = round((time.time() - t0) * 1000)
        return {"ok": r.status_code == 200, "status": r.status_code, "latency_ms": ms, "model": model,
                "error": None if r.status_code == 200 else _redact(r.text[:200])}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "status": None, "latency_ms": round((time.time() - t0) * 1000), "model": model,
                "error": _redact(f"{type(e).__name__}")}
