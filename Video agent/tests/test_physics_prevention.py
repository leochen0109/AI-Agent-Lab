"""Offline native storyboard prevention and legacy prompt compatibility."""
import hashlib
import json

from app import consistency, native as n, store, trace
from app.agents import craft
from test_v6_native import ANCHORS, _board, _native_project


def test_fields_and_system():
    shot = n._clean_shot({"risk": ["bad", "液体倾倒", "liquid", "contact", "mirror"],
                          "physics": ["", " x ", "x", "字"*30, "a", "b"]})
    assert shot["risk"] == ["liquid", "contact"]
    assert shot["physics"] == ["x", "字"*24, "a"]
    assert n._clean_shot({"physics": "手不穿瓶"})["physics"] == ["手不穿瓶"]
    sys = n.director_system({})
    assert craft.PHYSICS_CRAFT in sys and len(craft.PHYSICS_CRAFT) <= 900
    example = json.loads(sys.split("只输出 JSON：")[-1])["segments"][0]
    assert example["layout"] and example["shots"][1]["risk"] and example["shots"][1]["physics"]


def fixture():
    g = n.normalize(_board())[0]
    p = {"anchors": ANCHORS, "settings": {}, "shots": [dict(x, id=str(i)) for i,x in enumerate(g.pop("shots"))]}
    g.update(id="G01", shot_ids=["0","1","2"], duration=8)
    return p, g


def test_legacy_snapshot_and_keep():
    p,g = fixture()
    g["layout"] = "ignored"
    p["shots"][0].update(risk=["liquid"], physics=["水不外溢"])
    old = n.compose_prompt(p,g,set())[0]
    assert hashlib.sha256(old.encode()).hexdigest() == "00252e3f6c125c319b7e76ed239007231b1b9444a1055fed6835ee46da611f3d"
    pid = _native_project()
    n.apply_board(pid,_board())
    with store.edit(pid) as p:
        g = p["segments"][0]
        g.pop("physics_v")
        n._refresh_prompts(p)
        g.update(video="old.mp4", video_fp=g["fingerprint"], status="done")
        n._refresh_prompts(p)
        assert g["status"] == "done"
    board = _board()
    board["segments"][0]["keep_id"] = "G01"
    n.apply_board(pid,board)
    kept,new = store.get(pid)["segments"]
    assert "physics_v" not in kept and kept["status"] == "done"
    assert new["physics_v"] == craft.PHYSICS_VERSION


def test_order_and_budget():
    p,g = fixture()
    g.update(layout="左手从左入画",physics_v=craft.PHYSICS_VERSION)
    p["shots"][1].update(risk=["contact"],physics=["手不融合"])
    text = n.compose_prompt(p,g,set())[0]
    assert text.index("空间锁定：") < text.index("第1个镜头") < text.index("止：照片递") < text.index("物理：手不融合。") < text.index("说：「")
    assert text.index("要求：") < text.index("防崩清单：") < text.index("不要：")
    assert craft.RISK_TAIL["contact"] in text and craft.RISK_TAIL["liquid"] not in text
    g["layout"] = "左"*40
    p["shots"] = [dict(p["shots"][0],id=t,risk=[t],physics=["不"*24,"手"*24,"水"*24]) for t in craft.RISK_TAIL]
    g["shot_ids"] = list(craft.RISK_TAIL)
    text = n.compose_prompt(p,g,set())[0]
    g.pop("physics_v")
    assert all(text.count(v)==1 for v in craft.RISK_TAIL.values())
    assert len(text)-len(n.compose_prompt(p,g,set())[0]) <= 400


def test_advisory_only():
    segs = n.normalize(_board())
    n.fit(segs, ANCHORS)
    keys = {"review_risk_"+k for k in ("dense","untagged","unguarded","crowded")} | {"review_morph_in_shot"}
    def found():
        issues = n.check_board(segs, ANCHORS, None, 14)
        assert not consistency.problems({"checks":{"storyboard":issues}}, blocking_only=True)
        return {i["code"] for i in issues} & keys
    for g in segs:
        for sh in g["shots"]:
            sh.update(action="他向前迈出一步，目光停在柜台边缘")
    a,b,c = segs[0]["shots"]
    a.update(risk=["contact"],physics=["手不融合"])
    assert not found()
    b.update(risk=["contact"],physics=["手掌朝上"], dialogue="", speaker="", duration=1)
    c.update(risk=["mirror"],duration=4)
    segs[1]["shots"][0]["action"]="冰块在杯中逐渐融化，水珠沿外壁滴落"
    assert found()==keys


def test_demo():
    from app import pipeline, settings
    from app.agents import crew

    settings.save({"pipeline_default":"native"})
    brief = "雨夜借伞"
    pid = store.new_project(brief)["id"]
    with store.edit(pid) as p:
        p["settings"]["target_duration"] = 16
    pipeline.apply_script(pid, crew.write_script(store.get(pid),brief))
    n.ensure_style(pid)
    pipeline.apply_anchors(pid,crew.design_anchors(store.get(pid)))
    n.apply_board(pid,n.plan_segments(store.get(pid)))
    p = store.get(pid)
    seg = p["segments"][0]
    old = n.compose_prompt(p,dict(seg,physics_v=None),set())[0]
    assert "空间锁定：" in seg["prompt"] and "物理：" in seg["prompt"] and "防崩清单：" in seg["prompt"]
    events = trace.read(pid,"segments")
    assert len(events)==1 and events[0]["physics_v"]==craft.PHYSICS_VERSION
    print(old,seg["prompt"],sep="\n---\n")
