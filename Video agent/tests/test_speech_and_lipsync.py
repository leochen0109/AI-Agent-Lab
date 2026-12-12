"""Homophone-tolerant speech check and full-length post lip-sync output."""
import pytest

from app import media, pipeline, qa


def test_homophones_pass_the_speech_check():
    assert qa.speech_similarity("万壑生。", "万鹤生。") == 1.0
    assert qa.speech_similarity("心即山河。", "心即山河") == 1.0
    assert qa.speech_similarity("万壑生。", "万物生。") < qa.SPEECH_MIN_SIMILARITY
    assert qa.speech_similarity("一念起，", "") == 0.0


def _clip(path, seconds, color):
    media.run(["-f", "lavfi", "-i", f"color=c={color}:s=320x180:r=30:d={seconds}",
               "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", path])
    return path


def test_truncated_lipsync_output_is_restored_to_source_length(tmp_path):
    source = _clip(tmp_path / "source.mp4", 4.0, "blue")
    synced = _clip(tmp_path / "shot.mp4", 1.4, "red")
    out = media.restore_length(synced, source, synced)      # same path, as the pipeline calls it
    assert abs(media.stream_duration(out, "v") - 4.0) < 0.1
    assert abs(media.stream_duration(out, "a") - 4.0) < 0.15
    assert media.probe(out)["width"] == 320


@pytest.mark.parametrize("model, overlay", [("wan3.0-video-prime", True), ("happywan-prime", True), ("happywan", True), ("wan2.7-i2v", False)])
def test_wan3_dialogue_keeps_an_existing_voice_without_a_lipsync_model(tmp_path, monkeypatch, model, overlay):
    # V6: no lip-sync model is called; for models that cannot take driving audio the old voice file is laid over
    calls = {}

    class FakeDS:
        def video(self, prompt, out, **kw):
            calls["audio"] = kw["audio"]
            return _clip(out, 4.0, "blue")

    pid = pipeline.store.new_project(title="lip")["id"]
    m = pipeline.Media(pid)
    m.ds, m.s = FakeDS(), {**m.s, "video_model": model, "lipsync_strategy": "auto", "dialogue_audio": "tts_drive"}
    monkeypatch.setattr(qa, "check_budget", lambda *a, **k: None)
    audio = media.silent_wav(tmp_path / "a.wav", 3.0)
    (tmp_path / "k.png").write_bytes(b"png")
    out, real = m.video("p", tmp_path / "s.mp4", mode="i2v", image=tmp_path / "k.png", refs=[], audio=audio,
                        duration=4, aspect="16:9", negative="", movement="", shot={"id": "S10", "shot_size": "近景"})
    assert (calls["audio"] is None) is overlay
    assert abs(media.stream_duration(out, "v") - 4.0) < 0.1
    assert not media.lipsync_failure_marker(out).exists()


def test_overlaid_voice_prompt_forbids_captions(tmp_path, monkeypatch):
    seen = []

    class FakeDS:
        def video(self, prompt, out, **kw):
            seen.append(prompt)
            return _clip(out, 4.0, "blue")

    pid = pipeline.store.new_project(title="cap")["id"]
    m = pipeline.Media(pid)
    m.ds, m.s = FakeDS(), {**m.s, "video_model": "wan3.0-video-prime", "lipsync_strategy": "auto", "dialogue_audio": "tts_drive"}
    monkeypatch.setattr(qa, "check_budget", lambda *a, **k: None)
    audio = media.silent_wav(tmp_path / "a.wav", 3.0)
    (tmp_path / "k.png").write_bytes(b"png")
    m.video("开口说话", tmp_path / "s.mp4", mode="i2v", image=tmp_path / "k.png", refs=[], audio=audio,
            duration=4, aspect="16:9", negative="", movement="", shot={"id": "S10", "shot_size": "近景"})
    assert "不出现任何字幕" in seen[0]


def test_an_old_lipsync_failure_marker_still_fails_qa(tmp_path):
    # projects made before V6 can carry a marker from a failed lip-sync call; QA keeps reporting it
    out = _clip(tmp_path / "s.mp4", 4.0, "blue")
    media.lipsync_failure_marker(out).write_text("no face", encoding="utf-8")
    res = qa.evaluate_shot_video(None, {}, {"id": "S10", "action": "说话", "duration": 4}, out, check_audio=False)
    assert res["hard_fail"] and any("口型后处理失败" in r for r in res["l1_failures"])


def test_wrong_tts_line_does_not_trigger_new_renders():
    s = {"lipsync_strategy": "auto", "dialogue_audio": "tts_drive"}
    shot = {"shot_size": "近景"}
    assert pipeline.needs_new_voice({"l1_failures": ["旁白语音与剧本不符（相似度 0.40）"]}, shot, s)
    assert pipeline.needs_new_voice({"l1_failures": ["台词语音与剧本不符（相似度 0.00）"]}, shot, s)
    assert not pipeline.needs_new_voice({"l1_failures": ["非预期黑屏：1.00–2.00s"]}, shot, s)
    assert not pipeline.needs_new_voice({"l1_failures": ["台词语音与剧本不符"]}, shot, {"lipsync_strategy": "wan3_native"})


def test_restart_closes_chat_cards_left_running():
    from app import runs
    pid = pipeline.store.new_project(title="stuck")["id"]
    with pipeline.store.edit(pid) as p:
        p["chat"] = [{"role": "tool", "name": "render_shot_videos", "status": "running"}]
    runs.reset_stuck_items(pid)
    assert pipeline.store.get(pid)["chat"][0]["status"] == "failed"


def test_calibration_reports_a_trend_per_judge():
    from app import calibration
    labels = [{"pid": "p", "sid": str(i), "ts": i, "human": h,
               "state_votes": [{"model": "m", "verdict": "contradiction"}]} for i, h in enumerate(["bad", "ok"])]
    assert calibration.summarize(labels)["state_models"]["m"]["trend"] == [1.0, 0.5]


def test_v3_clone_keeps_end_keyframes():
    pid = pipeline.store.new_project(title="src")["id"]
    d = pipeline.store.project_dir(pid) / "keyframes"
    d.mkdir(parents=True, exist_ok=True)
    (d / "a.png").write_bytes(b"a")
    (d / "b.png").write_bytes(b"b")
    with pipeline.store.edit(pid) as p:
        p["shots"] = [{"id": "S01", "keyframe": "keyframes/a.png", "end_keyframe": "keyframes/b.png", "duration": 4}]
    out = pipeline.clone_project_v3(pid)
    assert out["shots"][0]["end_keyframe"] == "keyframes/b.png"
    assert (pipeline.store.project_dir(out["id"]) / "keyframes/b.png").exists()


def test_wide_dialogue_shot_never_sends_audio_to_the_video_model():
    s = {"dialogue_audio": "tts_drive", "lipsync_strategy": "auto"}
    wide = {"dialogue": "灯……", "audio": "a.wav", "shot_size": "全景"}
    near = {**wide, "shot_size": "近景"}
    assert pipeline.dialogue_input(wide, s) == (False, "", False)          # voice is mixed in at assembly
    assert pipeline.dialogue_input(near, s) == (True, "", True)
    assert pipeline.dialogue_input(near, s, end_kf="end.png") == (False, "", False)
