"""V5.4 A1/A2: dialogue shots must have a voice (retry, then block), the report counts are real,
the storyboard shows `dialogue`, and the QA page cannot hide warnings. Offline, mock media."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app import media, pipeline, settings, store

ROOT = Path(__file__).resolve().parent.parent


def _project(dialogue_ids=("S01", "S02")):
    pid = store.new_project(brief="a short drama")["id"]
    with store.edit(pid) as p:
        p["anchors"] = [{"id": "c1", "name": "Tom", "type": "character", "voice": "Cherry", "visual_prompt": "a man"}]
        p["shots"] = [{"id": f"S0{i}", "duration": 4, "action": "walk", "dialogue": f"line {i}" if f"S0{i}" in dialogue_ids else "",
                       "speaker": "Tom", "characters": ["Tom"], "narration": "", "status": {}} for i in (1, 2, 3)]
    return pid


def test_tts_is_retried_and_succeeds(monkeypatch):
    pid = _project()
    calls = {}

    def flaky(self, text, out, voice, instructions="", language="zh"):
        calls[text] = calls.get(text, 0) + 1
        if text == "line 1" and calls[text] < 3:
            raise RuntimeError("503")
        return media.silent_wav(out, 1.5)

    monkeypatch.setattr(pipeline.Media, "tts", flaky)
    res = pipeline.synth_voices(pid)
    assert calls["line 1"] == 3
    assert res["failed"] == 0 and res["voice"]["voiced"] == 2 and res["voice"]["missing"] == []


def test_failed_tts_is_recorded_and_assemble_blocks(monkeypatch):
    pid = _project()

    def broken(self, text, out, voice, instructions="", language="zh"):
        if text == "line 2":
            raise RuntimeError("quota")
        return media.silent_wav(out, 1.5)

    monkeypatch.setattr(pipeline.Media, "tts", broken)
    res = pipeline.synth_voices(pid)
    assert res["failed"] == 1 and res["voice"]["missing"] == ["S02"]
    s2 = next(s for s in store.get(pid)["shots"] if s["id"] == "S02")
    assert s2["status"]["audio"] == "failed" and "配音失败" in s2["errors"]["audio"]
    with pytest.raises(RuntimeError, match="没有配音"):
        pipeline.assemble(pid)
    assert pipeline.voice_summary(res["voice"]) == "配音 1/2，缺 S02"


def test_silent_assemble_only_when_allowed_and_dialogue_is_not_burned_in(monkeypatch):
    pid = _project()
    monkeypatch.setattr(pipeline.Media, "tts", lambda self, *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    out = pipeline.assemble(pid, allow_silent=True)
    assert out["voice"]["missing"] == ["S01", "S02"] and out["voice"]["silent_allowed"] is True
    srt = store.abspath(pid, out["srt"]).read_text(encoding="utf-8")
    assert "line 1" not in srt and "line 2" not in srt


def test_mock_voice_never_trips_the_gate():
    pid = _project()
    pipeline.synth_voices(pid)
    out = pipeline.assemble(pid)
    assert out["voice"]["missing"] == [] and out["voice"]["summary"] == "配音 2/2"
    assert settings.load()["allow_silent_assemble"] is False


def test_empty_wav_counts_as_missing(monkeypatch):
    pid = _project(("S01",))
    pipeline.synth_voices(pid)
    p = store.get(pid)
    wav = store.abspath(pid, next(s for s in p["shots"] if s["id"] == "S01")["audio"])
    wav.write_bytes(b"")
    assert pipeline.missing_dialogue_voice(store.get(pid)) == ["S01"]


# ---------------------------------------------------------------- A2 front end (pure functions run in node)
@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_storyboard_shows_dialogue_and_qa_summary_counts_warnings():
    src = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    a, b = src.index("function speakerSelect"), src.index("// ---- storyboard")
    js = "const esc = s => String(s ?? '');\n" + src[a:b] + """
const chars = [{name: '苏念'}];
const out = {
  unmatched: speakerSelect({id: 'S02', dialogue: '胆子不小', speaker: '陆深'}, chars),
  noSpeaker: speakerSelect({id: 'S03', dialogue: '你是谁', speaker: ''}, chars),
  none: speakerSelect({id: 'S04', dialogue: '', speaker: ''}, chars),
  at: attention({shots: [{id: 'S01', dialogue: 'x', audio: ''}, {id: 'S02', dialogue: 'y', audio: 'a.wav'}],
                 checks: {storyboard: [{where: 'S05', message: 'crowded'}]}, gate: {keys: ['prompt_ref_missing:S14']},
                 stale_stages: {}}),
};
console.log(JSON.stringify(out));
"""
    r = subprocess.run(["node", "-e", js], capture_output=True, encoding="utf8", check=True)
    o = json.loads(r.stdout)
    assert "台词（未指定说话人）" in o["noSpeaker"] and "无台词" not in o["unmatched"].replace("改为无台词", "")
    assert "<option selected>陆深</option>" in o["unmatched"]
    assert "value=\"\" selected>无台词" in o["none"]
    assert o["at"]["missing"] == ["S01"] and o["at"]["count"] == 3 and o["at"]["gate"] == 1


# ---------------------------------------------------------------- A3 key beats
def _script(*actions):
    return {"scenes": [{"id": "sc1", "lines": [{"type": "action", "text": t} for t in actions]}]}


def test_script_beats_skip_shot_markers_and_find_flashback():
    from app import validate
    sc = _script("【镜头1·2s】特写：手腕被攥住", "【闪回0.5秒】十五年前，雨夜，小女孩松开哥哥的手", "【插入】手机屏幕亮起")
    beats = validate.script_beats(sc)
    assert [b["key"] for b in beats] == ["闪回", "插入"]


def test_storyboard_check_flags_a_dropped_flashback_and_accepts_a_merged_one():
    from app import validate
    sc = _script("【闪回0.5秒】十五年前，雨夜，小女孩松开哥哥的手")
    shots = [{"id": "S01", "duration": 3, "action": "特写：手腕被攥住", "characters": [], "props": []}]
    hard = validate.check_beats(shots, sc)
    assert hard and hard[0]["code"] == "beat_missing" and "闪回" in hard[0]["message"]
    assert validate.check_beats(shots, sc, hard=False)[0]["code"].startswith("review_")
    shots[0]["action"] += "，插入闪回0.5秒：十五年前雨夜小女孩松开哥哥的手"
    assert validate.check_beats(shots, sc) == []


def test_prune_silent_keeps_the_shot_that_carries_a_beat():
    from app.agents import crew
    project = {"script": _script("【闪回0.5秒】十五年前，雨夜"), "anchors": []}
    data = {"shots": [{"id": "S01", "duration": 5, "action": "对白", "dialogue": "你好"},
                      {"id": "S02", "duration": 5, "action": "闪回0.5秒：十五年前雨夜", "dialogue": "", "narration": ""},
                      {"id": "S03", "duration": 5, "action": "空镜：窗外", "dialogue": "", "narration": ""},
                      {"id": "S04", "duration": 5, "action": "收尾", "dialogue": "再见"}]}
    crew._prune_silent(project, data, 10, False)
    assert any("闪回" in s["action"] for s in data["shots"])
    assert not any(s["action"].startswith("空镜") for s in data["shots"])
