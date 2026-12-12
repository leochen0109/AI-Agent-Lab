"""A stage reply that is a bare JSON list (seen live on qwen4-max) is wrapped into the stage's dict."""
import pytest

from app import llm, store, validate
from app.agents import crew

ANCHORS = [{"id": "C1", "type": "character", "name": "阿婆"}]
SHOTS = [{"id": "S01", "duration": 3}]


@pytest.mark.parametrize("stage, reply, key", [("anchors", ANCHORS, "anchors"), ("storyboard", SHOTS, "shots"),
                                               ("script", [{"id": "sc1"}], "scenes"), ("prompts", [{"id": "S01"}], "prompts"),
                                               ("other", [1, 2], "items")])
def test_checked_wraps_a_top_level_list(monkeypatch, stage, reply, key):
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: reply)
    seen = []
    p = store.new_project(brief="雨夜狐仙借伞")
    data = crew._checked(stage, p, "sys", "user", 0.5, lambda d: (seen.append(d), [])[1])
    assert isinstance(data, dict) and data[key] == reply and data["_issues"] == []
    assert isinstance(seen[0], dict) and seen[0][key] == reply                     # check() also got the dict


def test_list_reply_that_fails_the_check_goes_through_repair_without_typeerror(monkeypatch):
    replies = iter([ANCHORS, {"anchors": ANCHORS + [{"id": "C2", "type": "scene", "name": "老屋"}]}])
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: next(replies))
    p = store.new_project(brief="雨夜狐仙借伞")
    check = lambda d: [] if len(d["anchors"]) == 2 else [validate.issue("x", "anchors", "少一个场景")]  # noqa: E731
    data = crew._checked("anchors", p, "sys", "user", 0.5, check)
    assert len(data["anchors"]) == 2 and data["_issues"] == []


def test_normalize_keeps_dicts_and_boxes_scalars():
    d = {"anchors": ANCHORS}
    assert crew._normalize_stage_dict("anchors", d) is d
    assert crew._normalize_stage_dict("storyboard", "oops") == {"raw": "oops"}
    assert crew._normalize_stage_dict("anchors", None) == {"raw": None}


# 2026-12-12 text-stage eval: an empty repair (no rule failures, so it "won") replaced a real script
def test_an_empty_repair_never_replaces_real_content(monkeypatch):
    scenes = [{"id": "sc1"}, {"id": "sc2"}]
    replies = iter([{"scenes": scenes}, {"scenes": []}])
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: next(replies))
    p = store.new_project(brief="大梁年间的半仙")
    check = lambda d: [validate.issue("total_duration", "剧本", "太短")] if d.get("scenes") else []  # noqa: E731
    data = crew._checked("script", p, "sys", "user", 0.5, check)
    assert data["scenes"] == scenes and not data.get("_repaired") and data["_issues"]


def test_a_script_or_storyboard_that_stays_empty_is_an_error_not_a_silent_pass(monkeypatch):
    for stage, key in (("script", "scenes"), ("storyboard", "shots")):
        monkeypatch.setattr(llm, "chat_json", lambda *a, **k: {key: []})
        p = store.new_project(brief="橘猫藏拖鞋")
        with pytest.raises(llm.LLMError):
            crew._checked(stage, p, "sys", "user", 0.5, lambda d: [])
