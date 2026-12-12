"""V5.4: SOTA model defaults (verified 2026-12-07), curated catalogue, one-click apply, thinking-only retry,
TTS default fix. Offline: fake HTTP and a fake OpenAI client."""
import json

import pytest
from fastapi.testclient import TestClient

from app import llm, models_catalog, settings
from app.main import app
from app.providers import dashscope as ds

c = TestClient(app)

EXPECTED = {   # V6 (产品优化方案 S1): the four core models; vl_model follows llm_model
    "llm_model": "qwen4-max", "vl_model": "qwen4-max", "image_model": "qwen-image-3.0-pro",
    "video_model": "happywan-prime", "omni_model": "qwen3.8-omni-flash",
}


@pytest.fixture
def own_settings(tmp_path, monkeypatch):
    f = tmp_path / "settings.json"
    monkeypatch.setattr(settings, "SETTINGS_FILE", f)
    return f


def test_defaults_are_the_sota_preset_and_strict():
    for k, v in EXPECTED.items():
        assert settings.DEFAULTS[k] == v, k
    assert models_catalog.sota_defaults() == EXPECTED
    assert settings.DEFAULTS["allow_model_fallback"] is False
    assert not set(settings.CLASSIC_MODEL_KEYS) & set(models_catalog.sota_defaults())
    assert "qwen3-tts-instruct-flash" in settings.KNOWN_UNAVAILABLE


def test_catalogue_lists_the_verified_models_and_tags_the_experimental_ones():
    d = models_catalog.domains()
    ids = {dom: [m["id"] for m in v["models"]] for dom, v in d.items()}
    assert ids == {"llm": ["qwen4-max"], "image": ["qwen-image-3.0-pro"], "video": ["happywan-prime"],
                   "omni": ["qwen3.8-omni-flash"]}                 # V6: four core models, nothing else listed
    pro = next(m for m in d["image"]["models"] if m["id"] == "qwen-image-3.0-pro")
    assert pro["sota"] and not pro["experimental"]
    for key, (dom, _label, default) in models_catalog.SLOTS.items():
        assert default in ids[dom], key


def test_available_endpoint_reports_current_models_without_secrets(own_settings):
    settings.save({"dashscope_api_key": "sk-secret-123456", "llm_model": "qwen3.7-plus", "vl_model": "qwen3-vl-plus"})
    r = c.get("/api/models/available")
    assert r.status_code == 200 and "sk-secret" not in r.text
    d = r.json()
    assert d["defaults"] == EXPECTED and d["allow_model_fallback"] is False
    assert "llm_model" in d["outdated"]           # vl_model follows llm_model and has no slot of its own (V6)
    slot = next(x for x in d["slots"] if x["key"] == "llm_model")
    assert slot["current"] == "qwen3.7-plus" and slot["default"] == "qwen4-max" and not slot["is_sota"]
    assert d["live"]["requested"] is False




def test_live_failure_is_reported_not_raised(own_settings, monkeypatch):
    import requests

    def boom(url, headers=None, timeout=None):
        raise requests.ConnectionError(f"cannot reach {url} with sk-secret-123456")

    monkeypatch.setattr(requests, "get", boom)
    monkeypatch.setitem(models_catalog._live_cache, "ids", None)
    settings.save({"dashscope_api_key": "sk-secret-123456"})
    d = c.get("/api/models/available?live=1")
    assert d.status_code == 200 and d.json()["live"]["ok"] is False and "sk-secret" not in d.text
    settings.save({"dashscope_api_key": ""})
    assert models_catalog.fetch_live_ids({**settings.DEFAULTS})["ok"] is False      # no key, no request


def test_apply_sota_upgrades_models_and_keeps_everything_else(own_settings):
    own_settings.write_text(json.dumps({
        "dashscope_api_key": "sk-secret-123456", "dashscope_region": "intl", "llm_base_url": "http://x/v1",
        "llm_model": "qwen3.7-plus", "vl_model": "qwen3-vl-plus", "video_model": "wan2.7-i2v",
        "burn_subtitles": False, "budget_limit_cny": 123.0,
        "allow_model_fallback": False}), encoding="utf-8")
    r = c.post("/api/settings/apply-sota", json={})
    assert r.status_code == 200 and "sk-secret" not in r.text
    body = r.json()
    assert body["applied"]["llm_model"] == {"from": "qwen3.7-plus", "to": "qwen4-max"}
    assert body["applied"]["video_model"] == {"from": "wan2.7-i2v", "to": "happywan-prime"}
    assert body["models"]["outdated"] == []
    saved = json.loads(own_settings.read_text(encoding="utf-8"))
    for k, v in EXPECTED.items():
        assert saved[k] == v
    assert saved["dashscope_api_key"] == "sk-secret-123456" and saved["dashscope_region"] == "intl"
    assert saved["llm_base_url"] == "http://x/v1" and saved["burn_subtitles"] is False
    assert saved["budget_limit_cny"] == 123.0 and saved["allow_model_fallback"] is False
    again = c.post("/api/settings/apply-sota", json={}).json()
    assert again["applied"] == {}                                                 # idempotent


def test_apply_sota_does_not_turn_fallback_on_or_off(own_settings):
    settings.save({"allow_model_fallback": True})
    c.post("/api/settings/apply-sota", json={})
    assert settings.load()["allow_model_fallback"] is True


def test_apply_sota_can_target_some_keys_and_rejects_bad_input(own_settings):
    settings.save({"llm_model": "qwen3.7-plus", "video_model": "wan2.7-i2v"})
    r = c.post("/api/settings/apply-sota", json={"keys": ["llm_model"]}).json()
    assert list(r["applied"]) == ["llm_model"] and settings.load()["video_model"] == "wan2.7-i2v"
    assert c.post("/api/settings/apply-sota", json={"keys": "llm_model"}).status_code == 400


def test_classic_audio_models_are_neither_shown_nor_warned_about(own_settings):
    # V6: TTS / lip-sync / music / ASR slots are out of the flow, so an old value there is not a warning either
    assert settings.model_warnings({**settings.DEFAULTS, "tts_model": "qwen3-tts-instruct-flash"}) == []
    assert settings.model_warnings({**settings.DEFAULTS}) == []
    assert not {"tts", "lipsync", "music", "asr"} & set(models_catalog.domains())


def test_dubbing_lipsync_and_music_calls_are_removed(tmp_path):
    # V6 (产品优化方案 S1): no TTS, music or lip-sync request can be sent any more
    for name in ("tts", "music", "post_lipsync"):
        assert not hasattr(ds.DashScope, name), name
    from app import pipeline, store, timing
    pid = store.new_project(title="removed")["id"]
    m = pipeline.Media(pid)
    m.ds = object()                                   # pretend a real key: the calls must refuse, not reach a model
    with pytest.raises(RuntimeError, match="V6"):
        m.tts("你好", tmp_path / "a.wav", "Cherry")
    with pytest.raises(RuntimeError, match="V6"):
        m.music("配乐", tmp_path / "m.mp3")
    assert not hasattr(pipeline.Media, "post_lipsync")
    assert timing.asr_words(None, tmp_path / "x.wav")["removed"] is True


# ---------------------------------------------------------------- enable_thinking retry
class ThinkingOnly:
    """The model rejects enable_thinking=False with the DashScope 400 and works with True."""
    def __init__(self, calls, msg="parameter.enable_thinking must be set to true for this model"):
        self.calls = calls

        class Err(Exception):
            status_code = 400

        class Completions:
            def create(_, **kw):
                calls.append((kw["model"], (kw.get("extra_body") or {}).get("enable_thinking")))
                if (kw.get("extra_body") or {}).get("enable_thinking") is not True:
                    raise Err(f"Error code: 400 - {msg}")
                m = type("M", (), {"content": "ok", "tool_calls": None})()
                return type("R", (), {"choices": [type("C", (), {"message": m})()], "usage": None})()

        class Chat:
            completions = Completions()
        self.chat = Chat()


def run_chat(monkeypatch, model, allow, client):
    llm.set_backend(None)
    monkeypatch.setattr(settings, "load", lambda: {**settings.DEFAULTS, "llm_api_key": "sk-test123456",
                                                    "llm_model": model, "llm_fallback_models": ["qwen3.6-plus"],
                                                    "allow_model_fallback": allow})
    monkeypatch.setattr(llm, "_client", lambda: client)
    return llm.chat([{"role": "user", "content": "hi"}])


@pytest.mark.parametrize("model", ["qwen3.8-2.4t-a95b", "glm-5.4"])
def test_thinking_only_models_are_retried_once_on_the_same_model(monkeypatch, model):
    calls = []
    r = run_chat(monkeypatch, model, False, ThinkingOnly(calls))
    assert r["content"] == "ok" and r["model"] == model
    assert [m for m, _ in calls] == [model, model] and calls[-1][1] is True


def test_thinking_retry_happens_once_and_never_switches_models(monkeypatch):
    calls = []

    class Stubborn:
        def __init__(self):
            class Err(Exception):
                status_code = 400

            class Completions:
                def create(_, **kw):
                    calls.append((kw["model"], (kw.get("extra_body") or {}).get("enable_thinking")))
                    raise Err("400 enable_thinking only supports true")

            class Chat:
                completions = Completions()
            self.chat = Chat()

    for allow in (False, True):
        calls.clear()
        with pytest.raises(llm.LLMError):
            run_chat(monkeypatch, "qwen3.8-2.4t-a95b", allow, Stubborn())
        assert len(calls) == 2 and {m for m, _ in calls} == {"qwen3.8-2.4t-a95b"}


def test_unrelated_400_is_not_treated_as_a_thinking_error(monkeypatch):
    calls = []
    client = ThinkingOnly(calls, msg="invalid temperature")
    with pytest.raises(llm.LLMError):
        run_chat(monkeypatch, "qwen3.7-plus", False, client)
    assert all(t is not True for _, t in calls)



def test_live_ids_are_merged_without_the_key(own_settings, monkeypatch):
    seen = {}

    class R:
        status_code = 200
        text = ""

        def json(self):
            return {"data": [{"id": "qwen4-max"}, {"id": "brand-new-model"}]}

    def get(url, headers=None, timeout=None):
        seen.update(url=url, auth=headers["Authorization"])
        return R()

    import requests
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setitem(models_catalog._live_cache, "ids", None)
    settings.save({"dashscope_api_key": "sk-secret-123456"})
    d = c.get("/api/models/available?live=1")
    assert "sk-secret" not in d.text
    j = d.json()
    assert seen["url"].endswith("/compatible-mode/v1/models") and seen["auth"] == "Bearer sk-secret-123456"
    assert j["live"]["ok"] and "brand-new-model" in j["live"]["extra"]
    assert next(m for m in j["domains"]["llm"]["models"] if m["id"] == "qwen4-max")["live"] is True
    assert next(m for m in j["domains"]["video"]["models"] if m["id"] == "happywan-prime")["live"] is False
