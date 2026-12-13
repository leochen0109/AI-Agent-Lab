"""V6 native audio-video pipeline (../V6_Spec.md §2): segments, rules, prompt composition, mock render, assembly."""
import time

from fastapi.testclient import TestClient

from app import native, settings, store
from app.agents.orchestrator import Runner, tools_for
from app.main import app

c = TestClient(app)

ANCHORS = [
    {"id": "char_1", "type": "character", "name": "林夏", "visual_prompt": "齐肩黑短发，圆框眼镜，米白开衫", "voice": "Cherry"},
    {"id": "char_2", "type": "character", "name": "老周", "visual_prompt": "花白头发，深棕毛衣", "voice": "Ethan"},
    {"id": "scene_1", "type": "scene", "name": "旧书店", "visual_prompt": "雨天傍晚的旧书店"},
    {"id": "prop_1", "type": "prop", "name": "旧照片", "visual_prompt": "泛黄的黑白照片"},
]


def _native_project(**st):
    settings.save({"pipeline_default": "native"})
    p = store.new_project("雨天书店里的旧照片")
    settings.save({"pipeline_default": "classic"})
    with store.edit(p["id"]) as px:
        px["anchors"] = [dict(a, status={}) for a in ANCHORS]
        px["settings"].update(st)
    return p["id"]


def _board(**over):
    seg1 = {"scene": "旧书店", "music": "低回的大提琴", "ambience": "雨声", "shots": [
        {"shot_size": "全景", "angle": "平视", "movement": "缓慢推进", "duration": 3, "characters": ["林夏"],
         "action": "林夏推门进店，收起湿漉漉的雨伞，门铃轻响", "sfx": "门铃声"},
        {"shot_size": "近景", "angle": "过肩", "movement": "手持", "duration": 3, "characters": ["林夏"], "props": ["旧照片"],
         "action": "林夏把夹在诗集里的旧照片递向柜台，眼神犹豫", "dialogue": "老板，这本书里夹着照片。", "speaker": "林夏"},
        {"shot_size": "特写", "angle": "平视", "movement": "固定", "duration": 2, "characters": [], "props": ["旧照片"],
         "action": "照片上两个年轻人站在书店门口，边角卷起发黄"}]}
    seg2 = {"scene": "旧书店", "music": "大提琴渐强", "ambience": "雨声", "shots": [
        {"shot_size": "近景", "angle": "过肩", "movement": "固定", "duration": 3, "characters": ["老周"],
         "action": "老周接过照片，手指微微发抖，抬眼看向林夏", "dialogue": "这是我二十年前拍的。", "speaker": "老周"},
        {"shot_size": "中景", "angle": "平视", "movement": "缓慢推进", "duration": 3, "characters": ["林夏", "老周"],
         "action": "两人隔着柜台对视，窗外霓虹在雨里晕开", "narration": "有些人，一直在原地等。"}]}
    states = [("门外雨幕里，门关着", "林夏站在门内，伞尖滴水"), ("照片夹在诗集里", "照片递到柜台上方"),
              ("照片平放在柜台上", "照片边角在灯下卷起"), ("照片在林夏手里", "照片在老周颤抖的手里"),
              ("两人隔着柜台", "两人隔着柜台对视")]
    for sh, (a0, a1) in zip(seg1["shots"] + seg2["shots"], states):
        sh.setdefault("start_state", a0)
        sh.setdefault("end_state", a1)
        sh.setdefault("action_count", 1)
    seg1["beat"], seg2["beat"] = "林夏在旧书里发现一张旧照片", "老周认出照片是自己拍的"
    b = {"segments": [seg1, seg2]}
    b.update(over)
    return b


def test_new_projects_default_to_native_and_tools_switch():
    pid = _native_project()
    p = store.get(pid)
    assert native.is_native(p) and p["settings"]["segment_seconds"] == 10 and p["segments"] == []
    names = {t["function"]["name"] for t in tools_for(p)}
    assert "render_segments" in names and not {"render_keyframes", "synthesize_voice"} & names
    settings.save({"pipeline_default": "classic"})
    assert not native.is_native(store.new_project("x"))


def test_rules_accept_a_dense_board():
    segs = native.normalize(_board())
    native.fit(segs, ANCHORS)
    found = native.check_board(segs, ANCHORS, None, 14)
    assert [i for i in found if not i["code"].startswith("review_")] == []


def test_rules_reject_static_and_sparse_shots():
    one_long = {"segments": [{"scene": "旧书店", "shots": [
        {"shot_size": "全景", "duration": 6, "characters": ["林夏"], "action": "林夏站在书店里，镜头停留在她身上"}]}]}
    segs = native.normalize(one_long)
    codes = {i["code"] for i in native.check_board(segs, ANCHORS, None, None)}
    assert {"cut_static", "seg_sparse"} <= codes


def test_rules_reference_speaker_lines_and_duration():
    b = _board()
    b["segments"][0]["shots"][1]["speaker"] = "阿远"                 # unknown, not in characters
    b["segments"][1]["shots"][0]["dialogue"] = "这是我二十年前在这家书店门口拍的照片，那时候她每天都来。"   # too long for 3 s
    b["segments"][0]["shots"][0]["characters"] = ["旧书店"]           # a scene used as character
    segs = native.normalize(b)
    codes = [i["code"] for i in native.check_board(segs, ANCHORS, None, 60)]
    assert "shot_speaker" in codes and "line_too_long" in codes and "ref_type" in codes and "total_duration" in codes


def test_fit_fixes_durations_and_missing_speaker():
    b = _board()
    b["segments"][1]["shots"][0]["characters"] = []
    b["segments"][0]["shots"][0]["duration"] = 9.4
    segs = native.normalize(b)
    notes = native.fit(segs, ANCHORS)
    assert segs[1]["shots"][0]["characters"] == ["老周","林夏"] and segs[0]["shots"][0]["duration"] == 6
    assert any("老周" in n for n in notes)


def test_apply_and_compose_prompt_with_references_and_voices(tmp_path):
    pid = _native_project()
    d = store.project_dir(pid) / "anchors"
    for a in ("char_1", "char_2", "scene_1"):          # prop_1 has no picture: described in words, never cited
        (d / f"{a}.png").write_bytes(b"png")
    with store.edit(pid) as p:
        for a in p["anchors"]:
            if a["id"] != "prop_1":
                a["image"] = f"anchors/{a['id']}.png"
    board = native.apply_board(pid, _board())
    assert [g["id"] for g in board["segments"]] == ["G01", "G02"]
    assert [s["id"] for s in board["shots"]] == ["S01", "S02", "S03", "S04", "S05"]
    assert board["shots"][2]["segment"] == "G01" and board["shots"][2]["offset"] == 6
    p = store.get(pid)
    g1 = p["segments"][0]
    assert g1["duration"] == 8 and g1["refs"] == ["char_1", "scene_1"]
    pr = g1["prompt"]
    assert "第1个镜头[0-3秒] 全景" in pr and "第3个镜头[6-8秒] 特写" in pr
    # HappyWan guide order: overview -> reference binding -> global setting -> shots -> sound -> negatives
    lines = pr.split("\n")
    assert lines[0].startswith("剧情短片中的一个 8 秒片段，3 个镜头：林夏在旧书里发现一张旧照片")
    assert lines[1].startswith("参考图：@图1 是角色「林夏」，只参考长相") and "@图2 是场景「旧书店」，只参考空间布局" in lines[1]
    assert "图3" not in pr and "电影感" not in pr
    assert lines[2].startswith("全局设定：") and "道具「旧照片」" in pr          # in words only, no @图
    assert "林夏（@图1）说：「老板，这本书里夹着照片。」" in pr
    assert "（起：门外雨幕里，门关着；止：林夏站在门内，伞尖滴水）" in pr and "{门铃声}" in pr
    assert "声音：阳光积极女声，普通话" in pr and "背景音乐：低回的大提琴，始终压在对白之下" in pr
    assert pr.rstrip().endswith("不要：无字幕，无水印，不出现参考以外的人物，不切到片段以外的场景。不用烟雾、光斑、粒子或自动变形代替动作。")
    assert "画外音（VO" in p["segments"][1]["prompt"]
    assert [(i["code"],i["where"]) for i in p["checks"]["prompts"]] == [
        ("unbound_anchor","G01"), ("unbound_anchor","G02")]  # 旧照片缺图


def test_edit_marks_only_its_segment_stale_and_mock_render_assemble():
    pid = _native_project(aspect="16:9")
    native.apply_board(pid, _board())
    res = native.render_segments(pid)
    assert res["rendered"] == ["G01", "G02"] and res["real"] is False
    p = store.get(pid)
    assert all(g["status"] == "done" and g["video"] for g in p["segments"])
    assert native.render_segments(pid)["rendered"] == []          # nothing changed: nothing re-rendered

    r = Runner(pid)
    out = r.edit_shot("S04", action="老周接过照片，愣住，把照片翻过来看背面的字")
    assert out["segment"] == "G02" and out["segment_status"] == "stale"
    p = store.get(pid)
    assert [g["status"] for g in p["segments"]] == ["done", "stale"]
    try:
        native.assemble(pid)
        raise AssertionError("assembly must refuse a stale segment")
    except RuntimeError as e:
        assert "G02" in str(e)
    assert native.render_segments(pid)["rendered"] == ["G02"]
    film = native.assemble(pid)
    assert film["pipeline"] == "native" and film["segments"] == 2 and film["duration"] > 12
    srt = (store.project_dir(pid) / film["srt"]).read_text(encoding="utf-8")
    assert "老板，这本书里夹着照片。" in srt and "有些人，一直在原地等。" in srt


def test_anchor_look_change_stales_only_segments_that_use_it():
    pid = _native_project()
    native.apply_board(pid, {"segments": [_board()["segments"][0], {"scene": "旧书店", "shots": [
        {"shot_size": "全景", "duration": 3, "characters": ["老周"], "action": "老周在柜台后擦拭老式收银机，抬头望向门口"},
        {"shot_size": "近景", "duration": 2, "characters": ["老周"], "action": "老周推了推老花镜，嘴角露出一丝笑意"}]}]})
    native.render_segments(pid)
    Runner(pid).edit_anchor("老周", visual_prompt="花白头发，藏青色毛衣，老花镜")
    p = store.get(pid)
    assert [g["status"] for g in p["segments"]] == ["done", "stale"]


def test_review_modes_cover_every_stage():
    pid = _native_project()
    native.apply_board(pid, {**_board(), "_issues": [], "_fitted": ["G01 第1镜时长 9.4s 调整为 6s"]})
    modes = {m["stage"]: m["mode"] for m in native.review_modes(store.get(pid))}
    assert modes["storyboard"] == "auto_fixed" and modes["prompts"] == "needs_user" and modes["videos"] == "pending"
    with store.edit(pid) as p:
        p["checks"]["storyboard"] = [{"code": "cut_static", "where": "S01", "message": "x"}]
    assert {m["stage"]: m["mode"] for m in native.review_modes(store.get(pid))}["storyboard"] == "needs_user"
    with store.edit(pid) as p:
        p["accepted_issues"] = ["cut_static:S01"]
    assert {m["stage"]: m["mode"] for m in native.review_modes(store.get(pid))}["storyboard"] == "user_confirmed"


def test_full_agent_turn_runs_native_end_to_end_offline():
    settings.save({"pipeline_default": "native"})
    try:
        pid = c.post("/api/projects", json={"brief": "雨夜狐仙借伞"}).json()["id"]
    finally:
        settings.save({"pipeline_default": "classic"})
    assert c.post(f"/api/projects/{pid}/chat", json={"text": "雨夜狐仙借伞"}).json()["ok"]
    t0 = time.time()
    time.sleep(0.3)
    while c.get(f"/api/projects/{pid}").json()["running"]:
        assert time.time() - t0 < 120
        time.sleep(0.3)
    p = c.get(f"/api/projects/{pid}").json()
    tools = [e for e in p["chat"] if e["role"] == "tool"]
    assert [t["status"] for t in tools] == ["done", "done", "done"]
    assert len(p["segments"]) == 2 and len(p["shots"]) == 5
    assert all(g["status"] == "done" for g in p["segments"])
    assert p["output"]["pipeline"] == "native" and (store.project_dir(pid) / p["output"]["video"]).exists()
    assert not any(s.get("keyframe") or s.get("audio") for s in p["shots"])     # no keyframes, no TTS


def test_normalize_drops_script_scenes_and_policy_errors_are_explained():
    scenes = {"items": [{"id": "sc1", "heading": "1 办公室", "lines": [{"type": "dialogue", "text": "x"}]}]}
    assert native.normalize(scenes) == []
    why = native.policy_reason('任务失败 FaceDetectionSuspect: {"code": 400}')
    assert "公众人物" in why and "原创" in why
    assert native.policy_reason("timeout") == ""


def test_run_production_stops_before_assembly_when_a_segment_fails(monkeypatch):
    pid = _native_project()
    native.apply_board(pid, _board())
    real_render = native.render_segments

    def half(pid_, ids=None, force=False, progress=None):
        res = real_render(pid_, ["G01"], force, progress)
        with store.edit(pid_) as p:
            p["segments"][1].update(status="failed", error=native.policy_reason("IPInfringementSuspect"), policy_block=True)
        return {**res, "failed": ["G02"], "failed_reasons": {"G02": "版权"}, "policy_blocked": ["G02"]}
    monkeypatch.setattr(native, "render_segments", half)
    res = Runner(pid).run_production("videos")
    assert res["stopped_before"] == "assemble" and res["needs_user"] and "G02" in res["problems"][0]
    assert not (store.get(pid).get("output") or {}).get("video")


def test_director_never_takes_a_repair_that_lost_the_board(monkeypatch):
    from app.agents import crew
    pid = _native_project()
    first = native.normalize(_board())
    first[0]["shots"][0]["duration"] = 6            # one static shot: a hard issue, so a repair is asked for
    calls = []

    def fake_ask(stage, project, system, user, temperature, check=None, **extra):
        calls.append(extra.get("attempt"))
        d = {"segments": [dict(g, shots=[dict(s) for s in g["shots"]]) for g in first]} if extra.get("attempt") == 1 \
            else {"items": [{"id": "sc1", "lines": [{"type": "dialogue", "text": "x"}]}]}   # the repair returned a script
        return d, check(d)
    monkeypatch.setattr(crew, "_ask", fake_ask)
    data = native.plan_segments(store.get(pid))
    assert calls == [1, 2] and native._shot_count(data) == 5 and not data.get("_repaired")
    assert any(i["code"] == "cut_static" for i in data["_issues"])


def test_prop_continuity_mentions_states_and_character_look():
    anchors = [dict(a) for a in ANCHORS] + [{"id": "prop_2", "type": "prop", "name": "半块玉佩", "visual_prompt": "半圆形羊脂白玉佩，平直断口"}]
    anchors[0]["visual_prompt"] = "齐肩黑短发，圆框眼镜，颈间一条红绳系着半块白玉佩，米白开衫"
    segs = native.normalize({"segments": [{"scene": "旧书店", "shots": [
        {"shot_size": "特写", "duration": 2, "characters": ["林夏"], "props": ["半块玉佩"], "action": "红绳崩断，半块玉佩落在地板上",
         "prop_states": {"半块玉佩": "落在地板上，完好无损"}},
        {"shot_size": "近景", "duration": 3, "characters": ["老周"], "action": "老周弯腰拾起玉佩，拇指摩挲断口",
         "dialogue": "这块玉佩我认得，它跟了我二十年了，我一直留着另一半。", "speaker": "老周"}]}]})
    notes = native.fit(segs, anchors)
    s2 = segs[0]["shots"][1]
    assert "半块玉佩" in s2["props"] and s2["prop_states"]["半块玉佩"] == "落在地板上，完好无损"   # added and carried
    assert s2["duration"] == 6 and any("延长" in n for n in notes)                                # a long line gets time
    assert not [i for i in native.check_board(segs, anchors, None, None) if i["code"] == "line_too_long"]
    pid = _native_project()
    with store.edit(pid) as p:
        p["anchors"] = [dict(a, status={}) for a in anchors]
    native.apply_board(pid, {"segments": segs})
    pr = store.get(pid)["segments"][0]["prompt"]
    assert "道具：半块玉佩（@图" not in pr and "道具：半块玉佩：落在地板上，完好无损" in pr and "道具连续性" in pr
    look = pr.split("角色「林夏」")[1].split("）")[0]
    assert "玉佩" not in look and "圆框眼镜" in look           # the pendant is the prop's job, not the outfit's


def test_odd_model_shapes_are_normalised():
    from app.agents import crew
    sc = crew._clean_script({"title": ["天命", "算法"], "scenes": [{"scene_id": "s1", "location": "街头算命摊", "time_of_day": "日",
        "action": ["午后长街", "云策端坐"], "dialogue": [{"character": "萧景琰", "line": "先生，我心悦一女子。"}], "narration": "大梁年间"}]})
    s0 = sc["scenes"][0]
    assert sc["title"] == "天命；算法" and s0["time"] == "日" and s0["id"] == "s1"
    assert [l["type"] for l in s0["lines"]] == ["action", "action", "dialogue", "narration"]
    assert s0["lines"][2] == {"type": "dialogue", "text": "先生，我心悦一女子。", "speaker": "萧景琰"}
    anchors = [{"id": "char_1", "type": "character", "name": "云策"}, {"id": "char_2", "type": "character", "name": "萧景琰"},
               {"id": "scene_1", "type": "scene", "name": "街头算命摊"}]
    segs = native.normalize({"items": [{"scene": "街头算命摊", "shots": [
        {"shot_size": "近景", "duration": 3, "characters": ["char_xiaojingyan"], "action": ["萧景琰快步走来", "神色焦虑"],
         "dialogue": {"speaker": "char_xiaojingyan", "text": "先生，我心悦一女子。", "emotion": "焦虑"}},
        {"shot_size": "特写", "duration": 3, "characters": ["云策"], "action": "云策铺开星盘图，指尖点在星轨上",
         "audio": {"dialogue": {"speaker": "云策", "line": "姻缘非天定。"}, "sfx": "纸张声"}}]}]})
    native.fit(segs, anchors)
    a, b = segs[0]["shots"]
    assert a["speaker"] == "萧景琰" and a["characters"] == ["萧景琰"] and a["dialogue"] == "先生，我心悦一女子。"
    assert a["action"] == "萧景琰快步走来；神色焦虑" and b["dialogue"] == "姻缘非天定。" and b["speaker"] == "云策" and b["sfx"] == "纸张声"
    assert not [i for i in native.check_board(segs, anchors, None, None) if i["code"] in ("shot_speaker", "ref_unknown")]


def test_split_props_need_parts_and_parts_are_picked_from_text():
    from app import validate
    script = {"scenes": [{"id": "sc1", "location": "旧书店", "lines": [
        {"type": "action", "text": "长命锁从正中断成两半，林夏颈间只挂着左半"}]}]}
    whole = {"id": "prop_1", "type": "prop", "name": "完整长命锁", "visual_prompt": "如意云头形银质长命锁，正面长命百岁"}
    codes = [i["code"] for i in validate.check_anchors([dict(a) for a in ANCHORS[:3]] + [whole], script)]
    assert "prop_parts_missing" in codes
    anchors = [dict(a) for a in ANCHORS[:3]] + [whole,
        {"id": "prop_2", "type": "prop", "name": "长命锁(左半)", "variant_of": "完整长命锁", "visual_prompt": "左半边，锯齿断口"},
        {"id": "prop_3", "type": "prop", "name": "长命锁(右半)", "variant_of": "完整长命锁", "visual_prompt": "右半边，锯齿断口"}]
    assert "prop_parts_missing" not in [i["code"] for i in validate.check_anchors(anchors, script)]
    shot = {"characters": ["林夏"], "action": "林夏低头看着颈间的长命锁左半，指尖摩挲锯齿断口"}
    assert native.mentioned_props(shot, anchors) == ["长命锁(左半)"]
    pid = _native_project()
    with store.edit(pid) as p:
        p["anchors"] = [dict(a, status={}) for a in anchors]
    native.apply_board(pid, {"segments": [{"scene": "旧书店", "shots": [
        {"shot_size": "特写", "duration": 3, "characters": ["林夏"], "props": ["长命锁(左半)"], "action": shot["action"]},
        {"shot_size": "特写", "duration": 3, "characters": ["老周"], "props": ["长命锁(右半)"], "action": "老周从衣领里取出另一半长命锁"}]}]})
    pr = store.get(pid)["segments"][0]["prompt"]
    assert "道具关系：「长命锁(左半)」、「长命锁(右半)」是同一个「完整长命锁」分开后的几部分" in pr
    assert "乱码文字" in pr


def test_style_is_set_before_anchors_when_missing():
    pid = _native_project()
    with store.edit(pid) as p:
        p["settings"].update(style_prompt="", style_name="", style_id="")
    assert native.ensure_style(pid) == "电影级写实"
    st = store.get(pid)["settings"]
    assert st["style_id"] == "cinematic_realism" and st["style_prompt"]
    assert native.ensure_style(pid) == "电影级写实"          # idempotent, never overrides a chosen style



# ---------------------------------------------------------------- V6 Rev 4: skills in the harness (A2, A3) and 5-45 s (S3)
def test_one_event_per_shot_with_start_and_end_state():
    b = _board()
    b["segments"][0]["shots"][0]["action_count"] = 2
    b["segments"][0]["shots"][1].pop("start_state")
    b["segments"][1]["shots"][1]["start_state"] = b["segments"][1]["shots"][1]["end_state"]
    b["segments"][1]["shots"][1].pop("narration")
    segs = native.normalize(b)
    native.fit(segs, ANCHORS)
    found = {(i["code"], i["where"]) for i in native.check_board(segs, ANCHORS, None, None)}
    assert ("shot_multi_event", "S01") in found and ("shot_state_missing", "S02") in found
    assert ("review_state_static", "S05") in found


def test_filler_words_are_flagged_and_never_written_by_us():
    from app.agents import craft
    b = _board()
    b["segments"][0]["shots"][0]["action"] = "林夏推门进店，画面充满电影感和氛围感"
    segs = native.normalize(b)
    found = [i for i in native.check_board(segs, ANCHORS, None, None) if i["code"] == "review_slop"]
    assert found and "电影感" in found[0]["message"] and "氛围感" in found[0]["message"]
    assert craft.strip_slop("高级感，雨夜小巷") == "雨夜小巷"
    pid = _native_project()
    native.apply_board(pid, _board())
    assert not craft.slop_hits(store.get(pid)["segments"][0]["prompt"])


def test_director_prompt_carries_the_storyboard_craft_and_segment_range():
    from app.agents import craft
    pid = _native_project(segment_seconds=30)
    sysmsg = native.director_system(store.get(pid))
    assert craft.STORYBOARD_CRAFT in sysmsg and "action_count" in sysmsg and "start_state" in sysmsg
    assert "约 30 秒" in sysmsg and "（5-45 秒）" in sysmsg and "2-10 个镜头" in sysmsg
    assert native.seg_limits(None, {"segment_seconds": 90}) == (5, 45, 45)
    assert native.seg_limits(None, {"segment_seconds": 3}) == (5, 5, 10)


def test_a_45_second_segment_passes_and_a_46_second_one_does_not():
    shots = [{"shot_size": z, "angle": "平视", "movement": "固定", "duration": 3, "characters": ["林夏"],
              "action": f"林夏在书架间第{k}次抽出一本书翻看，又放回原处", "start_state": f"第{k}本书在书架上",
              "end_state": f"第{k}本书回到书架", "action_count": 1} for k, z in zip(range(15), ["全景", "近景", "特写"] * 5)]
    segs = native.normalize({"segments": [{"scene": "旧书店", "shots": shots}]})
    assert not [i for i in native.check_board(segs, ANCHORS, None, None, limits=(5, 30, 45)) if i["code"] == "seg_duration"]
    segs[0]["shots"].append(dict(shots[0], duration=1))
    assert [i for i in native.check_board(segs, ANCHORS, None, None, limits=(5, 30, 45)) if i["code"] == "seg_duration"]


def test_screenwriter_prompt_carries_the_script_craft():
    from app.agents import craft, crew
    assert craft.SCRIPT_CRAFT in crew.SCREENWRITER_SYS and "{craft}" not in crew.SCREENWRITER_SYS
    assert "七步" in craft.SCRIPT_CRAFT and craft.CRAFT_VERSION



def test_text_stage_eval_runs_offline(tmp_path, monkeypatch):
    from app.tools import eval_text_stage as ev
    monkeypatch.setattr(ev, "OUT", tmp_path)
    res = ev.main(["--offline", "--only", "dl,unseen", "--label", "t"])
    assert res["passed"] == 2 and all(r["a2_complete"] == 1.0 and r["prompt_structure_ok"] for r in res["items"])
    md = (tmp_path / "text_stage_t.md").read_text(encoding="utf-8")
    assert "人工抽查" in md and "第1个镜头[" in md


def test_background_description_does_not_require_character_image():
    pid = _native_project()
    with store.edit(pid) as p:
        p["anchors"][2]["visual_prompt"] = "左侧老周档口，木桌一张"
    native.apply_board(pid, _board())
    p = store.get(pid)
    g = p["segments"][0]
    text, sent = native.compose_prompt(p, g, {"char_1", "scene_1"})
    assert "老周档口" in text
    errors = native.check_prompt(p, g, text, sent)
    assert [i["message"] for i in errors if i["code"] == "unbound_anchor"] == ["旧照片 没有对应参考图"]
    p["checks"]["prompts"] = errors + [dict(code="unbound_anchor", where=g["id"], message="老周 没有对应参考图")]
    native.clear_obsolete_ref_errors(p)
    assert p["checks"]["prompts"] == errors
    assert any(i["message"] == "林夏 没有对应参考图" for i in native.check_prompt(p,g,text,[]))
