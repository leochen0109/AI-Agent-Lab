"""V5.4: SOTA model defaults (verified 2026-12-07), curated catalogue, one-click apply, thinking-only retry,
TTS default fix. Offline: fake HTTP and a fake OpenAI client."""
import json

import pytest
from fastapi.testclient import TestClient

from app import llm, models_catalog, settings
from app.main import app
from app.providers import dashscope as ds

c = TestClient(app)

EXPECTED = {
    "llm_model": "qwen4-max", "vl_model": "qwen4-max", "image_model": "wan2.7-image-pro",
    "video_model": "happywan-prime", "video_fallback_model": "happywan", "r2v_model": "wan2.7-r2v",
    "tts_model": "qwen3-tts-flash", "lipsync_model": "videoretalk", "asr_model": "qwen-audio-3.1-asr-flash",
    "music_model": "qwen-audio-3.1-tts-next", "omni_model": "qwen3.5-omni-plus",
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
    assert settings.DEFAULTS["tts_model"] != "qwen3-tts-instruct-flash"
    assert "qwen3-tts-instruct-flash" in settings.KNOWN_UNAVAILABLE


def test_catalogue_lists_the_verified_models_and_tags_the_experimental_ones():
    d = models_catalog.domains()
    ids = {dom: [m["id"] for m in v["models"]] for dom, v in d.items()}
    assert ids["llm"] == ["qwen4-max", "qwen3.8-max", "qwen3.7-max", "qwen3.8-flash", "qwen3.7-plus", "qwen3.6-plus",
                          "deepseek-v4-pro", "kimi-k3.1-pro", "qwen3.8-2.4t-a95b", "glm-5.4",
                          "qwen3.5-omni-plus", "qwen3.8-omni-flash"]
    assert ids["vl"] == ["qwen4-max", "qwen3.8-max", "qwen3.7-plus", "qwen3.6-plus", "qwen3.5-omni-plus", "qwen3.8-omni-flash"]
    assert ids["image"] == ["wan2.7-image-pro", "qwen-image-3.0-pro", "qwen-image-3.0", "z-image-turbo"]
    assert ids["video"] == ["happywan-prime", "happywan", "wan3.0-video-prime", "wan3.0-video", "wan2.7-i2v", "wan2.7-t2v", "wan2.7-r2v"]
    assert ids["tts"] == ["qwen3-tts-flash"] and ids["lipsync"] == ["videoretalk"]
    assert ids["asr"] == ["qwen-audio-3.1-asr-flash", "qwen-audio-3.0-asr-flash"]
    assert ids["music"] == ["qwen-audio-3.1-tts-next"] and ids["omni"] == ["qwen3.5-omni-plus", "qwen3.8-omni-flash"]
    pro = next(m for m in d["image"]["models"] if m["id"] == "qwen-image-3.0-pro")
    assert pro["experimental"] and "i2i 未验证" in pro["tag"] and not pro["sota"]
    assert next(m for m in d["image"]["models"] if m["id"] == "wan2.7-image-pro")["sota"]
    # every SOTA default is selectable in its own domain
    for key, (dom, _label, default) in models_catalog.SLOTS.items():
        assert default in ids[dom], key


def test_available_endpoint_reports_current_models_without_secrets(own_settings):
    settings.save({"dashscope_api_key": "sk-secret-123456", "llm_model": "qwen3.7-plus", "vl_model": "qwen3-vl-plus"})
    r = c.get("/api/models/available")
    assert r.status_code == 200 and "sk-secret" not in r.text
    d = r.json()
    assert d["defaults"] == EXPECTED and d["allow_model_fallback"] is False
    assert {"llm_model", "vl_model"} <= set(d["outdated"])
    slot = next(x for x in d["slots"] if x["key"] == "llm_model")
    assert slot["current"] == "qwen3.7-plus" and slot["default"] == "qwen4-max" and not slot["is_sota"]
    assert d["live"]["requested"] is False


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
    assert j["live"]["ok"] and j["live"]["extra"] == ["brand-new-model"]
    assert next(m for m in j["domains"]["llm"]["models"] if m["id"] == "qwen4-max")["live"] is True
    assert next(m for m in j["domains"]["llm"]["models"] if m["id"] == "glm-5.4")["live"] is False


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
        "tts_model": "qwen3-tts-instruct-flash", "burn_subtitles": False, "budget_limit_cny": 123.0,
        "allow_model_fallback": False}), encoding="utf-8")
    r = c.post("/api/settings/apply-sota", json={})
    assert r.status_code == 200 and "sk-secret" not in r.text
    body = r.json()
    assert body["applied"]["llm_model"] == {"from": "qwen3.7-plus", "to": "qwen4-max"}
    assert body["applied"]["tts_model"]["to"] == "qwen3-tts-flash"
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


def test_old_instruct_tts_setting_is_flagged_as_unavailable(own_settings):
    w = settings.model_warnings({**settings.DEFAULTS, "tts_model": "qwen3-tts-instruct-flash"})
    assert any("qwen3-tts-instruct-flash" in x for x in w)
    assert settings.model_warnings({**settings.DEFAULTS}) == []


def test_tts_keeps_the_selected_model_even_with_acting_instructions(monkeypatch, tmp_path):
    sent = []

    class Resp:
        status_code = 200
        text = "{}"
        content = b"RIFF"

        def json(self):
            return {"output": {"audio": {"url": "http://a/x.wav"}}}

        def raise_for_status(self):
            pass

        def iter_content(self, n):
            yield b"RIFF"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    monkeypatch.setattr(ds.requests, "post", lambda url, **kw: (sent.append(kw["json"]), Resp())[1])
    monkeypatch.setattr(ds.requests, "get", lambda *a, **kw: Resp())
    for allow, expected in ((False, "qwen3-tts-flash"), (True, "qwen3-tts-flash")):
        sent.clear()
        d = ds.DashScope({**settings.DEFAULTS, "dashscope_api_key": "sk-x", "allow_model_fallback": allow})
        d.tts("你好", tmp_path / "a.wav", voice="Cherry", instructions="温柔")
        assert sent[0]["model"] == expected and "instructions" not in sent[0]["input"]   # known 404 model is never auto-picked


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
