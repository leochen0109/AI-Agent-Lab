"""Offline checks for directional tools, object continuity and prompt-only fallback."""
import copy

import pytest

from app import native, prop_guard as guard, store
from test_v6_native import _board, _native_project


@pytest.mark.parametrize("action,expected", [
    ("把手机凑到桌面拍照", "后摄朝下、屏幕朝上"),
    ("手机前置自拍", "前置镜头"),
    ("相机对准树枝拍摄", "取景器朝拍摄者"),
    ("镊子夹起一颗珠子", "先夹稳再抬起"),
    ("举起水杯喝水", "容器开口贴近嘴唇"),
    ("用壶往杯里倒水", "出液口对准接收容器"),
    ("用钢笔签名", "笔尖接触书写面"),
    ("钥匙插入锁孔", "齿端沿锁孔"),
])
def test_tool_direction(action,expected):
    sh = guard.protect(dict(action=action), {})
    assert expected in sh["_guard"]
    if "自拍" in action:
        assert "后置" not in sh["_guard"]


def test_no_device_rules_from_spoken_words():
    sh = guard.protect(dict(action="她抬起头", dialogue="用手机拍照"), {})
    assert not sh["_guard"] and not sh["_risks"]
    assert not guard.protect(dict(action="钥匙串晃动",start_state="钥匙插入锁孔"), {})["_guard"]


def test_binding_ambiguity_and_scope():
    props = [dict(name=n,type="prop") for n in ("蓝色名片", "白色名片")]
    a = dict(segment="A",scene="办公室",props=["蓝色名片"])
    b = dict(segment="B",scene="办公室",props=[],action="他接过卡片")
    c = dict(segment="B",scene="办公室",props=["白色名片"])
    assert not guard.bind([a,b,c], props, {"B"})
    c["scene"] = "门外"
    assert not guard.bind([a,b,c], props, {"A"})
    assert guard.bind([a,b,c], props, {"B"})
    assert b["props"] == ["蓝色名片"]
    assert not guard.bind([a,b,c], props, {"B"})


def test_face_specific_inheritance():
    a = dict(type="prop",name="价签",screen_text=dict(position="纸板正面",text="八元"))
    sh = dict(props=["价签"],action="翻到背面")
    front = guard.lettering(dict(anchors=[a]))
    assert not guard.protect(sh,front)["screen_text"]
    assert not guard.protect(dict(sh,action="只见背面",screen_text=a["screen_text"]),front)["screen_text"]
    assert not guard.tool_rules("翻开价签露出记号笔写的两个大字")
    assert guard.protect(dict(sh,action="正面字迹清晰"),front)["screen_text"]["text"]=="八元"
    reverse = dict(sh,screen_text=dict(position="纸板背面",text="售罄"))
    both = guard.lettering(dict(anchors=[a],shots=[reverse]))
    assert guard.protect(sh,both)["screen_text"]["text"]=="售罄"
    conflict = guard.lettering(dict(anchors=[a],shots=[dict(sh,screen_text="九元")]))
    assert not guard.protect(dict(sh, action="正面清晰可读"), conflict)["screen_text"]


def test_board_to_prompt_and_old_version():
    pid = _native_project()
    board = _board()
    shots = board["segments"][0]["shots"]
    shots[0].update(action="她用筷子夹起一张纸片",start_state="纸片在碗里",end_state="夹稳后悬停")
    shots[1].update(props=["退货标签"],action="标签正面清晰可读，手机对准桌面拍照",
                    start_state="放平",end_state="拍下标签",risk=["hand_fine"])
    with store.edit(pid) as p:
        p["anchors"].append(dict(type="prop",id="prop_8",name="退货标签",screen_text="退货",visual_prompt="标签"))
    native.apply_board(pid,copy.deepcopy(board))
    p=store.get(pid)
    g=p["segments"][0]
    assert g["prop_v"]==guard.VERSION
    assert "退货标签" in p["shots"][0]["props"]
    first,second = g["prompt"].splitlines()[next(i for i,l in enumerate(g["prompt"].splitlines()) if l.startswith("第1个镜头")):][:2]
    assert "先夹稳再抬起" in first and "虚焦表面" in first and "仅显示" not in first
    assert "后摄朝下" in second and "仅显示「退货」" in second
    assert "布料、头发、黏体" in g["prompt"]
    with store.edit(pid) as p:
        g=p["segments"][0]
        g.pop("prop_v")
        p["shots"][0]["props"]=[]
        native._refresh_prompts(p)
        legacy=g["fingerprint"]
    board["segments"][0]["keep_id"]="G01"
    native.apply_board(pid,board)
    after=store.get(pid)["segments"][0]
    assert "prop_v" not in after and after["fingerprint"]==legacy
