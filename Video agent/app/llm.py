"""OpenAI-compatible LLM client (Qwen via DashScope compatible mode by default).

- chat(): plain / tool-calling completion with a model fallback chain
- chat_json(): ask for a JSON object and parse it robustly
- vision_json(): send images to a VL model (Qwen-VL) and parse JSON
"""
from __future__ import annotations

import base64
import contextvars
import json
import mimetypes
import os
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from . import settings

_override = None   # tests can inject a fake backend with .chat(messages, tools, json_mode, model)


_scope: contextvars.ContextVar = contextvars.ContextVar("llm_usage_project", default=None)


@contextmanager
def usage_scope(pid: str | None):
    """LLM calls made inside this block (and in threads that copy the context) are counted on
    project `pid` (contract I3). A missing pid leaves any enclosing scope in place."""
    if not pid:
        yield
        return
    token = _scope.set(pid)
    try:
        yield
    finally:
        _scope.reset(token)


_PROJECT_MODELS: dict = {}


def project_models(pid: str | None = None) -> dict:
    """Contract I6: the text models a project was created with ({"llm_model", "vl_model"}), {} for none. Read once
    per project (they are fixed at creation)."""
    pid = pid or _scope.get()
    if not pid:
        return {}
    if pid not in _PROJECT_MODELS:
        try:
            from . import store
            _PROJECT_MODELS[pid] = dict(store.get(pid).get("models_override") or {})
        except Exception:  # noqa: BLE001  (no project, no override)
            return {}
    return _PROJECT_MODELS[pid]


def _note_usage(result: dict) -> dict:
    pid = _scope.get()
    if pid:
        u = (result or {}).get("usage") or {}
        try:
            from . import store
            store.add_llm_usage(pid, u.get("prompt_tokens") or 0, u.get("completion_tokens") or 0)
        except Exception as e:  # noqa: BLE001  (a counter must never break a call)
            print(f"[llm] usage not recorded: {e}")
    return result


def set_backend(fake) -> None:
    global _override
    _override = fake


def is_fixed_story() -> bool:
    """True for the offline demo brain: its canned story ignores the request, so rules that
    compare the output with the request (length, line coverage) do not apply to it."""
    return bool(getattr(_override, "fixed_story", False))


class LLMError(RuntimeError):
    pass


def _client():
    from openai import OpenAI
    s = settings.load()
    key = settings.llm_key(s)
    if not key:
        raise LLMError("还没有配置大模型 API Key。请到「设置」里填写 DashScope API Key（或任意 OpenAI 兼容接口）。")
    return OpenAI(base_url=settings.llm_base(s), api_key=key, timeout=180, max_retries=0)


def _model_chain(primary: str, fallbacks: list[str]) -> list[str]:
    chain = [primary] + [m for m in (fallbacks or []) if m and m != primary]
    return [m for m in chain if m]


def _is_model_error(e: Exception) -> bool:
    msg = str(e).lower()
    return any(k in msg for k in ("model_not_found", "model not found", "does not exist", "invalid model",
                                   "not supported", "unsupported model", "access denied", "model is not"))


def _thinking_only(e: Exception, kwargs: dict) -> bool:
    """True when DashScope answers 400 that `enable_thinking` can only be true (e.g. qwen3.8-2.4t-a95b, glm-5.4)
    and this request did not already ask for thinking."""
    msg = str(e).lower()
    if "enable_thinking" not in msg or "true" not in msg:
        return False
    if getattr(e, "status_code", 400) not in (400, None):
        return False
    return (kwargs.get("extra_body") or {}).get("enable_thinking") is not True


RATE_RETRIES = 4                 # 429 / "Too many requests": back off 1s -> 2s -> 4s -> 8s (or Retry-After) before giving up
RATE_MAX_WAIT = 30.0
_sleep = time.sleep              # tests replace this
_gates: dict[str, threading.BoundedSemaphore] = {}
_gates_lock = threading.Lock()


def is_rate_limited(e: Exception) -> bool:
    """HTTP 429 or a provider's throttling text (DashScope: 'InternalError.Algo ... Too many requests')."""
    if getattr(e, "status_code", None) == 429 or type(e).__name__ == "RateLimitError":
        return True
    t = str(e).lower()
    return "429" in t and ("too many requests" in t or "rate limit" in t or "throttl" in t) or "too many requests" in t \
        or "requests rate limit" in t


def retry_wait(e: Exception, attempt: int) -> float:
    """Seconds to wait before retry number attempt+1: Retry-After when the server sent one, else 1s, 2s, 4s."""
    try:
        ra = float(((getattr(e, "response", None) and e.response.headers) or {}).get("retry-after"))
    except (TypeError, ValueError, AttributeError):
        ra = 0.0
    return min(RATE_MAX_WAIT, ra if ra > 0 else float(2 ** attempt))


def _gate(model: str | None) -> threading.BoundedSemaphore:
    """Caps in-flight chat calls so parallel shot workers cannot trip the provider's rate limit at once.
    Third-party models (kimi-k3*) get a tighter cap. LLM_MAX_CONCURRENCY overrides the default of 4."""
    k3 = str(model or "").lower().startswith("kimi-k3")
    key = "k3" if k3 else "all"
    with _gates_lock:
        if key not in _gates:
            n = int(os.environ.get("LLM_MAX_CONCURRENCY", "4") or 4)
            _gates[key] = threading.BoundedSemaphore(max(1, min(2, n) if k3 else n))
        return _gates[key]


def _create_once(client, kwargs: dict):
    """One completion call. On the thinking-only 400, retry ONCE on the exact same model with
    enable_thinking=True. This never changes the model, whatever allow_model_fallback says."""
    try:
        return client.chat.completions.create(**kwargs)
    except Exception as e:  # noqa: BLE001
        if not _thinking_only(e, kwargs):
            raise
        kw = {**kwargs, "extra_body": {**(kwargs.get("extra_body") or {}), "enable_thinking": True}}
        return client.chat.completions.create(**kw)


def _create(client, kwargs: dict):
    """_create_once plus exponential backoff on rate limiting (same model every time)."""
    for attempt in range(RATE_RETRIES + 1):
        try:
            return _create_once(client, kwargs)
        except Exception as e:  # noqa: BLE001
            if attempt >= RATE_RETRIES or not is_rate_limited(e):
                raise
            w = retry_wait(e, attempt)
            print(f"[llm] {kwargs.get('model')} rate limited, retry {attempt + 1}/{RATE_RETRIES} in {w:.0f}s")
            _sleep(w)


def is_omni(model: str | None) -> bool:
    """DashScope Qwen-Omni models (qwen3.5-omni-plus, qwen3.8-omni-flash, ...) only answer streaming requests."""
    return "omni" in (model or "").lower()


def _json_reminder(messages: list[dict]) -> list[dict]:
    """Omni calls carry no response_format, so JSON mode becomes an instruction in the system prompt."""
    note = "只输出一个合法的 JSON 对象，不要输出 markdown 代码块或任何其他文字。(Reply with a single valid JSON object only.)"
    msgs = [dict(m) for m in messages]
    if msgs and msgs[0].get("role") == "system" and isinstance(msgs[0].get("content"), str):
        msgs[0]["content"] = f"{msgs[0]['content']}\n\n{note}"
    else:
        msgs.insert(0, {"role": "system", "content": note})
    return msgs


def _collect_stream(stream) -> tuple[str, list[dict], dict]:
    """Fold streamed chunks into the same (text, tool_calls, usage) a non-streaming reply gives."""
    parts: list[str] = []
    calls: dict[int, dict] = {}
    usage: dict = {}
    for chunk in stream:
        u = getattr(chunk, "usage", None)
        if u:
            usage = {"prompt_tokens": getattr(u, "prompt_tokens", 0) or 0,
                     "completion_tokens": getattr(u, "completion_tokens", 0) or 0}
        for ch in (getattr(chunk, "choices", None) or []):       # the usage-only chunk has no choices
            delta = getattr(ch, "delta", None)
            if delta is None:
                continue
            if getattr(delta, "content", None):
                parts.append(delta.content)
            for tc in (getattr(delta, "tool_calls", None) or []):
                slot = calls.setdefault(getattr(tc, "index", 0) or 0, {"id": "", "name": "", "arguments": ""})
                if getattr(tc, "id", None):
                    slot["id"] = tc.id
                fn = getattr(tc, "function", None)
                if fn is not None:
                    slot["name"] += getattr(fn, "name", None) or ""
                    slot["arguments"] += getattr(fn, "arguments", None) or ""
    out = [{**c, "arguments": c["arguments"] or "{}"} for _, c in sorted(calls.items())]
    return "".join(parts), out, usage


def _run(client, kwargs: dict) -> tuple[str, list[dict], dict]:
    """One completion on the exact model in kwargs, streaming or not, normalised to (text, tool_calls, usage)."""
    with _gate(kwargs.get("model")):
        return _run_unlocked(client, kwargs)


def _run_unlocked(client, kwargs: dict) -> tuple[str, list[dict], dict]:
    if kwargs.get("stream"):
        try:
            stream = _create(client, kwargs)
        except Exception as e:  # noqa: BLE001
            if "stream_options" not in kwargs or "stream_options" not in str(e).lower():
                raise
            stream = _create(client, {k: v for k, v in kwargs.items() if k != "stream_options"})   # same model
        return _collect_stream(stream)
    r = _create(client, kwargs)
    msg = r.choices[0].message
    calls = [{"id": tc.id, "name": tc.function.name, "arguments": tc.function.arguments or "{}"}
             for tc in (msg.tool_calls or [])]
    u = getattr(r, "usage", None)
    return msg.content or "", calls, ({"prompt_tokens": u.prompt_tokens, "completion_tokens": u.completion_tokens} if u else {})


def omit_temperature(model: str | None) -> bool:
    """kimi-k3* rejects the `temperature` parameter outright (HTTP 400), so it is never sent for them."""
    return str(model or "").lower().startswith("kimi-k3")


def temperature_unsupported(err: Exception) -> bool:
    """True when an API error says the temperature parameter is not supported by this model."""
    t = str(err).lower()
    return "temperature" in t and ("not supported" in t or "unsupported" in t or "invalid_parameter" in t
                                   or "does not support" in t) and ("400" in t or "parameter" in t)


def _run_t(client, kwargs: dict):
    """_run, but if the model refuses `temperature`, drop it and retry once on the SAME model."""
    try:
        return _run(client, kwargs)
    except Exception as e:  # noqa: BLE001
        if "temperature" in kwargs and temperature_unsupported(e):
            kwargs.pop("temperature", None)
            return _run(client, kwargs)
        raise


def chat(messages: list[dict], tools: list[dict] | None = None, json_mode: bool = False,
         temperature: float = 0.7, model: str | None = None, vision: bool = False) -> dict:
    """Returns {"content": str, "tool_calls": [{"id","name","arguments"}]}"""
    if _override is not None:
        return _note_usage(_override.chat(messages, tools=tools, json_mode=json_mode, model=model))
    s = settings.load()
    strict = not settings.fallback_allowed(s)
    pm = project_models()                                  # contract I6: a project's own text models win
    if vision:
        chain = _model_chain(model or pm.get("vl_model") or s["vl_model"], [] if strict else s.get("vl_fallback_models", []))
    else:
        chain = _model_chain(model or pm.get("llm_model") or s["llm_model"], [] if strict else s.get("llm_fallback_models", []))
    client = _client()
    last: Exception | None = None
    for m in chain:
        omni = is_omni(m)
        kwargs: dict[str, Any] = {"model": m, "messages": _json_reminder(messages) if (omni and json_mode) else messages,
                                  "temperature": temperature}
        if omit_temperature(m):
            kwargs.pop("temperature", None)
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        if omni:           # stream only; no response_format / enable_thinking (JSON is asked for in the prompt)
            kwargs["stream"] = True
            kwargs["stream_options"] = {"include_usage": True}
        else:
            if json_mode:
                kwargs["response_format"] = {"type": "json_object"}
            if m.startswith(("qwen3", "qwen4")) and not vision:
                kwargs["extra_body"] = {"enable_thinking": False}
        try:
            text, calls, usage = _run_t(client, kwargs)
        except Exception as e:  # noqa: BLE001
            last = e
            if is_rate_limited(e):            # already backed off RATE_RETRIES times on this model
                if len(chain) > 1:
                    continue                  # fallback chain on: try the next model
                raise LLMError(f"大模型被限流（{m}，429 Too many requests），已退避重试 {RATE_RETRIES} 次仍失败：{e}") from e
            if _is_model_error(e):
                continue
            # some endpoints reject extra_body / response_format: retry once without them
            if ("extra_body" in kwargs or "response_format" in kwargs) and "enable_thinking" not in str(e).lower():
                kwargs.pop("extra_body", None)
                kwargs.pop("response_format", None)
                try:
                    text, calls, usage = _run_t(client, kwargs)
                except Exception as e2:  # noqa: BLE001
                    last = e2
                    if _is_model_error(e2):
                        continue
                    raise LLMError(f"大模型调用失败（{m}）：{e2}") from e2
            else:
                raise LLMError(f"大模型调用失败（{m}）：{e}") from e
        return _note_usage({"content": text, "tool_calls": calls, "model": m, "usage": usage})
    if strict:
        raise LLMError(f"所选模型 {chain[0] if chain else '（未设置）'} 不可用（未开启自动回退）：{last}")
    raise LLMError(f"所有候选模型都不可用：{chain}，最后错误：{last}")


def parse_json(text: str) -> Any:
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    try:
        return json.loads(t)
    except Exception:
        pass
    start, end = t.find("{"), t.rfind("}")
    if start >= 0 and end > start:
        frag = t[start:end + 1]
        try:
            return json.loads(frag)
        except Exception:
            frag2 = re.sub(r",\s*([}\]])", r"\1", frag)  # trailing commas
            return json.loads(frag2)
    raise ValueError("模型没有返回合法 JSON")


def chat_json(system: str, user: str, temperature: float = 0.7, retries: int = 2,
              meta: list | None = None) -> dict:
    """meta, when given, collects every raw reply: {"model", "raw", "usage"}."""
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    err = None
    for _ in range(retries + 1):
        r = chat(messages, json_mode=True, temperature=temperature)
        if meta is not None:
            meta.append({"model": r.get("model", ""), "raw": r["content"], "usage": r.get("usage") or {}})
        try:
            return parse_json(r["content"])
        except Exception as e:  # noqa: BLE001
            err = e
            messages = messages + [{"role": "assistant", "content": r["content"][:4000]},
                                   {"role": "user", "content": "上面的输出不是合法 JSON。请只输出一个完整、合法的 JSON 对象，不要任何解释或 Markdown。"}]
    raise LLMError(f"JSON 解析失败：{err}")


def image_data_uri(path: str | Path, max_side: int = 1024) -> str:
    """Downscale and inline an image for a VL model."""
    from PIL import Image
    import io
    p = Path(path)
    try:
        im = Image.open(p).convert("RGB")
        im.thumbnail((max_side, max_side))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=88)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception:
        mime = mimetypes.guess_type(str(p))[0] or "image/png"
        return f"data:{mime};base64," + base64.b64encode(p.read_bytes()).decode()


def vision_json(prompt: str, images: list[str | Path], model: str | None = None) -> dict:
    content: list[dict] = [{"type": "image_url", "image_url": {"url": image_data_uri(i)}} for i in images]
    content.append({"type": "text", "text": prompt})
    r = chat([{"role": "user", "content": content}], vision=True, temperature=0.2, model=model)
    return parse_json(r["content"])
