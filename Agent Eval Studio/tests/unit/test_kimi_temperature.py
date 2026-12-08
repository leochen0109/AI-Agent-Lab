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
