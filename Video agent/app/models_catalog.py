"""Curated model catalogue and the SOTA preset (V5.4).

Verified on the project key on 2026-12-07 (happywan-prime / happywan on 2026-12-08; happywan-prime native audio,
multi-shot prompts and reference mode probed on 2026-12-11, see app/tools/probe_happywan.py). The catalogue is static on purpose: the Settings page works
offline, and `fetch_live_ids()` can add whatever DashScope lists on top of it. API keys are never part of
any value returned or logged here.
"""
from __future__ import annotations

import time
from typing import Any

from . import settings

VERIFIED_ON = "2026-12-12"
# V6 (产品优化方案 S1): exactly four core models. vl_model follows llm_model; everything else is not shown.
CLASSIC_ONLY: set[str] = set()

# setting key -> (domain, label, SOTA default)
SLOTS: dict[str, tuple[str, str, str]] = {
    "llm_model": ("llm", "Agent 思考、看图", "qwen4-max"),
    "image_model": ("image", "图像生成（主体设定图、首帧）", "qwen-image-3.0-pro"),
    "video_model": ("video", "视频生成（自带声音）", "happywan-prime"),
    "omni_model": ("omni", "质检（画面和声音）", "qwen3.8-omni-flash"),
}
SOTA_DEFAULTS: dict[str, str] = {k: v[2] for k, v in SLOTS.items()}
SOTA_DEFAULTS["vl_model"] = "qwen4-max"     # mirrors llm_model, written together by apply_sota

DOMAIN_LABELS = {"llm": "思考与看图", "image": "图像", "video": "视频", "omni": "质检"}

EXPERIMENTAL_NOTE = "实验 / i2i 未验证"
# domain -> [(model id, {optional note / experimental tag})]
_VERIFIED: dict[str, list[tuple[str, dict]]] = {
    "llm": [("qwen4-max", {"note": "Agent 思考、读图、写剧本和分镜；支持 function calling"})],
    "image": [("qwen-image-3.0-pro", {"note": "千问图像 3.0 旗舰版；同步接口，图像编辑最多 3 张参考图（多参考图 i2i 已在本机 Key 上实测通过，2026-12-12）"})],
    "video": [("happywan-prime", {"note": "原生音视频（对白、旁白、音效、配乐同一次生成）；单次 2-45 秒；提示词可写多镜头"
                                          "「第N个镜头[a-b秒]」；参考模式最多 50 张参考图（图1、图2…）"})],
    "omni": [("qwen3.8-omni-flash", {"note": "质检：同时看画面和听声音；流式调用", "tag": "Omni"})],
}

_live_cache: dict[str, Any] = {"at": 0.0, "key": "", "ids": None, "error": ""}
LIVE_TTL_S = 600


def sota_defaults() -> dict[str, str]:
    return dict(SOTA_DEFAULTS)


def _sota_ids(domain: str) -> set[str]:
    return {d for k, (dom, _l, d) in SLOTS.items() if dom == domain}


def domains() -> dict[str, dict]:
    out = {}
    for dom, items in _VERIFIED.items():
        sota = _sota_ids(dom)
        out[dom] = {"label": DOMAIN_LABELS[dom], "models": [
            {"id": mid, "sota": mid in sota, "experimental": bool(meta.get("experimental")),
             "tag": meta.get("tag", ""), "note": meta.get("note", "")} for mid, meta in items]}
    return out


def slots(current: dict | None = None) -> list[dict]:
    cur = current if current is not None else settings.load()
    out = []
    for key, (dom, label, default) in SLOTS.items():
        value = cur.get(key)
        classic = key in CLASSIC_ONLY
        out.append({"key": key, "domain": dom, "label": label + ("（仅经典管线）" if classic else ""), "default": default,
                    "current": value, "is_sota": value == default, "classic_only": classic})
    return out


def fetch_live_ids(s: dict | None = None, force: bool = False) -> dict:
    """Model ids listed by `{llm_base}/models`. Cached for 10 minutes; never raises, never includes the key."""
    s = s or settings.load()
    key = settings.llm_key(s)
    if not key:
        return {"ok": False, "ids": [], "error": "未配置 API Key"}
    base = settings.llm_base(s)
    now = time.time()
    if (not force and _live_cache["key"] == base and _live_cache["ids"] is not None
            and now - _live_cache["at"] < LIVE_TTL_S):
        return {"ok": True, "ids": list(_live_cache["ids"]), "cached": True, "error": ""}
    try:
        import requests
        r = requests.get(f"{base}/models", headers={"Authorization": f"Bearer {key}"}, timeout=8)
        if r.status_code != 200:
            return {"ok": False, "ids": [], "error": f"HTTP {r.status_code}"}
        ids = sorted({str(m.get("id")) for m in (r.json().get("data") or []) if m.get("id")})
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "ids": [], "error": str(e).replace(key, "****")[:200]}
    _live_cache.update({"at": now, "key": base, "ids": ids, "error": ""})
    return {"ok": True, "ids": ids, "cached": False, "error": ""}


def available(live: bool = False) -> dict:
    s = settings.load()
    doms = domains()
    live_info: dict = {"requested": bool(live), "ok": None, "count": 0, "error": ""}
    if live:
        res = fetch_live_ids(s)
        live_info.update({"ok": res["ok"], "count": len(res["ids"]), "error": res["error"]})
        if res["ok"]:
            ids = set(res["ids"])
            for dom, d in doms.items():
                for m in d["models"]:
                    m["live"] = m["id"] in ids
            curated = {m["id"] for d in doms.values() for m in d["models"]}
            live_info["extra"] = [i for i in res["ids"] if i not in curated]
    slot_list = slots(s)
    return {"verified_on": VERIFIED_ON, "defaults": sota_defaults(), "domains": doms, "slots": slot_list,
            "outdated": [x["key"] for x in slot_list if not x["is_sota"]],
            "allow_model_fallback": settings.fallback_allowed(s), "live": live_info}


def apply_sota(only: list[str] | None = None) -> dict:
    """Write the SOTA model names into settings.json. Touches the model keys only: API keys, region and
    every other setting stay as they are, and `allow_model_fallback` is not changed."""
    before = settings.load()
    keys = [k for k in SOTA_DEFAULTS if not only or k in only]
    patch = {k: SOTA_DEFAULTS[k] for k in keys}
    changes = {k: {"from": before.get(k), "to": v} for k, v in patch.items() if before.get(k) != v}
    settings.save(patch)
    return {"applied": changes, "unchanged": [k for k in patch if k not in changes]}
