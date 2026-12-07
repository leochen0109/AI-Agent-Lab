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


# ------------------------------------------------------------------ v5.0 QA (Gemini, live WF·v5_0): "无冲突" and truncation
import json  # noqa: E402

import pytest  # noqa: E402

from backend.services import llm  # noqa: E402


def test_no_conflict_said_in_words_is_empty():
    for none in ("无冲突", "没有冲突", "无明显冲突", "无参考冲突", "无明显的参考冲突", "无冲突。", "“无冲突”", "none", "N/A",
                 ["无冲突"], ["没有冲突", ""], [{"anchor": "", "why": "无冲突"}], [{"anchor": "小禾", "why": "无明显冲突"}]):
        assert as_conflicts(none) == [], none
    assert as_list("无冲突") == [] and as_list(["无冲突"]) == []
    # the live payload: "无冲突" on every shot of `product` scored 0/9; it is 9/9 now
    live = {"shots": [{"id": f"S{i:02d}", "actions": ["展示产品"], "state_changes": [], "first_frame_ok": True,
                       "video_prompt_ok": True, "matches_shot": True, "reference_conflicts": "无冲突"} for i in range(1, 10)],
            "covers_script": True, "follows_skill": True}
    assert summarise(live, 9)["score"] == 1.0
    # real conflicts, and actions that merely start with 无, are kept
    assert as_conflicts("白天引用夜景") == [{"anchor": "?", "why": "白天引用夜景"}]
    assert as_conflicts([{"anchor": "小禾", "why": "已脱下雨衣却引用穿雨衣的外观"}])[0]["anchor"] == "小禾"
    assert as_list("无人机升起") == ["无人机升起"]


def _snap(n: int) -> dict:
    return {"script": {"title": "t"}, "anchors": [{"type": "character", "name": "小禾", "visual_prompt": "x"}],
            "shots": [{"id": f"S{i:02d}", "action": f"动作{i}", "image_prompt": "p", "video_prompt": "v"} for i in range(1, n + 1)]}


def _good(sid: str) -> dict:
    return {"id": sid, "actions": ["a"], "state_changes": [], "first_frame_ok": True, "video_prompt_ok": True,
            "matches_shot": True, "reference_conflicts": []}


@pytest.fixture()
def fake_llm(monkeypatch):
    calls = []
    monkeypatch.setattr(text_judge, "available", lambda: True)

    def install(reply):
        def chat_json(system, user, model=None, max_tokens=4096):
            brief = json.loads(user)
            calls.append(brief)
            return reply(brief, len(calls))
        monkeypatch.setattr(llm, "chat_json", chat_json)
        return calls
    return install


def test_long_storyboard_is_judged_in_batches_of_six_and_merged(fake_llm):
    def reply(brief, k):
        shots = [_good(s["id"]) for s in brief["分镜"]]
        if k == 2:
            shots[1]["actions"] = ["a", "b", "c"]                       # S08 is crowded
        return {"shots": shots, "covers_script": True, "follows_skill": k == 1, "missing_variants": [f"m{k}", "共同"]}
    calls = fake_llm(reply)
    r = text_judge.judge(_snap(12), "story")
    assert len(calls) == 2 and [len(c["分镜"]) for c in calls] == [6, 6]
    assert [s["id"] for s in calls[1]["分镜"]] == [f"S{i:02d}" for i in range(7, 13)]
    assert all(len(c["全部分镜概要"]) == 12 and "说明" in c for c in calls)     # coverage is still judged on the whole
    d = r["detail"]
    assert d["shots_judged"] == 12 and d["batches"] == 2 and [j["id"] for j in d["shots"]] == [f"S{i:02d}" for i in range(1, 13)]
    assert d["shots_ok"] == 11 and d["follows_skill"] is False and d["covers_script"] is True   # all() over batches
    assert d["missing_variants"] == ["m1", "共同", "m2"]
    assert r["score"] == round(11 / 12 * 0.8, 4)


def test_short_storyboard_is_one_call_as_before(fake_llm):
    calls = fake_llm(lambda brief, k: {"shots": [_good(s["id"]) for s in brief["分镜"]], "covers_script": True, "follows_skill": True})
    r = text_judge.judge(_snap(6))
    assert len(calls) == 1 and "说明" not in calls[0] and "全部分镜概要" not in calls[0]
    assert r["score"] == 1.0 and r["detail"]["batches"] == 1
    calls = fake_llm(lambda brief, k: {"shots": [_good(s["id"]) for s in brief["分镜"]], "covers_script": True})
    text_judge.judge(_snap(9))
    assert [len(c["分镜"]) for c in calls[1:]] == [6, 3]


def test_truncated_reply_is_not_scored_instead_of_failing_unjudged_shots(fake_llm):
    # the live failure: 1 of 14 shots came back and summarise() gave 1/14 = 0.07
    fake_llm(lambda brief, k: {"shots": [_good(brief["分镜"][0]["id"])], "covers_script": True, "follows_skill": True})
    r = text_judge.judge(_snap(14))
    assert r["score"] is None and r["evidence"].startswith("text_judge_incomplete")
    assert r["detail"]["incomplete"] is True and r["detail"]["shots_judged"] == 3 and r["confidence"] == 0.0
    # shots from another batch or repeated ids are not counted as judged
    fake_llm(lambda brief, k: {"shots": [_good("S01")] * 6})
    assert text_judge.judge(_snap(12))["score"] is None
    # summarise() only refuses when asked to (the live judge); mock ground truth keeps its old arithmetic
    part = {"shots": [_good("S01")]}
    assert summarise(part, 14, require_all=True)["score"] is None
    assert summarise(part, 14)["score"] == round(1 / 14, 4)


def test_judge_errors_in_any_batch_are_not_scored(fake_llm):
    def reply(brief, k):
        if k == 2:
            raise RuntimeError("Unterminated string starting at: line 1")
        return {"shots": [_good(s["id"]) for s in brief["分镜"]]}
    fake_llm(reply)
    r = text_judge.judge(_snap(10))
    assert r["score"] is None and r["evidence"].startswith("text judge error")


def test_chat_json_sends_max_tokens(monkeypatch):
    sent = []
    monkeypatch.setattr(llm, "_post", lambda body, **kw: sent.append(body) or {"choices": [{"message": {"content": "{}"}}]})
    llm.chat_json("s", "u", model="qwen-max")
    llm.chat_json("s", "u", max_tokens=8000)
    assert sent[0]["max_tokens"] == 4096 and sent[1]["max_tokens"] == 8000


# ------------------------------------------------------------------ WF-LIVE Release v1 (54 tasks) QA: broken-JSON debris
from backend.evaluation.text_judge import _empty, _non_conflict, known_anchor_names, merge_batches  # noqa: E402


def test_stray_brackets_are_empty_and_stringified_arrays_unpack():
    # qwen-max wrote arrays as broken JSON; what survived in the stored replies was "[" (and "]", "[\n]")
    for debris in ("[", "]", "[\n]", " [ ", "[]"):
        assert _empty(debris) and as_list(debris) == [] and as_conflicts(debris) == []
    assert as_list(["["]) == [] and as_conflicts([{"anchor": "?", "why": "["}]) == []
    assert as_list('["a", "b"]') == ["a", "b"] and as_list("['a', 'b']") == ["a", "b"]
    assert as_list(['["站长闭上双眼", "胸口起伏"]', "c"]) == ["站长闭上双眼", "胸口起伏", "c"]       # stored list of one string
    assert as_list("[动作一]") == ["[动作一]"]                                                     # not an array: kept as text
    assert as_conflicts('[{"anchor": "A", "why": "白天引用夜景"}]') == [{"anchor": "A", "why": "白天引用夜景"}]
    stored = {"anchor": "?", "why": "[{'anchor': '小禾', 'why': '角色已脱下雨衣，却引用穿雨衣的外观'}]"}
    assert as_conflicts([stored]) == [{"anchor": "小禾", "why": "角色已脱下雨衣，却引用穿雨衣的外观"}]
    # a shot whose lists were only debris is not crowded any more
    shot = {"id": "S01", "actions": ["["], "state_changes": ["["], "reference_conflicts": [{"anchor": "?", "why": "["}]}
    assert shot_ok(shot) and problems(shot) == []
    assert normalise(normalise(shot)) == normalise(shot)                                           # idempotent


def test_missing_variants_drop_notes_that_say_nothing_is_missing():
    res = {"shots": [{"id": "S01", "actions": ["a"]}],
           "missing_variants": ["均已通过锚点变体覆盖，没有缺失", "[", "小禾湿身后的外观变体"]}
    assert summarise(res, 1)["missing_variants"] == ["小禾湿身后的外观变体"]
    merged = merge_batches([{"shots": [{"id": "S01"}], "missing_variants": ["无明显缺失", "x"]},
                            {"shots": [{"id": "S02"}], "missing_variants": "['x', '雨后街道变体']"}], [["S01"], ["S02"]])
    assert merged["missing_variants"] == ["x", "雨后街道变体"]


def test_non_conflict_strips_denials_before_looking_for_contrasts():
    for ok in ("锚点外观中【生病的绿萝】描述与镜头内容一致，没有冲突", "锚点外观中【林恩】和【生病的绿萝】描述与镜头内容一致，没有冲突",
               "女主播的外观与锚点描述一致，符合锚点描述。无冲突。", "并无明显矛盾", "未发现问题", "无冲突"):
        assert _non_conflict(ok), ok
    for bad in ("角色已脱下雨衣，却引用穿雨衣的外观", "白天引用夜景", "没有冲突，但白天引用夜景", "镜头是平静海面却引用暴风雨场景"):
        assert not _non_conflict(bad), bad
    assert as_conflicts([{"anchor": "绿萝", "why": "锚点外观中【生病的绿萝】描述与镜头内容一致，没有冲突"}]) == []


def test_conflict_noise_prompt_timing_and_bare_anchor_names_are_dropped():
    known = {"农人", "小禾"}
    noise = ["anchor", "covers_script", {"anchor": "image_prompt", "why": "图像提示描绘的是站长睁开眼睛的状态，而镜头是闭眼的过程"},
             {"anchor": "?", "why": "anchor"}, {"anchor": "why", "why": "x"}]
    assert as_conflicts(noise) == [] and as_conflicts(noise, known) == []
    timing = {"anchor": "农人", "why": "image_prompt 描述的是准备挥砍的动作，而非正在挥砍的状态"}
    assert as_conflicts([timing]) == []                                       # a first-frame remark, not a reference conflict
    look = {"anchor": "小禾", "why": "image_prompt 中小禾穿着雨衣，但锚点外观是脱下雨衣后的样子"}
    assert as_conflicts([look]) == [look]                                     # an appearance clash stays
    # a bare anchor name is a conflict without a reason: dropped only when the snapshot's anchors are known
    assert as_conflicts(["农人", "小禾（湿）"], known) == []
    assert as_conflicts([{"anchor": "?", "why": "农人"}, {"anchor": "农人"}], known) == []
    assert as_conflicts(["农人"]) == [{"anchor": "?", "why": "农人"}]
    assert as_conflicts(["白天引用夜景"], known) == [{"anchor": "?", "why": "白天引用夜景"}]
    # unchanged without known anchors
    assert as_conflicts([{"anchor": "", "why": ""}, "白天引用夜景", {"why": "x"}]) == [
        {"anchor": "?", "why": "白天引用夜景"}, {"anchor": "?", "why": "x"}]
    snap = {"anchors": [{"name": "小禾（雨衣）"}, {"name": "农人"}, {"type": "scene"}]}
    assert known_anchor_names(snap) == {"小禾（雨衣）", "小禾", "农人"}
    d = summarise({"shots": [{"id": "S01", "actions": ["a"], "reference_conflicts": ["农人"]}]}, 1, known_anchors=known)
    assert d["shots_ok"] == 1 and d["score"] == 1.0


def test_judge_sends_shot_states_and_uses_the_snapshot_anchors(fake_llm):
    snap = _snap(2)
    snap["anchors"] = [{"type": "character", "name": "农人", "visual_prompt": "x"}]
    snap["shots"][0].update(start_state="农人站立，手握镰刀", end_state="农人弯腰")

    def reply(brief, k):
        return {"shots": [{**_good(s["id"]), "reference_conflicts": ["农人"]} for s in brief["分镜"]],
                "covers_script": True, "follows_skill": True}
    calls = fake_llm(reply)
    r = text_judge.judge(snap)
    sent = calls[0]["分镜"][0]
    assert sent["start_state"] == "农人站立，手握镰刀" and sent["end_state"] == "农人弯腰"
    assert "start_state" not in calls[0]["分镜"][1]                            # empty fields are still left out
    assert r["score"] == 1.0 and r["detail"]["shots_ok"] == 2                 # a bare anchor name is not a conflict
    assert text_judge.version() == f"text:{text_judge.model()}:pdcadd09c"      # the prompt (and its hash) is unchanged
