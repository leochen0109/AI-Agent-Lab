"""Spec v2.1 E6: every workflow rule has a case that passes and a case that fails. Pure functions, no database."""
import copy

from backend.evaluation import text_judge, workflow_rules as R
from backend.evaluation.scoring import workflow_failure, workflow_score

GOOD = {
    "kind": "request", "settings": {"aspect": "16:9", "target_duration": 10}, "skill": "movie",
    "script": {"title": "雨", "scenes": [{"id": "sc1", "location": "便利店门口", "lines": [
        {"type": "action", "text": "雨夜"}, {"type": "dialogue", "speaker": "小雨", "text": "你也没带伞吗？"}]}]},
    "anchors": [{"type": "character", "name": "小雨", "visual_prompt": "二十三岁女生，红色围巾"},
                {"type": "scene", "name": "便利店门口", "visual_prompt": "雨夜便利店门口，暖白灯光"}],
    "shots": [{"id": "S01", "scene": "便利店门口", "characters": ["小雨"], "duration": 5, "action": "小雨走到屋檐下",
               "shot_size": "中景", "angle": "平视", "movement": "固定", "dialogue": "你也没带伞吗？", "speaker": "小雨",
               "image_prompt": "中景，【小雨】站在【便利店门口】", "video_prompt": "【小雨】转头说话"},
              {"id": "S02", "scene": "便利店门口", "characters": ["小雨"], "duration": 5, "action": "小雨撑开伞",
               "shot_size": "全景", "angle": "平视", "movement": "固定", "image_prompt": "全景，【小雨】拿着伞",
               "video_prompt": "【小雨】撑开伞"}],
    "tools": [{"name": "write_script", "status": "done"}], "film": True, "film_stale": False, "last_message": "好了",
}
SPEC = {"kind": "request", "skill": "movie", "settings": {"aspect": "16:9", "target_duration": 10}, "expect": {}}


def hard(stage, snap=GOOD, spec=SPEC):
    return [i["code"] for i in R.run(snap, spec)[stage]["issues"] if i["hard"]]


def changed(**kw):
    s = copy.deepcopy(GOOD)
    for path, v in kw.items():
        obj = s
        keys = path.split("__")
        for k in keys[:-1]:
            obj = obj[int(k)] if k.isdigit() else obj[k]
        obj[keys[-1]] = v
    return s


def test_good_snapshot_passes_every_stage():
    res = R.run(GOOD, SPEC)
    assert {k: [i["code"] for i in v["issues"] if i["hard"]] for k, v in res.items()} == {k: [] for k in res}
    assert R.shot_summary(GOOD, res) == {"shots": 2, "shots_clean": 2, "unknown_refs": 0}


def test_intake_settings_skill_and_asking():
    assert hard("intake", changed(settings={"aspect": "9:16", "target_duration": 10})) == ["setting_lost"]
    assert hard("intake", changed(skill="news")) == ["skill_lost"]
    assert R.run(GOOD, {"kind": "request"})["intake"]["applies"] is False       # nothing stated: nothing to check
    asked = changed(script={}, last_message="你想要什么风格？")
    res = R.run(asked, {**SPEC, "expect": {"ask_first": True}})
    assert not [i for i in res["intake"]["issues"] if i["hard"]] and res["script"]["applies"] is False
    assert hard("intake", GOOD, {**SPEC, "expect": {"ask_first": True}}) == ["should_ask"]


def test_script_rules():
    assert hard("script", changed(script={})) == ["script_missing"]
    assert hard("script", changed(script__scenes__0__lines__1__speaker="")) == ["speaker_missing"]
    assert hard("script", changed(script__scenes__0__lines__1__type="song")) == ["line_type"]
    assert hard("script", changed(script__scenes__0__lines__1__text="很长的一句台词" * 10)) == ["script_too_long"]


def test_anchor_rules():
    assert hard("anchors", changed(anchors=GOOD["anchors"][1:])) == ["speaker_no_anchor"]
    assert hard("anchors", changed(anchors=GOOD["anchors"][:1])) == ["location_no_anchor"]
    assert hard("anchors", changed(anchors__0__type="person")) == ["anchor_type", "speaker_no_anchor"]
    assert hard("anchors", changed(anchors__0__visual_prompt="", )) == ["anchor_look"]
    assert hard("anchors", changed(anchors__1__variant_of="海边")) == ["variant_parent"]


def test_storyboard_rules():
    assert hard("storyboard", changed(shots__0__shot_size="超特写")) == ["bad_value"]
    assert hard("storyboard", changed(shots__0__duration=9, shots__1__duration=1)) == ["bad_duration"]
    assert hard("storyboard", changed(shots__0__characters=["小雨", "路人"])) == ["unknown_ref"]
    assert hard("storyboard", changed(shots__0__characters=["便利店门口"], shots__0__speaker="旁白")) == ["ref_wrong_type"]
    assert hard("storyboard", changed(shots__0__speaker="")) == ["no_speaker"]
    assert hard("storyboard", changed(shots__0__characters=[])) == ["speaker_off_screen"]
    assert hard("storyboard", changed(shots__0__dialogue="你也没带伞吗？" * 4)) == ["line_too_long"]
    assert hard("storyboard", changed(shots__1__duration=12)) == ["total_off_target"]
    # a variant that was never defined falls back to its root: shown, not failed
    res = R.run(changed(shots__0__characters=["小雨（湿）"]), SPEC)["storyboard"]["issues"]
    assert [i["code"] for i in res] == ["variant_undefined"] and not res[0]["hard"]


def test_line_margin_boundary():
    # 7 characters need 1.75 s; with 0.5 s left over that fits in 3 s but not in 2 s
    assert R.speech_seconds("你也没带伞吗？") == 1.5
    assert not hard("storyboard", changed(shots__0__duration=3, shots__1__duration=7))
    assert hard("storyboard", changed(shots__0__dialogue="你也没带伞吗呀呢？", shots__0__duration=2, shots__1__duration=8)) == ["line_too_long"]


def test_prompt_rules():
    assert hard("prompts", changed(shots__0__video_prompt="")) == ["prompt_missing"]
    assert hard("prompts", changed(shots__0__image_prompt="小雨走到屋檐下")) == ["prompt_is_action"]
    assert hard("prompts", changed(shots__0__image_prompt="中景，【小雨】和【老王】")) == ["prompt_unknown_ref"]
    assert hard("prompts", changed(shots__0__status={"prompts": "failed"})) == ["prompt_failed"]


def test_tool_rules():
    assert hard("tools", changed(tools=[{"name": "plan", "status": "failed", "error": "bad args"}])) == ["tool_failed"]
    spec = {**SPEC, "expect": {"require": ["edit_shot"], "forbid": ["write_script"]}}
    assert hard("tools", GOOD, spec) == ["tool_not_called", "tool_not_allowed"]


def test_assembly_only_with_a_film():
    assert R.run(changed(film=False), SPEC)["assembly"]["applies"] is False
    assert hard("assembly", changed(film_stale=True)) == ["film_stale"]
    assert hard("assembly", changed(shots__0__video_has_voice=True, shots__0__video_line="旧台词")) == ["old_line"]


def test_edit_expectations():
    before = {"settings": {"aspect": "16:9"}, "film": True, "film_id": "f1", "anchors": [],
              "shots": [{"id": "S01", "dialogue": "旧", "audio": "a1", "video": "v1", "keyframe": "k1"},
                        {"id": "S02", "dialogue": "", "video": "v2", "keyframe": "k2"}]}
    good = {**copy.deepcopy(before), "film_stale": True}
    good["shots"][0].update(dialogue="新台词", status={"video": "stale"})
    good["shots"][0].pop("audio")
    spec = {"kind": "edit", "expect": {"changed": [{"path": "shot:S01.dialogue", "contains": "新"}],
                                       "renewed": [{"shot": "S01", "fields": ["audio", "video"]}], "untouched": ["S02"],
                                       "film_renewed": True, "require": ["edit_shot"]}}
    assert R.check_edit(spec, before, good) == []
    bad = copy.deepcopy(good)
    bad["shots"][0]["status"] = {}
    bad["shots"][1]["status"] = {"video": "stale"}
    bad["film_stale"] = False
    assert [i["code"] for i in R.check_edit(spec, before, bad)] == ["stale_not_marked", "touched_needlessly", "film_not_stale"]
    # imported edits carry only the agent's own check: it is reported as such
    res = R.run({"kind": "edit", "tools": [{"name": "edit_shot", "status": "done"}],
                 "edit": {"imported": {"passed": False, "failures": ["S02 的 audio 仍是旧内容"]}}}, spec)
    assert [i["code"] for i in res["edit"]["issues"]] == ["agent_check"]


def test_film_renewed_accepts_a_reassembly_during_the_edit():
    """I4 snapshots report output {has_film, stale} with no path: a film re-assembled in the edit turn reads stale == False."""
    before = {"film": True, "film_id": "film", "film_stale": False, "shots": []}
    after = {"film": True, "film_id": "film", "film_stale": False, "shots": []}
    spec = {"kind": "edit", "expect": {"film_renewed": True}}
    assert [i["code"] for i in R.check_edit(spec, before, after)] == ["film_not_stale"]
    for tool in ("assemble_film", "run_production"):
        ok = {**after, "tools": [{"name": "edit_shot", "status": "done"}, {"name": tool, "status": "ok"}]}
        assert R.check_edit(spec, before, ok) == []
    failed = {**after, "tools": [{"name": "assemble_film", "status": "error", "error": "ffmpeg"}]}
    assert [i["code"] for i in R.check_edit(spec, before, failed)] == ["film_not_stale"]    # a failed assembly renews nothing
    other = {**after, "tools": [{"name": "edit_shot", "status": "done"}]}
    assert [i["code"] for i in R.check_edit(spec, before, other)] == ["film_not_stale"]
    assert R.check_edit(spec, before, {**after, "film_id": "film_v2"}) == []                 # a new film file still counts


def test_state_fields_are_version_dependent():
    assert R.state_fields(GOOD)["provided"] is False
    v4 = changed(shots__0__start_state="站着", shots__0__end_state="说完", shots__0__state_change=True)
    sf = R.state_fields(v4)
    assert sf["provided"] and {i["code"] for i in sf["issues"]} == {"state_missing", "end_frame_missing"}
    assert all(not i["hard"] for i in sf["issues"])


def _rows(passed: dict, sem=None):
    rows = [{"verification": f"wf:{k}", "type": "hard", "na": v is None, "passed": v, "score": None if v is None else float(v),
             "weight": 10, "confidence": 1.0, "evidence": k} for k, v in passed.items()]
    rows.append({"verification": "wf:semantic", "type": "soft", "na": sem is None, "passed": None if sem is None else sem >= 0.7,
                 "score": sem, "weight": 30, "confidence": 0.8, "evidence": "sem",
                 "problems": [("prompts", "x"), ("prompts", "y"), ("anchors", "z")]})
    return rows


def test_workflow_scoring_and_first_failing_stage():
    ok = {"intake": None, "script": True, "storyboard": True, "prompts": True}
    assert workflow_score(_rows(ok, 0.9), "succeeded")["verdict"] == "pass"
    pending = workflow_score(_rows(ok, None), "succeeded")
    assert pending["verdict"] == "needs_review" and pending["text_judge_pending"]
    assert workflow_score(_rows({**ok, "storyboard": False}, None), "succeeded")["verdict"] == "fail"
    assert workflow_failure(_rows({**ok, "script": False, "storyboard": False}, 0.9), "succeeded", {})[0] == "Script"
    # rules pass, meaning fails: the stage the text judge complained about most
    assert workflow_failure(_rows(ok, 0.5), "succeeded", {})[0] == "Prompts"
    assert workflow_failure(_rows(ok, 0.9), "failed", {"type": "media_not_mock", "message": "m"})[0] == "Execution"


def test_text_judge_summary_and_version():
    res = {"shots": [{"id": "S01", "actions": ["a"], "state_changes": []},
                     {"id": "S02", "actions": ["a", "b", "c"], "state_changes": []}], "covers_script": False}
    d = text_judge.summarise(res, 2)
    assert d["shots_ok"] == 1 and d["score"] == 0.4
    assert text_judge.version().startswith(f"text:{text_judge.model()}:p")
