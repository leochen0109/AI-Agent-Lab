"""V5.4 B1/B3/B4: reference-image routing, end-frame policy, prop constraints, video spot check. Offline, $0."""
from app import pipeline, settings, store, v54


def _anchors():
    return [{"id": "c1", "name": "陆深", "type": "character"}, {"id": "c2", "name": "苏念", "type": "character"},
            {"id": "p1", "name": "半月玉坠", "type": "prop", "description": "半块月牙形玉坠，断口可见"},
            {"id": "p2", "name": "手机", "type": "prop", "description": "黑色智能手机"}]


def test_r2v_routing_is_off_by_default_and_smart_only_for_multi_ref_shots():
    shot = {"characters": ["陆深", "苏念"], "props": []}
    assert v54.shot_video_mode(shot, "i2v", {}, 2, False) == "i2v"
    smart = {"r2v_policy": "smart"}
    assert v54.shot_video_mode(shot, "i2v", smart, 2, False) == "r2v"
    assert v54.shot_video_mode({"characters": ["陆深"], "props": ["手机"]}, "i2v", smart, 2, False) == "r2v"
    assert v54.shot_video_mode({"characters": ["陆深"], "props": []}, "i2v", smart, 1, False) == "i2v"      # one reference: keep the keyframe
    assert v54.shot_video_mode(shot, "i2v", smart, 2, True) == "i2v"                                          # lip sync keeps i2v
    assert v54.shot_video_mode(shot, "i2v", smart, 12, False) == "i2v"
    assert v54.shot_video_mode(shot, "animatic", smart, 2, False) == "animatic"


def test_end_frame_policy():
    one = {"state_changes": ["门由关到开"], "duration": 4, "start_state": "门关着", "end_state": "门开着"}
    assert v54.end_frame_wanted(one, {})[0] is True                                   # default: always
    assert v54.end_frame_wanted(one, {"kf2v_policy": "smart"})[0] is True
    assert v54.end_frame_wanted({**one, "state_changes": ["a", "b"]}, {"kf2v_policy": "smart"})[0] is False
    assert v54.end_frame_wanted({**one, "duration": 2}, {"kf2v_policy": "smart"})[0] is False
    assert v54.end_frame_wanted({**one, "end_state": "门关着"}, {"kf2v_policy": "smart"})[0] is False
    ok, why = v54.end_frame_wanted(one, {"kf2v_policy": "off"})
    assert not ok and why
    shot = {**one, "end_image_prompt": "门开了"}
    assert pipeline.end_frame_plan(shot, {"kf2v_policy": "off", "dialogue_audio": "tts_drive"})[0] is False
    assert pipeline.end_frame_plan(shot, {"dialogue_audio": "tts_drive"})[0] is True


def test_prop_constraints_are_derived_and_reach_the_prompts():
    a = _anchors()
    assert "不得画成完整的一整块" in v54.constraints_for(a[2])[0]
    assert "后置摄像头" in v54.constraints_for(a[3])[0]
    assert v54.constraints_for(a[0]) == []
    p = {"settings": {"aspect": "16:9"}, "style": {}}
    assert "硬性要求" in pipeline.anchor_prompt(p, a[2])
    shot = {"props": ["半月玉坠"], "image_prompt": "特写：玉坠", "shot_size": "特写", "angle": "平视"}
    kp = pipeline.keyframe_prompt(p, shot, a)
    assert "道具硬性要求" in kp and "半月玉坠" in kp
    assert v54.constraint_negative(v54.shot_constraints(shot, a))
    assert "道具硬性要求" not in pipeline.keyframe_prompt(p, {**shot, "props": []}, a)
    assert v54.constraints_for({**a[2], "constraints": "只露出断口"}) == ["只露出断口"]


def test_prop_conflict_precheck_flags_a_prompt_that_contradicts_the_constraint():
    a = _anchors()
    bad = {"id": "S07", "props": ["半月玉坠"], "action": "两半玉坠拼合成完整的一块", "image_prompt": ""}
    ok = {"id": "S08", "props": ["半月玉坠"], "action": "特写：半月玉坠贴在锁骨处", "image_prompt": ""}
    found = v54.prop_conflicts([bad, ok], a)
    assert [f["where"] for f in found] == ["S07"] and found[0]["code"].startswith("review_")


def test_video_spot_check_plan():
    a = _anchors()
    dlg, quiet = {"dialogue": "你好"}, {"dialogue": "", "props": []}
    assert v54.qa_plan(dlg, a, {}, False, 1, True) == (False, 1)                         # off: untouched
    spot = {"video_qa_mode": "spot"}
    assert v54.qa_plan(dlg, a, spot, False, 1, True) == (True, 2)
    assert v54.qa_plan(quiet, a, spot, False, 1, True) == (False, 1)
    assert v54.qa_plan({"props": ["半月玉坠"]}, a, spot, False, 1, True) == (True, 2)
    assert v54.qa_plan(dlg, a, {"video_qa_mode": "spot"}, False, 1, False) == (False, 1)   # mock run: never
    assert v54.qa_plan(quiet, a, {"video_qa_mode": "full"}, False, 1, True)[0] is True
    assert v54.qa_plan(dlg, a, spot, True, 5, True)[1] == 2                              # capped


def test_render_videos_still_works_with_smart_routing_in_mock_mode():
    pid = store.new_project(brief="两人对峙")["id"]
    with store.edit(pid) as p:
        p["anchors"] = [{"id": "c1", "name": "陆深", "type": "character", "visual_prompt": "男"},
                        {"id": "c2", "name": "苏念", "type": "character", "visual_prompt": "女"}]
        p["shots"] = [{"id": "S01", "duration": 3, "action": "对峙", "characters": ["陆深", "苏念"], "props": [], "dialogue": "",
                       "narration": "", "scene": "", "shot_size": "中景", "angle": "平视", "movement": "固定", "status": {}}]
    settings.save({"r2v_policy": "smart"})
    try:
        pipeline.render_anchors(pid)
        pipeline.render_keyframes(pid)
        res = pipeline.render_videos(pid)
        assert res["failed"] == 0
        s = store.get(pid)["shots"][0]
        assert s["video"] and any("参考图" in n for n in s.get("notes") or [])
    finally:
        settings.save({"r2v_policy": "off"})
