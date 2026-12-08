"""kimi-k3* rejects `temperature`: omitted for it, and dropped + retried once (same model) when the API refuses it."""
from backend.services import llm, models_catalog


def _patch_post(monkeypatch, fail_first):
    seen = []

    def fake(payload, timeout=90):
        seen.append(dict(payload))
        if fail_first and len(seen) == 1:
            raise RuntimeError("m HTTP 400: Parameter 'temperature'=0 is not supported for this model")
        return {"choices": [{"message": {"content": "{\"a\": 1}"}}]}

    monkeypatch.setattr(llm, "_post", fake)
    return seen


def test_kimi_k3_chat_json_sends_no_temperature(monkeypatch):
    seen = _patch_post(monkeypatch, False)
    assert llm.chat_json("s", "u", model="kimi-k3.1-pro") == {"a": 1}
    assert len(seen) == 1 and "temperature" not in seen[0]


def test_other_models_keep_temperature(monkeypatch):
    seen = _patch_post(monkeypatch, False)
    llm.chat_json("s", "u", model="qwen-max")
    assert seen[0]["temperature"] == 0


def test_temperature_400_retries_once_on_same_model(monkeypatch):
    seen = _patch_post(monkeypatch, True)
    assert llm.chat_json("s", "u", model="future-model") == {"a": 1}
    assert len(seen) == 2 and "temperature" in seen[0] and "temperature" not in seen[1]
    assert seen[0]["model"] == seen[1]["model"] == "future-model"


def test_other_400_is_not_retried(monkeypatch):
    seen = _patch_post(monkeypatch, False)
    def boom(payload, timeout=90):
        seen.append(1); raise RuntimeError("m HTTP 400: bad model")
    monkeypatch.setattr(llm, "_post", boom)
    try:
        llm.chat_json("s", "u", model="x")
        assert False
    except RuntimeError:
        assert len(seen) == 1


def test_probe_drops_temperature_for_kimi_k3(monkeypatch):
    calls = []

    class R:
        status_code = 200
        text = "ok"

    def fake_post(url, json=None, **kw):
        calls.append(dict(json)); return R()

    monkeypatch.setattr(models_catalog.config, "OFFLINE", False, raising=False)
    monkeypatch.setattr(models_catalog.config, "dashscope_key", lambda: "k")
    monkeypatch.setattr(models_catalog.requests, "post", fake_post)
    out = models_catalog.probe("kimi-k3.1-pro")
    assert out["ok"] and "temperature" not in calls[0]


# ---- 429 backoff in the lowest layer (_post) ----
def _fake_requests(monkeypatch, codes, headers=None):
    seen = []

    class R:
        def __init__(self, c):
            self.status_code = c; self.text = "Too many requests" if c == 429 else "ok"; self.headers = headers or {}
        def json(self):
            return {"choices": [{"message": {"content": "{\"a\": 1}"}}]}

    def post(url, **kw):
        seen.append(1); return R(codes[min(len(seen) - 1, len(codes) - 1)])
    monkeypatch.setattr(llm.requests, "post", post)
    monkeypatch.setattr(llm.config, "dashscope_key", lambda: "k")
    waits = []
    monkeypatch.setattr(llm, "_sleep", waits.append)
    return seen, waits


def test_post_backs_off_1_2_4_on_429_then_succeeds(monkeypatch):
    seen, waits = _fake_requests(monkeypatch, [429, 429, 429, 200])
    assert llm.chat_json("s", "u", model="kimi-k3.1-pro") == {"a": 1}
    assert len(seen) == 4 and waits == [1.0, 2.0, 4.0]


def test_post_gives_up_after_three_retries(monkeypatch):
    import pytest
    seen, waits = _fake_requests(monkeypatch, [429])
    with pytest.raises(RuntimeError, match="429"):
        llm.chat_json("s", "u", model="kimi-k3.1-pro")
    assert len(seen) == 5 and len(waits) == 4


def test_post_honours_retry_after(monkeypatch):
    seen, waits = _fake_requests(monkeypatch, [429, 200], headers={"Retry-After": "5"})
    llm.chat_json("s", "u", model="x")
    assert waits == [5.0]


def test_ask_omni_retries_a_429(monkeypatch):
    from backend.services import media_spot
    codes = [429, 200]
    waits = []
    monkeypatch.setattr(llm, "_sleep", waits.append)
    monkeypatch.setattr(media_spot.config, "dashscope_key", lambda: "k")

    class R:
        def __init__(self, c):
            self.status_code = c; self.text = "x"; self.headers = {}
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def iter_lines(self, decode_unicode=True):
            yield 'data: {"choices":[{"delta":{"content":"{\\"answer\\": \\"yes\\", \\"reason\\": \\"r\\"}"}}]}'
            yield "data: [DONE]"
    seq = iter(codes)
    monkeypatch.setattr(media_spot.requests, "post", lambda *a, **k: R(next(seq)))
    assert media_spot.ask_omni("qwen3.5-omni-plus", b"x", "q")["answer"] == "yes"
    assert waits == [1.0]
