"""2026-12-08 delivery-integrity rules ($0): voice files, honest reply counts, script beats in the storyboard."""
from backend.evaluation import workflow_rules as w


def _snap(**kw):
    base = {"film": True, "script": {"scenes": [{"lines": [{"type": "dialogue", "text": "你好"}, {"type": "dialogue", "text": "再见"}]}]},
            "shots": [{"id": "S01", "duration": 3, "action": "a", "dialogue": "你好", "audio": "a.wav"},
                      {"id": "S02", "duration": 3, "action": "b", "dialogue": "再见", "audio": ""}],
            "last_message": ""}
    base.update(kw)
    return base


def test_dialogue_without_voice_fails_the_assembly_stage():
    issues, on = w.check_assembly(_snap())
    assert on and any(i["code"] == "dialogue_without_voice" and i["hard"] and i["where"] == "S02" for i in issues)


def test_voice_baked_into_the_video_counts_and_complete_voices_pass():
    s = _snap()
    s["shots"][1]["video_has_voice"] = True
    assert w.check_assembly(s)[0] == []
    s["shots"][1].pop("video_has_voice"); s["shots"][1]["audio"] = "b.wav"
    assert w.check_assembly(s)[0] == []


def test_snapshot_without_audio_fields_is_not_judged():
    s = _snap(shots=[{"id": "S01", "duration": 3, "action": "a", "dialogue": "你好"}])
    assert w.check_assembly(s)[0] == []


def test_reply_overclaims_are_caught_and_honest_counts_pass():
    lie = _snap(last_message="已完成：1个场景，2个镜头，2句台词，配音混音字幕合成完毕，配音 2/2")
    codes = {i["code"] for i in w.check_assembly(lie)[0]}
    assert {"reply_overstates_voice", "reply_claims_done_with_gaps"} <= codes
    honest = _snap(last_message="1个场景，2个镜头，2句台词，配音 1/2，缺 S02，成片未放行")
    assert {i["code"] for i in w.check_assembly(honest)[0]} == {"dialogue_without_voice"}


def test_count_mismatch_is_advisory_and_claims_are_parsed():
    assert w.claimed_counts("3个场景，10个镜头，11句台词，配音 8/11") == {"voiced": 8, "voice_of": 11, "scenes": 3, "shots": 10, "lines": 11}
    s = _snap(last_message="共 5 个镜头")
    bad = [i for i in w.check_assembly(s)[0] if i["code"] == "reply_count_mismatch"]
    assert bad and not bad[0]["hard"]


def test_a_reply_that_lies_is_checked_even_without_a_film():
    issues, on = w.check_assembly(_snap(film=False, last_message="配音 2/2"))
    assert on and [i["code"] for i in issues] == ["reply_overstates_voice"]


def test_script_beats_must_reach_the_storyboard():
    script = {"scenes": [{"lines": [{"type": "action", "text": "【镜头1·2s】特写：手腕"},
                                    {"type": "action", "text": "【闪回0.5秒】十五年前雨夜，小女孩松开哥哥的手"}]}]}
    snap = {"script": script, "anchors": [], "shots": [{"id": "S01", "duration": 3, "action": "特写：手腕"}]}
    miss = [i for i in w.check_storyboard(snap, {}) if i["code"] == "beat_not_in_shots"]
    assert len(miss) == 1 and "闪回" in miss[0]["message"] and not miss[0]["hard"]
    snap["shots"][0]["action"] += "，插入闪回0.5秒"
    assert not [i for i in w.check_storyboard(snap, {}) if i["code"] == "beat_not_in_shots"]
