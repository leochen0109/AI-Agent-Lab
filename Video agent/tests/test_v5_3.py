"""V5.3 (docs/V5.3_Spec.md): native English creation (VA53-1), explicit model selection (VA53-2),
first-frame start_state alignment (VA53-3). Offline: fake HTTP, scripted LLM, mock media."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app import llm, media, pipeline, settings, store
from app.agents import crew
from app.agents import orchestrator as orch
from app.main import app
from app.providers import dashscope as ds
from app.providers.dashscope import DashScopeError

c = TestClient(app)


# ---------------------------------------------------------------- VA53-1 language
def test_english_brief_is_detected_and_chinese_stays_chinese():
    en = c.post("/api/projects", json={"brief": "A lonely lighthouse keeper relights the lamp during a storm"}).json()["id"]
    zh = c.post("/api/projects", json={"brief": "雨夜狐仙借伞"}).json()["id"]
    mixed = c.post("/api/projects", json={"brief": "做一个 vlog，记录周末去 Hangzhou 西湖骑行"}).json()["id"]
    assert store.get(en)["settings"]["language"] == "en"
    assert store.get(zh)["settings"]["language"] == "zh"
    assert store.get(mixed)["settings"]["language"] == "zh"
    assert store.new_project(brief="")["settings"]["language"] == "zh"


def test_explicit_language_wins_and_is_validated():
    pid = c.post("/api/projects", json={"brief": "雨夜狐仙借伞", "language": "en"}).json()["id"]
    assert store.get(pid)["settings"]["language"] == "en"
    assert c.post("/api/projects", json={"brief": "x", "language": "fr"}).status_code == 400
    assert c.patch(f"/api/projects/{pid}/settings", json={"language": "zh"}).json()["language"] == "zh"
    assert c.patch(f"/api/projects/{pid}/settings", json={"language": "de"}).status_code == 400
    r = orch.Runner(pid)
    assert r.update_settings(language="en")["settings"]["language"] == "en"
    tool = next(t for t in orch.TOOLS if t["function"]["name"] == "update_settings")
    assert tool["function"]["parameters"]["properties"]["language"]["enum"] == ["zh", "en"]


class Recorder:
    def __init__(self, reply):
        self.reply, self.users = reply, []

    def chat(self, messages, tools=None, json_mode=False, model=None):
        self.users.append(messages[-1]["content"])
        return {"content": json.dumps(self.reply, ensure_ascii=False), "tool_calls": []}


def test_english_projects_send_english_instructions_to_writer_and_director():
    script = {"title": "The Last Lamp", "logline": "A keeper relights the lamp.", "scenes": [
        {"location": "Lighthouse", "time": "night", "lines": [{"type": "narration", "speaker": "旁白", "text": "The sea was angry."}]}]}
    rec = Recorder(script)
    llm.set_backend(rec)
    pid = store.new_project(brief="A keeper relights the lamp", language="en")["id"]
    crew.write_script(store.get(pid), "A keeper relights the lamp")
    assert "Language: ENGLISH" in rec.users[0] and "never Chinese" in rec.users[0]
    with store.edit(pid) as p:
        p["script"] = script
    board = Recorder({"shots": []})
    llm.set_backend(board)
    crew.plan_storyboard(store.get(pid))
    assert "Copy dialogue and narration from the script verbatim in English" in board.users[0]
    assert "中景" in board.users[0]                                  # enums stay in the allowed set
    zh = store.new_project(brief="雨夜狐仙借伞")["id"]
    rec2 = Recorder(script)
    llm.set_backend(rec2)
    crew.write_script(store.get(zh), "雨夜狐仙借伞")
    assert "Language: ENGLISH" not in rec2.users[0]


class Resp:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body or {}
        self.text = json.dumps(self._body)

    def json(self):
        return self._body


def tts_payloads(monkeypatch, tmp_path, **kw):
    sent = []

    def fake_post(url, headers=None, json=None, timeout=None, **_):
        sent.append(json)
        return Resp(body={"output": {"audio": {"data": ""}}})

    monkeypatch.setattr(ds.requests, "post", fake_post)
    client = ds.DashScope({**settings.DEFAULTS, "dashscope_api_key": "sk-test123456"})
    try:
        client.tts(kw.pop("text"), tmp_path / "a.wav", **kw)
    except Exception:
        pass                                     # the fake reply carries no audio; only the request matters
    return sent[0]["input"]


def test_tts_sends_english_for_english_projects_and_english_text(monkeypatch, tmp_path):
    assert tts_payloads(monkeypatch, tmp_path, text="你好，借你一把伞。")["language_type"] == "Chinese"
    assert tts_payloads(monkeypatch, tmp_path, text="你好", language="en")["language_type"] == "English"
    assert tts_payloads(monkeypatch, tmp_path, text="Where are you going tonight?")["language_type"] == "English"


def test_voice_synthesis_passes_the_project_language(monkeypatch):
    pid = store.new_project(brief="A cat on a roof", language="en")["id"]
    with store.edit(pid) as p:
        p["anchors"] = [{"id": "c1", "name": "Tom", "type": "character", "voice": "Cherry", "visual_prompt": "a man"}]
        p["shots"] = [{"id": "S01", "duration": 4, "dialogue": "Hello there.", "speaker": "Tom", "characters": ["Tom"],
                       "narration": "", "status": {}}]
    seen = []

    def fake_tts(self, text, out, voice, instructions="", language="zh"):
        seen.append(language)
        return media.silent_wav(out, 1.0)

    monkeypatch.setattr(pipeline.Media, "tts", fake_tts)
    pipeline.synth_voices(pid)
    assert seen == ["en"]


def test_english_subtitles_wrap_on_spaces_only():
    img = Image.new("RGB", (400, 100))
    d = ImageDraw.Draw(img)
    fnt = media.font(28)
    text = "The lighthouse keeper climbed the spiral staircase while the storm kept raging outside"
    lines = media._wrap(d, text, fnt, 160)
    assert len(lines) > 1
    words = text.split()
    assert " ".join(lines).split() == words                       # every word intact, in order
    assert all(w in words for ln in lines for w in ln.split())
    zh = media._wrap(d, "灯塔看守人顺着螺旋楼梯往上爬，外面的风暴越来越大", fnt, 160)
    assert "".join(zh) == "灯塔看守人顺着螺旋楼梯往上爬，外面的风暴越来越大"
    out = media.subtitle_png("Where are you going tonight, my old friend?", (640, 360), Path(store.project_dir(
        store.new_project(brief="x")["id"])) / "sub.png")
    assert out.exists()


# ---------------------------------------------------------------- VA53-2 explicit models
class FailingModels:
    """An OpenAI-compatible client whose models all report model_not_found."""
    def __init__(self, tried):
        self.tried = tried

        class Completions:
            def create(_, **kw):
                tried.append(kw["model"])
                raise RuntimeError("model_not_found: the model does not exist")

        class Chat:
            completions = Completions()
        self.chat = Chat()


def run_llm(monkeypatch, allow):
    tried = []
    llm.set_backend(None)
    monkeypatch.setattr(settings, "load", lambda: {**settings.DEFAULTS, "llm_api_key": "sk-test123456",
                                                    "llm_model": "qwen3.7-plus",
                                                    "llm_fallback_models": ["qwen3.6-plus", "qwen-max"],
                                                    "allow_model_fallback": allow})
    monkeypatch.setattr(llm, "_client", lambda: FailingModels(tried))
    with pytest.raises(llm.LLMError) as e:
        llm.chat([{"role": "user", "content": "hi"}])
    return tried, str(e.value)


def test_llm_uses_only_the_selected_model_unless_fallback_is_allowed(monkeypatch):
    tried, msg = run_llm(monkeypatch, False)
    assert tried == ["qwen3.7-plus"] and "qwen3.7-plus" in msg and "自动回退" in msg
    tried, _ = run_llm(monkeypatch, True)
    assert tried == ["qwen3.7-plus", "qwen3.6-plus", "qwen-max"]


def video_attempts(monkeypatch, tmp_path, allow, *, probed=frozenset(), routes=None):
    pid = store.new_project(title="vm")["id"]
    img = tmp_path / "kf.png"
    Image.new("RGB", (64, 64)).save(img)
    monkeypatch.setattr(settings, "load", lambda: {
        **settings.DEFAULTS, "dashscope_api_key": "sk-test123456", "media_mode": "real",
        "video_model": "wan3.0-video", "video_fallback_model": "wan2.7-i2v",
        "video_model_routes": routes or {}, "allow_model_fallback": allow})
    monkeypatch.setattr(settings, "probed_unavailable", lambda: set(probed))
    tried = []

    def fake_video(self, prompt, out_p, *, model=None, **kw):
        tried.append(model)
        if model == "wan3.0-video":
            raise DashScopeError("rejected", category="Invalid Parameters", model=model)
        Path(out_p).parent.mkdir(parents=True, exist_ok=True)
        Path(out_p).write_bytes(b"ok")
        return Path(out_p)

    monkeypatch.setattr(ds.DashScope, "video", fake_video)
    m = pipeline.Media(pid)
    shot = {"id": "S01", "shot_size": "远景", "characters": [], "action": "海浪"}
    try:
        m.video("p", store.project_dir(pid) / "videos" / "v.mp4", mode="i2v", image=img, refs=[], audio=None,
                duration=5, aspect="16:9", negative="", movement="固定", shot=shot)
        err = ""
    except DashScopeError as e:
        err = str(e)
    return tried, err


def test_video_uses_only_the_selected_model_unless_fallback_is_allowed(monkeypatch, tmp_path):
    tried, err = video_attempts(monkeypatch, tmp_path, False, routes={"scenic": "wan2.7-i2v"})
    assert tried == ["wan3.0-video"] and "wan3.0-video" in err and "自动回退" in err      # no route, no fallback
    tried, err = video_attempts(monkeypatch, tmp_path, True)
    assert tried == ["wan3.0-video", "wan2.7-i2v"] and err == ""
    tried, err = video_attempts(monkeypatch, tmp_path, True, routes={"scenic": "wan2.7-i2v"})
    assert tried == ["wan2.7-i2v"]                                                       # routing only when allowed
    tried, err = video_attempts(monkeypatch, tmp_path, False, probed={"wan3.0-video"})
    assert tried == [] and "不可用" in err


def test_fallback_is_off_by_default_and_reported_in_meta():
    assert settings.DEFAULTS["allow_model_fallback"] is False
    v = c.get("/api/meta").json()["version"]
    assert v["app_version"] == "5.3.0"
    assert v["settings"]["allow_model_fallback"] is False


# ---------------------------------------------------------------- VA53-3 first frame
def test_prompt_engineer_is_told_to_draw_the_start_state_moment_only():
    for phrase in ("start_state 那一瞬间的静止画面", "准备…", "即将…", "正要…", "end_state 才有的表情"):
        assert phrase in crew.PROMPT_SYS, phrase
