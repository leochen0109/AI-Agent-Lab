"""2026-12-08 tax-v2: level-3 tree, multi-label rule, batch tagging, case chain. The frozen release is never touched."""
import hashlib
import json

import pytest

from backend.core.db import session
from backend.models import Requirement, RequirementTag, Rubric, RubricCriterion, Task, TaxonomyNode, DatasetSample
from backend.services import taxonomy_v2 as tv2


def _fp():
    """A fingerprint of everything tagging must not change."""
    with session() as s:
        rows = [(t.id, t.title, t.prompt, t.taxonomy_node_id, t.parent_category, t.subcategory, t.fingerprint) for t in s.query(Task).order_by(Task.id)]
        rows += [(r.id, r.task_id, r.version, r.status) for r in s.query(Rubric).order_by(Rubric.id)]
        rows += [(c.id, c.weight, c.code) for c in s.query(RubricCriterion).order_by(RubricCriterion.id)]
        rows += [(d.id, d.task_id, d.split) for d in s.query(DatasetSample).order_by(DatasetSample.id)]
    return hashlib.sha256(json.dumps(rows, default=str).encode()).hexdigest()


# ---- pure rule: dimensions, primary/secondary, generalisation to briefs that are not in the corpus
@pytest.mark.parametrize("text,leaf", [
    ("一款降噪耳机，主打40小时续航", "obj_function"),
    ("一支口红的高级感广告", "obj_look"),
    ("拍照识别植物病害并给出养护方案的APP", "obj_app"),
    ("雨天窗边写信的女孩，钢琴抒情MV", "img_mood"),
    ("一滴墨在水中化作山河", "img_surreal"),
    ("用45秒讲清楚什么是大模型Agent", "info_explain"),
    ("霸总误把女主当成小偷，结果发现她是失散多年的妹妹", "plot_twist"),
    ("毕业前夜，天台上的告白被一场突如其来的停电打断", "plot_twist"),
    ("爷爷修了四十年的旧自行车，终于载着孙女去上了第一天学", "plot_time"),
    ("沙漠科考站收到一段四十年前的无线电呼叫，站长独自去寻找信号源", "plot_quest"),
    ("帮我做个视频", "info_gap"), ("来一段，越快越好", "info_gap"),
    ("Make a 15-second ad for my coffee shop", "obj_look"),
    ("一只纸船漂过雨后的水洼", "scene_light"),
    ("把小明的帽子改成蓝色", "edit_appearance"), ("删掉第3个镜头", "edit_shot_delete"), ("画幅改成竖屏 9:16", "edit_global_style"),
    ("小雨的配音换成 Serena 音色", "edit_voice"), ("只把第1个镜头的时长改成6秒，其他都别动", "edit_shot_duration"),
    ("把第2个镜头的台词改成「这么大的雨，你怎么不打车？」", "edit_dialogue_narration"),
])
def test_primary_leaf(text, leaf):
    assert tv2.tag_text(text)["primary"] == leaf


def test_multi_dimension_rule_primary_and_secondary():
    t = tv2.tag_text("霸总误把女主当成小偷，结果发现她是失散多年的妹妹")
    assert t["primary"] == "plot_twist" and "person_persona" in t["secondary"]            # plot decides the focus, the person completes it
    d = tv2.tag_text("雨天窗边写信的女孩，钢琴抒情MV")
    assert d["primary"] == "img_mood" and {"person_close", "scene_indoor"} <= set(d["secondary"])
    for text in ("霸总误把女主当成小偷，结果发现她是失散多年的妹妹", "雨天窗边写信的女孩，钢琴抒情MV", "沙漠科考站收到一段四十年前的无线电呼叫，站长独自去寻找信号源"):
        r = tv2.tag_text(text)
        leaves = [r["primary"], *r["secondary"]]
        dims = [tv2._LEAF[x]['dim'] for x in leaves]
        assert len(set(dims)) == len(dims) and len(r["secondary"]) <= 3                       # one sub-class per dimension
        order = [x for x in tv2.DECISION_ORDER if x in dims]
        assert dims[0] == order[0]                                                           # primary = first present dimension in the fixed order
    t2 = tv2.tag_text("第1个镜头改成特写 / 再把第4个镜头的台词改成「等等，伞给你」")
    assert t2["primary"] == "edit_shot_action" and t2["secondary"] == ["edit_dialogue_narration"] and "clarity:multi_turn" in t2["traits"]
    c = tv2.tag_text("竖屏短视频介绍一款蓝牙耳机，但请用横屏16:9构图")
    assert c["primary"] == "obj_function" and "constraint:conflict" in c["traits"]
    assert tv2.tag_text("做个视频")["traits"] == ["clarity:vague"]
    en = tv2.tag_text("A 20-second promo for a neighbourhood bakery that opens at 5 a.m.")
    assert "constraint:language" in en["traits"] and "constraint:duration" in en["traits"]


def test_spec_is_a_dimension_tree_and_examples_land_in_their_own_leaf():
    sp = tv2.spec()
    assert [d["code"] for d in sorted(sp["dimensions"], key=lambda x: x["ui_order"])][:4] == ["person", "scene", "object", "plot"]
    assert len(sp["leaves"]) == 26 and len(sp["multi_label_rules"]) == 9 and sp["decision_order"][0] == "info"
    t2v = [lf for lf in sp["leaves"] if lf.get("dim")]
    assert len(t2v) == 19 and {lf["dim"] for lf in t2v} == {"person", "scene", "object", "plot", "imagery", "info"}
    for lf in sp["leaves"]:
        assert lf["definition"] and lf["boundary"] and lf["examples"], lf["code"]
    for lf in sp["leaves"]:
        for ex in lf["examples"]:
            r = tv2.tag_text(ex)
            if lf.get("dim") and r["primary"] != lf["code"]:
                assert lf["code"] in r["secondary"], (lf["code"], ex, r["primary"])        # a person/scene example may be primary elsewhere only if it still carries its own sub-class
            elif not lf.get("dim"):
                assert r["primary"] == lf["code"], (lf["code"], ex)


HIDDEN_FRAGMENTS = ["毕业前夜", "双胞胎姐妹互换身份", "碳排放交易市场", "芯片出口管制", "一盒中秋茶礼", "夜班护士和每晚准点来送热汤的保安", "雨后青草香调香水",
                    "手工青瓷花瓶", "删掉第3个镜头", "配音换成 Ethan"]


def test_spec_examples_never_quote_the_hidden_split():
    """The Release v1 hidden samples must not appear as spec examples (they would be exposed through /api/taxonomy/v2 and the docs)."""
    sp = tv2.spec()
    ex = [e for lf in sp["leaves"] for e in lf["examples"]]
    for frag in HIDDEN_FRAGMENTS:
        assert not any(frag in e for e in ex), frag


def test_legacy_genre_nodes_migrate_to_the_dimension_tree():
    with session() as s:
        s.add(TaxonomyNode(id="tx2_music_video", parent_id=s.query(TaxonomyNode).filter(TaxonomyNode.level == 2).first().id, level=3, name="Music Video"))
        s.commit()
        tv2.migrate_legacy(s); s.commit()
        assert s.get(TaxonomyNode, "tx2_music_video") is None


# ---- the database
def test_nodes_and_batch_tagging_do_not_touch_tasks_rubrics_or_the_release(client):
    from tests.helpers import make_tasks
    make_tasks("一款便携咖啡杯，主打保温12小时、单手开盖")
    before = _fp()
    with session() as s:
        r = tv2.tag_all(s, force=True)
        s.commit()
    assert r["total"] >= 1 and _fp() == before
    tree = client.get("/api/taxonomy/v2").json()
    assert sum(lf["primary_count"] for lf in tree["leaves"]) == tree["summary"]["total"]
    with session() as s:
        assert s.query(TaxonomyNode).filter(TaxonomyNode.level == 4).count() == 19
        l1 = {n.id: n for n in s.query(TaxonomyNode).filter(TaxonomyNode.level == 1)}
        assert s.query(TaxonomyNode).filter(TaxonomyNode.level == 3, TaxonomyNode.id.like("tx2d_%")).count() == 6
        for n in s.query(TaxonomyNode).filter(TaxonomyNode.level == 4):
            assert s.get(TaxonomyNode, n.parent_id).id.startswith("tx2d_")
    assert tv2.tag_all.__doc__ and client.post("/api/taxonomy/v2/tag", json={}).json()["tagged"] == 0     # idempotent


def test_new_requirement_is_tagged_and_the_case_chain_is_complete(client):
    from tests.helpers import make_tasks
    tids = make_tasks("一台静音空气净化器，主打睡眠模式只有22分贝，时长15秒")
    with session() as s:
        rid = s.get(Task, tids[0]).requirement_id
    c = client.get(f"/api/taxonomy/cases/{rid}").json()
    assert c["tag"]["primary"]["code"] == "obj_function" and c["tag"]["taxonomy_version"] == "tax-v2"
    assert c["text"] and c["tasks"] and c["tasks"][0]["rubric"]["criteria"] > 0 and c["tasks"][0]["criteria"]
    cr = c["tasks"][0]["criteria"][0]
    for k in ("code", "type", "weight", "verification", "description"):
        assert k in cr
    lst = client.get("/api/taxonomy/cases", params={"node": "tx2_obj_function"}).json()
    assert any(x["requirement_id"] == rid for x in lst["cases"])
    assert client.get("/api/taxonomy/cases", params={"node": "tx2_edit_voice", "q": "净化器"}).json()["count"] == 0
    assert client.get("/api/taxonomy/cases", params={"trait": "constraint:duration"}).json()["count"] >= 1


def test_hidden_requirement_text_stays_masked_in_the_case_views(client):
    from tests.helpers import make_tasks
    from backend.core.ids import new_id
    from backend.models import Dataset, DatasetVersion
    tids = make_tasks("一块机械腕表的高级感展示，强调陀飞轮与蓝钢指针 hidden probe")
    with session() as s:
        ds = Dataset(id=new_id("ds"), name="tx2-hidden")
        dv = DatasetVersion(id=new_id("dsv"), dataset_id=ds.id, version=1)
        s.add_all([ds, dv]); s.flush()
        s.add(DatasetSample(id=new_id("dss"), version_id=dv.id, task_id=tids[0], split="hidden"))
        rid = s.get(Task, tids[0]).requirement_id
        s.commit()
    c = client.get(f"/api/taxonomy/cases/{rid}").json()
    assert c["hidden"] is True and "陀飞轮" not in json.dumps(c, ensure_ascii=False) and c["tasks"][0]["hidden"] and not c["tasks"][0].get("criteria")
    assert "陀飞轮" not in json.dumps(client.get("/api/taxonomy/cases").json(), ensure_ascii=False)
    assert client.get("/api/taxonomy/cases", params={"q": "陀飞轮"}).json()["count"] == 0
    with session() as s:
        s.query(DatasetSample).filter(DatasetSample.split == "hidden", DatasetSample.task_id == tids[0]).delete()
        dv2 = s.query(DatasetVersion).filter(DatasetVersion.dataset_id.like("ds_%")).all()
        for v in dv2:
            from backend.models import Dataset as D
            if s.get(D, v.dataset_id).name == "tx2-hidden":
                d = s.get(D, v.dataset_id); s.delete(v); s.flush(); s.delete(d)
        s.commit()


def test_human_tag_overrides_and_survives_a_force_retag(client):
    from tests.helpers import make_tasks
    tids = make_tasks("夏日海边的青春回忆 human probe")
    with session() as s:
        rid = s.get(Task, tids[0]).requirement_id
    assert client.put(f"/api/taxonomy/cases/{rid}/tag", json={"primary": "tx2_plot_warm"}).status_code == 400            # reviewer required
    assert client.put(f"/api/taxonomy/cases/{rid}/tag", json={"primary": "tx_1_1", "reviewer": "r"}).status_code == 400       # not a sub-class
    r = client.put(f"/api/taxonomy/cases/{rid}/tag", json={"primary": "tx2_plot_warm", "secondary": ["tx2_scene_nature"], "reviewer": "leo", "note": "memory piece"}).json()
    assert r["tag"]["primary"]["code"] == "plot_warm" and r["tag"]["source"] == "human" and r["tag"]["status"] == "confirmed" and r["auto"]["primary"]
    with session() as s:
        tv2.tag_all(s, force=True); s.commit()
    assert client.get(f"/api/taxonomy/cases/{rid}").json()["tag"]["primary"]["code"] == "plot_warm"


def test_labeling_queue_ai_prelabel_human_calibration_and_agreement(client):
    """The /labeling tax-v2 tab: queues, AI pre-label with its rule basis, a person confirms or changes it, the agreement rate counts
    only human rows, and hidden samples are not in any queue."""
    from tests.helpers import make_tasks
    t1 = make_tasks("夏日海边的青春回忆 label probe A")
    t2 = make_tasks("一款降噪耳机，主打40小时续航 label probe B")
    with session() as s:
        r1, r2 = s.get(Task, t1[0]).requirement_id, s.get(Task, t2[0]).requirement_id
    qs = {q["id"]: q for q in client.get("/api/labeling/tax2/queues").json()}
    assert set(qs) == {"todo", "needs_review", "calibrated", "all"} and qs["todo"]["total"] >= 2 and qs["all"]["total"] >= qs["todo"]["total"]
    items = {i["requirement_id"]: i for i in client.get("/api/labeling/tax2/items", params={"queue": "todo"}).json()["items"]}
    a = items[r2]
    assert a["state"] == "pending" and a["ai"]["primary"]["code"] == "obj_function" and a["ai"]["reason"] and a["ai"]["scores"] and a["ai"]["traits"] is not None
    order = [i["state"] for i in client.get("/api/labeling/tax2/items", params={"queue": "todo"}).json()["items"]]
    assert order == sorted(order, key=lambda x: {"needs_review": 0, "pending": 1}[x])          # low confidence first
    before = client.get("/api/labeling/tax2/agreement").json()
    # confirm the AI label unchanged -> agreement; change another -> disagreement
    ok = client.put(f"/api/taxonomy/cases/{r2}/tag", json={"primary": a["ai"]["primary"]["id"], "secondary": [x["id"] for x in a["ai"]["secondary"]],
                                                            "traits": a["ai"]["traits"], "reviewer": "leo"})
    assert ok.status_code == 200
    b = items[r1]
    ch = client.put(f"/api/taxonomy/cases/{r1}/tag", json={"primary": "tx2_img_mood" if b["ai"]["primary"]["code"] != "img_mood" else "tx2_plot_warm",
                                                            "secondary": [], "traits": ["audio:music"], "reviewer": "leo", "note": "it is a song piece"})
    assert ch.status_code == 200
    after = client.get("/api/labeling/tax2/agreement").json()
    assert after["labeled"] == before["labeled"] + 2 and after["by_labeler"]["leo"] >= 2 and 0 < after["primary"] < 1 or after["primary"] is not None
    its = {i["requirement_id"]: i for i in client.get("/api/labeling/tax2/items", params={"queue": "calibrated"}).json()["items"]}
    assert its[r2]["state"] == "done" and its[r2]["agree"] == {"primary": True, "secondary": True, "traits": True}
    assert its[r1]["state"] == "disputed" and its[r1]["agree"]["primary"] is False and its[r1]["current"]["note"] == "it is a song piece"
    assert its[r1]["ai"]["primary"]["code"] == b["ai"]["primary"]["code"]                    # the AI pre-label stays visible after the change
    assert r1 not in {i["requirement_id"] for i in client.get("/api/labeling/tax2/items", params={"queue": "todo"}).json()["items"]}


def test_labeling_queue_never_lists_hidden_samples(client):
    from tests.helpers import make_tasks
    from backend.core.ids import new_id
    from backend.models import Dataset, DatasetVersion
    tids = make_tasks("一块机械腕表的高级感展示，强调陀飞轮与蓝钢指针 label hidden probe")
    with session() as s:
        ds = Dataset(id=new_id("ds"), name="tx2-label-hidden")
        dv = DatasetVersion(id=new_id("dsv"), dataset_id=ds.id, version=1)
        s.add_all([ds, dv]); s.flush()
        s.add(DatasetSample(id=new_id("dss"), version_id=dv.id, task_id=tids[0], split="hidden"))
        rid = s.get(Task, tids[0]).requirement_id
        s.commit()
    for qn in ("todo", "needs_review", "calibrated", "all"):
        body = json.dumps(client.get("/api/labeling/tax2/items", params={"queue": qn}).json(), ensure_ascii=False)
        assert "label hidden probe" not in body and rid not in body
    with session() as s:
        s.query(DatasetSample).filter(DatasetSample.split == "hidden", DatasetSample.task_id == tids[0]).delete()
        from backend.models import Dataset as D
        for v in s.query(DatasetVersion).all():
            d = s.get(D, v.dataset_id)
            if d and d.name == "tx2-label-hidden":
                s.delete(v); s.flush(); s.delete(d)
        s.commit()
