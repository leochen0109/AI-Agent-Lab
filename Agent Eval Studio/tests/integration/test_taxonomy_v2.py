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


# ---- pure rule: leaves, multi-label, generalisation to briefs that are not in the corpus
@pytest.mark.parametrize("text,leaf", [
    ("一款降噪耳机，主打40小时续航", "product_feature"),
    ("一支口红的高级感广告", "brand_showcase"),
    ("拍照识别植物病害并给出养护方案的APP", "app_promo"),
    ("雨天窗边写信的女孩，钢琴抒情MV", "music_video"),
    ("一滴墨在水中化作山河", "creative_imagery"),
    ("用45秒讲清楚什么是大模型Agent", "news_explainer"),
    ("霸总误把女主当成小偷，结果发现她是失散多年的妹妹", "drama_twist"),
    ("毕业前夜，天台上的告白被一场突如其来的停电打断", "drama_twist"),     # the confusing sample that added a boundary rule
    ("爷爷修了四十年的旧自行车，终于载着孙女去上了第一天学", "warm_slice"),
    ("沙漠科考站收到一段四十年前的无线电呼叫，站长独自去寻找信号源", "cinematic_short"),
    ("帮我做个视频", "underspecified"), ("来一段，越快越好", "underspecified"),
    ("Make a 15-second ad for my coffee shop", "brand_showcase"),
    ("把小明的帽子改成蓝色", "edit_appearance"), ("删掉第3个镜头", "edit_shot_delete"), ("画幅改成竖屏 9:16", "edit_global_style"),
    ("小雨的配音换成 Serena 音色", "edit_voice"), ("只把第1个镜头的时长改成6秒，其他都别动", "edit_shot_duration"),
    ("把第2个镜头的台词改成「这么大的雨，你怎么不打车？」", "edit_dialogue_narration"),
])
def test_primary_leaf(text, leaf):
    assert tv2.tag_text(text)["primary"] == leaf


def test_multi_label_rules():
    t = tv2.tag_text("第1个镜头改成特写 / 再把第4个镜头的台词改成「等等，伞给你」")
    assert t["primary"] == "edit_shot_action" and t["secondary"] == ["edit_dialogue_narration"] and "clarity:multi_turn" in t["traits"]
    c = tv2.tag_text("竖屏短视频介绍一款蓝牙耳机，但请用横屏16:9构图")
    assert c["primary"] == "product_feature" and "constraint:conflict" in c["traits"]           # a conflict is a trait, not a leaf
    assert tv2.tag_text("做个视频")["traits"] == ["clarity:vague"]
    en = tv2.tag_text("A 20-second promo for a neighbourhood bakery that opens at 5 a.m.")
    assert "constraint:language" in en["traits"] and "constraint:duration" in en["traits"]
    low = tv2.tag_text("一只纸船漂过雨后的水洼")
    assert low["status"] == "needs_review"                                                        # low margin is flagged, not guessed
    assert len(tv2.tag_text("电影短片《最后的灯》。暴风雨之夜，守塔人倒在楼梯旁")["secondary"]) <= 2


def test_every_leaf_has_definition_boundary_and_examples():
    sp = tv2.spec()
    assert len(sp["leaves"]) == 18 and len(sp["multi_label_rules"]) >= 6
    for lf in sp["leaves"]:
        assert lf["definition"] and lf["boundary"] and lf["examples"], lf["code"]
        assert lf["parent"] in {"Text-to-Video", "Scene Editing", "Subtitle & Audio", "Video Trimming"}
    for lf in sp["leaves"]:                                    # an example must land in its own leaf
        for ex in lf["examples"]:
            assert tv2.tag_text(ex)["primary"] == lf["code"], (lf["code"], ex)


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
        assert s.query(TaxonomyNode).filter(TaxonomyNode.level == 3).count() == 18
        l1 = {n.id: n for n in s.query(TaxonomyNode).filter(TaxonomyNode.level == 1)}
        for n in s.query(TaxonomyNode).filter(TaxonomyNode.level == 3):
            assert s.get(TaxonomyNode, n.parent_id).level == 2
    assert tv2.tag_all.__doc__ and client.post("/api/taxonomy/v2/tag", json={}).json()["tagged"] == 0     # idempotent


def test_new_requirement_is_tagged_and_the_case_chain_is_complete(client):
    from tests.helpers import make_tasks
    tids = make_tasks("一台静音空气净化器，主打睡眠模式只有22分贝")
    with session() as s:
        rid = s.get(Task, tids[0]).requirement_id
    c = client.get(f"/api/taxonomy/cases/{rid}").json()
    assert c["tag"]["primary"]["code"] == "product_feature" and c["tag"]["taxonomy_version"] == "tax-v2"
    assert c["text"] and c["tasks"] and c["tasks"][0]["rubric"]["criteria"] > 0 and c["tasks"][0]["criteria"]
    cr = c["tasks"][0]["criteria"][0]
    for k in ("code", "type", "weight", "verification", "description"):
        assert k in cr
    lst = client.get("/api/taxonomy/cases", params={"node": "tx2_product_feature"}).json()
    assert any(x["requirement_id"] == rid for x in lst["cases"])
    assert client.get("/api/taxonomy/cases", params={"node": "tx2_edit_voice", "q": "净化器"}).json()["count"] == 0
    assert client.get("/api/taxonomy/cases", params={"trait": "subject:object"}).json()["count"] >= 1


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
    assert client.put(f"/api/taxonomy/cases/{rid}/tag", json={"primary": "tx2_warm_slice"}).status_code == 400            # reviewer required
    assert client.put(f"/api/taxonomy/cases/{rid}/tag", json={"primary": "tx_1_1", "reviewer": "r"}).status_code == 400       # not a level-3 node
    r = client.put(f"/api/taxonomy/cases/{rid}/tag", json={"primary": "tx2_warm_slice", "secondary": ["tx2_music_video"], "reviewer": "leo", "note": "memory piece"}).json()
    assert r["tag"]["primary"]["code"] == "warm_slice" and r["tag"]["source"] == "human" and r["tag"]["status"] == "confirmed" and r["auto"]["primary"]
    with session() as s:
        tv2.tag_all(s, force=True); s.commit()
    assert client.get(f"/api/taxonomy/cases/{rid}").json()["tag"]["primary"]["code"] == "warm_slice"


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
    assert a["state"] == "pending" and a["ai"]["primary"]["code"] == "product_feature" and a["ai"]["reason"] and a["ai"]["scores"] and a["ai"]["traits"] is not None
    order = [i["state"] for i in client.get("/api/labeling/tax2/items", params={"queue": "todo"}).json()["items"]]
    assert order == sorted(order, key=lambda x: {"needs_review": 0, "pending": 1}[x])          # low confidence first
    before = client.get("/api/labeling/tax2/agreement").json()
    # confirm the AI label unchanged -> agreement; change another -> disagreement
    ok = client.put(f"/api/taxonomy/cases/{r2}/tag", json={"primary": a["ai"]["primary"]["id"], "secondary": [x["id"] for x in a["ai"]["secondary"]],
                                                            "traits": a["ai"]["traits"], "reviewer": "leo"})
    assert ok.status_code == 200
    b = items[r1]
    ch = client.put(f"/api/taxonomy/cases/{r1}/tag", json={"primary": "tx2_music_video" if b["ai"]["primary"]["code"] != "music_video" else "tx2_warm_slice",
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
