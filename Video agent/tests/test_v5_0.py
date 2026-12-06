"""V5.0 (docs/V5.0_Spec.md): state variants (V5-1), shot density (V5-2), outfit edits (V5-3),
no lip-sync driving on no-face close-ups (V5-4). Offline: demo LLM or scripted replies, mock media."""
import copy
import json

from PIL import Image

from app import llm, pipeline, settings, store, validate
from app.agents import crew
from app.agents import orchestrator as orch
from app.tools import eval_workflow as ev


def codes(issues):
    return {i["code"] for i in issues}


def scene(loc, time, *actions):
    return {"id": loc, "heading": f"{loc} {time}", "location": loc, "time": time, "summary": "",
            "lines": [{"type": "action", "text": t} for t in actions]}


# ---------------------------------------------------------------- V5-1 state variants
LAMP_SCRIPT = {"title": "t", "scenes": [
    scene("灯塔", "夜", "暴风雨中巨浪拍打灯塔", "林夏穿着黄色雨衣冲上楼梯"),
    scene("灯塔", "清晨", "雨过天晴，海面平静", "林夏把雨衣挂在栏杆上，望向大海")]}


def anchor(name, typ, look, variant_of=""):
    return {"name": name, "type": typ, "visual_prompt": look, "variant_of": variant_of}


def test_v5_1_script_with_a_state_flip_needs_a_variant():
    base_only = [anchor("灯塔", "scene", "悬崖上的白色灯塔，暴风雨之夜，巨浪翻涌"),
                 anchor("林夏", "character", "二十岁女生，短发，穿着黄色雨衣")]
    found = [i for i in validate.check_anchors(base_only, LAMP_SCRIPT) if i["code"] == "anchor_variant_missing"]
    assert {i["where"] for i in found} == {"灯塔", "林夏"}
    assert all("variant_of" in i["message"] for i in found)
    modelled = base_only + [anchor("灯塔(黎明)", "scene", "悬崖上的白色灯塔，雨过天晴的清晨，海面平静", "灯塔"),
                            anchor("林夏(脱下雨衣)", "character", "二十岁女生，短发，白色毛衣，雨衣已脱下", "林夏")]
    assert "anchor_variant_missing" not in codes(validate.check_anchors(modelled, LAMP_SCRIPT))


def test_v5_1_one_state_only_needs_no_variant():
    script = {"title": "t", "scenes": [scene("便利店", "夜", "便利店里灯光明亮"), scene("便利店", "夜", "阿明穿着外套结账")]}
    anchors = [anchor("便利店", "scene", "深夜的便利店，暖白灯光"), anchor("阿明", "character", "青年，穿着灰色外套")]
    assert "anchor_variant_missing" not in codes(validate.check_anchors(anchors, script))


def shot(sid="S01", **kw):
    base = {"id": sid, "scene": "灯塔", "characters": [], "props": [], "shot_size": "全景", "angle": "平视",
            "movement": "固定", "duration": 4, "action": "镜头缓缓推近", "beats": ["推近"], "state_changes": [],
            "start_state": "灯塔静立", "end_state": "灯塔静立", "dialogue": "", "speaker": "", "narration": "",
            "transition": "切"}
    return {**base, **kw}


VARIANTS = [anchor("灯塔", "scene", "悬崖上的白色灯塔，暴风雨之夜，巨浪翻涌"),
            anchor("灯塔(黎明)", "scene", "悬崖上的白色灯塔，雨过天晴的清晨，海面平静", "灯塔"),
            anchor("林夏", "character", "二十岁女生，短发，穿着黄色雨衣"),
            anchor("林夏(脱下雨衣)", "character", "二十岁女生，短发，白色毛衣，雨衣已脱下", "林夏")]


def test_v5_1_shot_bound_to_the_contradicting_base_is_flagged_with_the_variant_to_use():
    calm = shot(start_state="雨过天晴，海面平静，晨光洒在灯塔上")
    found = [i for i in validate.check_storyboard([calm], VARIANTS) if i["code"] == "ref_state_conflict"]
    assert len(found) == 1 and "灯塔(黎明)" in found[0]["message"]
    coat = shot("S02", characters=["林夏"], start_state="林夏的雨衣挂在栏杆上，她望向大海",
                action="林夏望向大海", beats=["望海"])
    found = [i for i in validate.check_storyboard([coat], VARIANTS) if i["code"] == "ref_state_conflict"]
    assert len(found) == 1 and "林夏(脱下雨衣)" in found[0]["message"]


def test_v5_1_shots_bound_to_the_matching_variant_pass():
    good = [shot(scene="灯塔(黎明)", start_state="雨过天晴，海面平静，晨光洒在灯塔上"),
            shot("S02", start_state="暴风雨中巨浪拍打灯塔"),
            shot("S03", scene="灯塔(黎明)", characters=["林夏(脱下雨衣)"], action="林夏望向大海", beats=["望海"],
                 start_state="林夏的雨衣挂在栏杆上，她望向大海")]
    assert "ref_state_conflict" not in codes(validate.check_storyboard(good, VARIANTS))


def test_v5_1_agent_prompts_ask_for_variants_and_binding():
    assert "白天/夜晚" in crew.ANCHOR_SYS and "time 字段" in crew.ANCHOR_SYS
    assert "以 start_state 为准选变体" in crew.DIRECTOR_SYS


# ---------------------------------------------------------------- V5-2 density
def test_v5_2_crowded_shots_fail_deterministically():
    cases = {
        "three beats": shot(beats=["进门", "脱衣", "坐下"]),
        "sequence in action": shot(action="林夏推门进来，然后脱下雨衣，随后坐下", beats=["进门", "坐下"]),
        "sequence inside a beat": shot(beats=["推门，然后脱衣", "接着坐下"]),
        "two state changes": shot(state_changes=["灯亮", "门开"]),
    }
    for name, s in cases.items():
        found = [i for i in validate.check_storyboard([s], VARIANTS) if i["code"] == "shot_crowded"]
        assert found, name
        assert "15%" in found[0]["message"], name


def test_v5_2_two_actions_and_ordinal_words_are_not_crowded():
    fine = [shot(action="我拧紧最后一颗螺丝，随后轻轻旋转调频旋钮", beats=["拧紧螺丝", "旋转旋钮"]),
            shot("S02", action="林夏回头", beats=["回头"], state_changes=["灯亮"])]
    assert "shot_crowded" not in codes(validate.check_storyboard(fine, VARIANTS))


class Scripted:
    def __init__(self, **replies):
        self.replies, self.seen = replies, {}

    def chat(self, messages, tools=None, json_mode=False, model=None):
        system, user = messages[0]["content"], messages[-1]["content"]
        stage = "review" if "分镜复核员" in system else "storyboard"
        self.seen.setdefault(stage, []).append(user)
        q = self.replies.get(stage) or [{}]
        return {"content": json.dumps(q[min(len(self.seen[stage]), len(q)) - 1], ensure_ascii=False), "tool_calls": []}


def test_v5_2_crowded_shot_is_split_in_the_one_repair_and_keeps_the_length():
    crowded = {"shots": [shot(duration=8, action="林夏推门进来，然后脱下雨衣，随后坐下", beats=["进门", "坐下"],
                              start_state="门关着", end_state="林夏坐下")]}
    split = {"shots": [shot(duration=4, action="林夏推门进来", beats=["进门"], start_state="门关着", end_state="林夏进门"),
                       shot(duration=4, action="林夏脱下雨衣后坐下", beats=["脱雨衣", "坐下"], start_state="林夏进门",
                            end_state="林夏坐下")]}
    fake = Scripted(storyboard=[crowded, split], review=[{"shots": []}])
    llm.set_backend(fake)
    p = store.new_project(brief="灯塔")
    with store.edit(p["id"]) as px:
        px["anchors"] = copy.deepcopy(VARIANTS)
        px["script"] = {"title": "t", "scenes": []}
        px["settings"]["target_duration"] = 8
    data = crew.plan_storyboard(store.get(p["id"]))
    assert len(fake.seen["storyboard"]) == 2 and "15%" in fake.seen["storyboard"][1]
    assert len(data["shots"]) == 2 and sum(s["duration"] for s in data["shots"]) == 8
    assert "shot_crowded" not in codes(data["_issues"])


# ---------------------------------------------------------------- V5-3 outfit edits
def outfit_base():
    edits = json.loads((ev.EVAL / "edits.json").read_text(encoding="utf-8"))
    from app import main as app_main
    pid = ev.build_base(app_main, edits["base"])
    r = orch.Runner(pid)
    r.gated = True
    r.user_text = "把阿明的黄色雨衣换成红色的"
    return pid, r


def test_v5_3_outfit_edit_rejects_english_style_soup_and_a_missing_colour():
    pid, r = outfit_base()
    before = copy.deepcopy(store.get(pid))
    a = next(x for x in before["anchors"] if x["name"] == "阿明")
    style = before["settings"].get("style_prompt") or "cinematic photorealism, live-action film still"
    with store.edit(pid) as p:
        p["settings"]["style_prompt"] = style
    english = r.edit_anchor(a["id"], visual_prompt="young Asian man wearing a red raincoat, standing in rainy night")
    assert "中文" in english["error"]
    soup = r.edit_anchor(a["id"], visual_prompt=style + "，青年男子，红色雨衣")
    assert "画风" in soup["error"]
    no_colour = r.edit_anchor(a["id"], visual_prompt="二十多岁青年男子，短发，穿着一件雨衣")
    assert "红" in no_colour["error"] and no_colour["current_visual_prompt"]
    after = store.get(pid)
    assert next(x for x in after["anchors"] if x["name"] == "阿明")["visual_prompt"] == a["visual_prompt"]
    assert [s.get("status") for s in after["shots"]] == [s.get("status") for s in before["shots"]]


def test_v5_3_outfit_edit_updates_the_look_and_marks_only_that_characters_shots():
    pid, r = outfit_base()
    before = copy.deepcopy(store.get(pid))
    a = next(x for x in before["anchors"] if x["name"] == "阿明")
    new_look = a["visual_prompt"].replace("黄色", "红色") if "黄色" in a["visual_prompt"] else a["visual_prompt"] + "，红色雨衣"
    res = r.edit_anchor(a["id"], visual_prompt=new_look)
    assert "error" not in res
    after = store.get(pid)
    a2 = next(x for x in after["anchors"] if x["name"] == "阿明")
    assert "红" in a2["visual_prompt"] and a2["status"]["image"] == "stale"
    with_him = {s["id"] for s in before["shots"] if "阿明" in (s.get("characters") or [])}
    assert with_him and set(res["affected_shots"]) == with_him
    for s in after["shots"]:
        if s["id"] in with_him:
            assert s["status"]["keyframe"] == "stale" and s["status"]["prompts"] == "stale", s["id"]
        else:
            old = next(x for x in before["shots"] if x["id"] == s["id"])
            assert s.get("status") == old.get("status") and s.get("keyframe") == old.get("keyframe"), s["id"]
    assert after["output"]["stale"] is True
    assert ev.check_edit("change_outfit", before, after) == []      # the evaluation's own change_outfit criteria


def test_v5_3_agent_guidance_names_the_single_edit_anchor_call():
    tool = next(t for t in orch.TOOLS if t["function"]["name"] == "edit_anchor")
    assert "中文" in tool["function"]["description"] and "画风" in tool["function"]["description"]
    assert "改角色服装或颜色：只调用一次 edit_anchor" in orch.SYSTEM


# ---------------------------------------------------------------- V5-4 no-face lip-sync guard
HANDS = {"id": "S09", "shot_size": "大特写", "characters": ["顾寒"], "props": ["玉佩"], "dialogue": "这玉佩……你从哪来的？",
         "speaker": "顾寒", "action": "顾寒将两块玉佩拼在一起", "start_state": "双手各持一半玉佩",
         "image_prompt": "大特写，【顾寒】的双手各持一半【玉佩】，背景虚化", "audio": "audio/S09.wav"}
FACE = {**HANDS, "id": "S10", "shot_size": "特写", "action": "顾寒抬眼看她",
        "image_prompt": "特写，【顾寒】的脸，眼神冷峻", "start_state": "顾寒垂眼"}


def test_v5_4_no_face_close_up_skips_lip_sync_driving_but_face_shots_keep_it():
    s = {**settings.load(), "dialogue_audio": "tts_drive", "lipsync_strategy": "tts_drive"}
    assert validate.no_face_close_up(HANDS) and not validate.no_face_close_up(FACE)
    assert pipeline.resolve_dialogue_strategy(HANDS, s) == "overlay"
    assert pipeline.dialogue_input(HANDS, s) == (False, "", False)
    assert pipeline.resolve_dialogue_strategy(FACE, s) == "tts_drive"
    assert pipeline.dialogue_input(FACE, s) == (True, "", True)
    assert pipeline.end_frame_blocked(HANDS, s) == ""            # no lip-sync, so an end frame is allowed


def test_v5_4_the_reason_is_recorded_in_the_shot_notes(tmp_path):
    pid = store.new_project(brief="玉佩")["id"]
    img = tmp_path / "k.png"
    Image.new("RGB", (64, 36), "gray").save(img)
    m = pipeline.Media(pid)
    for shot_, expect in ((HANDS, True), (FACE, False)):
        m.video("p", tmp_path / f"{shot_['id']}.mp4", mode="i2v", image=img, refs=[], audio=None, duration=3,
                aspect="16:9", negative="", movement="固定", shot=shot_)
        notes = m.take_notes()
        assert (pipeline.NO_FACE_NOTE in notes) is expect, shot_["id"]
