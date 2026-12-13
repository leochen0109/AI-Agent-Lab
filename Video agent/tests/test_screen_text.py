"""Offline native text controls."""
from app import native, store
from app.agents import craft, crew
from test_v6_native import _board, _native_project


def test_text_rules_and_keep():
    pid = _native_project()
    board = _board()
    board["segments"][0]["shots"][0]["screen_text"] = dict(text="旧书店", position="门牌中央", font="宋体")
    native.apply_board(pid, board)
    p = store.get(pid)
    g, other = p["segments"]
    assert g["text_v"] == craft.TEXT_VERSION
    assert "门牌中央仅显示「旧书店」，宋体" in g["prompt"]
    assert "画面文字：" not in other["prompt"] and craft.TEXT_RULE in other["prompt"]
    before = g["fingerprint"]
    board = _board()
    board["segments"][0]["keep_id"] = "G01"
    native.apply_board(pid, board)
    assert store.get(pid)["segments"][0]["fingerprint"] == before
    with store.edit(pid) as p:
        g = p["segments"][0]
        g.pop("text_v")
        native._refresh_prompts(p)
        assert craft.TEXT_RULE not in g["prompt"] and "画面文字：" not in g["prompt"]
        legacy = g["fingerprint"]
    native.apply_board(pid, board)
    assert store.get(pid)["segments"][0]["fingerprint"] == legacy


def test_limits():
    assert native._screen_text("2026-12-13")["text"] == "2026-12-13"
    assert not native._screen_text("一二三四五六七八九")
    assert not native._screen_text("12345678901234567")
    assert native._screen_text({"text":"¥19.90","font":"?"})["font"] == "黑体"


def test_source_and_advisories(monkeypatch):
    pid = _native_project(target_duration=14)
    calls = []

    def ask(stage, project, system, user, temperature, check, **extra):
        assert craft.TEXT_CRAFT in system
        calls.append(extra["attempt"])
        d = _board()
        for sh, text in zip(d["segments"][0]["shots"], ["书店", "擅自添加", "一二三四五六七八九"]):
            sh["screen_text"] = text
        return d, check(d)

    monkeypatch.setattr(crew, "_ask", ask)
    data = native.plan_segments(store.get(pid), "门牌写书店")
    assert calls == [1]
    assert {"review_text_source","review_text_length"} <= {i["code"] for i in data["_issues"]}
    native.apply_board(pid, data)
    prompt = store.get(pid)["segments"][0]["prompt"]
    assert "仅显示「书店」" in prompt and "擅自添加" not in prompt
