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
