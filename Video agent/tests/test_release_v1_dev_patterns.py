"""Release v1 dev-split failure patterns (bench_26120661cc81b8, Stage 8 imp_2612072e03dea0), reproduced with
synthetic storyboards (no dataset text). Each test is one generalisable pattern:

- line_too_long: a 2 s shot carrying a 2 s line (needs line + 0.5 s)
- total_off_target: a 15-20 s film padded with 2 s wordless b-roll beyond +15%
- no_speaker: a line with no speaker in a one-character shot
- speaker_no_anchor: speaker "主播" vs anchor "新闻主播"
- semantic "crowded": two kinds of state change written into one shot (non-blocking reviewer note + prompt rules)
- should_ask: a request with no subject must end the turn on a question, production tools refused
Offline: scripted LLM, mock media."""
import copy
import json
import time

import pytest
from fastapi.testclient import TestClient

from app import consistency, llm, store, validate
from app.agents import crew
from app.agents import orchestrator as orch
from app.main import app

c = TestClient(app)
STUDIO_MARGIN = 0.5          # Studio wf-rules-v1: a line needs units/4 + 0.5 s
TOL = validate.DURATION_TOLERANCE


def shot(dur, narration="", dialogue="", speaker="", characters=None, changes=None, action="画面", beats=None):
    return {"scene": "客厅", "characters": characters if characters is not None else [], "props": [],
            "shot_size": "中景", "angle": "平视", "movement": "固定", "duration": dur, "action": action,
            "beats": beats or ["动作"], "state_changes": changes or [], "start_state": "起", "end_state": "止",
            "dialogue": dialogue, "speaker": speaker, "narration": narration, "transition": "切"}


ANCHORS = [{"name": "客厅", "type": "scene"}, {"name": "阿青", "type": "character"}]


def need(s):
    return (validate.spoken_units(s.get("dialogue") or "") + validate.spoken_units(s.get("narration") or "")) / 4


def studio_line_ok(shots):
    return all(not need(s) or need(s) + STUDIO_MARGIN <= float(s["duration"]) + 1e-9 for s in shots)


def within(shots, target):
    return abs(sum(float(s["duration"]) for s in shots) - target) <= target * TOL


class Board:
    """Director returns `board`; the reviewer returns nothing to add."""
    def __init__(self, board, review=None):
        self.board, self.review, self.calls = board, review or {"shots": []}, 0

    def chat(self, messages, tools=None, json_mode=False, model=None):
        if "分镜复核员" in messages[0]["content"]:
            return {"content": json.dumps(self.review, ensure_ascii=False), "tool_calls": []}
        self.calls += 1
        return {"content": json.dumps(self.board, ensure_ascii=False), "tool_calls": []}


def project(target, anchors=None):
    p = store.new_project(brief="一款家庭日程 App 的短广告")
    with store.edit(p["id"]) as px:
        px["anchors"] = copy.deepcopy(anchors or ANCHORS)
        px["script"] = {"title": "t", "scenes": []}
        px["settings"]["target_duration"] = target
    return store.get(p["id"])


# ---------------------------------------------------------------- line_too_long
def test_two_second_shots_with_two_second_lines_are_lengthened_to_cover_the_margin():
    board = {"shots": [shot(3, narration="工作忙，记性差。"), shot(2, narration="老人的药孩子的课"),
                       shot(2, narration="智能提醒自动同步"), shot(2, dialogue="刚吃完我去接孩子", speaker="阿青",
                                                                  characters=["阿青"]),
                       *[shot(3) for _ in range(5)], shot(3, narration="立即下载")]}
    llm.set_backend(Board(board))
    data = crew.plan_storyboard(project(30))
    assert studio_line_ok(data["shots"])
    assert within(data["shots"], 30)
    assert "line_too_long" not in {i["code"] for i in data["_issues"]}


# ---------------------------------------------------------------- total_off_target
@pytest.mark.parametrize("target, board", [
    (15, [shot(4, narration="想出去玩？却被比价搞得头大？"), shot(2, changes=["屏幕亮起"]),
          shot(4, narration="一键规划，全网比价。"), shot(2), shot(2), shot(2), shot(2, dialogue="出发！", speaker="阿青",
                                                                               characters=["阿青"]),
          shot(3, narration="聪明旅行，从此开始。")]),
    (20, [shot(5, narration="城市还在沉睡，这里已经苏醒。"), shot(2), shot(5, narration="零添加纯手工，每一口都是麦香。"),
          shot(2), shot(4, narration="五点开门，只为等你。"), shot(2), shot(2), shot(2), shot(2)]),
])
def test_short_film_padded_with_wordless_b_roll_ends_within_tolerance(target, board):
    llm.set_backend(Board({"shots": board}))
    data = crew.plan_storyboard(project(target))
    assert within(data["shots"], target), sum(s["duration"] for s in data["shots"])
    assert studio_line_ok(data["shots"])
    said = "".join(s["narration"] + s["dialogue"] for s in data["shots"])
    assert all(x in said for x in ("一键规划", "零添加", "出发") if x in json.dumps(board, ensure_ascii=False))
    assert "total_duration" not in {i["code"] for i in data["_issues"]}


def test_when_every_wordless_shot_has_a_state_change_the_last_resort_pass_drops_them():
    # every spoken shot sits at its floor (8 characters: 2 s + 0.5 s -> 3 s), so only dropping can fit 15 s
    board = [shot(3, narration="世界太吵一键静音"), shot(2, changes=["表情转为平静"]), shot(3, narration="云感佩戴久戴不痛"),
             shot(3, narration="原音重现动次打次"), shot(2, changes=["停下脚步"]), shot(3, narration="私人静界即刻拥有"),
             shot(2, changes=["图标浮现"]), shot(2, changes=["灯光亮起"])]
    llm.set_backend(Board({"shots": board}))
    data = crew.plan_storyboard(project(15))
    assert within(data["shots"], 15)
    assert any("过渡镜头" in n for n in data["_fitted"])
    assert all((s["narration"] or s["dialogue"]) or s["state_changes"] for s in data["shots"])
    assert len(data["shots"]) >= 2


def test_pruning_never_touches_spoken_shots_and_keeps_two_shots():
    shots = [shot(8, narration="一" * 20), shot(8, narration="二" * 20), shot(8, narration="三" * 20)]
    data = {"shots": shots, "_issues": []}
    crew._prune_silent({"anchors": ANCHORS, "script": None}, data, 15, False)
    assert len(data["shots"]) == 3                       # nothing wordless to drop: left for the director
    data = {"shots": [shot(2, changes=["a"]), shot(2, changes=["b"]), shot(2, changes=["c"])], "_issues": []}
    crew._prune_silent({"anchors": ANCHORS, "script": None}, data, 2, False)
    assert len(data["shots"]) == 2


# ---------------------------------------------------------------- no_speaker / speaker_no_anchor
def test_line_without_speaker_in_a_one_character_shot_gets_that_speaker():
    shots = [shot(4, dialogue="我去接孩子", characters=["阿青"])]
    validate.fit_speakers(shots, ANCHORS)
    assert shots[0]["speaker"] == "阿青"


def test_speaker_alias_renames_the_only_matching_character_anchor():
    anchors = [{"name": "新闻主播", "type": "character"}, {"name": "主角", "type": "character"}]
    script = {"scenes": [{"lines": [{"type": "dialogue", "speaker": "主播", "text": "演练是生命的预演。"},
                                    {"type": "narration", "speaker": "旁白", "text": "警报响起。"}]}]}
    validate.fit_anchor_names(anchors, script)
    assert {a["name"] for a in anchors} == {"主播", "主角"}
    assert not [i for i in validate.check_anchors(anchors, script) if i["code"] == "anchor_missing"]


# ---------------------------------------------------------------- semantic "crowded" (state changes)
@pytest.mark.parametrize("action, n", [
    ("他从口袋掏出充电盒并打开，取出耳机戴入耳中。", 3),
    ("他停下脚步，深呼吸，脸上露出享受的微笑。", 2),
    ("他戴上耳机，露出自信的笑容，画面右侧浮现 Logo。", 3),
    ("他转身走向石桌。", 2),
])
def test_change_kinds_counts_each_kind_of_visible_change(action, n):
    assert len(validate.change_kinds(action)) == n


@pytest.mark.parametrize("action", ["他坐在窗边看书，窗外下着雨。", "镜头缓慢推进，展示机身的磨砂质感。",
                                    "她把面团揉圆，面团回弹。"])
def test_change_kinds_leaves_one_beat_shots_alone(action):
    assert len(validate.change_kinds(action)) <= 1


def test_two_change_kinds_add_a_non_blocking_note_that_drives_the_repair():
    s = shot(4, action="林远停下脚步，脸上露出享受的微笑。", beats=["停下", "微笑"])
    found = validate.check_storyboard([{**s, "id": "S01"}], ANCHORS)
    note = [i for i in found if i["code"] == "review_state_changes"]
    assert note and "姿态变化" in note[0]["message"] and "表情转变" in note[0]["message"]
    p = {"checks": {"storyboard": found}}
    assert not [i for i in consistency.problems(p, ("storyboard",), blocking_only=True) if i["code"] == "review_state_changes"]
    # a declared second state change is still the existing hard rule, not doubled
    s2 = {**s, "id": "S01", "state_changes": ["停下", "微笑"]}
    codes = [i["code"] for i in validate.check_storyboard([s2], ANCHORS)]
    assert "shot_crowded" in codes and "review_state_changes" not in codes


def test_crowded_shot_is_sent_back_once_and_the_simpler_board_is_kept():
    crowded = {"shots": [shot(4, narration="一键静音。", action="他取出耳机戴入耳中，露出微笑。", beats=["取出", "戴上"]),
                         shot(4, narration="即刻拥有。")]}
    simple = {"shots": [shot(4, narration="一键静音。", action="他把耳机戴入耳中。", beats=["戴上"],
                             changes=["戴上耳机"]), shot(4, narration="即刻拥有。")]}

    class Seq(Board):
        def chat(self, messages, tools=None, json_mode=False, model=None):
            if "分镜复核员" in messages[0]["content"]:
                return {"content": '{"shots": []}', "tool_calls": []}
            self.calls += 1
            return {"content": json.dumps(crowded if self.calls == 1 else simple, ensure_ascii=False), "tool_calls": []}
    backend = Seq(None)
    llm.set_backend(backend)
    data = crew.plan_storyboard(project(8))
    assert backend.calls == 2
    assert data["shots"][0]["action"] == "他把耳机戴入耳中。"
    assert "review_state_changes" not in {i["code"] for i in data["_issues"]}


def test_generation_rules_define_state_changes_the_way_the_reader_counts_them():
    for kind in ("表情", "姿态", "出现/消失", "拿放", "位置"):
        assert kind in crew.DIRECTOR_SYS
    assert "先删去次要的那处" in crew.DIRECTOR_SYS and "不要拆" in crew.DIRECTOR_SYS
    assert "先给有台词/旁白的镜头分配时长" in crew.DIRECTOR_SYS
    assert "表情转变" in crew.REVIEW_SYS and "Logo" in crew.REVIEW_SYS
    assert "不要用「随后」「然后」「接着」追加分镜里没有的动作" in crew.PROMPT_SYS


# ---------------------------------------------------------------- should_ask (enforced)
class ProducesAnyway:
    """A model that ignores the ask-first hint and goes straight to production."""
    def __init__(self, final_text="好的，已经开始制作。"):
        self.step, self.final, self.seen = 0, final_text, []

    def chat(self, messages, tools=None, json_mode=False, model=None):
        self.step += 1
        self.seen.append(messages[-1])
        if self.step == 1:
            return {"content": "", "tool_calls": [{"id": "c1", "name": "write_script", "arguments": "{}"},
                                                  {"id": "c2", "name": "run_production", "arguments": "{}"}],
                    "model": "spy", "usage": {}}
        return {"content": self.final, "tool_calls": [], "model": "spy", "usage": {}}


def wait_idle(pid):
    time.sleep(0.3)
    t0 = time.time()
    while c.get(f"/api/projects/{pid}").json()["running"]:
        assert time.time() - t0 < 60
        time.sleep(0.2)


def last_reply(pid):
    return next(e["text"] for e in reversed(store.get(pid)["chat"]) if e.get("role") == "assistant")


@pytest.mark.parametrize("text", ["来一段，越快越好", "随便整一个", "make a video asap"])
def test_vague_request_refuses_production_tools_and_ends_on_a_question(text):
    spy = ProducesAnyway()
    llm.set_backend(spy)
    pid = c.post("/api/projects", json={"brief": ""}).json()["id"]
    assert c.post(f"/api/projects/{pid}/chat", json={"text": text}).json()["ok"]
    wait_idle(pid)
    p = store.get(pid)
    assert not (p.get("script") or {}).get("scenes") and not p["shots"]
    tools = [e for e in p["chat"] if e.get("role") == "tool"]
    assert tools and all("不能开始生产" in json.dumps(e.get("result"), ensure_ascii=False) for e in tools)
    assert "？" in last_reply(pid) or "?" in last_reply(pid)          # what Studio reads as "asked"


def test_model_question_is_kept_and_no_fallback_is_added():
    spy = ProducesAnyway(final_text="想拍什么主题？多长？")
    llm.set_backend(spy)
    pid = c.post("/api/projects", json={"brief": ""}).json()["id"]
    c.post(f"/api/projects/{pid}/chat", json={"text": "来一段"})
    wait_idle(pid)
    assert last_reply(pid) == "想拍什么主题？多长？"


def test_english_project_gets_an_english_fallback_question():
    llm.set_backend(ProducesAnyway(final_text="Starting now."))
    pid = c.post("/api/projects", json={"brief": "", "language": "en"}).json()["id"]
    c.post(f"/api/projects/{pid}/chat", json={"text": "just do it"})
    wait_idle(pid)
    assert last_reply(pid).startswith("A few quick questions") and "?" in last_reply(pid)


def test_a_request_with_a_subject_is_not_blocked():
    assert not orch.must_ask_first(store.get(store.new_project(brief="")["id"]), "雨夜狐仙借伞，30 秒竖屏")
    assert not orch.must_ask_first(store.get(store.new_project(brief="雨夜狐仙借伞")["id"]), "生成")
    p = store.get(store.new_project(brief="")["id"])
    assert orch.must_ask_first(p, "来一段，越快越好")
    assert not orch.must_ask_first(p, "来一段", mode="edit")
    assert not orch.must_ask_first(p, "来一段", attachments=[{"kind": "image", "name": "a.png", "path": "x"}])


# ---------------------------------------------------------------- verification run bench_26120894c0a326 (dev split)
from app import media, pipeline  # noqa: E402


def voiced_project(monkeypatch, target, board, secs_per_char=0.3, videos=()):
    """A planned board, then voices that run longer than the 4-chars-per-second estimate."""
    monkeypatch.setattr(llm, "is_fixed_story", lambda: False)
    pid = store.new_project(brief="一对老夫妻的和解短片")["id"]
    with store.edit(pid) as px:
        px["anchors"] = copy.deepcopy(ANCHORS)
        px["settings"]["target_duration"] = target
        px["shots"] = [{**copy.deepcopy(s), "id": f"S{i:02d}", "status": {}, **({"video": "v.mp4"} if i in videos else {})}
                       for i, s in enumerate(board, 1)]

    def long_tts(self, text, out, voice, instructions="", language="zh"):
        return media.silent_wav(out, max(1.2, len(text) * secs_per_char))
    monkeypatch.setattr(pipeline.Media, "tts", long_tts)
    return pid


def total(pid):
    return sum(float(s["duration"]) for s in store.get(pid)["shots"])


def test_voices_longer_than_planned_give_the_overflow_back_from_picture_slack(monkeypatch):
    """total_off_target: planned within +15%, pushed over it by the recorded lines; the slack of wordless and
    long-held shots pays it back, and every line keeps its recorded length plus the margin."""
    board = [shot(4, dialogue="叔、姨，您俩的双人套餐到了！", speaker="阿青", characters=["阿青"]),
             shot(5, dialogue="备注写着她胃不好，粥要熬烂点，别放姜。", speaker="阿青", characters=["阿青"]),
             shot(4, dialogue="三年了，你还记得我不吃姜？", speaker="阿青", characters=["阿青"]),
             shot(3, narration="凉了，过来吃吧。"), shot(7), shot(7), shot(7), shot(7), shot(7)]
    pid = voiced_project(monkeypatch, 45, board, secs_per_char=0.4)
    assert 45 * (1 - TOL) <= total(pid) <= 45 * (1 + TOL)                  # planned within the budget
    out = pipeline.synth_voices(pid)
    shots = store.get(pid)["shots"]
    assert total(pid) <= 45 * (1 + TOL) and out["fitted"]
    for s in shots:
        if s.get("audio_len") or s.get("narr_audio_len"):
            assert s["duration"] >= (s.get("audio_len") or 0) + (s.get("narr_audio_len") or 0) + 0.6
    assert studio_line_ok(shots) and len(shots) == len(board)               # no line cut, no shot deleted


def test_voice_refit_never_shortens_a_shot_with_a_video_and_never_goes_below_the_old_total(monkeypatch):
    board = [shot(8, dialogue="这是一句很长很长的台词，要占很久的时间才能说完。", speaker="阿青", characters=["阿青"]),
             shot(5), shot(5)]
    pid = voiced_project(monkeypatch, 15, board, secs_per_char=0.45, videos=(2,))
    before = total(pid)                                                     # 18: already over 17.25 before voices
    pipeline.synth_voices(pid)
    shots = store.get(pid)["shots"]
    assert shots[1]["duration"] == 5                                        # has a video: untouched
    assert total(pid) == pytest.approx(before) or total(pid) >= 15 * (1 + TOL)


def test_voice_refit_leaves_projects_without_a_target_alone(monkeypatch):
    board = [shot(2, dialogue="一句比两秒长得多的台词需要更多时间。", speaker="阿青", characters=["阿青"]), shot(6)]
    pid = voiced_project(monkeypatch, 0, board)
    pipeline.synth_voices(pid)
    assert store.get(pid)["shots"][1]["duration"] == 6


def test_crowded_review_note_asks_to_drop_the_minor_change_before_splitting(monkeypatch):
    """semantic crowded (dev app promos): "请拆分" made the repair split; the note now asks to drop first."""
    class Rev(Board):
        pass
    review = {"shots": [{"id": "S01", "actions": ["浮现"], "state_changes": ["Logo 浮现", "下载按钮浮现"], "conflicts": []}]}
    llm.set_backend(Rev({"shots": []}, review))
    notes = crew.review_storyboard(project(15), [{**shot(4), "id": "S01"}])
    msg = [n["message"] for n in notes if n["code"] == "review_crowded"][0]
    assert "先删去次要的变化" in msg and "首帧就已存在" in msg and "请拆分" not in msg



# ---------------------------------------------------------------- Core-14 round 1 (dev split): bare script, voice time
def test_a_bare_list_of_scenes_gets_a_title_and_never_stops_the_pipeline():
    """The model answered the script stage with the bare scene list (no title); the repair did the same, script_schema
    kept failing and the run stopped to ask about a title, with no shots. The title is filled from the brief."""
    scenes = [{"id": "sc1", "location": "客厅", "lines": [{"type": "action", "text": "她翻开一本手工书。"}]}]

    class Bare(Board):
        def chat(self, messages, tools=None, json_mode=False, model=None):
            self.calls += 1
            return {"content": json.dumps(scenes, ensure_ascii=False), "tool_calls": []}
    backend = Bare(None)
    llm.set_backend(backend)
    p = {**project(30), "script": {}}                                            # a new film: no current title
    data = crew.write_script(p, "给妈妈的信：女儿每年写一封信，母亲把它们订成了书")
    assert data["title"] == "给妈妈的信" and backend.calls == 1                # no repair call spent on metadata
    assert "script_schema" not in {i["code"] for i in data["_issues"]}
    en = crew._fill_script_meta({"scenes": scenes}, "A 20-second promo for a neighbourhood bakery that opens at 5")
    assert en["title"] == "A 20-second promo for a neighbourhood"
    kept = crew._fill_script_meta({"scenes": scenes}, "改一下第二场", {"title": "备注里的三年"})
    assert kept["title"] == "备注里的三年"                                     # an edit keeps the current title


def test_english_lines_are_timed_by_words_not_letters():
    line = "Before dawn, the ovens wake and the street still sleeps."
    assert validate.speech_s(line) < 6 < len(line) * 0.23                        # the old mock voice made it 12.7 s
    assert validate.speech_s("她每年生日都给我写一封信。") == pytest.approx(12 / 4 + 0.15)


@pytest.mark.parametrize("target,lines", [
    (20, ["面包房五点开门，第一炉面包刚出炉。", "老街还在睡，烤箱已经醒了。", "黄油和麦香飘出门外。", "", "推门进来，带走今天的第一份温暖。"]),
    (20, ["Before dawn, the ovens wake.", "The street still sleeps, the dough is rising.", "", "Doors open at five. Come in."]),
])
def test_a_planned_board_stays_within_budget_after_the_mock_voices(monkeypatch, target, lines):
    """Planning and the voice track use one speech figure, so recording the lines adds no overflow."""
    board = [shot(3, narration=t) if t else shot(4) for t in lines]
    sh = copy.deepcopy(board)
    validate.fit_durations(sh), validate.fit_total(sh, target), validate.fit_total_duration(sh, target)
    monkeypatch.setattr(llm, "is_fixed_story", lambda: False)
    pid = store.new_project(brief="面包房短广告")["id"]
    with store.edit(pid) as px:
        px["anchors"] = copy.deepcopy(ANCHORS)
        px["settings"]["target_duration"] = target
        px["shots"] = [{**s, "id": f"S{i:02d}", "status": {}} for i, s in enumerate(sh, 1)]
    planned = total(pid)
    pipeline.synth_voices(pid)                                                     # the real mock voice, no fake
    assert total(pid) == planned and within(store.get(pid)["shots"], target)
