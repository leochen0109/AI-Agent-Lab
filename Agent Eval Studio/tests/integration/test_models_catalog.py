"""Studio model upgrade (2026-12-07, offline, $0): SOTA defaults with judge independence, the grouped catalog, the
connectivity probe, and the thinking-only retry that never changes the requested model."""
import pytest

from backend.core import config
from backend.evaluation import text_judge
from backend.services import llm, models_catalog


@pytest.fixture()
def clean_models():
    f = config.runtime_models_file()
    saved = f.read_text(encoding="utf-8") if f.exists() else None
    yield
    if saved is None:
        f.unlink(missing_ok=True)
    else:
        f.write_text(saved, encoding="utf-8")


def test_sota_defaults_keep_the_judge_independent(client, clean_models):
    client.post("/api/models", json={r: None for r in config.MODEL_ROLES})
    d = config.default_models()
    assert d == {"llm_model": "qwen4-max", "text_judge_model": "qwen3.8-max", "vlm_model": "qwen3.8-max",
                 "improver_model": "qwen4-max"}
    assert config.SUT_MODEL == "qwen4-max" and d["text_judge_model"] != config.SUT_MODEL
    assert text_judge.version() == "text:qwen3.8-max:pdcadd09c"            # prompt unchanged: only the model part moved
    m = client.get("/api/models").json()
    assert m["sut_model"] == "qwen4-max" and m["judge_is_sut"] is False
    m = client.post("/api/models", json={"text_judge_model": "qwen4-max"}).json()
    assert m["judge_is_sut"] is True                                         # allowed, but flagged for the UI warning


def test_catalog_is_grouped_by_tier_and_offline_makes_no_call(client, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("no network call offline")
    monkeypatch.setattr(models_catalog.requests, "get", boom)
    monkeypatch.setattr(models_catalog.requests, "post", boom)
    c = client.get("/api/models/catalog").json()
    tiers = {g["tier"]: [m["id"] for m in g["models"]] for g in c["groups"]}
    assert tiers == {"flagship": ["qwen4-max", "qwen3.8-max", "qwen3.7-max", "qwen-max"],
                     "plus_flash": ["qwen3.8-flash", "qwen3.7-plus", "qwen3.6-plus"],
                     "vision": ["qwen4-max", "qwen3.8-max", "qwen3.7-plus", "qwen3.6-plus"],
                     "omni": ["qwen3.8-omni-flash", "qwen3.5-omni-plus"],
                     "reasoning": ["qwen3.8-2.4t-a95b", "glm-5.4"], "third_party": ["deepseek-v4-pro", "kimi-k3.1-pro"]}
    flag = {m["id"]: m for m in c["groups"][0]["models"]}
    assert "SOTA" in flag["qwen4-max"]["sota"] and "SOTA" in flag["qwen3.8-max"]["sota"]
    assert all(m.get("thinking_only") for m in c["groups"][3]["models"])
    assert c["verified"] == "2026-12-07" and c["live"] == {"ok": False, "error": "offline", "count": 0}
    assert all(m["live"] is None for g in c["groups"] for m in g["models"])
    p = client.post("/api/models/probe", json={"model": "qwen4-max"}).json()
    assert p["ok"] is False and p["status"] is None and "offline" in p["error"]
    assert client.post("/api/models/probe", json={"model": "bad name"}).status_code == 400
    assert client.post("/api/models/probe", json={}).status_code == 400
    assert client.get("/api/models").status_code == 200                      # the old endpoint is unchanged


def test_live_catalog_merge_and_probe_never_leak_the_key(monkeypatch):
    monkeypatch.setattr(config, "OFFLINE", False)
    monkeypatch.setattr(config, "dashscope_key", lambda: "sk-test-secret-123456")

    class R:
        def __init__(self, code, data=None, text=""):
            self.status_code, self._data, self.text = code, data, text

        def json(self):
            return self._data
    seen = []
    monkeypatch.setattr(models_catalog.requests, "get", lambda url, **kw: seen.append(kw["headers"]) or
                        R(200, {"data": [{"id": "qwen4-max"}, {"id": "qwen-new-x"}]}))
    c = models_catalog.catalog()
    flag = {m["id"]: m["live"] for m in c["groups"][0]["models"]}
    assert flag["qwen4-max"] is True and flag["qwen3.7-max"] is False
    assert c["groups"][-1]["tier"] == "live_other" and c["groups"][-1]["models"] == [{"id": "qwen-new-x", "live": True}]
    assert "sk-test" not in str(c)
    calls = []

    def post(url, json=None, **kw):
        calls.append(json)
        if len(calls) == 1:
            return R(400, text='{"message": "enable_thinking only supports true for this model; key sk-test-secret-123456"}')
        return R(200)
    monkeypatch.setattr(models_catalog.requests, "post", post)
    p = models_catalog.probe("glm-5.4")
    assert p["ok"] is True and p["status"] == 200 and [x["model"] for x in calls] == ["glm-5.4", "glm-5.4"]
    assert calls[0]["max_tokens"] == 1 and calls[1]["enable_thinking"] is True
    calls.clear()
    monkeypatch.setattr(models_catalog.requests, "post", lambda url, json=None, **kw: calls.append(json) or
                        R(401, text="invalid key sk-test-secret-123456"))
    p = models_catalog.probe("qwen4-max")
    assert p["ok"] is False and p["status"] == 401 and "sk-test" not in p["error"] and "***" in p["error"]


def test_thinking_only_model_is_retried_once_with_the_same_model(monkeypatch):
    sent = []

    def post(body, **kw):
        sent.append(dict(body))
        if len(sent) == 1:
            raise RuntimeError(f"{body['model']} HTTP 400: parameter.enable_thinking must be set to true")
        return {"choices": [{"message": {"content": '{"ok": 1}'}}]}
    monkeypatch.setattr(llm, "_post", post)
    assert llm.chat_json("s", "u", model="qwen3.8-2.4t-a95b") == {"ok": 1}
    assert [b["model"] for b in sent] == ["qwen3.8-2.4t-a95b"] * 2
    assert [b["enable_thinking"] for b in sent] == [False, True]
    sent.clear()

    def other(body, **kw):
        sent.append(body)
        raise RuntimeError(f"{body['model']} HTTP 400: invalid parameter max_tokens")
    monkeypatch.setattr(llm, "_post", other)
    with pytest.raises(RuntimeError):
        llm.chat_json("s", "u", model="qwen4-max")
    assert len(sent) == 1                                                    # no retry, never another model

    def always(body, **kw):
        sent.append(body)
        raise RuntimeError(f"{body['model']} HTTP 400: enable_thinking must be true")
    sent.clear()
    monkeypatch.setattr(llm, "_post", always)
    with pytest.raises(RuntimeError):
        llm.chat_json("s", "u", model="glm-5.4")
    assert [b["model"] for b in sent] == ["glm-5.4", "glm-5.4"]              # exactly one retry
