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


def test_prompt_naming_a_prop_outside_the_shot_adds_it_but_a_character_stays_an_error():
    anchors = [{"name": "林浅", "type": "character"}, {"name": "顾寒", "type": "character"},
               {"name": "玉佩", "type": "prop"}, {"name": "书房", "type": "scene"}]
    shot = {"id": "S16", "scene": "书房", "characters": ["林浅"], "props": []}
    pr = {"image_prompt": "【书房】里【林浅】抬头，身后站着【顾寒】", "video_prompt": "镜头拉远，【玉佩】落地",
          "end_image_prompt": ""}
    added = crew._add_mentioned(anchors, shot, pr)
    assert added == ["玉佩"] and pr["add_props"] == ["玉佩"] and "add_characters" not in pr
    merged = {**shot, **pr, "props": ["玉佩"]}
    left = [i for i in validate.check_prompts([merged], anchors) if i["code"] == "prompt_ref_outside"]
    assert len(left) == 1 and "顾寒" in left[0]["message"] and "删掉" in left[0]["message"]
    s = {"id": "S16", "scene": "书房", "characters": ["林浅"], "props": [], "status": {}}
    pipeline._put_prompts(s, {**pr, "state_changes": []})
    assert s["characters"] == ["林浅"] and s["props"] == ["玉佩"]
    assert any("玉佩" in n for n in s["auto_fixes"])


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


# ------------------------------------------------ V4.0 final polish: Leo's spot-review defects (v4_release)
SPOT_ANCHORS = [{"name": n, "type": t} for n, t in (("顾寒", "character"), ("林浅", "character"), ("女子", "character"),
                                                    ("主播", "character"), ("总裁办公室", "scene"),
                                                    ("半圆翡翠玉佩", "prop"), ("墨滴", "prop"), ("纯白空间", "scene"))]


def spot(**kw):
    base = {"id": "S01", "scene": "", "characters": [], "props": [], "shot_size": "中景", "dialogue": "", "speaker": "",
            "narration": "", "state_changes": [], "end_image_prompt": ""}
    return {**base, **kw}


def prompt_codes(s):
    return codes(validate.check_prompts([s], SPOT_ANCHORS))


def test_spot_short_drama_s16_character_in_an_empty_shot_is_a_rule_failure():
    s = spot(id="S16", scene="总裁办公室", shot_size="大远景", action="画面逐渐变黑，最后出现字幕",
             start_state="办公室全景，灯光昏暗", end_state="全黑屏幕，显示白色字幕",
             image_prompt="大远景鸟瞰，【总裁办公室】全景，【顾寒】独自伫立在房间中央，窗外霓虹",
             video_prompt="镜头拉远，室内灯光熄灭，画面转黑，为字幕留出空间")
    assert "prompt_ref_outside" in prompt_codes(s)
    msg = next(i["message"] for i in validate.check_prompts([s], SPOT_ANCHORS) if i["code"] == "prompt_ref_outside")
    assert "顾寒" in msg and "无" in msg


def test_spot_short_drama_s09_hands_close_up_must_not_lip_sync():
    s = spot(id="S09", scene="总裁办公室", characters=["顾寒"], props=["半圆翡翠玉佩"], shot_size="大特写",
             dialogue="这玉佩……你从哪来的？", speaker="顾寒", action="顾寒将两块玉佩靠近拼在一起",
             start_state="双手各持一半玉佩", end_state="两块玉佩完美拼合",
             image_prompt="大特写，【顾寒】的双手各持一半【半圆翡翠玉佩】，背景虚化",
             video_prompt="【顾寒】双手将玉佩靠近拼合。【顾寒】开口说话，口型与神态自然")
    assert "prompt_lipsync_no_face" in prompt_codes(s)
    fixed = {**s, "video_prompt": "【顾寒】双手微微颤抖，将两块玉佩慢慢靠近，严丝合缝地拼成完整的圆形"}
    assert "prompt_lipsync_no_face" not in prompt_codes(fixed)
    face = {**s, "image_prompt": "大特写，【顾寒】的脸与举到眼前的【半圆翡翠玉佩】"}       # a face is in frame
    assert "prompt_lipsync_no_face" not in prompt_codes(face)


def test_spot_movie_s10_first_frame_must_not_show_the_end_smile():
    s = spot(id="S10", characters=["女子"], shot_size="特写", action="女子嘴角含笑，眼神愈发深邃",
             start_state="女子面部平静", end_state="女子笑容加深，眼神更具穿透力",
             image_prompt="特写平视。【女子】直面镜头，嘴角含笑，她的眼神愈发深邃神秘",
             video_prompt="镜头缓慢推进，【女子】的笑容逐渐加深")
    assert {"prompt_first_frame_motion", "prompt_first_frame_result"} <= prompt_codes(s)
    fixed = {**s, "image_prompt": "特写平视。【女子】直面镜头，面部平静，眼神沉静，黑色湿发贴在脸颊"}
    assert not prompt_codes(fixed) & {"prompt_first_frame_motion", "prompt_first_frame_result"}


def test_spot_news_s01_video_prompt_must_bring_in_the_title():
    s = spot(id="S01", characters=["主播"], narration="很多人混淆了大模型和Agent。",
             action="主播面带微笑直视镜头，屏幕上方浮现标题大字", start_state="主播站立，背景干净无字",
             end_state="主播保持微笑，头顶出现标题文字",
             image_prompt="中景平视。【主播】面带微笑直视前方，背景简洁明亮，无文字干扰",
             video_prompt="镜头保持固定。【主播】保持微笑注视镜头。背景光线稳定，无其他动态元素")
    found = prompt_codes(s)
    assert "prompt_overlay_missing" in found
    assert "prompt_first_frame_result" not in found               # "保持微笑": the smile was there from the start
    fixed = {**s, "video_prompt": "镜头固定。【主播】微笑注视镜头，画面上方淡入标题大字「什么是Agent？」"}
    assert "prompt_overlay_missing" not in prompt_codes(fixed)


def test_spot_creative_s01_video_prompt_must_not_freeze_a_falling_drop():
    s = spot(id="S01", scene="纯白空间", props=["墨滴"], shot_size="大特写", narration="天地未分，混沌如一。",
             action="一滴墨汁悬浮在上方", start_state="墨滴悬浮于上方，静止不动",
             end_state="墨滴开始微微下坠，即将接触水面",
             image_prompt="大特写。【墨滴】悬浮于【纯白空间】上方，饱满圆润",
             video_prompt="镜头固定。【墨滴】保持绝对静止，仅表面高光微弱闪烁，无实际位移")
    assert "prompt_video_static" in prompt_codes(s)
    fixed = {**s, "video_prompt": "镜头保持绝对静止。【墨滴】微微颤动后开始缓缓下坠，逼近水面"}   # camera may stay still
    assert "prompt_video_static" not in prompt_codes(fixed)


def test_spot_creative_s05_first_frame_must_not_show_the_spreading():
    s = spot(id="S05", shot_size="近景", action="墨色边缘逐渐晕染变淡，形成山脉轮廓",
             start_state="画面充满黑色烟雾状纹理，边缘模糊", end_state="黑色转为深灰与浅灰的层叠结构，形成抽象的山峦轮廓",
             image_prompt="近景平视。黑色墨团边缘逐渐晕染变淡，形成层层叠叠的灰色纹理，宛如山脉轮廓初现",
             video_prompt="镜头缓慢推进，墨团边缘向外晕染，由深黑渐变为浅灰，呈现山峦轮廓")
    assert "prompt_first_frame_motion" in prompt_codes(s)
    fixed = {**s, "image_prompt": "近景平视。画面充满浓黑烟雾状墨团纹理，边缘模糊，半透明液体中光影折射"}
    assert "prompt_first_frame_motion" not in prompt_codes(fixed)


def test_polish_rules_leave_valid_shots_alone():
    good = [
        spot(characters=["主播"], action="主播抬手示意", start_state="主播双手自然下垂", end_state="主播右手抬起",
             image_prompt="中景平视，【主播】站在演播室，双手自然下垂，面带微笑，无文字",
             video_prompt="【主播】抬起右手做出请的手势，开口说话，口型与神态自然"),
        spot(scene="纯白空间", props=["墨滴"], shot_size="特写", action="墨滴静置", start_state="墨滴静置",
             end_state="墨滴静置", image_prompt="特写，【墨滴】静置于【纯白空间】，高光柔和",
             video_prompt="镜头保持绝对静止，【墨滴】表面高光微弱闪烁，无实际位移"),        # nothing changes
        spot(characters=["女子"], shot_size="特写", action="女子微笑着眨眼", start_state="女子微笑",
             end_state="女子微笑眨眼", image_prompt="特写，【女子】面带微笑，渐变色的背景虚化",
             video_prompt="【女子】轻轻眨眼，笑容不变"),
        spot(characters=["顾寒"], shot_size="特写", dialogue="你来了。", speaker="顾寒", action="顾寒开口",
             start_state="顾寒沉默", end_state="顾寒说完", image_prompt="特写，【顾寒】的脸，眼神冷峻",
             video_prompt="【顾寒】开口说话，口型与神态自然"),
    ]
    for s in good:
        assert not prompt_codes(s) & {"prompt_lipsync_no_face", "prompt_first_frame_motion", "prompt_first_frame_result",
                                      "prompt_video_static", "prompt_overlay_missing", "prompt_ref_outside"}, s


def test_polish_rules_find_exactly_the_six_rejected_shots_in_the_spot_sample():
    """Replays Leo's 30-shot sample from v4_release: the 6 rejected shots are flagged, the 24 accepted are not."""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "reports" / "V4"
    report = json.loads((root / "eval_v4_release.json").read_text(encoding="utf-8"))
    sample = re.findall(r"^## \d+\. (\S+) (S\d+)", (root / "spot_review.md").read_text(encoding="utf-8"), re.M)
    rejected = {("short_drama", "S09"), ("short_drama", "S16"), ("movie", "S10"), ("news", "S01"),
                ("creative", "S01"), ("creative", "S05")}
    new_codes = {"prompt_lipsync_no_face", "prompt_first_frame_motion", "prompt_first_frame_result",
                 "prompt_video_static", "prompt_overlay_missing", "prompt_ref_outside"}
    by = {(q["id"], s["id"]): (s, q["anchor_list"]) for q in report["requests"] for s in q["storyboard"]}
    assert len(sample) == 30
    flagged = {k for k in sample if codes(validate.check_prompts([by[k][0]], by[k][1], states=False)) & new_codes}
    assert flagged == rejected
