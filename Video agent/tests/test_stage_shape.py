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
