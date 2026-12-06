"""V4 W1-W3, W5, W9: traces, rule checks with one repair, shot feasibility, skipped prompt shots."""
import json
import re

from app import llm, pipeline, store, trace, validate
from app.agents import crew

ANCHORS = [{"id": "ch1", "type": "character", "name": "阿明", "visual_prompt": "青年", "status": {}},
           {"id": "sc1", "type": "scene", "name": "便利店", "visual_prompt": "雨夜", "status": {}}]


def shot(sid="S01", **kw):
    return {"id": sid, "scene": "便利店", "characters": ["阿明"], "props": [], "shot_size": "中景", "angle": "平视",
            "movement": "固定", "duration": 4, "action": "阿明抬头看雨", "dialogue": "", "speaker": "", "narration": "",
            "transition": "切", "beats": ["抬头看雨"], "state_changes": [], "start_state": "低头", "end_state": "抬头", **kw}


class Scripted:
    """Replies by system prompt; each stage has a queue and repeats its last reply."""
    def __init__(self, **replies):
        self.replies, self.seen = replies, {}

    def chat(self, messages, tools=None, json_mode=False, model=None):
        system, user = messages[0]["content"], messages[-1]["content"]
        stage = ("prompts" if "提示词工程师 Agent" in system else "review" if "分镜复核员" in system else "storyboard")
        self.seen.setdefault(stage, []).append(user)
        q = self.replies.get(stage) or [{}]
        data = q[min(len(self.seen[stage]), len(q)) - 1]
        return {"content": json.dumps(data, ensure_ascii=False), "tool_calls": []}


def project(shots=()):
    p = store.new_project(brief="雨夜")
    with store.edit(p["id"]) as px:
        px["anchors"] = [dict(a) for a in ANCHORS]
        px["shots"] = [dict(s) for s in shots]
        px["script"] = {"title": "t", "scenes": []}
    return p["id"]


def codes(issues):
    return {i["code"] for i in issues}


def test_rules_flag_crowded_unknown_and_long_lines():
    bad = shot(beats=["进门", "脱衣", "坐下"], state_changes=["开灯", "脱衣"], characters=["陌生人"],
               dialogue="这是一句非常非常长的台词无论如何都不可能在两秒之内说完", speaker="陌生人", duration=2)
    found = codes(validate.check_storyboard([bad], ANCHORS))
    assert {"shot_crowded", "ref_unknown", "line_too_long"} <= found
    assert validate.check_storyboard([shot()], ANCHORS) == []


def test_storyboard_gets_one_repair_with_the_errors_and_keeps_what_is_still_wrong():
    crowded = {"shots": [shot(beats=["a", "b", "c"])]}
    fake = Scripted(storyboard=[crowded, crowded], review=[{"shots": []}])
    llm.set_backend(fake)
    pid = project()
    data = crew.plan_storyboard(store.get(pid))
    assert len(fake.seen["storyboard"]) == 2                       # asked once, repaired once
    assert "最多 2 个" in fake.seen["storyboard"][1]
    assert "shot_crowded" in codes(data["_issues"])
    records = trace.read(pid, "storyboard")
    assert len(records) == 2 and records[0]["validation"] and records[0]["prompt_version"]


def test_missing_prompt_is_requested_again_and_never_filled_with_the_action():
    good = {"image_prompt": "【阿明】在【便利店】低头", "video_prompt": "阿明缓缓抬头"}
    fake = Scripted(prompts=[{"prompts": [{"id": "S01", **good}]}, {"prompts": []}])
    llm.set_backend(fake)
    pid = project()
    pipeline.apply_storyboard(pid, {"shots": [shot("S01"), shot("S02", action="阿明收伞")]})
    p = store.get(pid)
    assert len(fake.seen["prompts"]) == 2 and "S02" in fake.seen["prompts"][1]
    s1, s2 = p["shots"]
    assert s1["status"]["prompts"] == "done"
    assert s2["status"]["prompts"] == "failed" and not s2.get("image_prompt")
    assert any(i["code"] == "prompt_missing" and i["where"] == "S02" for i in p["checks"]["prompts"])


def test_prompt_naming_a_character_outside_the_shot_adds_it_as_a_reference():
    anchors = [{"name": "林浅", "type": "character"}, {"name": "顾寒", "type": "character"},
               {"name": "玉佩", "type": "prop"}, {"name": "书房", "type": "scene"}]
    shot = {"id": "S16", "scene": "书房", "characters": ["林浅"], "props": []}
    pr = {"image_prompt": "【书房】里【林浅】抬头，身后站着【顾寒】", "video_prompt": "镜头拉远，【玉佩】落地",
          "end_image_prompt": ""}
    added = crew._add_mentioned(anchors, shot, pr)
    assert added == ["顾寒", "玉佩"]
    assert pr["add_characters"] == ["顾寒"] and pr["add_props"] == ["玉佩"]
    merged = {**shot, **pr, "characters": ["林浅", "顾寒"], "props": ["玉佩"]}
    assert not [i for i in validate.check_prompts([merged], anchors) if i["code"] == "prompt_ref_outside"]
    # applying it writes the reference to the shot and leaves a note
    s = {"id": "S16", "scene": "书房", "characters": ["林浅"], "props": [], "status": {}}
    pipeline._put_prompts(s, {**pr, "state_changes": []})
    assert s["characters"] == ["林浅", "顾寒"] and s["props"] == ["玉佩"]
    assert any("顾寒" in n for n in s["auto_fixes"])


def test_total_length_is_fitted_when_the_plan_is_up_to_forty_percent_short():
    shots = [{"id": f"S{i}", "duration": 4, "dialogue": "", "narration": ""} for i in range(1, 12)]   # 44 s
    notes = validate.fit_total(shots, 60)
    assert notes and 57 <= sum(s["duration"] for s in shots) <= 63
    far = [{"id": f"S{i}", "duration": 3, "dialogue": "", "narration": ""} for i in range(1, 8)]      # 21 s, too far
    assert validate.fit_total(far, 60) == [] and sum(s["duration"] for s in far) == 21


def test_shot_budget_scales_with_the_target_length():
    assert validate.shot_budget(20) == (4, 8)
    assert validate.shot_budget(60) == (10, 24)
    assert "4 到 8 个" in crew._budget_line(20)
