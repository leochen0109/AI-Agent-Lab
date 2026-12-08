"""kimi-k3* rejects `temperature`: never sent for it, and dropped + retried once on a 400 for any model."""
from app import llm


class _Boom(Exception):
    pass


def _chat_with(monkeypatch, model, fail_first=False):
    seen = []

    def fake_run(client, kwargs):
        seen.append(dict(kwargs))
        if fail_first and len(seen) == 1 and "temperature" in kwargs:
            raise _Boom("Error code: 400 - Parameter 'temperature'=0.5 is not supported for kimi-k3 model")
        return "ok", [], {}

    monkeypatch.setattr(llm, "_override", None)
    monkeypatch.setattr(llm, "_run", fake_run)
    monkeypatch.setattr(llm, "_client", lambda: object())
    monkeypatch.setattr(llm, "_note_usage", lambda r: r)
    r = llm.chat([{"role": "user", "content": "hi"}], temperature=0.5, model=model)
    return r, seen


def test_omit_temperature_rule():
    assert llm.omit_temperature("kimi-k3.1-pro") and llm.omit_temperature("Kimi-K3")
    assert not llm.omit_temperature("qwen-max") and not llm.omit_temperature(None)


def test_kimi_k3_never_gets_temperature(monkeypatch):
    r, seen = _chat_with(monkeypatch, "kimi-k3.1-pro")
    assert r["content"] == "ok" and len(seen) == 1 and "temperature" not in seen[0]


def test_other_models_still_get_temperature(monkeypatch):
    _, seen = _chat_with(monkeypatch, "qwen-max")
    assert seen[0]["temperature"] == 0.5


def test_400_temperature_unsupported_retries_once_same_model(monkeypatch):
    r, seen = _chat_with(monkeypatch, "some-new-model", fail_first=True)
    assert r["content"] == "ok" and len(seen) == 2
    assert "temperature" in seen[0] and "temperature" not in seen[1]
    assert seen[0]["model"] == seen[1]["model"] == "some-new-model"


def test_unrelated_errors_are_not_mistaken_for_temperature():
    assert not llm.temperature_unsupported(Exception("Error code: 400 - model not found"))
    assert llm.temperature_unsupported(Exception("400 Parameter 'temperature'=0.5 is not supported"))


# ---- 429 / Too many requests: exponential backoff on the SAME model, then fallback chain or a clear error ----
import pytest


class _Rate(Exception):
    status_code = 429

    def __init__(self, ra=None):
        super().__init__("Error code: 429 - InternalError.Algo: An error occurred in model serving, error message is: [Too many requests.]")
        self.response = type("R", (), {"headers": {"retry-after": ra} if ra else {}})()


def test_is_rate_limited_detects_429_variants():
    assert llm.is_rate_limited(_Rate())
    assert llm.is_rate_limited(Exception("Error code: 429 - Too many requests"))
    assert llm.is_rate_limited(Exception("Requests rate limit exceeded"))
    assert not llm.is_rate_limited(Exception("Error code: 400 - bad"))


def test_backoff_1_2_4_then_success(monkeypatch):
    waits, n = [], {"i": 0}

    class C:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    n["i"] += 1
                    if n["i"] <= 3:
                        raise _Rate()
                    return "done"
    monkeypatch.setattr(llm, "_sleep", waits.append)
    assert llm._create(C, {"model": "kimi-k3.1-pro"}) == "done"
    assert waits == [1.0, 2.0, 4.0] and n["i"] == 4


def test_retry_after_header_is_honoured_and_capped():
    assert llm.retry_wait(_Rate("7"), 0) == 7.0
    assert llm.retry_wait(_Rate("999"), 0) == llm.RATE_MAX_WAIT


def test_gives_up_after_three_retries_with_a_clear_error(monkeypatch):
    monkeypatch.setattr(llm, "_sleep", lambda s: None)
    calls = {"i": 0}

    def run(client, kwargs):
        calls["i"] += 1
        raise _Rate()
    monkeypatch.setattr(llm, "_override", None)
    monkeypatch.setattr(llm, "_run", run)
    monkeypatch.setattr(llm, "_client", lambda: object())
    with pytest.raises(llm.LLMError) as ei:
        llm.chat([{"role": "user", "content": "hi"}], model="kimi-k3.1-pro")
    assert "限流" in str(ei.value) and calls["i"] == 1      # _run is mocked: the retry loop lives in _create


def test_fallback_chain_is_used_when_still_rate_limited(monkeypatch):
    seen = []

    def run(client, kwargs):
        seen.append(kwargs["model"])
        if kwargs["model"] == "kimi-k3.1-pro":
            raise _Rate()
        return "ok", [], {}
    monkeypatch.setattr(llm, "_override", None)
    monkeypatch.setattr(llm, "_run", run)
    monkeypatch.setattr(llm, "_client", lambda: object())
    monkeypatch.setattr(llm, "_note_usage", lambda r: r)
    monkeypatch.setattr(llm, "_model_chain", lambda p, f: [p, "qwen-max"])
    assert llm.chat([{"role": "user", "content": "hi"}], model="kimi-k3.1-pro")["model"] == "qwen-max"
    assert seen == ["kimi-k3.1-pro", "qwen-max"]


def test_concurrency_gate_caps_in_flight_calls(monkeypatch):
    import threading, time
    llm._gates.clear()
    monkeypatch.setenv("LLM_MAX_CONCURRENCY", "4")
    cur, peak, lock = {"n": 0}, {"n": 0}, threading.Lock()

    def inner(client, kwargs):
        with lock:
            cur["n"] += 1; peak["n"] = max(peak["n"], cur["n"])
        time.sleep(0.05)
        with lock:
            cur["n"] -= 1
        return "", [], {}
    monkeypatch.setattr(llm, "_run_unlocked", inner)
    ts = [threading.Thread(target=llm._run, args=(None, {"model": "kimi-k3.1-pro"})) for _ in range(8)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert peak["n"] <= 2          # kimi-k3* gets the tighter cap
    llm._gates.clear()
