"""V5.2 (docs/V5.2_Spec.md): total-length and speaker repairs (VA52-1), boundary requests (VA52-2).
Offline only: deterministic rules, scripted or demo LLM, mock media. No benchmark prompts are used."""
import copy
import json

from app import llm, store, validate
from app.agents import crew
from app.agents import orchestrator as orch


def codes(issues):
    return {i["code"] for i in issues}


def shot(sid, dur, **kw):
    base = {"id": sid, "scene": "办公室", "characters": [], "props": [], "shot_size": "中景", "angle": "平视",
            "movement": "固定", "duration": dur, "action": "画面", "beats": ["画面"], "state_changes": [],
            "start_state": "a", "end_state": "a", "dialogue": "", "speaker": "", "narration": "", "transition": "切"}
    return {**base, **kw}


ANCHORS = [{"name": "办公室", "type": "scene", "visual_prompt": "明亮的开放式办公室"},
           {"name": "小美", "type": "character", "visual_prompt": "年轻女生，短发"},
           {"name": "我(成年)", "type": "character", "visual_prompt": "三十岁男性"}]


def floors(shots):
    return [validate._floor_s(s) for s in shots]


# ---------------------------------------------------------------- VA52-1 fit_total_duration
def promo_board():
    """35 s for a 25 s target, every shot carrying a short narration line."""
    lines = ["月底账单如山？", "一拍即录。", "智能报表，", "收支一目了然。", "", "", "智记APP，让记账简单高效。"]
    durs = [6, 5, 5, 5, 4, 4, 6]
    return [shot(f"S{i:02d}", d, narration=t) for i, (d, t) in enumerate(zip(durs, lines), 1)]


def test_over_budget_board_is_trimmed_into_tolerance_without_cutting_lines():
    sh = promo_board()
    assert sum(s["duration"] for s in sh) == 35
    lows = floors(sh)
    notes = validate.fit_total_duration(sh, 25)
    total = sum(s["duration"] for s in sh)
    assert notes and "35s" in notes[0] and total <= 25 * 1.15
    for s, low in zip(sh, lows):
        assert validate.MIN_SHOT_S <= s["duration"] <= validate.MAX_SHOT_S
        assert s["duration"] >= low and s["duration"] >= validate._spoken_need(s)
    assert "total_duration" not in codes(validate.check_storyboard(sh, ANCHORS, target_s=25, coverage=False))


def test_in_budget_board_is_untouched():
    sh = [shot("S01", 5), shot("S02", 5), shot("S03", 5), shot("S04", 5), shot("S05", 6)]
    before = copy.deepcopy(sh)
    assert validate.fit_total_duration(sh, 25) == [] and sh == before
    assert validate.fit_total_duration(sh, None) == [] and sh == before


def test_under_budget_board_is_padded_visual_shots_first_and_never_past_the_limit():
    sh = [shot("S01", 3, narration="一句很短的旁白。"), shot("S02", 3), shot("S03", 3)]
    notes = validate.fit_total_duration(sh, 20)
    total = sum(s["duration"] for s in sh)
    assert notes and 17 <= total <= 23
    assert all(s["duration"] <= validate.MAX_SHOT_S for s in sh)
    assert sh[1]["duration"] + sh[2]["duration"] > 2 * sh[0]["duration"] - 2      # visual shots grew first
    capped = [shot("S01", 14), shot("S02", 14)]
    validate.fit_total_duration(capped, 60)                                          # cannot reach: stops at 15
    assert [s["duration"] for s in capped] == [15, 15]


def test_tight_spoken_shots_are_never_cut():
    line = "这是一句需要好几秒钟才能说完的完整台词内容"            # about 5 s of speech
    sh = [shot(f"S{i}", 6, dialogue=line, speaker="小美", characters=["小美"]) for i in range(1, 5)]
    lows = floors(sh)
    assert lows == [6, 6, 6, 6]
    assert validate.fit_total_duration(sh, 12) == []              # nothing can be trimmed
    assert [s["duration"] for s in sh] == [6, 6, 6, 6]
    msg = next(i["message"] for i in validate.check_storyboard(sh, ANCHORS, target_s=12, coverage=False)
               if i["code"] == "total_duration")
    assert "超出目标约 12 秒" in msg and "删减" in msg


def test_short_board_advice_names_the_missing_seconds():
    sh = [shot("S01", 4), shot("S02", 4)]
    msg = next(i["message"] for i in validate.check_storyboard(sh, ANCHORS, target_s=30, coverage=False)
               if i["code"] == "total_duration")
    assert "比目标少约 22 秒" in msg


# ---------------------------------------------------------------- VA52-1 fit_speakers
def test_speaker_without_a_line_is_cleared():
    sh = [shot("S01", 4, speaker="小美", characters=["小美"])]
    notes = validate.fit_speakers(sh, ANCHORS)
    assert sh[0]["speaker"] == "" and notes and "S01" in notes[0]


def test_narrator_dialogue_becomes_narration():
    sh = [shot("S01", 6, speaker="旁白", dialogue="那年夏天，风是甜的。", narration="开场。")]
    validate.fit_speakers(sh, ANCHORS)
    assert sh[0]["dialogue"] == "" and sh[0]["speaker"] == ""
    assert sh[0]["narration"] == "开场。 那年夏天，风是甜的。"
    assert "shot_speaker" not in codes(validate.check_storyboard(sh, ANCHORS))


def test_a_character_named_like_a_narrator_keeps_the_line():
    sh = [shot("S01", 5, speaker="我(成年)", dialogue="外婆，我回来了。")]
    validate.fit_speakers(sh, ANCHORS)
    assert sh[0]["dialogue"] and sh[0]["characters"] == ["我(成年)"]


def test_known_speaker_missing_from_the_cast_is_added():
    sh = [shot("S06", 4, speaker="小美", dialogue="心宽，路自宽。", characters=[])]
    assert "shot_speaker" in codes(validate.check_storyboard(copy.deepcopy(sh), ANCHORS))
    notes = validate.fit_speakers(sh, ANCHORS)
    assert sh[0]["characters"] == ["小美"] and notes
    assert "shot_speaker" not in codes(validate.check_storyboard(sh, ANCHORS))
    unknown = [shot("S07", 4, speaker="路人", dialogue="借过。")]
    validate.fit_speakers(unknown, ANCHORS)                         # no anchor: left for the rules
    assert unknown[0]["characters"] == [] and "shot_speaker" in codes(validate.check_storyboard(unknown, ANCHORS))


class Scripted:
    def __init__(self, board):
        self.board = board

    def chat(self, messages, tools=None, json_mode=False, model=None):
        reply = {"shots": []} if "分镜复核员" in messages[0]["content"] else self.board
        return {"content": json.dumps(reply, ensure_ascii=False), "tool_calls": []}


def test_storyboard_stage_runs_both_repairs_before_the_rules():
    board = {"shots": [s for s in promo_board()] + [shot("S08", 3, speaker="小美", dialogue="真方便！", characters=[])]}
    for s in board["shots"]:
        s.pop("id")
    llm.set_backend(Scripted(board))
    p = store.new_project(brief="记账")
    with store.edit(p["id"]) as px:
        px["anchors"] = copy.deepcopy(ANCHORS)
        px["script"] = {"title": "t", "scenes": []}
        px["settings"]["target_duration"] = 28
    data = crew.plan_storyboard(store.get(p["id"]))
    assert not codes(data["_issues"]) & {"total_duration", "shot_speaker"}
    assert data["shots"][-1]["characters"] == ["小美"]
    assert any("加入本镜头角色" in n for n in data["_fitted"])
    assert sum(s["duration"] for s in data["shots"]) <= 28 * 1.15


# ---------------------------------------------------------------- VA52-2 durations
def test_five_second_film_is_one_or_two_shots_and_passes():
    assert validate.shot_budget(5) == (1, 2)
    one = [shot("S01", 5, beats=["奔跑"], action="一个人在海滩奔跑")]
    assert validate.check_storyboard(one, ANCHORS, target_s=5, coverage=False) == []
    assert validate.fit_total_duration(one, 5) == []
    assert "1 到 2 个" in crew._budget_line(5)


def test_two_minute_film_has_a_sane_budget_and_passes():
    lo, hi = validate.shot_budget(120)
    assert (lo, hi) == (20, 45) and validate.shot_budget(600)[1] == validate.MAX_SHOTS
    board = [shot(f"S{i:02d}", 5) for i in range(1, 25)]           # 24 shots, 120 s
    assert validate.check_storyboard(board, ANCHORS, target_s=120, coverage=False) == []
    assert validate.fit_total_duration(board, 120) == []
    assert validate.shot_budget(20) == (4, 8) and validate.shot_budget(60) == (10, 24)   # unchanged


def test_english_lines_are_timed_without_false_errors():
    s = shot("S01", 4, speaker="小美", characters=["小美"], dialogue="Hey, where are you going?",
             narration="")
    assert validate.spoken_units("Hey, where are you going?") == 7.5
    assert not codes(validate.check_storyboard([s], ANCHORS, coverage=False)) & {"line_too_long", "shot_speaker"}


# ---------------------------------------------------------------- VA52-2 intake
def test_producer_asks_before_producing_on_content_free_requests():
    assert "不要调用任何生产工具" in orch.SYSTEM and "2-3 个简短的问题" in orch.SYSTEM
    assert "write_script / design_anchors / plan_storyboard / run_production" in orch.SYSTEM
    for text in ("帮我做个视频", "随便来一个短片", "make a video", "Make me a short video please", "做个30秒的视频，16:9"):
        assert orch.is_underspecified(text), text
    for text in ("日落时分一个人在海滩奔跑，10秒 16:9", "做一个咖啡杯广告", "A cat chasing a laser pointer, 15s",
                 "我想做个旅行vlog"):
        assert not orch.is_underspecified(text), text


def test_intake_hints_reach_the_producer_only_when_they_apply():
    p = store.new_project(brief="")
    ctx = orch._user_context(store.get(p["id"]), "帮我做个视频", "create", "", [])
    assert "先问 2-3 个简短的问题" in ctx
    ctx = orch._user_context(store.get(p["id"]), "日落时分一个人在海滩奔跑，10秒 16:9", "create", "", [])
    assert "先问" not in ctx and "画幅互相矛盾" not in ctx
    ctx = orch._user_context(store.get(p["id"]), "做一个咖啡广告，16:9，发抖音要竖屏", "create", "", [])
    assert "画幅互相矛盾" in ctx
    with store.edit(p["id"]) as px:                                   # a running project: no intake hint
        px["script"] = {"title": "t", "scenes": []}
    assert "先问" not in orch._user_context(store.get(p["id"]), "再来一个", "create", "", [])
    assert "画幅互相矛盾" in orch.SYSTEM and "写明选了哪个" in orch.SYSTEM


# ---------------------------------------------------------------- VA52-2 English edit_anchor
def runner_with(look, said):
    p = store.new_project(brief="x")
    with store.edit(p["id"]) as px:
        px["anchors"] = [{"id": "c1", "name": "Amy", "type": "character", "visual_prompt": look, "status": {}}]
    r = orch.Runner(p["id"])
    r.user_text = said
    return p["id"], r


def test_chinese_anchor_and_chinese_turn_still_refuse_english():
    _, r = runner_with("二十岁女生，短发，黄色雨衣", "把她的雨衣换成红色")
    res = r.edit_anchor("c1", visual_prompt="young woman, short hair, red raincoat")
    assert "中文" in res["error"]


def test_english_turn_or_english_anchor_accepts_english():
    pid, r = runner_with("二十岁女生，短发，黄色雨衣", "Make her raincoat red")
    res = r.edit_anchor("c1", visual_prompt="young woman, short hair, red raincoat")
    assert "error" not in res and "red raincoat" in store.get(pid)["anchors"][0]["visual_prompt"]
    pid, r = runner_with("young woman, short hair, yellow raincoat", "把她的雨衣换成红色")
    res = r.edit_anchor("c1", visual_prompt="young woman, short hair, red raincoat")
    assert "error" not in res


def test_english_colour_request_is_still_checked():
    _, r = runner_with("young woman, short hair, yellow raincoat", "Make her raincoat red")
    res = r.edit_anchor("c1", visual_prompt="young woman, short hair, raincoat")
    assert "红" in res["error"]
    pid, r = runner_with("young woman, short hair, yellow raincoat", "Make her raincoat red")
    assert "error" not in r.edit_anchor("c1", visual_prompt="young woman, short hair, 红色 raincoat")


# ================================================================ V5.2 follow-up (items 1 to 6)
class Seq:
    """Storyboard replies in order; the reviewer returns a fixed reply."""
    def __init__(self, boards, review=None):
        self.boards, self.review, self.n = boards, review or {"shots": []}, 0

    def chat(self, messages, tools=None, json_mode=False, model=None):
        if "分镜复核员" in messages[0]["content"]:
            reply = self.review
        else:
            reply = self.boards[min(self.n, len(self.boards) - 1)]
            self.n += 1
        return {"content": json.dumps(reply, ensure_ascii=False), "tool_calls": []}


def board_project(target):
    p = store.new_project(brief="x")
    with store.edit(p["id"]) as px:
        px["anchors"] = copy.deepcopy(ANCHORS)
        px["script"] = {"title": "t", "scenes": []}
        px["settings"]["target_duration"] = target
    return store.get(p["id"])


def raw(*shots):
    return {"shots": [{k: v for k, v in s.items() if k != "id"} for s in shots]}


# ---- 1. a repair may not trade a reviewer note for a hard failure
def test_repair_with_a_new_hard_failure_does_not_replace_a_hard_clean_answer():
    first = raw(shot("S01", 5, narration="一句旁白。"), shot("S02", 5, narration="又一句旁白。"))
    long_line = "这是一句需要好几秒钟才能说完的旁白内容"                       # floor 6 s per shot
    worse = raw(*[shot(f"S{i}", 6, narration=long_line) for i in range(1, 6)])     # 30 s for 10 s, cannot be fitted
    crowded = {"shots": [{"id": "S01", "actions": ["a", "b", "c"], "state_changes": []}]}
    llm.set_backend(Seq([first, worse], review=crowded))
    data = crew.plan_storyboard(board_project(10))
    assert len(data["shots"]) == 2
    assert {i["code"] for i in data["_issues"]} == {"review_crowded"}
    assert crew._hard_count(data["_issues"]) == 0


def test_short_targets_warn_about_silent_filler():
    assert "空镜" in crew._budget_line(20) and "23 秒" in crew._budget_line(20)
    assert "空镜会把总时长顶出上限" not in crew._budget_line(60)


# ---- 2. silent b-roll is pruned after the repair, never inside fit_total_duration
def test_silent_broll_is_pruned_to_fit_and_ids_are_renumbered():
    line = "这句旁白大约需要三秒钟说完"                                      # about 3.3 s of speech: floor 4 s
    shots = [shot("S01", 4, narration=line), shot("S02", 3), shot("S03", 4, narration=line),
             shot("S04", 3), shot("S05", 3), shot("S06", 4, narration=line)]
    for s in shots:
        s["duration"] = 4 if s["narration"] else 3
    tight = raw(*shots)                                     # 21 s for 12 s; trimming silent shots alone leaves 18 s
    llm.set_backend(Seq([tight, tight], review={"shots": [{"id": "S06", "actions": ["a", "b", "c"]}]}))
    data = crew.plan_storyboard(board_project(12))
    left = data["shots"]
    assert len(left) == 3 and all((s.get("narration") or "").strip() for s in left)
    assert sum(s["duration"] for s in left) <= 12 * 1.15
    assert any("删去" in n and "空镜" in n for n in data["_fitted"])
    assert "total_duration" not in codes(data["_issues"])
    assert any(i["code"] == "review_crowded" for i in data["_issues"])               # surviving note kept
    assert all(i["where"] in {f"S{k:02d}" for k in range(1, len(left) + 1)} | {"分镜"} for i in data["_issues"])


def test_pruning_keeps_lines_and_at_least_two_shots():
    talk = [shot(f"S0{i}", 6, narration="这是一句需要好几秒钟才能说完的旁白内容") for i in range(1, 4)]
    llm.set_backend(Seq([raw(*talk)]))
    data = crew.plan_storyboard(board_project(6))
    assert len(data["shots"]) == 3                                       # nothing silent to drop
    silent = [shot("S01", 5), shot("S02", 5), shot("S03", 5), shot("S04", 5)]
    llm.set_backend(Seq([raw(*silent)]))
    data = crew.plan_storyboard(board_project(5))
    assert len(data["shots"]) == 2


def test_fit_total_duration_still_never_deletes_shots():
    sh = [shot(f"S{i}", 5) for i in range(1, 8)]
    validate.fit_total_duration(sh, 6)
    assert len(sh) == 7 and all(s["duration"] == validate.MIN_SHOT_S for s in sh)


# ---- 3. anchor names follow the script speakers; dialogue without a speaker
def news_script(*speakers):
    return {"title": "t", "scenes": [{"location": "演播室", "lines": [
        {"type": "dialogue", "speaker": sp, "text": "大家好。"} for sp in speakers]}]}


def test_unique_partial_anchor_name_is_aligned_with_the_speaker():
    anchors = [{"name": "新闻主播", "type": "character", "visual_prompt": "男主播"},
               {"name": "新闻主播(西装)", "type": "character", "variant_of": "新闻主播", "visual_prompt": "西装"},
               {"name": "演播室", "type": "scene", "visual_prompt": "明亮"}]
    notes = validate.fit_anchor_names(anchors, news_script("主播"))
    assert notes and anchors[0]["name"] == "主播"
    assert anchors[1]["variant_of"] == "主播" and anchors[1]["name"] == "主播(西装)"
    assert "anchor_missing" not in codes(validate.check_anchors(anchors, news_script("主播")))


def test_anchor_names_are_left_alone_when_ambiguous_locked_or_already_matched():
    two = [{"name": "新闻主播", "type": "character", "visual_prompt": "a"},
           {"name": "体育主播", "type": "character", "visual_prompt": "b"}]
    assert validate.fit_anchor_names(two, news_script("主播")) == [] and two[0]["name"] == "新闻主播"
    locked = [{"name": "新闻主播", "type": "character", "visual_prompt": "a", "locked": True}]
    assert validate.fit_anchor_names(locked, news_script("主播")) == []
    taken = [{"name": "新闻主播", "type": "character", "visual_prompt": "a"}]
    assert validate.fit_anchor_names(taken, news_script("新闻主播", "主播")) == [] and taken[0]["name"] == "新闻主播"
    narr = [{"name": "旁白员", "type": "character", "visual_prompt": "a"}]
    assert validate.fit_anchor_names(narr, news_script("旁白")) == []


def test_apply_anchors_aligns_names_with_the_script():
    p = store.new_project(brief="x")
    with store.edit(p["id"]) as px:
        px["script"] = news_script("主播")
    from app import pipeline
    pipeline.apply_anchors(p["id"], {"anchors": [{"name": "新闻主播", "type": "character", "visual_prompt": "男主播"}]})
    assert [a["name"] for a in store.get(p["id"])["anchors"]] == ["主播"]


def test_dialogue_without_a_speaker_gets_the_only_character_or_becomes_voice_over():
    one = [shot("S01", 4, dialogue="欢迎收看。", characters=["小美"])]
    validate.fit_speakers(one, ANCHORS)
    assert one[0]["speaker"] == "小美" and one[0]["dialogue"] == "欢迎收看。"
    off = [shot("S02", 4, dialogue="以下是新闻。", narration="", characters=[])]
    validate.fit_speakers(off, ANCHORS)
    assert off[0]["dialogue"] == "" and off[0]["narration"] == "以下是新闻。"
    two = [shot("S03", 4, dialogue="你好。", characters=["小美", "我(成年)"])]
    validate.fit_speakers(two, ANCHORS)
    assert two[0]["speaker"] == "" and two[0]["dialogue"] == "你好。"                 # left for the rules
    for s in one + off:
        assert "shot_speaker" not in codes(validate.check_storyboard([s], ANCHORS))


# ---- 4. urgency words carry no content
def test_urgency_words_are_filler():
    for text in ("来一段，越快越好", "快点给我做个视频", "马上来一个短片", "make a video asap", "quickly make a clip"):
        assert orch.is_underspecified(text), text
    for text in ("日落时分一个人在海滩奔跑，10秒 16:9", "做一个咖啡杯广告", "我想做个旅行vlog", "快递小哥雨中送餐，越快越好"):
        assert not orch.is_underspecified(text), text


# ---- 5. a voice-only edit leaves the pictures alone
def test_voice_only_edit_marks_only_the_speakers_lines():
    from app import consistency
    p = store.new_project(brief="x")
    with store.edit(p["id"]) as px:
        px["anchors"] = [{"id": "c1", "name": "小美", "type": "character", "visual_prompt": "短发", "voice": "Cherry",
                          "image": "anchors/a.png", "status": {"image": "done"}}]
        px["shots"] = [shot("S01", 4, characters=["小美"], dialogue="你好。", speaker="小美", audio="audio/1.wav",
                            keyframe="keyframes/1.png", status={"keyframe": "done", "audio": "done"}),
                       shot("S02", 4, characters=["小美"], keyframe="keyframes/2.png", status={"keyframe": "done"})]
    voices = [v["id"] for v in __import__("app.pipeline", fromlist=["VOICES"]).VOICES]
    other = next(v for v in voices if v != "Cherry")
    r = orch.Runner(p["id"])
    res = r.edit_anchor("c1", voice=other)
    assert res["affected_shots"] == ["S01"]
    after = store.get(p["id"])
    assert after["shots"][1]["status"]["keyframe"] == "done"                        # S02 untouched
    assert "只需 synthesize_voice" in res["voice_note"] and "不要重画首帧" in res["voice_note"]
    assert "只改音色时" in orch.SYSTEM
    res = r.edit_anchor("c1", visual_prompt="长发，红色外套")
    assert res["affected_shots"] == ["S01", "S02"]
    assert consistency.uses_anchor(after["shots"][1], "小美")


# ---- 6. lip-sync wording is stripped from a no-face close-up that the retry did not fix
def test_lip_clauses_are_stripped_deterministically():
    vp = "镜头固定。【顾寒】双手将玉佩靠近拼合，严丝合缝。【顾寒】开口说话，口型与神态自然。光线柔和。"
    out = validate.strip_lip_clauses(vp)
    assert "开口" not in out and "口型" not in out and "玉佩靠近拼合" in out and "光线柔和" in out
    assert validate.strip_lip_clauses("开口说话。") == "开口说话。"                  # nothing would be left


def test_prompt_engineer_falls_back_to_stripping_after_the_retry():
    s = shot("S09", 3, shot_size="大特写", characters=["小美"], dialogue="这是什么？", speaker="小美",
             action="小美双手打开盒子", start_state="双手捧着盒子", end_state="盒子打开")
    bad = {"prompts": [{"id": "S09", "image_prompt": "大特写，【小美】的双手捧着一个木盒，背景虚化",
                        "video_prompt": "【小美】双手缓缓打开木盒。【小美】开口说话，口型与神态自然。",
                        "end_image_prompt": "", "state_changes": [], "conflicts": []}]}

    class Same:
        def chat(self, messages, tools=None, json_mode=False, model=None):
            return {"content": json.dumps(bad, ensure_ascii=False), "tool_calls": []}
    llm.set_backend(Same())
    p = board_project(10)
    issues: list = []
    out = crew.engineer_prompts(p, [s], issues)
    assert "口型" not in out["S09"]["video_prompt"] and "打开木盒" in out["S09"]["video_prompt"]
    assert "prompt_lipsync_no_face" not in codes(issues)
    assert out["S09"]["auto_fixes"]
