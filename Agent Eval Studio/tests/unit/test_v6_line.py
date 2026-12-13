"""V6 Rev 4 data line (产品优化方案 B1-B4): taxonomy Skill, rubric by category, import + funnel + AI review + gate,
formal version, Harbor export and validation. Offline: no model call; a 6 s film is made with ffmpeg."""
import json
import subprocess

import pytest
from sqlalchemy import select

from backend import skills
from backend.core import media
from backend.core.db import session
from backend.models import Execution, Requirement, Task
from backend.services import v6harbor, v6line as L

tx = skills.taxonomy


def test_classify_main_and_secondary_with_reason():
    k = tx.classify("一款便携咖啡杯，主打保温12小时、单手开盖")
    assert k["main_dim"] == "object" and k["main_sub"] == "ob_product" and k["status"] == "auto" and "命中" in k["reason"]
    k = tx.classify("外卖小哥送错了订单，结果却意外撮合了一对冷战三年的老夫妻")
    assert k["main_dim"] == "plot" and k["secondary"]
    assert tx.classify("删掉第3个镜头")["kind"] == "edit"
    assert tx.classify("做个视频")["status"] == "needs_review"


def test_rubric_focus_follows_the_main_category_and_sums_to_100():
    obj = skills.rubric.build("一款便携咖啡杯，主打保温12小时", "object", "ob_product", [], tx.dim_name, tx.sub)
    plot = skills.rubric.build("外卖小哥送错了订单，结果撮合了老夫妻", "plot", "pl_twist", ["ch_relation"], tx.dim_name, tx.sub)
    for rows in (obj, plot):
        assert round(sum(r["weight"] for r in rows), 1) == 100
        assert all(r["rationale"] and r["weight_source"] and len(r["code"]) <= 8 for r in rows)
        assert any(r["evaluation_scope"] == "film" and r["weight"] > 0 for r in rows)
    assert {"S-LOOK", "S-SELL"} <= {r["code"] for r in obj} and "S-ARC" not in {r["code"] for r in obj}
    assert {"S-ARC", "S-TURN"} <= {r["code"] for r in plot} and "S-LOOK" not in {r["code"] for r in plot}
    assert any(r["code"] == "H-NUM1" and "12小时" in r["description"] for r in obj)          # the explicit constraint is hard
    main = [r for r in plot if r["group"].startswith("主类别")]
    assert sum(r["weight"] for r in main) > 50                                                # the main category weighs most


def _film(path, seconds=6):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size=320x180:rate=25:duration={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(path)], check=True, capture_output=True)


@pytest.fixture
def va_project(tmp_path, monkeypatch):
    root = tmp_path / "projects"
    d = root / "p-test-1"
    _film(d / "render" / "final.mp4")
    shots = [{"id": "S01", "segment": "G01", "offset": 0, "duration": 3, "action": "老板把擀面杖拍在案板上", "dialogue": "不拍！",
              "speaker": "老张", "characters": ["老张"], "shot_size": "全景"},
             {"id": "S02", "segment": "G01", "offset": 3, "duration": 3, "action": "儿子举着手机后退一步", "characters": ["小张"], "shot_size": "近景"}]
    p = {"id": "p-test-1", "title": "测试面馆", "brief": "6 秒横屏 16:9：面馆老板固执拒绝拍短视频，结果儿子偷偷拍火了，父子冲突", "created_at": 1.0,
         "updated_at": 2.0, "settings": {"pipeline": "native", "aspect": "16:9", "target_duration": 6},
         "segments": [{"id": "G01", "scene": "面馆", "duration": 6, "shot_ids": ["S01", "S02"], "prompt": "第1个镜头[0-3秒] 全景：老板拍案板"}],
         "shots": shots, "script": {"title": "测试面馆", "scenes": [{"id": "sc1"}]},
         "output": {"video": "render/final.mp4", "duration": 6.0, "resolution": "320x180"},
         "cost": {"spent_cny": 4.5, "runs": [{"started_at": 10.0, "ended_at": 70.0}]}, "llm_usage": {}}
    (d / "project.json").write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
    (d / "traces").mkdir()
    (d / "traces" / "1_0001_segments.json").write_text(json.dumps({"stage": "segments", "ts": 11, "model": "qwen4-max", "validation": []}), encoding="utf-8")
    (d / "traces" / "1_0002_video_call.json").write_text(json.dumps({"stage": "video_call", "ts": 12, "segment": "G01", "real": True,
                                                                      "duration": 6, "refs": [], "has_audio": True, "prompt": "x"}), encoding="utf-8")
    (d / "traces" / "1_0003_tool.json").write_text(json.dumps({"stage": "tool", "ts": 13, "name": "assemble_film", "arguments": {},
                                                                "result": {"ok": True}, "elapsed": 2}), encoding="utf-8")
    monkeypatch.setenv("LDPS_VA_PROJECTS_DIR", str(root))
    return "p-test-1"


def test_import_label_review_gate_version_and_harbor(va_project, tmp_path):
    with session() as s:
        r = L.import_project(s, va_project)
        e = s.get(Execution, r["execution_id"])
        assert e.media_mode == "real" and e.context == "v6" and L._v6(e)["label_status"] == "pending"
        t = s.get(Task, e.task_id)
        assert t.status == "published" and s.get(Requirement, t.requirement_id).source == "real"
        assert L.gate(s, e)["ok"] is False                                      # not labelled yet
        assert L.import_project(s, va_project)["existing"] is True               # never imported twice
        exe_id = e.id
    with session() as s:
        e = s.get(Execution, exe_id)
        out = L.label(s, e, "off")
        a = out["annotation"]
        d = L.execution_detail(s, exe_id)
        l1 = {x["code"]: x for x in d["annotation"]["results"] if x["layer"] == 1}
        assert l1["H-PLAY"]["verdict"] == "pass" and l1["H-AUDIO"]["verdict"] == "pass" and l1["H-ASPECT"]["verdict"] == "pass"
        for x in d["annotation"]["results"]:                                     # four elements on every item
            assert x["verdict"] in ("pass", "fail", "uncertain") and x["reason"] and 0 <= x["confidence"] <= 1
            assert x["verdict"] == "pass" or x["failure_stage"] or x["verdict"] == "uncertain"
        assert a["needs_review"] and out["review"]                                # offline film items are uncertain -> AI review
        assert d["review"]["reviewer"].startswith("AI 复核") and d["review"]["reason"]
        assert L._v6(e)["label_status"] == "reviewed" and L.gate(s, e)["ok"]
    with session() as s:
        L.create_demo_samples(s)
    with session() as s:
        b = L.build_version(s)
        assert b["created"] and b["included"] == [exe_id]
        assert all("演示数据" in x["reason"] for x in b["blocked"])              # demo samples never enter a formal version
    with session() as s:
        files, manifest = v6harbor.export(s)
        rep = v6harbor.validate(files)
        assert rep["ok"], rep["checks"]
        task = next(x for x in manifest["tasks"] if x["execution_id"] == exe_id)
        tid = task["task_id"]
        result = json.loads(files[f"trajectories/{exe_id}.jsonl"].splitlines()[-1])
        annotation = json.loads(files[f"{tid}/tests/annotation.json"])
        assert annotation == result["annotation"]
        assert annotation["id"] == a["annotation_id"] and annotation["review"]["id"] == out["review"]["review_id"]
        items = annotation["results"]
        assert all("evidence" in x and x["reason"] and x["verdict"] for x in items)
        expected = sum(x["weight"]*x["score"] for x in items) / sum(x["weight"] for x in items)
        if any(x["type"]=="hard" and x["verdict"]!="pass" for x in items):
            expected = 0
        assert result["reward"] == pytest.approx(expected)
        assert task["reward"] == result["reward"] == out["review"]["reward"]
        assert any(c["check"]=="Mock 运行" and c["reward"]==result["reward"] for c in rep["checks"])
        assert result["scoring_version"] == L.SCORING_V6
        assert result["score"] == round(expected*100, 1)
        # Execute the exported verifier, including the binding to the original film.
        import runpy
        import shutil
        for name in ("annotation.json", "rubric.json", "test_outputs.py"):
            (tmp_path/name).write_text(files[f"{tid}/tests/{name}"], "utf8")
        film = tmp_path/"film.mp4"
        shutil.copyfile(L.film_path(s.get(Execution,exe_id)), film)
        verify = runpy.run_path(str(tmp_path/"test_outputs.py"))["verify"]

        def probe(path):
            info = media.probe(path)
            streams = [{"codec_type":"video", "width":info["width"], "height":info["height"]}]
            if info["has_audio"]:
                streams.append({"codec_type":"audio"})
            return {"streams":streams, "format":{"duration":info["duration_s"]}}

        assert verify(tmp_path, tmp_path, probe) == pytest.approx(expected)
        with film.open("ab") as stream:
            stream.write(b"different film")
        assert verify(tmp_path, tmp_path, probe) == 0
        corrupted = dict(files)
        annotation["results"].pop()
        corrupted[f"{tid}/tests/annotation.json"] = json.dumps(annotation)
        assert not v6harbor.validate(corrupted)["ok"]
        st = v6harbor.four_steps(s)
        assert [x["data_kind"] for x in st["steps"]] == ["真实数据", "真实数据", "演示数据", "演示数据"]
        assert L.attribution(s)["真实数据"] is not None


def test_coverage_gaps_and_derived_drafts_are_not_duplicates():
    with session() as s:
        cov = L.coverage(s)
        assert len(cov["rows"]) == 56 and cov["gaps"] and len(cov["dims"]) == 10           # tax-video-v1: 10 domains, 56 leaves
        sid = cov["gaps"][0]["id"]
        r = L.derive(s, sid, 3, "off")
        assert len(r["drafts"]) == 3 and all(d["status"] == "draft" and d["main_sub"] == sid for d in r["drafts"])
        texts = [d["prompt"] for d in r["drafts"]]
        assert all(tx.jaccard(a, b) < tx.DUP_JACCARD for i, a in enumerate(texts) for b in texts[i + 1:])
        ids = [d["id"] for d in r["drafts"]]
        assert sorted(L.confirm_drafts(s, ids)["published"]) == sorted(ids)
        assert s.get(Task, ids[0]).status == "published"
        can_run = {x["id"]:x for x in L.runnable(s)}
        assert all(can_run[i]["priority"] == 0 and not can_run[i]["has_real"] for i in ids)


def test_rubric_view_and_api_routes():
    from fastapi.testclient import TestClient
    from backend.main import app
    c = TestClient(app)
    with session() as s:
        t = s.scalar(select(Task).where(Task.status == "published", Task.domain_id == "video_agent"))
        tid = t.id
    v = c.get(f"/api/line/b2/rubric/{tid}").json()
    assert v["rubric"]["generator"] in ("rubric-cat-v6", "rubric-video-v2") and v["total"] == 100 and len(v["steps"]) == 4
    v2 = c.post(f"/api/line/b2/rubric/{tid}/regenerate", json={}).json()
    assert v2["rubric"]["version"] == v["rubric"]["version"] + 1                 # versions only ever added
    assert v2["rubric"]["generator"] == "rubric-video-v2"                          # a new rubric always comes from the video taxonomy
    assert c.get("/api/line/overview").status_code == 200
    assert {x["name"] for x in c.get("/api/line/skills").json()["skills"]} == {"video_taxonomy", "taxonomy", "rubric", "annotation", "review_arbiter"}
    assert c.get("/api/line/demo-evidence").status_code == 200
    assert c.get("/api/line/b1/induce").json()["dimensions"]


def test_an_excluded_film_stays_out_of_new_versions_and_offline_labels_are_not_model_labels(va_project):
    """2026-12-12 (Leo): films with missing anchor pictures were rerun; the old ones leave the formal dataset."""
    with session() as s:
        e = s.get(Execution, L.import_project(s, va_project)["execution_id"])
        L.label(s, e, "off")
        assert L.gate(s, e)["ok"] and not L.model_labelled(s, e)
        exe_id = e.id
    with session() as s:
        r = L.exclude_project(s, va_project, "主体设定图缺失，已重跑替换")
        assert r["executions"] == [exe_id] and L.excluded_map()[va_project].startswith("主体")
    with session() as s:
        e = s.get(Execution, exe_id)
        g = L.gate(s, e)
        assert not g["ok"] and g["reason"].startswith("已排除")
        assert next(x for x in L.executions(s) if x["id"] == exe_id)["excluded"]
        b = L.build_version(s)
        assert not b["created"] and any(x["execution_id"] == exe_id and "已排除" in x["reason"] for x in b["blocked"])


# ---------------------------------------------------------------- V6.1 video taxonomy (3DCodeFactory structure)
vt = skills.video_taxonomy


def test_video_taxonomy_keeps_the_3dcodefactory_structure_and_names_everything_in_chinese():
    d = vt.load()
    assert len(d["domains"]) == 10 and len(d["leaves"]) == 56 and d["source"]["commit"].startswith("a4e50136")
    per = {x["id"]: sum(1 for l in d["leaves"] if l["domain"] == x["id"]) for x in d["domains"]}
    assert list(per.values()) == [8, 7, 5, 8, 9, 4, 5, 4, 3, 3]                    # Table S1 of the paper
    assert all(l["id"].startswith(l["domain"] + "L") and len(l["seeds"]) >= 3 and l["cues"] for l in d["leaves"])
    assert all(not any(c.isascii() and c.isalpha() for c in x["name"]) for x in d["domains"] + d["leaves"])
    assert set(d["forms"]) == {"plot", "info", "promo", "mv", "doc"}


def test_video_taxonomy_maps_a_brief_to_leaves_and_a_form():
    k = vt.classify("一款便携保温咖啡杯，保温 12 小时、单手开盖，通勤族早高峰的种草短视频。")
    assert vt.leaf_label(k["main_sub"]) == "日常物品·厨具" and k["form"] == "promo" and vt.legacy_dim(k) == "object"
    k = vt.classify("50 秒竖屏：一只橘猫偷偷把主人的拖鞋一只只藏进纸箱，主人回家后的反应要有反转")
    assert vt.leaf_label(k["main_sub"]) == "自然·动物" and k["form"] == "plot"
    k = vt.classify("渡船船工摆渡了四十年的最后一天，渡船靠岸")
    assert vt.sub(k["main_sub"])["dim"] == "D08" and vt.legacy_dim(k) is None          # no tax-v6 counterpart
    assert vt.classify("删掉第3个镜头")["kind"] == "edit"
    m = vt.from_model({"main_leaf": "D06L01", "leaves": ["D09L01", "X99", "D06L01"], "form": "info", "confidence": 0.9, "reason": "快讯"}, "x")
    assert m["main_sub"] == "D06L01" and m["secondary"] == ["D09L01"] and m["source"] == "model"
    assert vt.from_model({"main_leaf": "nope"}, "一只橘猫")["source"] == "rule"


def test_rubric_video_v1_follows_form_and_domains_and_sums_to_100():
    k = vt.classify("渡船船工摆渡了四十年的最后一天，结果在渡船上遇到了当年的恋人")
    rows = skills.rubric.build_video("渡船船工摆渡了四十年的最后一天", k, vt)
    codes = {r["code"] for r in rows}
    assert round(sum(r["weight"] for r in rows), 1) == 100 and all(len(r["code"]) <= 8 for r in rows)
    assert {"S-ARC", "S-TURN", "S-VEH"} <= codes and all(r["rationale"] and r["weight_source"] for r in rows)


def _old_rubric(s, t, main_dim, main_sub):
    from backend.models import Rubric, RubricCriterion
    from backend.core.ids import new_id
    rows = skills.rubric.build(t.prompt, main_dim, main_sub, [], skills.taxonomy.dim_name, skills.taxonomy.sub)
    from sqlalchemy import func
    v = (s.scalar(select(func.max(Rubric.version)).where(Rubric.task_id == t.id)) or 0) + 1
    rb = Rubric(id=new_id("rub"), task_id=t.id, version=v, status="approved", generator="rubric-cat-v6", total_weight=100.0,
                note=json.dumps({"main_dim": main_dim, "main_sub": main_sub}))
    s.add(rb)
    s.flush()
    for r in rows:
        s.add(RubricCriterion(id=new_id("crit"), rubric_id=rb.id, code=r["code"], dimension=r["dimension"], description=r["description"],
                              expected=r["group"], verification=r["verification"], weight=r["weight"], type=r["type"],
                              evaluation_scope=r["evaluation_scope"], rationale=r["rationale"], weight_source=r["weight_source"]))
    s.flush()
    return rb


def test_reconcile_keeps_matching_rubrics_and_regenerates_conflicting_or_unmatched_ones(va_project):
    with session() as s:
        e = s.get(Execution, L.import_project(s, va_project)["execution_id"])      # 面馆父子冲突：剧情
        t = s.get(Task, e.task_id)
        L.set_task_category(t, vt.classify(t.prompt))
        keep_rb = _old_rubric(s, t, "plot", "pl_conflict")
        L._set_v6(e, rubric_id=keep_rb.id, label_status="reviewed")
        boat = L._task(s, L._requirement(s, "渡船船工摆渡了四十年的最后一天", "expert", "expert"), "渡船船工摆渡了四十年的最后一天",
                       status="published", method="expert", source="expert", cat=L._slim(vt.classify("渡船船工摆渡了四十年的最后一天")))
        _old_rubric(s, boat, "character", "ch_lead")
        r = L.reconcile(s)
        kinds = {x["task_id"]: x["kind"] for x in r["rebuilt"]}
        assert kinds.get(boat.id) == "无法对照" and t.id not in kinds
        assert L.rubric_of(s, boat).generator == "rubric-video-v2" and L.rubric_of(s, t).generator == "rubric-cat-v6"
        assert L._v6(e)["label_status"] == "reviewed"                                    # a matching rubric keeps its labels


def test_a_conflicting_rubric_sends_its_film_back_to_labelling(va_project):
    with session() as s:
        e = s.get(Execution, L.import_project(s, va_project)["execution_id"])
        t = s.get(Task, e.task_id)
        L.set_task_category(t, vt.classify(t.prompt))
        rb = _old_rubric(s, t, "object", "ob_product")                                  # a product rubric on a family drama
        L._set_v6(e, rubric_id=rb.id, label_status="reviewed")
        r = L.reconcile(s)
        x = next(x for x in r["rebuilt"] if x["task_id"] == t.id)
        assert x["kind"] == "冲突" and x["relabel"][0]["execution_id"] == e.id
        assert L._v6(e)["label_status"] == "pending" and L._v6(e)["rubric_id"] == x["new_rubric"]
        out = L.label(s, e, "off")
        assert out["annotation"]["score"] is not None


def test_retag_tree_and_titles(va_project):
    from fastapi.testclient import TestClient
    from backend.main import app
    with session() as s:
        L.import_project(s, va_project)
        r = L.retag_all(s, "off")
        assert r["tasks"] > 0 and r["requests"] > 0
    tree = TestClient(app).get("/api/line/taxonomy/tree").json()
    assert tree["version"] == "tax-video-v1" and tree["totals"]["leaves"] == 56 and len(tree["domains"]) == 10
    assert tree["source"]["name"] == "3DCodeFactory" and tree["tasks"]
    assert all({"main", "tagged", "films", "samples"} <= set(x) for d in tree["domains"] for x in d["leaves"])
    assert L.film_title({"title": "60 秒竖屏（9", "script": {"title": "三十层光"}}) == "三十层光"
    assert L.film_title({"title": "第七晚"}) == "第七晚"
    assert L.film_title({"title": "60 秒竖屏（9", "brief": "60 秒竖屏（9:16）产品种草短视频：一款折叠电动滑板车。核心卖点"}) == "一款折叠电动滑板车"
    assert L.film_title({"title": "60 秒横屏短片《开湖的", "brief": "60 秒横屏短片《开湖的那一天》：牧人"}) == "开湖的那一天"


def test_model_tag_answers_are_read_as_a_list_or_under_items():
    assert L._tag_rows([{"i": 3, "main_leaf": "D06L01"}])[3]["main_leaf"] == "D06L01"           # the numbers the model gave win
    assert L._tag_rows({"items": [{"i": 1, "main_leaf": "D06L01"}]})[1]["main_leaf"] == "D06L01"
    assert L._tag_rows([{"main_leaf": "D06L01"}, {"main_leaf": "D03L01"}])[2]["main_leaf"] == "D03L01"
    assert L._tag_rows("oops") == {}


def test_a_video_rubric_made_from_an_older_category_is_made_again(va_project):
    with session() as s:
        e = s.get(Execution, L.import_project(s, va_project)["execution_id"])
        t = s.get(Task, e.task_id)
        L.set_task_category(t, vt.classify(t.prompt))
        rb = L.build_rubric(s, t)
        L._set_v6(e, rubric_id=rb.id, label_status="reviewed")
        assert L.compare_rubric(s, t)["keep"]
        L.set_task_category(t, {**vt.classify(t.prompt), "main_sub": "D08L03", "form": "doc"})   # the model tagged it differently
        c = L.compare_rubric(s, t)
        assert not c["keep"] and c["kind"] == "分类更新"
        r = L.reconcile(s)
        assert any(x["task_id"] == t.id for x in r["rebuilt"]) and L._v6(e)["label_status"] == "pending"
        assert L.compare_rubric(s, t)["keep"]


# ---------------------------------------------------------------- V6.2 (Spec 11): /tasks/ fixes
def test_display_title_reads_like_a_name():
    T = lambda title, prompt: L.display_title(Task(title=title, prompt=prompt))
    assert T("[需求] pg:43d2001252：做一个15秒的暖心短片：雨后窗台，一只橘猫", "做一个15秒的暖心短片：雨后窗台，一只橘猫") == "雨后窗台，一只橘猫"
    assert T("[需求] rel_nw：台风橙色预警快讯：路径、影响范围", "台风橙色预警快讯：路径、影响范围") == "台风橙色预警快讯：路径、影响范围"
    assert T("60秒纪实短片《六点的菜", "60 秒横屏：清晨六点的菜市场") == "六点的菜…"
    assert T("60秒横屏短片《悔棋》（", "60 秒横屏：棋社里两个老人") == "悔棋"
    assert T("60秒横屏短片", "60 秒横屏：暴雨夜，店主们把沙袋搬到老人门口。对白为主") == "暴雨夜，店主们把沙袋搬到老人门口"
    assert T("《最后的灯》 · real request", "电影短片《最后的灯》。暴风雨之夜") == "最后的灯"
    assert T("第七晚", "45 秒横屏短片：雨夜，便利店") == "第七晚"


def test_corpus_lists_a_repeated_request_once_and_reading_tags_writes_nothing():
    from backend.models import RequirementTag
    with session() as s:
        text = "测试用重复需求：一只白鹭飞过稻田，30 秒横屏"
        for _ in range(2):
            s.add(Requirement(id=L.new_id("req"), domain_id="video_agent", text=text, source="expert", origin="seed", language="zh"))
        s.flush()
        c = L.corpus(s)
        assert sum(1 for i in c["items"] if i["text"] == text) == 1 and c["duplicates"] >= 1
        before = s.scalar(select(L.func.count()).select_from(RequirementTag))
        tg = L.stored_tags(s)
        assert s.scalar(select(L.func.count()).select_from(RequirementTag)) == before          # step 3 is read only
        assert len(tg["items"]) == c["create"]
        ind = L.induce(s)                                                                      # step 2 sums the step-3 tags
        assert ind["requests_used"] == len(tg["items"])
        assert sum(d["main"] for d in ind["dimensions"]) == sum(1 for i in tg["items"] if i["main_sub"])


def test_task_list_and_detail_api(va_project):
    from fastapi.testclient import TestClient
    from backend.main import app
    with session() as s:
        L.import_project(s, va_project)
    c = TestClient(app)
    d = c.get("/api/line/tasks").json()
    assert d["tasks"] and len(d["domains"]) == 10 and d["taxonomy_version"] == "tax-video-v1"
    assert all(t["main"] and t["main_zh"] and t["title"] and not t["title"].startswith("[需求]") for t in d["tasks"])
    real = next(t for t in d["tasks"] if t["runs"])
    det = c.get(f"/api/line/tasks/{real['id']}").json()
    assert det["id"] == real["id"] and det["runs"] and det["runs"][0]["task_id"] == real["id"]
    assert det["rubric"] is None or det["rubric"]["criteria"] == det["rubric"]["hard"] + det["rubric"]["soft"]
    assert c.get("/api/line/tasks/task_nope").status_code == 404
    assert c.get("/api/line/b1/tags").json()["items"]


def test_the_film_url_a_run_gives_actually_serves_the_film(va_project):
    """V6.2: execution and labelling pages play the film from the run's film_url (it pointed at a route that did not exist)."""
    from fastapi.testclient import TestClient
    from backend.main import app
    with session() as s:
        exe = L.import_project(s, va_project)["execution_id"]
    c = TestClient(app)
    url = c.get(f"/api/line/runs/{exe}").json()["film_url"]
    assert url.startswith("/api/line/film/")
    r = c.get(url)
    assert r.status_code == 200 and r.headers["content-type"] == "video/mp4" and len(r.content) > 1000


def test_a_rubric_reason_with_the_same_category_on_both_sides_reads_sensibly():
    old = "分类更新：评分标准生成时的分类（室内场景·服务场所，剧情）与现在的分类（室内场景·服务场所，剧情）不同"
    assert "其他叶子涉及的域有变化" in L.readable_why(old)
    other = "分类更新：评分标准生成时的分类（日常物品·办公用品，剧情）与现在的分类（角色·人类，剧情）不同"
    assert L.readable_why(other) == other


def test_v63_parser_and_slices():
    good = L.ank.res("H-NUM1","pass","12 公斤",stage="",evidence=["00:01"])
    bad = L.ank.res("H-NUM1","fail","未出现",stage="剧本")
    for raw in ([good], {"items":[good]}, {"results":[good]}):
        assert L._items(raw)==[good]
    assert not L._items(None) and not L._items([])
    assert L.ank.merge_slices("H-NUM1",[bad,good],"any")["evidence"]==["00:01"]
    assert L.ank.merge_slices("H-NUM1",[good,bad],"all")["verdict"]=="fail"


def test_v63_refs():
    p = {"shots":[{"id":"S03","end_state":"看见拖鞋"}],"anchors":[{"name":"拖鞋","id":"prop"}],
         "segments":[{"id":"G01","shot_ids":["S03"],"refs":["prop"],"duration":7}]}
    item = dict(verdict="fail",reason="拖鞋变色",evidence=["00:06"],failure_owner="model")
    L.attribute_refs(p,item)
    assert item["failure_owner"]=="model"
    p["segments"][0]["sent_refs"]=[]
    L.attribute_refs(p,item)
    assert item["failure_owner"]=="agent" and "G01" in item["reason"]


def test_v63_candidate_filters_and_review(va_project,monkeypatch):
    import shutil
    root=L.va_projects_dir()
    for name,patch in [("mock",{"media_mode":"mock"}),("excluded",{}),("hidden",{"split":"hidden"}),("none",{"output":{}}),("new",{})]:
        shutil.copytree(root/va_project,root/name)
        f=root/name/"project.json"
        f.write_text(json.dumps({**json.loads(f.read_text("utf8")),"id":name,**patch}),encoding="utf8")
    monkeypatch.setattr(L,"excluded_map",lambda:{"excluded":"excluded",va_project:"old"})
    with session() as s:
        assert [r["id"] for r in L.candidates(s)]==["new"]
        r=L.import_project(s,"new")
        e=s.get(Execution,r["execution_id"])
        assert L._v6(e)["label_status"]=="pending" and r["rubric_id"] and not L.candidates(s)
        monkeypatch.setattr(L,"models_on",lambda *a:True)
        rows=L.rubric_rows(s,s.get(L.Rubric,r["rubric_id"]))
        reply=[{"code":row["code"],"verdict":"pass","reason":"可见"} for row in rows]
        monkeypatch.setattr(L.llm,"chat_json",lambda *a,**kw:reply)
        monkeypatch.setattr(L,"_omni_call",lambda *a:reply)
        L.annotate(s,e)
        assert all(x["verdict"]=="pass" for x in L.execution_detail(s,e.id)["annotation"]["results"] if x["layer"]==2)
        monkeypatch.setattr(L.llm,"chat_json",lambda *a,**kw:1/0)
        L.arbitrate(s,e)
        review=L.execution_detail(s,e.id)["review"]
        assert review["source"]=="offline" and "zero" in review["fallback_reason"]
        monkeypatch.setattr(L.llm,"chat_json",lambda *a,**kw:[{"decision":"accept","final_verdict":"pass"}])
        assert L.arbitrate(s,e)["source"]==L.TEXT_MODEL
        original=s.get(L.Annotation,L._v6(e)["annotation_id"])
        monkeypatch.setattr(L.llm,"chat_json",lambda *a,**kw:pytest.fail("text called twice"))
        monkeypatch.setattr(L,"_omni_call",lambda *a:pytest.fail("valid slice called twice"))
        L.annotate(s,e,reuse=original)
        original.stage_verdicts["calls"][-1]["error"]="bad JSON"
        retried=[]
        monkeypatch.setattr(L,"_omni_call",lambda *a:retried.append(1) or reply)
        L.annotate(s,e,reuse=original)
        assert retried==[1]
        s.rollback()


def test_v63_recover_and_mask(va_project, monkeypatch):
    monkeypatch.setattr(L,"excluded_map",lambda:{})
    from backend.services import labeling
    from backend.core.ids import new_id
    with session() as s:
        run=L.PosttrainRecord(id=new_id("ptr"),kind="v6_real_run",ref="t",data={"status":"running"})
        s.add(run)
        s.flush()
        L.recover_runs(s)
        assert run.data["status"]=="interrupted" and "候选" in run.data["error"]
        item=L.import_project(s,va_project)
        e=s.get(Execution,item["execution_id"])
        L._set_v6(e,excluded=None)
        L.label(s,e,"off")
        x=L.build_version(s,source_splits={e.id:"hidden"})
        assert v6harbor.four_steps(s,x["version_id"])["steps"][0]["rows"] == []
        sample=L.versions(s)[0]["samples"][0]
        assert sample["id"].startswith("***") and "labels" not in sample and "task" not in sample
        assert not any(r["id"]==e.task_id for r in L.runnable(s))
        labeling.ensure_default_queues(s)
        assert s.get(labeling.LabelQueue, "v6-task-"+x["version_id"]).filter["dataset_version_id"]==x["version_id"]
        s.rollback()


def test_unit_examples():
    from pathlib import Path
    examples = next(d/"Shared/claim_examples.json" for d in Path(__file__).resolve().parents if (d/"Shared/claim_examples.json").exists())
    for brief, expected in json.loads(examples.read_text("utf8")):
        assert [desc.split("「")[1].split("」")[0] for key,desc in L.rbk._claims(brief) if key=="NUM"]==expected


def test_review_requires_one_film_decision():
    final = {"decision":"accept","final_verdict":"fail"}
    assert L.review_decision({"results":[{"decision":"overturn"},final]})==final
    assert L.review_decision({"summary":final})==final
    with pytest.raises(ValueError):
        L.review_decision([final, {**final,"final_verdict":"pass"}])


def test_change_array_uses_existing_weights_and_hard_gate():
    rows=[{"code":"H","type":"hard","weight":5},{"code":"S","type":"soft","weight":95}]
    results={c:L.ank.res(c,"pass","ok",stage="") for c in ("H","S")}
    data=[{"code":"H","from":"pass","to":"fail","why":"00:01 黑屏"}]
    assert L.review_decision(data,rows,results)["final_verdict"]=="fail"
    with pytest.raises(ValueError):
        L.review_decision([dict(data[0],code="bad")],rows,results)


def test_v63_manual_labeling_uses_the_video_taxonomy():
    """V6.3: the task labeling card reads and writes tax-video-v1; the model's answer is kept and agreement is human vs model."""
    from fastapi.testclient import TestClient
    from backend.main import app
    from backend.services import labeling
    with session() as s:
        # Earlier dataset tests may assign the first video task to a hidden split.
        L.ensure_taxonomy(s)
        prompt = "45 秒横屏剧情，面馆老板教女儿做一碗牛肉面，用对白交代过程。"
        req = L._requirement(s, prompt, "synthetic", "derived")
        t = L._task(s, req, prompt, status="published", method="test",
                    source="synthetic", cat=L.tx.classify(prompt))
        assert t.id not in L.visibility.hidden_task_ids(s)
        tid = t.id
        ai = L.category_view(t)
        assert not ai["human"] and ai["taxonomy_version"] == "tax-video-v1" and ai["agree"] is None
        text = labeling.readable_constraints(t.constraints or {})
        assert "{" not in text and "分类（tax-video-v1）" in text
    c = TestClient(app)
    opts = c.get("/api/line/category/options").json()
    assert len(opts["domains"]) == 10 and sum(len(d["leaves"]) for d in opts["domains"]) == 56 and opts["forms"]
    leaf = "D10L02" if ai["ai"]["main_sub"] != "D10L02" else "D10L01"
    assert c.put(f"/api/line/tasks/{tid}/category", json={"main_sub": "nope", "reviewer": "leo"}).status_code == 400
    assert c.put(f"/api/line/tasks/{tid}/category", json={"main_sub": leaf}).status_code == 400          # no name
    r = c.put(f"/api/line/tasks/{tid}/category", json={"main_sub": leaf, "secondary": [leaf, "D09L01"], "form": "plot",
                                                       "reviewer": "leo", "note": "主体是菜"}).json()
    assert r["human"] and r["reviewer"] == "leo" and r["current"]["main_sub"] == leaf
    assert [x["id"] for x in r["current"]["secondary"]] == ["D09L01"]                                      # main leaf not repeated
    assert r["ai"]["main_sub"] == ai["ai"]["main_sub"] and r["agree"]["main"] is False                     # model answer kept
    agr = c.get("/api/line/category/agreement").json()
    assert agr["labeled"] == 1 and agr["rate"]["main"] == 0
    with session() as s:
        assert L.task_category(s.get(Task, tid))["source"] == "human"
        L.retag_all(s)                                                                                        # retag leaves people alone
        assert L.task_category(s.get(Task, tid))["main_sub"] == leaf


@pytest.mark.parametrize("hard,soft,weight,expected", [
    ("pass", "fail", 1, 0.25),
    ("pass", "fail", 7, 0.70),
    ("pass", "pass", 7, 1.0),
    ("pass", "uncertain", 1, 0.625),
    ("fail", "pass", 1, 0.0),
    ("uncertain", "pass", 1, 0.0),
    (None, "pass", 1, 0.0),
])
def test_continuous_reward_is_independent_of_sampling_reference(hard, soft, weight, expected):
    rows = [{"code":"H","type":"hard","weight":weight}, {"code":"S","type":"soft","weight":3}]
    results = {"S": L.ank.res("S", soft, "test")}
    if hard:
        results["H"] = L.ank.res("H", hard, "test")
    summary = L.ank.combine(rows, results)
    assert summary["reward"] == pytest.approx(expected)
    assert summary["score"] == round(expected*100, 1)
    assert summary["hard_pass"] == (hard=="pass")
    assert summary["verdict"] == ("pass" if hard=="pass" else "fail")
    assert summary["needs_review"] == (hard in (None,"uncertain") or soft=="uncertain")
    review = L.arb.offline(rows, results, summary)
    assert review["reward"] == pytest.approx(expected)
    assert review["final_verdict"] == summary["verdict"]


def test_review_recomputes_gate_without_changing_initial_evidence():
    rows = [{"code":"H","type":"hard","weight":1}, {"code":"S","type":"soft","weight":2}]
    items = {key: L.ank.res(key, "pass", "test", evidence=["00:02"]) for key in ("H","S")}
    after = L.ank.reviewed_items(items, [{"code":"H","to":"fail","why":"复核失败"}])
    assert L.ank.reward_summary(rows, after)["reward"] == 0
    assert items["H"]["verdict"] == "pass" and after["H"]["evidence"] == ["00:02"]
    after = L.ank.reviewed_items(after,[{"code":"H","to":"pass"},{"code":"S","to":"fail"}])
    assert L.ank.reward_summary(rows,after)["reward"] == pytest.approx(1/3)
