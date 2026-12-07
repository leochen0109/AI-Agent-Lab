"""Optional Qwen access (DashScope OpenAI-compatible). Every caller has an offline fallback."""
from __future__ import annotations

import base64
import json
import re

import requests

from ..core import config


def available() -> bool:
    return bool(config.dashscope_key())


def _post(payload: dict, timeout: int = 90) -> dict:
    r = requests.post(f"{config.DASHSCOPE_BASE}/compatible-mode/v1/chat/completions",
                      headers={"Authorization": f"Bearer {config.dashscope_key()}", "Content-Type": "application/json"},
                      json=payload, timeout=timeout)
    if r.status_code != 200:
        raise RuntimeError(f"{payload.get('model')} HTTP {r.status_code}: {r.text[:300]}")
    return r.json()


def parse_json(text: str) -> dict:
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    try:
        return json.loads(t)
    except Exception:
        a, b = t.find("{"), t.rfind("}")
        return json.loads(t[a:b + 1])


def thinking_required(err: Exception) -> bool:
    """DashScope answers HTTP 400 when a thinking-only model is called with enable_thinking=false."""
    s = str(err)
    return "HTTP 400" in s and "enable_thinking" in s


def chat_json(system: str, user: str, model: str | None = None, max_tokens: int = 4096) -> dict:
    # max_tokens is sent explicitly: without it qwen-max cut long JSON replies short (Gemini QA, WF·v5_0)
    # spec v5.3 E53-2: the caller's model, else the explicitly selected one (data/runtime_models.json), else .env
    body = {"model": model or config.active_model("llm_model"), "temperature": 0, "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_object"}, "enable_thinking": False}
    try:
        out = _post(body)
    except RuntimeError as e:
        # a thinking-only model refuses enable_thinking=false: retry once with thinking on, SAME model (never another)
        if not thinking_required(e):
            raise
        out = _post({**body, "enable_thinking": True})
    return parse_json(out["choices"][0]["message"]["content"])


def vision_json(prompt: str, images: list[bytes]) -> dict:
    content = [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(b).decode()}}
               for b in images]
    content.append({"type": "text", "text": prompt})
    out = _post({"model": config.active_model("vlm_model"), "temperature": 0, "messages": [{"role": "user", "content": content}]}, timeout=120)
    return parse_json(out["choices"][0]["message"]["content"])
