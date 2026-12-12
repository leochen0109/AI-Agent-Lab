"""V6 post-training loop (V6_Spec §3): taskgen from a taxonomy leaf, rubric with reasons, wf-rules-v6 scoring of a
native Video Agent project, validity metrics, attribution and the Harbor-style export. Offline, $0."""
import copy
import json
from pathlib import Path

from backend.core.db import session
from backend.evaluation import native_rules
from backend.models import Annotation, Execution, RubricCriterion, Task
from backend.services import posttrain

FIX = json.loads((Path(__file__).resolve().parents[1] / "fixtures" / "v6_native_project.json").read_text(encoding="utf-8"))


def _batch(code="product_feature", n=4, salt=7):
    with session() as s:
        return posttrain.generate_tasks(s, code, n, use_llm=False, salt=salt)


def test_axes_plan_spreads_values_and_never_repeats_a_combination():
    plan = posttrain.plan_axes("cinematic_short", 4, salt=3)
    combos = {json.dumps({k: v for k, v in c.items() if k != "subject"}, sort_keys=True) for c in plan}
    assert len(combos) == 4
    assert len({c["duration"] for c in plan}) == 4 and len({c["aspect"] for c in plan}) >= 2


def test_taskgen_creates_tasks_that_tag_back_to_their_leaf():
    rec = _batch("product_feature", 4, salt=11)
    assert rec["method"] == "template" and rec["n"] == 4
    ok = [i for i in rec["items"] if i["accepted"]]
    assert len(ok) == 4 and rec["round_trip_rate"] >= 0.75
    with session() as s:
        t = s.get(Task, ok[0]["task_id"])
        assert t.input_requirements["v6"]["leaf"] == "product_feature" and t.origin == "synthetic"


def test_taskgen_refuses_edit_leaves_and_skips_near_duplicates():
    with session() as s:
        try:
            posttrain.generate_tasks(s, "edit_voice", 2, use_llm=False)
            raise AssertionError("edit leaves are not request tasks")
        except ValueError:
            pass
    again = _batch("product_feature", 4, salt=11)          # same salt -> same briefs -> near duplicates
    assert all(not i["accepted"] for i in again["items"])


def test_rubric_rows_carry_rationale_and_weight_source_and_sum_to_100():
    rec = _batch("music_video", 3, salt=21)
    tid = rec["items"][0]["task_id"]
    with session() as s:
        rv = posttrain.rubric_view(s, tid)
    crit = rv["criteria"]
    assert rv["generator"] == "rubric-v6" and abs(sum(c["weight"] for c in crit) - 100) < 0.5
    assert all(c["rationale"] and c["weight_source"] for c in crit)
    checks = {c["verification"] for c in crit}
    assert {"stage:delivery", "stage:rhythm", "stage:duration", "stage:aspect", "stage:pace", "stage:no_dialogue"} <= checks
    assert rv["hard_weight"] > rv["soft_weight"]


def test_underspecified_leaf_rubric_asks_first(monkeypatch):
    # This test is about the rubric. Other suites may already have inserted the generic template.
    monkeypatch.setitem(posttrain.SUBJECTS, "underspecified", ["随便拍段片子给我看看呀", "整一个什么作品吧"])
    rec = _batch("underspecified", 2, salt=5)
    with session() as s:
        rv = posttrain.rubric_view(s, rec["items"][0]["task_id"])
    assert [c["verification"] for c in rv["criteria"]] == ["stage:intake"]
    assert json.loads(rv["criteria"][0]["expected"])["must_ask"] is True


def test_claims_extracted_for_selling_point_rubric():
    claims = posttrain._claims("一款降噪耳机，主打通勤降噪40分贝、续航30小时，30秒，竖屏9:16")
    assert "40分贝" in claims and "30小时" in claims


def _crit(task_id):
    with session() as s:
        rv = posttrain.rubric_view(s, task_id)
    return [{k: c[k] for k in ("code", "dimension", "type", "weight", "verification", "stage_id", "expected", "threshold",
                               "rationale", "weight_source")} for c in rv["criteria"]]


def test_native_rules_pass_a_clean_native_project_and_fail_a_static_one():
    rec = _batch("cinematic_short", 2, salt=31)
    crit = _crit(rec["items"][0]["task_id"])
    p = copy.deepcopy(FIX["project"])
    for c in crit:                       # point the explicit constraints at the fixture's own settings
        if c["verification"] == "stage:duration":
            c["expected"] = json.dumps({"target_s": p["output"]["duration"]})
        if c["verification"] == "stage:aspect":
            c["expected"] = json.dumps({"aspect": p["settings"]["aspect"]})
    good = native_rules.run(p, crit)
    assert good["hard_pass"], [r for r in good["rows"] if r["type"] == "hard" and not r["passed"]]
    bad = copy.deepcopy(p)
    bad["shots"][0]["duration"] = 6
    bad["shots"][0]["dialogue"] = bad["shots"][0]["narration"] = ""
    bad["segments"][0]["status"] = "failed"
    res = native_rules.run(bad, crit)
    assert not res["hard_pass"] and res["failure_category"] == "Storyboard"
    rhythm = next(r for r in res["rows"] if r["verification"] == "stage:rhythm")
    assert "S01" in rhythm["evidence"]


def test_score_project_writes_execution_annotation_and_timeline():
    rec = _batch("warm_slice", 2, salt=41)
    tid = rec["items"][0]["task_id"]
    with session() as s:
        t = s.get(Task, tid)
        out = posttrain.score_project(s, t, copy.deepcopy(FIX["project"]), FIX["traces"], latency_s=22.0)
    assert out["execution_id"] and out["score"]["verdict"] in ("pass", "fail", "needs_review")
    steps = [e["step"] for e in out["timeline"]]
    assert steps[0] == "taskgen" and steps[-1] == "score" and "segments" in steps and "video_call" in steps
    with session() as s:
        e = s.get(Execution, out["execution_id"])
        a = s.query(Annotation).filter(Annotation.execution_id == e.id).one()
        assert e.context == "posttrain" and e.media_mode == "mock" and a.judge_version == "wf-rules-v6"
        assert a.stage_verdicts and all(r.get("rationale") for r in a.results)
    with session() as s:
        assert any(x["id"] == tid and x["last_run"] for x in posttrain.task_list(s))


def test_validity_reports_checks_and_a_labelled_simulated_curve():
    _batch("news_explainer", 3, salt=51)
    with session() as s:
        v = posttrain.validity(s)
    keys = {c["key"] for c in v["checks"]}
    assert {"coverage", "round_trip", "diversity", "rubric_explained", "judge_agreement", "separation"} <= keys
    rub = next(c for c in v["checks"] if c["key"] == "rubric_explained")
    assert rub["value"] == 1.0
    assert v["downstream"]["simulated"] is True and "模拟" in v["downstream"]["label"]


def test_harbor_export_has_instruction_tests_reward_and_trajectories():
    rec = _batch("app_promo", 2, salt=61)
    tid = rec["items"][0]["task_id"]
    with session() as s:
        posttrain.score_project(s, s.get(Task, tid), copy.deepcopy(FIX["project"]), FIX["traces"], latency_s=10)
        h = posttrain.harbor_export(s, [tid])
    t = h["tasks"][0]
    assert h["format"] == "harbor-style-v6" and t["instruction"] and t["tests"] and t["reward"]["formula"]
    assert t["trajectories"] and t["trajectories"][0]["steps"][-1]["step"] == "score"


def test_api_endpoints(client):
    r = client.post("/api/v6/taskgen", json={"leaf": "scene_clip", "n": 2, "use_llm": False})
    assert r.status_code == 200 and len(r.json()["items"]) == 2
    tid = next(i["task_id"] for i in r.json()["items"] if i.get("task_id"))
    assert client.get(f"/api/v6/rubric/{tid}").json()["criteria"]
    assert client.get("/api/v6/leaves").json()["leaves"]
    assert client.get("/api/v6/validity").status_code == 200
    assert client.get("/api/v6/attribution").status_code == 200
    assert client.get("/api/v6/export/harbor.json").json()["format"] == "harbor-style-v6"
    r = client.post(f"/api/v6/loop/{tid}", json={})
    assert r.status_code == 409                                  # no Video Agent in tests
    assert client.post(f"/api/v6/loop/{tid}", json={"media": "real"}).status_code == 400   # real media needs a confirmation
