"""Curated model catalogue and the SOTA preset (V5.4).

Verified on the project key on 2026-12-07 (happywan-prime / happywan on 2026-12-08). The catalogue is static on purpose: the Settings page works
offline, and `fetch_live_ids()` can add whatever DashScope lists on top of it. API keys are never part of
any value returned or logged here.
"""
from __future__ import annotations

import time
from typing import Any

from . import settings

VERIFIED_ON = "2026-12-08"

# setting key -> (domain, label, SOTA default)
SLOTS: dict[str, tuple[str, str, str]] = {
    "llm_model": ("llm", "LLM（Agent 大脑）", "qwen4-max"),
    "vl_model": ("vl", "视觉模型（VL）", "qwen4-max"),
    "image_model": ("image", "图像模型", "wan2.7-image-pro"),
    "video_model": ("video", "主视频模型", "happywan-prime"),
    "video_fallback_model": ("video", "备用视频模型（仅允许回退时使用）", "happywan"),
    "r2v_model": ("video", "参考生视频模型", "wan2.7-r2v"),
    "tts_model": ("tts", "配音模型", "qwen3-tts-flash"),
    "lipsync_model": ("lipsync", "口型模型", "videoretalk"),
    "asr_model": ("asr", "语音识别（ASR）", "qwen-audio-3.1-asr-flash"),
    "music_model": ("music", "配乐模型", "qwen-audio-3.1-tts-next"),
    "omni_model": ("omni", "全模态模型（Omni）", "qwen3.5-omni-plus"),
}
SOTA_DEFAULTS: dict[str, str] = {k: v[2] for k, v in SLOTS.items()}

DOMAIN_LABELS = {"llm": "LLM", "vl": "视觉", "image": "图像", "video": "视频", "tts": "配音", "lipsync": "口型",
                 "asr": "ASR", "music": "配乐", "omni": "Omni"}

EXPERIMENTAL_NOTE = "实验 / i2i 未验证"
# Omni models can run as LLM / VL: llm.chat streams them and puts JSON instructions in the prompt
_OMNI_META = {"tag": "Omni", "note": "Omni 模型：流式调用、不带 response_format / enable_thinking；可用于基准对比，未列为推荐默认"}
# domain -> [(model id, {optional note / experimental tag})]
_VERIFIED: dict[str, list[tuple[str, dict]]] = {
    "llm": [(m, {}) for m in ("qwen4-max", "qwen3.8-max", "qwen3.7-max", "qwen3.8-flash", "qwen3.7-plus", "qwen3.6-plus",
                              "deepseek-v4-pro", "kimi-k3.1-pro")]
            + [("qwen3.8-2.4t-a95b", {"note": "只支持思考模式，调用时自动开启 enable_thinking"}),
               ("glm-5.4", {"note": "只支持思考模式，调用时自动开启 enable_thinking"})]
           + [(m, dict(_OMNI_META)) for m in ("qwen3.5-omni-plus", "qwen3.8-omni-flash")],
    "vl": [(m, {}) for m in ("qwen4-max", "qwen3.8-max", "qwen3.7-plus", "qwen3.6-plus")]
          + [(m, dict(_OMNI_META)) for m in ("qwen3.5-omni-plus", "qwen3.8-omni-flash")],
    "image": [("wan2.7-image-pro", {"note": "文生图 + 多参考图图生图均已验证"}),
              ("qwen-image-3.0-pro", {"experimental": True, "tag": EXPERIMENTAL_NOTE,
                                      "note": "文生图可用；多参考图 i2i 协议未验证，主体一致性可能不如 wan2.7-image-pro"}),
              ("qwen-image-3.0", {"experimental": True, "tag": "实验", "note": "多参考图 i2i 协议未验证"}),
              ("z-image-turbo", {})],
    # happywan-prime / happywan verified live on 2026-12-08 (input.media protocol, same as wan3.0-video*)
    "video": [(m, {}) for m in ("happywan-prime", "happywan", "wan3.0-video-prime", "wan3.0-video", "wan2.7-i2v",
                                 "wan2.7-t2v", "wan2.7-r2v")],
    "tts": [("qwen3-tts-flash", {"note": "qwen3-tts-instruct-flash 在当前 Key 上返回 404，已不再作为默认"})],
    "lipsync": [("videoretalk", {})],
    "asr": [(m, {}) for m in ("qwen-audio-3.1-asr-flash", "qwen-audio-3.0-asr-flash")],
    "music": [("qwen-audio-3.1-tts-next", {})],
    "omni": [(m, {}) for m in ("qwen3.5-omni-plus", "qwen3.8-omni-flash")],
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
        out.append({"key": key, "domain": dom, "label": label, "default": default, "current": value,
                    "is_sota": value == default})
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
