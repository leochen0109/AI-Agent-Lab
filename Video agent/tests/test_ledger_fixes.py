"""Bug-ledger fixes: BUG-04 (ask-first ignores the stored brief), OBS-07 (placeholder WAV header kept in the
delivered TTS file), OBS-08 (generated vs final resolution). Offline: scripted LLM, fake HTTP, ffmpeg test clips."""
import base64
import struct
import time
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import llm, media, pipeline, qa, settings, store
from app.agents import orchestrator as orch
from app.main import app
from app.providers import dashscope as ds

c = TestClient(app)
ASK = "先问 2-3 个简短的问题"


# ---------------------------------------------------------------- BUG-04
@pytest.mark.parametrize("brief, text", [
    ("雨夜狐仙借伞", "帮我做一个 30 秒竖屏视频，越快越好"),
    ("雨夜狐仙借伞", "生成"),
    ("A lighthouse keeper relights the lamp during a storm", "please make a video, 20s, asap"),
    ("A lighthouse keeper relights the lamp during a storm", "just make it"),
])
def test_bug04_brief_plus_instruction_turn_goes_straight_to_production(brief, text):
    p = store.get(store.new_project(brief=brief)["id"])
    assert orch.is_underspecified(text)                       # the turn alone carries no subject
    ctx = orch._user_context(p, text, "create", "", [])
    assert ASK not in ctx and f"[项目 brief：{brief}]" in ctx and ctx.endswith(text)


def test_bug04_truly_empty_requests_still_ask():
    p = store.get(store.new_project(brief="")["id"])
    assert ASK in orch._user_context(p, "帮我做个视频", "create", "", [])
    assert ASK in orch._user_context(p, "make a video", "create", "", [])
    vague = store.get(store.new_project(brief="做个视频")["id"])           # the brief is empty of content too
    assert ASK in orch._user_context(vague, "越快越好", "create", "", [])
    assert "项目 brief" in orch._user_context(vague, "越快越好", "create", "", [])


def test_bug04_a_specific_turn_and_a_running_project_are_unchanged():
    p = store.get(store.new_project(brief="雨夜狐仙借伞")["id"])
    assert ASK not in orch._user_context(p, "日落时分一个人在海滩奔跑，10秒 16:9", "create", "", [])
    assert "项目 brief" not in orch._user_context(store.get(store.new_project(brief="")["id"]), "日落海滩", "create", "", [])


class Spy:
    """Records what the model is shown; answers with plain text so no production tool runs."""
    def __init__(self):
        self.seen = []

    def chat(self, messages, tools=None, json_mode=False, model=None):
        self.seen.append(messages[-1]["content"])
        return {"content": "好的。", "tool_calls": [], "model": "spy", "usage": {}}


def wait_idle(pid):
    time.sleep(0.3)
    t0 = time.time()
    while c.get(f"/api/projects/{pid}").json()["running"]:
        assert time.time() - t0 < 60
        time.sleep(0.2)


@pytest.mark.parametrize("brief, text", [("雨夜狐仙借伞", "生成，30 秒竖屏，越快越好"),
                                         ("A fox spirit borrows an umbrella on a rainy night", "make it, 20s, asap")])
def test_bug04_through_the_chat_api(brief, text):
    spy = Spy()
    llm.set_backend(spy)
    pid = c.post("/api/projects", json={"brief": brief}).json()["id"]      # created with a brief, first turn is a command
    assert c.post(f"/api/projects/{pid}/chat", json={"text": text}).json()["ok"]
    wait_idle(pid)
    assert len(spy.seen) == 1 and ASK not in spy.seen[0] and brief in spy.seen[0]
    empty = c.post("/api/projects", json={"brief": ""}).json()["id"]       # nothing anywhere: still asks
    spy.seen.clear()
    assert c.post(f"/api/projects/{empty}/chat", json={"text": "帮我做个视频"}).json()["ok"]
    wait_idle(empty)
    assert ASK in spy.seen[0]


# ---------------------------------------------------------------- OBS-07
RATE, CH, SW = 24000, 1, 2


def placeholder_wav(seconds: float) -> bytes:
    pcm = b"\x01\x02" * int(seconds * RATE * CH)
    head = (b"RIFF" + struct.pack("<I", 0xFFFFFFFF) + b"WAVEfmt " +
            struct.pack("<IHHIIHH", 16, 1, CH, RATE, RATE * CH * SW, CH * SW, SW * 8) +
            b"data" + struct.pack("<I", 0x7FFFFFFF))
    return head + pcm


class Resp:
    status_code, text = 200, "{}"

    def __init__(self, body=None, content=b""):
        self._b, self.content = body or {}, content

    def json(self):
        return self._b

    def raise_for_status(self):
        pass

    def iter_content(self, n):
        yield self.content

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def header_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / w.getframerate()


@pytest.mark.parametrize("branch", ["url", "base64"])
def test_obs07_delivered_tts_wav_has_a_real_header(monkeypatch, tmp_path, branch):
    raw = placeholder_wav(3.68)
    body = ({"output": {"audio": {"url": "http://a/x.wav"}}} if branch == "url"
            else {"output": {"audio": {"data": base64.b64encode(raw).decode()}}})
    monkeypatch.setattr(ds.requests, "post", lambda url, **kw: Resp(body))
    monkeypatch.setattr(ds.requests, "get", lambda *a, **kw: Resp(content=raw))
    out = ds.DashScope({**settings.DEFAULTS, "dashscope_api_key": "sk-x"}).tts("你好", tmp_path / "a.wav", voice="Cherry")
    data_bytes = out.stat().st_size - 44
    assert data_bytes == int(3.68 * RATE) * SW                                   # no byte was lost or added
    assert header_seconds(out) == pytest.approx(data_bytes / (RATE * CH * SW), abs=0.05)
    assert header_seconds(out) == pytest.approx(3.68, abs=0.05)                  # was 44739 s
    assert media.wav_duration(out) == pytest.approx(3.68, abs=0.05)


def test_obs07_fix_wav_header_leaves_good_and_foreign_files_alone(tmp_path):
    good = tmp_path / "good.wav"
    with wave.open(str(good), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(b"\x00\x01" * 1600)
    before = good.read_bytes()
    assert ds.fix_wav_header(good) is False and good.read_bytes() == before
    mp3 = tmp_path / "a.mp3"
    mp3.write_bytes(b"ID3\x04" + b"\x00" * 64)
    assert ds.fix_wav_header(mp3) is False and mp3.read_bytes().startswith(b"ID3")
    # a LIST chunk after the data (valid file) must not be treated as placeholder
    pcm = b"\x00\x01" * 800
    f = tmp_path / "list.wav"
    f.write_bytes(b"RIFF" + struct.pack("<I", 36 + len(pcm) + 12) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16)
                  + b"data" + struct.pack("<I", len(pcm)) + pcm + b"LIST" + struct.pack("<I", 4) + b"INFO")
    before = f.read_bytes()
    assert ds.fix_wav_header(f) is False and f.read_bytes() == before


def test_obs07_media_wav_duration_is_unchanged_for_placeholder_files(tmp_path):
    f = tmp_path / "p.wav"
    f.write_bytes(placeholder_wav(2.0))
    assert media.wav_duration(f) == pytest.approx(2.0, abs=0.05)                 # the old fallback still works


# ---------------------------------------------------------------- OBS-08
def _clip(tmp_path, name, size, dur=2.0):
    out = tmp_path / name
    media.run(["-f", "lavfi", "-i", f"testsrc2=size={size}:rate=24:duration={dur}",
               "-f", "lavfi", "-i", f"sine=frequency=440:duration={dur}", "-shortest", "-pix_fmt", "yuv420p", out])
    return out


def _film(tmp_path, size, real, render_height):
    pid = store.new_project(brief="灯塔")["id"]
    pdir = store.project_dir(pid)
    clip = _clip(tmp_path, "src.mp4", size)
    (pdir / "videos").mkdir(exist_ok=True)
    (pdir / "videos" / "S01.mp4").write_bytes(clip.read_bytes())
    with store.edit(pid) as px:
        px["settings"]["aspect"] = "16:9"
        px["shots"] = [{"id": "S01", "scene": "灯塔", "action": "仰望", "duration": 2, "video": "videos/S01.mp4",
                        "video_real": real, "v2_status": qa.PASSED, "status": {}}]
    settings.save({"render_height": render_height})
    try:
        return pipeline.assemble(pid, subtitles=False)
    finally:
        settings.save({"render_height": 1080})


def test_obs08_output_tells_generated_and_final_resolution_apart(tmp_path):
    out = _film(tmp_path, "1280x720", True, 1080)
    assert out["source_resolution"] == "1280x720" and out["upscaled"] is True
    assert out["resolution"] == "1920x1080"                                        # existing field keeps its meaning
    out = _film(tmp_path, "1280x720", True, 720)
    assert out["source_resolution"] == "1280x720" and out["resolution"] == "1280x720" and out["upscaled"] is False


def test_obs08_animatic_only_film_has_no_source_resolution(tmp_path):
    out = _film(tmp_path, "640x360", False, 1080)
    assert out["source_resolution"] == "" and out["upscaled"] is False and out["resolution"] == "1920x1080"
