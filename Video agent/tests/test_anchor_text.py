"""Anchor design and outbound image request coverage, without remote calls."""
from app import pipeline, store
from app.agents import craft, crew


def test_anchor_text_requests(monkeypatch):
    p = store.new_project("门牌写春风小店")
    pid = p["id"]
    def design(stage, project, system, user, *args):
        assert craft.ANCHOR_TEXT_CRAFT in system
        return {"anchors": [
            dict(type="scene", name="店面", visual_prompt="木门", screen_text=dict(text="春风小店",position="门牌中央")),
            dict(type="character", name="店主", visual_prompt="蓝衬衫", screen_text="随便编"),
            dict(type="prop", name="纸盒", visual_prompt="红纸盒", screen_text="12345678901234567"),
        ]}
    monkeypatch.setattr(crew, "_checked", design)
    data = crew.design_anchors(p)
    anchors = pipeline.apply_anchors(pid, data)
    assert [bool(a.get("screen_text")) for a in anchors] == [True,False,False]
    assert crew.anchor_briefs(store.get(pid))[0]["screen_text"]["text"] == "春风小店"
    calls = {}
    def image(self, prompt, out, size, **kw):
        calls[kw["title"].split()[0]] = (prompt, kw["negative"])
        out.touch()
    monkeypatch.setattr(pipeline.Media, "image", image)
    monkeypatch.setattr(pipeline, "_style", lambda p: ("", "text, watermark, blurry"))
    assert pipeline.render_anchors(pid)["rendered"] == 3
    assert "门牌中央显示「春风小店」" in calls["店面"][0]
    assert "text" not in calls["店面"][1] and "watermark" in calls["店面"][1]
    for name, surface in [("店主","胸牌"), ("纸盒","包装")]:
        assert surface in calls[name][0] and "整图无可读文字" in calls[name][0]
        assert "乱码文字" in calls[name][1]
    assert pipeline.render_anchors(pid)["rendered"] == 0
    calls.clear()
    assert pipeline.render_anchors(pid, ["店面"], force=True)["rendered"] == 1
    assert "春风小店" in calls["店面"][0]
