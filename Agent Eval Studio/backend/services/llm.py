"""Optional Qwen access (DashScope OpenAI-compatible). Every caller has an offline fallback."""
from __future__ import annotations

import base64
import json
import os
import re
import threading
import time

import requests

from ..core import config


def available() -> bool:
    return bool(config.dashscope_key())


RATE_RETRIES = 4                 # 429 / transient 503: back off 1s -> 2s -> 4s -> 8s (or Retry-After), same model
RATE_MAX_WAIT = 30.0
_sleep = time.sleep              # tests replace this
_gate = threading.BoundedSemaphore(max(1, int(os.environ.get("LLM_MAX_CONCURRENCY", "4") or 4)))


def is_rate_limited(e: Exception) -> bool:
    t = str(e).lower()
    return "http 429" in t or "too many requests" in t or "requests rate limit" in t or "throttl" in t


def _post_once(payload: dict, timeout: int):
    r = requests.post(f"{config.DASHSCOPE_BASE}/compatible-mode/v1/chat/completions",
                      headers={"Authorization": f"Bearer {config.dashscope_key()}", "Content-Type": "application/json"},
                      json=payload, timeout=timeout)
    if r.status_code != 200:
        err = RuntimeError(f"{payload.get('model')} HTTP {r.status_code}: {r.text[:300]}")
        err.retry_after = r.headers.get("Retry-After")        # type: ignore[attr-defined]
        raise err
    return r.json()


def retry_wait(e: Exception, attempt: int) -> float:
    try:
        ra = float(getattr(e, "retry_after", None))
    except (TypeError, ValueError):
        ra = 0.0
    return min(RATE_MAX_WAIT, ra if ra > 0 else float(2 ** attempt))


def _post(payload: dict, timeout: int = 90) -> dict:
    """One chat call. At most LLM_MAX_CONCURRENCY run at once; on 429 it backs off and retries the SAME model."""
    with _gate:
        for attempt in range(RATE_RETRIES + 1):
            try:
                return _post_once(payload, timeout)
            except RuntimeError as e:
                if attempt >= RATE_RETRIES or not (is_rate_limited(e) or "HTTP 503" in str(e)):
                    raise
                _sleep(retry_wait(e, attempt))
    raise RuntimeError("unreachable")


def report_usage(model, usage):
    import logging
    logging.getLogger(__name__).info("usage model=%s input=%s output=%s", model,
                                     usage.get("prompt_tokens"), usage.get("completion_tokens"))


def single_object(data):
    if isinstance(data, list) and len(data) == 1:
        data = data[0]
    if not isinstance(data, dict):
        raise ValueError("expected one JSON object")
    return data


def parse_json(text: str) -> dict | list:
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    try:
        return json.loads(t)
    except Exception:
        a, b = t.find("{"), t.rfind("}")
        return json.loads(t[a:b + 1])


def omit_temperature(model: str | None) -> bool:
    """kimi-k3* rejects `temperature` (HTTP 400): never send it for them."""
    return str(model or "").lower().startswith("kimi-k3")


def temperature_unsupported(err: Exception) -> bool:
    t = str(err).lower()
    return "temperature" in t and ("not supported" in t or "unsupported" in t or "does not support" in t)


def post_t(payload: dict, timeout: int = 90) -> dict:
    """_post with the temperature guard: skipped for kimi-k3*, and dropped + retried once (same model) if refused."""
    if omit_temperature(payload.get("model")):
        payload = {k: v for k, v in payload.items() if k != "temperature"}
    kw = {} if timeout == 90 else {"timeout": timeout}
    try:
        return _post(payload, **kw)
    except RuntimeError as e:
        if "temperature" in payload and temperature_unsupported(e):
            return _post({k: v for k, v in payload.items() if k != "temperature"}, **kw)
        raise


def thinking_required(err: Exception) -> bool:
    """DashScope answers HTTP 400 when a thinking-only model is called with enable_thinking=false."""
    s = str(err)
    return "HTTP 400" in s and "enable_thinking" in s


def chat_json(system: str, user: str, model: str | None = None, max_tokens: int = 4096) -> dict | list:
    # max_tokens is sent explicitly: without it qwen-max cut long JSON replies short (Gemini QA, WF·v5_0)
    # spec v5.3 E53-2: the caller's model, else the explicitly selected one (data/runtime_models.json), else .env
    body = {"model": model or config.active_model("llm_model"), "temperature": 0, "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_object"}, "enable_thinking": False}
    try:
        out = post_t(body)
    except RuntimeError as e:
        # a thinking-only model refuses enable_thinking=false: retry once with thinking on, SAME model (never another)
        if not thinking_required(e):
            raise
        out = post_t({**body, "enable_thinking": True})
    report_usage(body["model"], out.get("usage") or {})
    return parse_json(out["choices"][0]["message"]["content"])


def vision_json(prompt: str, images: list[bytes]) -> dict:
    content = [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(b).decode()}}
               for b in images]
    content.append({"type": "text", "text": prompt})
    out = post_t({"model": config.active_model("vlm_model"), "temperature": 0, "messages": [{"role": "user", "content": content}]}, timeout=120)
    return parse_json(out["choices"][0]["message"]["content"])
