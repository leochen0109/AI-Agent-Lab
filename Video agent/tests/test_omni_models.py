"""Omni models (qwen3.5-omni-plus, qwen3.8-omni-flash, ...) as llm_model / vl_model.
DashScope answers them only in stream mode, so llm.chat streams, folds the chunks back into the usual reply
and never moves to another model unless allow_model_fallback is on. Offline: a fake OpenAI client."""
import json
from types import SimpleNamespace as NS

import pytest

from app import llm, models_catalog, settings

OMNI = "qwen3.5-omni-plus"


def chunk(content=None, usage=None, tool_calls=None, empty=False):
    if empty:
        return NS(choices=[], usage=usage)
    return NS(choices=[NS(delta=NS(content=content, tool_calls=tool_calls))], usage=usage)


class Err(Exception):
    status_code = 400


class FakeClient:
    """Streaming-only like DashScope's Omni endpoint. `script` is the chunk list for a streaming call."""
    def __init__(self, script=None, fail=None):
        self.calls, self.script, self.fail = [], script, fail

        outer = self

        class Completions:
            def create(_, **kw):
                outer.calls.append(kw)
                if outer.fail and outer.fail(kw):
                    raise Err(outer.fail(kw))
                if not kw.get("stream"):
                    raise Err("This model only supports stream mode, please enable the stream parameter to access the model.")
                return iter(outer.script)

        self.chat = NS(completions=Completions())


def use(monkeypatch, client, *, llm_model=OMNI, vl_model=OMNI, allow=False, fallbacks=("qwen3.6-plus",)):
    llm.set_backend(None)
    monkeypatch.setattr(settings, "load", lambda: {**settings.DEFAULTS, "llm_api_key": "sk-test123456",
                                                    "llm_model": llm_model, "vl_model": vl_model,
                                                    "llm_fallback_models": list(fallbacks), "vl_fallback_models": list(fallbacks),
                                                    "allow_model_fallback": allow})
    monkeypatch.setattr(llm, "_client", lambda: client)


PAYLOAD = {"title": "灯塔", "shots": [{"id": "S01", "duration": 3}]}
TEXT = json.dumps(PAYLOAD, ensure_ascii=False)
CUTS = [TEXT[:5], TEXT[5:11], TEXT[11:12], TEXT[12:]]            # the JSON arrives in pieces, one cut mid-token


def stream_of(parts):
    return [chunk(None)] + [chunk(p) for p in parts] + [chunk(empty=True, usage=NS(prompt_tokens=12, completion_tokens=34))]


def test_omni_call_streams_and_aggregates_chunks_into_valid_json(monkeypatch):
    client = FakeClient(stream_of(CUTS))
    use(monkeypatch, client)
    r = llm.chat([{"role": "system", "content": "s"}, {"role": "user", "content": "u"}], json_mode=True)
    kw = client.calls[0]
    assert len(client.calls) == 1 and kw["model"] == OMNI and kw["stream"] is True
    assert kw["stream_options"] == {"include_usage": True}
    assert "response_format" not in kw and "extra_body" not in kw                 # no enable_thinking either
    assert set(r) == {"content", "tool_calls", "model", "usage"}                   # same shape as a non-stream reply
    assert r["content"] == TEXT and r["model"] == OMNI and r["tool_calls"] == []
    assert r["usage"] == {"prompt_tokens": 12, "completion_tokens": 34}
    assert llm.parse_json(r["content"]) == PAYLOAD
    assert any("JSON" in m["content"] for m in kw["messages"] if m["role"] == "system")      # JSON asked for in the prompt


def test_chat_json_works_through_an_omni_model(monkeypatch):
    client = FakeClient(stream_of(CUTS))
    use(monkeypatch, client)
    meta = []
    assert llm.chat_json("你是编剧，返回 JSON。", "写个灯塔故事", meta=meta) == PAYLOAD
    assert len(client.calls) == 1 and meta[0]["model"] == OMNI
    sys_msg = client.calls[0]["messages"][0]["content"]
    assert sys_msg.startswith("你是编剧，返回 JSON。") and sys_msg != "你是编剧，返回 JSON。"   # reminder appended, original kept


def test_omni_messages_are_not_mutated_and_plain_calls_get_no_json_reminder(monkeypatch):
    client = FakeClient(stream_of(["好的"]))
    use(monkeypatch, client)
    msgs = [{"role": "user", "content": "hi"}]
    llm.chat(msgs, json_mode=True)
    assert msgs == [{"role": "user", "content": "hi"}]                              # caller's list untouched
    assert client.calls[0]["messages"][0]["role"] == "system"                        # no system prompt: one was added
    llm.chat(msgs)
    assert client.calls[1]["messages"] == msgs


def test_omni_vision_call_uses_vl_model_and_streams(monkeypatch):
    client = FakeClient(stream_of(["一只狐狸"]))
    use(monkeypatch, client, llm_model="qwen4-max", vl_model="qwen3.8-omni-flash")
    r = llm.chat([{"role": "user", "content": [{"type": "text", "text": "图里有什么"}]}], vision=True)
    assert client.calls[0]["model"] == "qwen3.8-omni-flash" and client.calls[0]["stream"] is True
    assert r["content"] == "一只狐狸"


def test_streamed_tool_calls_are_assembled(monkeypatch):
    fn = lambda name=None, args=None: NS(name=name, arguments=args)                # noqa: E731
    script = [chunk(tool_calls=[NS(index=0, id="call_1", function=fn("write_script", '{"brief"'))]),
              chunk(tool_calls=[NS(index=0, id=None, function=fn(None, ': "灯塔"}'))]),
              chunk(tool_calls=[NS(index=1, id="call_2", function=fn("run_production", None))]),
              chunk(empty=True, usage=None)]
    client = FakeClient(script)
    use(monkeypatch, client)
    r = llm.chat([{"role": "user", "content": "go"}], tools=[{"type": "function", "function": {"name": "write_script"}}])
    assert r["tool_calls"] == [{"id": "call_1", "name": "write_script", "arguments": '{"brief": "灯塔"}'},
                               {"id": "call_2", "name": "run_production", "arguments": "{}"}]
    assert r["usage"] == {} and client.calls[0]["tool_choice"] == "auto"


def test_stream_options_rejected_retries_the_same_model_without_it(monkeypatch):
    client = FakeClient(stream_of(CUTS), fail=lambda kw: "stream_options is not allowed" if "stream_options" in kw else None)
    use(monkeypatch, client, allow=True)                                            # even with fallback on
    r = llm.chat([{"role": "user", "content": "u"}], json_mode=True)
    assert [c["model"] for c in client.calls] == [OMNI, OMNI] and "stream_options" not in client.calls[1]
    assert client.calls[1]["stream"] is True and llm.parse_json(r["content"]) == PAYLOAD
    assert r["usage"] == {"prompt_tokens": 12, "completion_tokens": 34}           # a server that still sends usage


def test_strict_mode_never_leaves_the_selected_omni_model(monkeypatch):
    client = FakeClient(stream_of(CUTS), fail=lambda kw: "model not found" if kw["model"] == OMNI else None)
    use(monkeypatch, client, allow=False, fallbacks=("qwen3.6-plus", "qwen4-max"))
    with pytest.raises(llm.LLMError) as ei:
        llm.chat([{"role": "user", "content": "u"}], json_mode=True)
    assert [c["model"] for c in client.calls] == [OMNI]                              # one call, no fallback
    assert OMNI in str(ei.value) and "未开启自动回退" in str(ei.value)
    with pytest.raises(llm.LLMError):                                                # same through chat_json
        llm.chat_json("s", "u")
    assert {c["model"] for c in client.calls} == {OMNI}


def test_non_model_errors_in_strict_mode_name_the_omni_model(monkeypatch):
    client = FakeClient(stream_of(CUTS), fail=lambda kw: "Throttling.RateQuota")
    use(monkeypatch, client, allow=False)
    with pytest.raises(llm.LLMError) as ei:
        llm.chat([{"role": "user", "content": "u"}])
    assert len(client.calls) == 1 and OMNI in str(ei.value)


def test_fallback_only_happens_when_explicitly_allowed(monkeypatch):
    """The contrast case: proves the strict test above is not passing by accident."""
    def fail(kw):
        return "model not found" if kw["model"] == OMNI else None
    client = FakeClient(stream_of(CUTS), fail=fail)
    use(monkeypatch, client, allow=True, fallbacks=("qwen3.6-plus",))

    orig = client.chat.completions.create

    def create(**kw):
        if kw["model"] != OMNI:
            client.calls.append(kw)
            msg = NS(content="fallback", tool_calls=None)
            return NS(choices=[NS(message=msg)], usage=None)
        return orig(**kw)
    client.chat.completions.create = create
    r = llm.chat([{"role": "user", "content": "u"}])
    assert r["model"] == "qwen3.6-plus" and [c["model"] for c in client.calls] == [OMNI, "qwen3.6-plus"]


def test_non_omni_models_are_untouched(monkeypatch):
    client = FakeClient()
    seen = []

    def create(**kw):
        seen.append(kw)
        return NS(choices=[NS(message=NS(content="{}", tool_calls=None))], usage=NS(prompt_tokens=1, completion_tokens=2))
    client.chat.completions.create = create
    use(monkeypatch, client, llm_model="qwen3.7-plus")
    r = llm.chat([{"role": "user", "content": "u"}], json_mode=True)
    assert "stream" not in seen[0] and seen[0]["response_format"] == {"type": "json_object"}
    assert seen[0]["extra_body"] == {"enable_thinking": False} and r["usage"] == {"prompt_tokens": 1, "completion_tokens": 2}
    assert llm.is_omni("QWEN3.8-OMNI-FLASH") and not llm.is_omni("qwen4-max") and not llm.is_omni(None)


def test_catalogue_offers_omni_as_llm_and_vl_but_keeps_qwen4_max_recommended():
    d = models_catalog.domains()
    for dom in ("llm", "vl"):
        models = {m["id"]: m for m in d[dom]["models"]}
        for omni in ("qwen3.5-omni-plus", "qwen3.8-omni-flash"):
            assert omni in models and models[omni]["tag"] == "Omni" and not models[omni]["sota"]
        assert models["qwen4-max"]["sota"] and models["qwen4-max"]["tag"] == ""
    assert models_catalog.sota_defaults()["llm_model"] == "qwen4-max" and models_catalog.sota_defaults()["vl_model"] == "qwen4-max"
    assert settings.DEFAULTS["llm_model"] == "qwen4-max" and settings.DEFAULTS["allow_model_fallback"] is False
    assert models_catalog.sota_defaults()["omni_model"] == "qwen3.5-omni-plus"        # the Omni slot is unchanged


# ---------------------------------------------------------------- qwen4 thinking default
@pytest.mark.parametrize("model", ["qwen4-max", "qwen3.8-max"])
def test_qwen4_and_qwen3_send_enable_thinking_false(monkeypatch, model):
    """DashScope turns deep thinking on by default for qwen4-max: ~4x output tokens and minutes per task."""
    client = FakeClient()
    seen = []

    def create(**kw):
        seen.append(kw)
        return NS(choices=[NS(message=NS(content="ok", tool_calls=None))], usage=None)
    client.chat.completions.create = create
    use(monkeypatch, client, llm_model=model)
    assert llm.chat([{"role": "user", "content": "u"}])["content"] == "ok"
    assert seen[0]["model"] == model and seen[0]["extra_body"] == {"enable_thinking": False}


def test_qwen4_thinking_only_400_still_retries_once_on_the_same_model(monkeypatch):
    calls = []

    def create(**kw):
        calls.append((kw["model"], (kw.get("extra_body") or {}).get("enable_thinking")))
        if (kw.get("extra_body") or {}).get("enable_thinking") is not True:
            raise Err("parameter.enable_thinking must be set to true for this model")
        return NS(choices=[NS(message=NS(content="ok", tool_calls=None))], usage=None)
    client = FakeClient()
    client.chat.completions.create = create
    use(monkeypatch, client, llm_model="qwen4-max", allow=False)
    assert llm.chat([{"role": "user", "content": "u"}])["model"] == "qwen4-max"
    assert calls == [("qwen4-max", False), ("qwen4-max", True)]


def test_vision_calls_keep_their_existing_thinking_behaviour(monkeypatch):
    client = FakeClient()
    seen = []

    def create(**kw):
        seen.append(kw)
        return NS(choices=[NS(message=NS(content="ok", tool_calls=None))], usage=None)
    client.chat.completions.create = create
    use(monkeypatch, client, vl_model="qwen4-max")
    llm.chat([{"role": "user", "content": "看图"}], vision=True)
    assert "extra_body" not in seen[0]
