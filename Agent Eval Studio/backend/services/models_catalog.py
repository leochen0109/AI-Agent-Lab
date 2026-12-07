"""Model catalog and connectivity probe (Studio model upgrade, 2026-12-07).

The catalog is the verified static list (config.MODEL_CATALOG) merged with what DashScope lists live when a key is set.
The key is only ever sent in the Authorization header; it is never returned, logged or put into an error message.
Nothing here chooses a model: the user picks one explicitly (POST /api/models)."""
from __future__ import annotations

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


def catalog() -> dict:
    live = live_models()
    listed = set(live["models"])
    groups = []
    for g in config.MODEL_CATALOG:
        groups.append({**g, "models": [{**m, "live": (m["id"] in listed) if live["ok"] else None} for m in g["models"]]})
    known = {m["id"] for g in config.MODEL_CATALOG for m in g["models"]}
    if live["ok"]:
        extra = [{"id": m, "live": True} for m in live["models"] if m not in known]
        if extra:
            groups.append({"tier": "live_other", "label": "Other (listed live)", "models": extra})
    return {"verified": config.CATALOG_VERIFIED, "groups": groups, "live": {"ok": live["ok"], "error": live["error"],
                                                                         "count": len(live["models"])},
            "defaults": config.default_models(), "sut_model": config.SUT_MODEL}


def probe(model: str) -> dict:
    """A 1-token chat call to see whether this exact model answers. Never switches models; never returns the key."""
    if not config.valid_model_name(model):
        raise ValueError(f"{model!r} is not a model name")
    if config.OFFLINE or not config.dashscope_key():
        return {"ok": False, "status": None, "latency_ms": None, "model": model,
                "error": "offline mode: no call made" if config.OFFLINE else "no DashScope key: no call made"}
    body = {"model": model, "max_tokens": 1, "temperature": 0, "enable_thinking": False,
            "messages": [{"role": "user", "content": "ping"}]}
    t0 = time.time()
    try:
        r = requests.post(f"{config.DASHSCOPE_BASE}/compatible-mode/v1/chat/completions", json=body, timeout=15,
                          headers={"Authorization": f"Bearer {config.dashscope_key()}", "Content-Type": "application/json"})
        if r.status_code == 400 and "enable_thinking" in r.text:          # thinking-only: same model, thinking on
            r = requests.post(f"{config.DASHSCOPE_BASE}/compatible-mode/v1/chat/completions",
                              json={**body, "enable_thinking": True}, timeout=15,
                              headers={"Authorization": f"Bearer {config.dashscope_key()}", "Content-Type": "application/json"})
        ms = round((time.time() - t0) * 1000)
        return {"ok": r.status_code == 200, "status": r.status_code, "latency_ms": ms, "model": model,
                "error": None if r.status_code == 200 else _redact(r.text[:200])}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "status": None, "latency_ms": round((time.time() - t0) * 1000), "model": model,
                "error": _redact(f"{type(e).__name__}")}
