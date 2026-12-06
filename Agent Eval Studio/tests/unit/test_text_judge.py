"""Text judge reply parsing (P0 found by Gemini QA in a live qwen-max run): list fields sometimes come back as strings,
and len() of a string counts characters, so every shot looked crowded (0/18 shots ok, score 0.0). Offline, no model."""
from backend.evaluation import text_judge
from backend.evaluation.text_judge import MAX_ACTIONS, as_conflicts, as_list, normalise, problems, shot_ok, summarise

# what qwen-max actually returned: actions as one 23-character string, state_changes as a string, conflicts empty strings
LIVE = {"shots": [
    {"id": "S01", "actions": "暴雨倾盆的江南古镇全景，雨水顺着青瓦屋檐流下", "state_changes": "无", "first_frame_ok": True,
     "video_prompt_ok": True, "matches_shot": True, "reference_conflicts": ""},
    {"id": "S02", "actions": "狐仙撑伞走过石桥", "state_changes": "", "first_frame_ok": True, "video_prompt_ok": True,
     "matches_shot": True, "reference_conflicts": "无"},
    {"id": "S03", "actions": "书生抬头；看见狐仙", "state_changes": "伞从合到开", "first_frame_ok": True, "video_prompt_ok": True,
     "matches_shot": True, "reference_conflicts": "none"},
], "covers_script": True, "follows_skill": True, "missing_variants": ""}


def test_the_live_qwen_max_payload_scores_every_valid_shot_as_ok():
    assert len(LIVE["shots"][0]["actions"]) > MAX_ACTIONS            # the old code counted these characters
    assert all(shot_ok(j) for j in LIVE["shots"])
    d = summarise(LIVE, 3)
    assert d["shots_ok"] == 3 and d["score"] == 1.0 and d["missing_variants"] == []
    assert all(problems(j) == [] for j in LIVE["shots"])
    s1, s3 = d["shots"][0], d["shots"][2]                             # stored normalised, for the stage view and spot review
    assert s1["actions"] == ["暴雨倾盆的江南古镇全景，雨水顺着青瓦屋檐流下"] and s1["state_changes"] == [] and s1["reference_conflicts"] == []
    assert s3["actions"] == ["书生抬头", "看见狐仙"] and s3["state_changes"] == ["伞从合到开"]


def test_string_fields_still_catch_real_problems_by_item_count():
    crowded = {"id": "S04", "actions": "推门；跑进雨里；摔倒", "state_changes": "门打开\n人倒下", "reference_conflicts": ""}
    assert not shot_ok(crowded)
    assert problems(crowded) == [("storyboard", "动作 3 个、状态变化 2 处，过于拥挤")]
    conflict = {"id": "S05", "actions": ["走"], "state_changes": [], "reference_conflicts": "角色已脱下雨衣，却引用穿雨衣的外观"}
    assert not shot_ok(conflict)
    assert problems(conflict) == [("anchors", "参考冲突：?，角色已脱下雨衣，却引用穿雨衣的外观")]
    d = summarise({"shots": [LIVE["shots"][0], crowded, conflict]}, 3)
    assert d["shots_ok"] == 1 and d["score"] == round(1 / 3, 4)


def test_well_formed_replies_are_unchanged():
    good = {"id": "S01", "actions": ["a", "b"], "state_changes": ["门打开"], "first_frame_ok": True, "video_prompt_ok": True,
            "matches_shot": True, "reference_conflicts": [{"anchor": "小禾", "why": "雨衣"}]}
    assert normalise(good) == good and normalise(normalise(good)) == good        # idempotent
    assert not shot_ok(good) and problems(good) == [("anchors", "参考冲突：小禾，雨衣")]
    assert shot_ok({**good, "reference_conflicts": []})
    assert not shot_ok({**good, "actions": ["a", "b", "c"], "reference_conflicts": []})


def test_normalisers_cover_empty_markers_delimiters_and_odd_types():
    for empty in (None, "", "无", "None", "null", "N/A", " 没有 ", "[]", [], ["", "无"]):
        assert as_list(empty) == [] and as_conflicts(empty) == []
    assert as_list("a;b；c\nd") == ["a", "b", "c", "d"] and as_list("一个完整的动作") == ["一个完整的动作"]
    assert as_list(("x", None, "y")) == ["x", "y"] and as_list(3) == [3]
    assert as_conflicts([{"anchor": "", "why": ""}, "白天引用夜景", {"why": "x"}]) == [
        {"anchor": "?", "why": "白天引用夜景"}, {"anchor": "?", "why": "x"}]


def test_yes_no_fields_given_as_strings_are_read_as_booleans():
    assert not shot_ok({"actions": ["a"], "first_frame_ok": "false"})
    assert not shot_ok({"actions": ["a"], "matches_shot": "否"})
    assert shot_ok({"actions": ["a"], "video_prompt_ok": "true"})
    d = summarise({"shots": [{"id": "S01", "actions": ["a"]}], "covers_script": "false"}, 1)
    assert d["score"] == 0.8 and d["covers_script"] is False                    # the script-coverage penalty still applies


def test_prompt_demands_arrays_and_the_version_changed():
    assert "必须是 JSON 数组" in text_judge.PROMPT
    assert text_judge.version() != f"text:{text_judge.model()}:pa0f3567f"      # old 0.0 annotations are never reused
