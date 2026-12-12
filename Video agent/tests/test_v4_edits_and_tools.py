"""V4 W4, W6-W8: end frames, edit consistency, tool invocation, spend defaults."""
import json

import pytest
from fastapi.testclient import TestClient

from app import consistency, llm, pipeline, qa, settings, store
from app.agents import orchestrator as orch
from app.demo_llm import DemoLLM
from app.main import app
from app.providers.dashscope import DashScopeError

c = TestClient(app)


def film():
    """A finished demo film built through the same steps the agent uses."""
    pid = store.new_project(brief="雨夜狐仙借伞")["id"]
    r = orch.Runner(pid)
    r.write_script(brief="雨夜狐仙借伞")
    r.design_anchors()
    r.run_production("anchors")
    return pid, r


def by_id(pid):
    return {s["id"]: s for s in store.get(pid)["shots"]}


def test_editing_a_line_marks_voice_video_and_film_and_blocks_a_stale_voice():
    pid, r = film()
    with store.edit(pid) as p:                      # as if the clip carried a lip-synced line
        s = p["shots"][1]
        s.update(video_has_voice=True, video_line=s["dialogue"])
    res = r.edit_shot("S02", dialogue="公子留步")
    s = by_id(pid)["S02"]
    assert not s.get("audio") and s["status"]["video"] == "stale" and store.get(pid)["output"]["stale"]
    assert "render_shot_videos" in res["video_note"]
    with pytest.raises(RuntimeError, match="旧台词"):
        pipeline.assemble(pid)
    r.render_shot_videos(["S02"], force=True)
    assert pipeline.assemble(pid)["video"]


def test_editing_the_action_rewrites_prompts_through_the_engineer():
    pid, r = film()
    before = by_id(pid)["S01"]["image_prompt"]
    with store.edit(pid) as p:
        p["shots"][0]["image_prompt"] = "旧提示词"
    r.edit_shot("S01", action="沈砚蹲下系鞋带")
    s = by_id(pid)["S01"]
    assert s["image_prompt"] == before and s["image_prompt"] != "沈砚蹲下系鞋带"
    assert s["status"]["prompts"] == "done" and s["status"]["keyframe"] == "stale" and s["status"]["video"] == "stale"


def test_ui_edit_marks_prompts_stale_and_rendering_refreshes_them():
    pid, _ = film()
    c.patch(f"/api/projects/{pid}/shots/S01", json={"action": "沈砚停下脚步"})
    s = by_id(pid)["S01"]
    assert s["status"]["prompts"] == "stale" and s["status"]["keyframe"] == "stale"
    pipeline.render_keyframes(pid, ["S01"])
    s = by_id(pid)["S01"]
    assert s["status"]["prompts"] == "done" and s["status"]["keyframe"] == "done"


def test_look_aspect_and_voice_changes_reach_downstream():
    pid, r = film()
    aid = next(a["id"] for a in store.get(pid)["anchors"] if a["name"] == "沈砚")
    r.edit_anchor(aid, visual_prompt="二十岁书生，红色长衫")
    shots = by_id(pid)
    assert shots["S01"]["status"]["keyframe"] == "stale" and shots["S02"]["status"]["keyframe"] == "done"
    r.update_settings(aspect="9:16")
    assert all(s["status"]["keyframe"] == "stale" and s["status"]["video"] == "stale" for s in by_id(pid).values())
    narr = by_id(pid)["S03"].get("narr_audio")
    woman = next(a["id"] for a in store.get(pid)["anchors"] if a["name"] == "白璃")
    r.edit_anchor(woman, voice="Serena")
    assert not by_id(pid)["S02"].get("audio") and by_id(pid)["S03"].get("narr_audio") == narr


def test_end_frame_is_planned_for_state_changes_but_not_lip_sync_close_ups():
    s = settings.load()
    base = {"state_changes": ["灯灭"], "end_image_prompt": "灯已熄灭", "dialogue": "", "shot_size": "全景"}
    assert pipeline.end_frame_plan(base, s) == (True, "")
    wide = {**base, "dialogue": "看", "speaker": "甲", "shot_size": "大远景"}
    assert pipeline.end_frame_plan(wide, s)[0]
    close = {**base, "dialogue": "看", "speaker": "甲", "shot_size": "近景"}
    wanted, why = pipeline.end_frame_plan(close, {**s, "lipsync_strategy": "auto", "dialogue_audio": "tts_drive"})
    assert not wanted and why
    assert not qa.shot_has_state_transition({"state_changes": [], "action": "灯熄灭"})

    pid, _ = film()
    with store.edit(pid) as p:
        p["shots"][0].update(state_changes=["灯灭"], end_image_prompt="灯已熄灭")
    pipeline.render_keyframes(pid, ["S01"], force=True)
    first = by_id(pid)["S01"]
    assert first["end_keyframe"] and (store.project_dir(pid) / first["end_keyframe"]).exists()


@pytest.mark.parametrize("name,raw,expect", [
    ("edit_shot", "{not json", "JSON"),
    ("edit_shot", "{}", "缺少必填参数"),
    ("edit_shot", '{"shot_id": "S01", "colour": "red"}', "未知参数"),
    ("render_keyframes", '{"shot_ids": "S01"}', "类型"),
    ("update_settings", '{"aspect": "4:3"}', "只能是"),
    ("launch_rocket", "{}", "未知工具"),
])
def test_bad_tool_arguments_are_errors(name, raw, expect):
    assert expect in orch._argument_error(name, raw)[1]


def test_unknown_ids_are_errors_not_silent_success():
    pid, r = film()
    assert "S02" in r.delete_shot("3")["error"] and len(by_id(pid)) == 3
    assert "error" in r.edit_shot("S09", action="x")
    assert "error" in r.render_keyframes(["S09"])
    assert "error" in r.edit_anchor("nobody", visual_prompt="x")
    assert "error" in r.update_settings(style_id="no_such_style")
    assert "error" in r.edit_shot("S01", characters=["陌生人"])


class Looping(DemoLLM):
    def chat(self, messages, tools=None, json_mode=False, model=None):
        return {"content": "", "tool_calls": [{"id": f"c{len(messages)}", "name": "list_styles", "arguments": "{}"}]}


def test_step_limit_and_truncation_are_reported(monkeypatch):
    llm.set_backend(Looping())
    monkeypatch.setattr(orch, "RESULT_LIMIT", 200)
    pid = store.new_project(brief="雨夜狐仙借伞")["id"]       # a real subject: a bare "x" now asks first
    orch.run_turn(pid, "开始制作")
    p = store.get(pid)
    assert "步上限" in p["chat"][-1]["text"]
    assert "已截断" in next(m["content"] for m in p["llm_messages"] if m["role"] == "tool")


def test_unresolved_problems_stop_paid_steps_until_the_user_accepts_them():
    pid, r = film()
    with store.edit(pid) as p:
        p["checks"] = {"storyboard": [{"code": "shot_crowded", "where": "S01", "message": "动作太多"}]}
    r.gated, r.turn = True, 1
    stop = r.render_keyframes(force=True)
    assert stop["needs_user"] and "动作太多" in stop["problems"][0]
    assert r.render_keyframes(force=True, accept_issues=True)["needs_user"]       # same turn: not the user's yes
    assert "needs_user" not in r.render_keyframes(["S02"])                        # other shots are unaffected
    r.turn = 2
    assert "needs_user" not in r.render_keyframes(force=True, accept_issues=True)
    assert "needs_user" not in r.render_shot_videos(force=True)                   # stays accepted
    r.gated = False
    assert "needs_user" not in r.render_keyframes(force=True)


def test_video_defaults_spend_once_and_skip_the_model_judge():
    d = settings.DEFAULTS
    assert d["video_max_attempts"] == 1 and d["video_review"] is False


def test_workflow_check_reports_only_workflow_errors(tmp_path):
    q = qa.check_video_workflow(None, {}, {"id": "S01", "duration": 4}, tmp_path / "missing.mp4")
    assert q["hard_fail"] and q["total_score"] is None and qa.v2_status_for(q) == qa.FAILED
    assert qa.pick_best_attempt([{"attempt": 1, "qa": q}])["attempt"] == 1


def test_unavailable_model_is_replaced_or_refused_before_a_paid_call(tmp_path, monkeypatch):
    calls = []

    class FakeDS:
        def video(self, prompt, out, **kw):
            calls.append(kw.get("model"))
            out.write_bytes(b"x")
            return out

    pid = store.new_project(title="probe")["id"]
    m = pipeline.Media(pid)
    m.ds, m.s = FakeDS(), {**m.s, "video_model": "wan-dead", "video_fallback_model": ""}
    monkeypatch.setattr(settings, "probed_unavailable", lambda: {"wan-dead"})
    monkeypatch.setattr(qa, "check_budget", lambda *a, **k: None)
    img = tmp_path / "k.png"
    img.write_bytes(b"png")
    kw = dict(mode="i2v", image=img, refs=[], audio=None, duration=4, aspect="16:9", negative="", movement="")
    with pytest.raises(DashScopeError, match="不可用"):
        m.video("p", tmp_path / "s.mp4", **kw)
    with pytest.raises(DashScopeError, match="缺少首帧"):
        m.video("p", tmp_path / "s.mp4", **{**kw, "image": None})
    assert calls == []


def test_an_edited_shot_shows_the_new_frame_not_an_older_attempt():
    pid, r = film()
    old = by_id(pid)["S01"]["keyframe"]
    r.edit_shot("S01", action="沈砚蹲下系鞋带", rerender="both")
    s = by_id(pid)["S01"]
    assert s["keyframe"] != old and s["keyframe"] == s["history"][-1]
    assert s["status"]["keyframe"] == "done"


def test_a_line_slightly_too_long_for_its_shot_is_lengthened_without_a_model_call():
    from app import validate
    shots = [{"id": "S01", "duration": 2, "dialogue": "这是一句需要大约三秒才能说完的话"}]
    notes = validate.fit_durations(shots)
    assert notes and shots[0]["duration"] >= 4
    assert not [i for i in validate.check_storyboard(shots, [], states=False) if i["code"] == "line_too_long"]


def test_total_length_is_scaled_only_when_close_to_the_target():
    from app import validate
    shots = [{"id": f"S{i}", "duration": 4, "dialogue": ""} for i in range(10)]     # 40 s
    assert validate.fit_total(shots, 50) and 45 <= sum(s["duration"] for s in shots) <= 55
    far = [{"id": "S1", "duration": 4}]
    assert validate.fit_total(far, 60) == [] and far[0]["duration"] == 4
    long = [{"id": f"S{i}", "duration": 5, "dialogue": ""} for i in range(7)]       # 35 s for 25 s: trimmed
    assert validate.fit_total(long, 25) and sum(s["duration"] for s in long) <= 28


def test_camera_values_outside_the_list_are_mapped():
    from app import validate
    shots = [{"id": "S1", "angle": "侧视", "movement": "缓慢推进镜头", "shot_size": "中景"}]
    assert validate.fit_enums(shots) and shots[0]["angle"] == "平视" and shots[0]["movement"] == "缓慢推进"


def test_write_script_does_not_replace_a_finished_story_by_accident():
    pid, r = film()
    title = store.get(pid)["script"]["title"]
    assert "replace_existing" in r.write_script(brief="一个完全不同的故事")["error"]
    assert store.get(pid)["script"]["title"] == title


def test_short_shots_still_scale_and_out_of_range_durations_are_clamped():
    from app import validate
    shots = [{"id": f"S{i}", "duration": 3, "dialogue": ""} for i in range(12)]     # 36 s for 30 s
    validate.fit_total(shots, 30)
    assert abs(sum(s["duration"] for s in shots) - 30) <= 1.5
    odd = [{"id": "S1", "duration": 1.5}]
    validate.fit_durations(odd)
    assert odd[0]["duration"] == 2
