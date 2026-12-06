"""Spec v3.0 Phase 0 to 2 (backend): Domain Packs, the in-place v3 migration, execution provenance, the workflow
evaluation boundary, dataset tiers, the domain-agnostic stage view, stage + rule clustering, stage comparison,
the regression gate and text-judge repeat scoring. Offline, no model calls, no cost."""
import json
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import MetaData, Table, create_engine, inspect, select, text

from backend import domains, migrate
from backend.core import config
from backend.core.db import Base, session
from backend.evaluation import scoring, text_judge, workflow_rules
from backend.models import (Artifact, DatasetVersion, DomainPackRecord, Execution, ExecutionEvent, ImprovementRecord,
                            ToolCall)
from backend.services import benchmark, llm, workflow
from tests.helpers import bench, make_tasks, make_version

AGENT = Path(__file__).resolve().parents[1] / "fixtures" / "agent"


@pytest.fixture()
def agent_dir(monkeypatch):
    monkeypatch.setattr(config, "VIDEO_AGENT_DIR", AGENT)


def fixtures() -> dict:
    with session() as s:
        workflow.ensure_agent(s)
        return workflow.import_fixtures(s)


def imported(fid: str = "last_lamp") -> str:
    """An imported run. last_lamp, because test_workflow.py inspects the untouched "movie" run in the same database."""
    with session() as s:
        workflow.import_report(s, "reports/V4/eval_small.json")
        tid = workflow._fixture_tasks(s)[fid].id
        return s.scalar(select(Execution.id).where(Execution.task_id == tid, Execution.context == "import"))


# ------------------------------------------------------------------ Domain Packs (§11.2)
def test_registry_has_the_flagship_and_three_skeleton_packs(client):
    ids = [p.id for p in domains.all_packs()]
    assert ids[0] == "video_agent" and set(ids) == {"video_agent", "coding_agent", "cs_agent", "data_agent"}
    video = domains.get("video_agent")
    assert video.status == "full" and video.rules_version == workflow_rules.RULES_VERSION
    assert video.stage_ids() == ["intake", "script", "anchors", "storyboard", "prompts", "tools", "edit", "assembly"]
    assert scoring.WF_ORDER == video.stage_ids()                      # one canonical order for attribution
    assert video.stage_for_tool("plan_storyboard") == "storyboard" and video.stage_for_tool("render_shot_videos") == "tools"
    with pytest.raises(KeyError):
        domains.get("nope")
    with session() as s:
        assert {r.id for r in s.scalars(select(DomainPackRecord))} == set(ids)
    listed = client.get("/api/domains").json()
    assert [d["id"] for d in listed][0] == "video_agent" and listed[0]["default"]
    st = client.get("/api/domains/coding_agent/stages").json()
    assert st["stages"][0]["id"] == "requirement_parsing" and client.get("/api/domains/x/stages").status_code == 404
    assert {d["id"] for d in client.get("/api/meta").json()["domains"]} == set(ids)


def test_skeleton_pack_rules_are_generic_and_attribute_the_first_failing_stage():
    pack = domains.get("cs_agent")
    snap = {"stages": {"intent_classification": {"status": "done"},
                       "policy_lookup": {"status": "failed"},
                       "resolution": {"status": "done", "issues": [{"code": "contradiction", "where": "turn 3",
                                                                    "message": "x", "hard": True}]}},
            "tools": [{"name": "crm_lookup", "status": "error"}]}
    res = pack.evaluate_rules(snap, {"expect": {"require": ["create_ticket"]}})
    v = pack.stage_verdicts(res)
    assert v["intent_classification"]["status"] == "pass" and v["policy_lookup"]["status"] == "fail"
    assert v["tool_calls"]["status"] == "fail" and v["tool_calls"]["hard_issues"] == 2
    assert v["escalation_handoff"]["status"] == "not_applicable"
    assert pack.first_failing_stage(v) == "policy_lookup"            # not the later tool or resolution failures
    crit = pack.build_rubric_criteria({"task_kind": "single_turn"})
    assert {c["evaluation_scope"] for c in crit} == {"agent_workflow"} and len(crit) == len(pack.stages)


# ------------------------------------------------------------------ in-place migration (§11.3)
V3 = {(t, c) for t, c, _ in migrate.V3_COLUMNS}


def v21_database(path: Path):
    """The V2.1 shape: every table and column of today except the v3 columns and the domain_packs table."""
    md = MetaData()
    for t in Base.metadata.sorted_tables:
        if t.name == "domain_packs":
            continue
        Table(t.name, md, *[c._copy() for c in t.columns if (t.name, c.name) not in V3])
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    md.create_all(engine)
    rows = {
        "tasks": [{"id": "task_a", "requirement_id": "req_a", "title": "t", "prompt": "p", "fingerprint": "f", "group_key": "g"}],
        "requirements": [{"id": "req_a", "text": "a request"}],
        "agent_versions": [{"id": "av_x", "agent_id": "agt_x", "key": "k", "label": "L", "version": "1", "kind": "mock"}],
        "agents": [{"id": "agt_x", "name": "x", "kind": "mock"}],
        "executions": [
            {"id": "exe_mock", "task_id": "task_a", "agent_version_id": "av_x", "mode": "mock", "origin": "mock", "context": "benchmark", "config": "{}"},
            {"id": "exe_imp", "task_id": "task_a", "agent_version_id": "av_x", "mode": "real", "origin": "workflow", "context": "import",
             "config": json.dumps({"imported": True, "media": "mock"})},
            {"id": "exe_live", "task_id": "task_a", "agent_version_id": "av_x", "mode": "real", "origin": "workflow", "context": "manual",
             "config": json.dumps({"media": "mock"})},
            {"id": "exe_full", "task_id": "task_a", "agent_version_id": "av_x", "mode": "real", "origin": "real", "context": "manual", "config": "{}"}],
        "tool_calls": [{"id": "tc_1", "execution_id": "exe_imp", "seq": 1, "name": "plan_storyboard", "status": "done"},
                       {"id": "tc_2", "execution_id": "exe_imp", "seq": 2, "name": "render_shot_videos", "status": "failed"}],
        "artifacts": [{"id": "art_1", "execution_id": "exe_full", "kind": "video", "label": "Final film", "path": "x"},
                      {"id": "art_2", "execution_id": "exe_full", "kind": "image", "label": "S01 keyframe", "path": "y"}],
        "rubrics": [{"id": "rub_a", "task_id": "task_a"}],
        "rubric_criteria": [{"id": "crit_1", "rubric_id": "rub_a", "code": "C1", "dimension": "Storyboard", "description": "d",
                             "verification": "wf:storyboard", "weight": 50, "type": "hard"}],
        "annotations": [{"id": "ann_1", "execution_id": "exe_imp", "rubric_id": "rub_a", "judge": "wf-rules", "judge_version": "j",
                         "scoring_version": "wf-scoring-v1",
                         "results": json.dumps([{"verification": "wf:storyboard", "na": False, "passed": False,
                                                 "issues": [{"code": "unknown_ref", "hard": True}]}])}],
        "datasets": [{"id": "ds_fx", "name": "V4 workflow fixtures"}, {"id": "ds_rel", "name": "Video Agent Core"}],
    }
    now = 1.0
    with engine.begin() as c:
        for table in ("agents", "agent_versions", "requirements", "tasks", "executions", "tool_calls", "artifacts", "rubrics",
                      "rubric_criteria", "annotations", "datasets"):
            cols = {col.name: col for col in md.tables[table].columns}
            for r in rows[table]:
                full = {k: v for k, v in r.items()}
                for name, col in cols.items():
                    if name not in full:
                        full[name] = now if name in ("created_at", "updated_at") else (
                            "{}" if str(col.type) == "JSON" else 0 if str(col.type) in ("FLOAT", "INTEGER", "BOOLEAN") else "")
                full = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in full.items()}
                c.execute(text(f"INSERT INTO {table} ({', '.join(full)}) VALUES ({', '.join(':' + k for k in full)})"), full)
    return engine


def counts(engine) -> dict:
    with engine.connect() as c:
        return {t: c.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar()
                for t in ("executions", "tool_calls", "artifacts", "annotations", "datasets", "rubric_criteria")}


def test_a_v21_database_upgrades_in_place_with_a_backup_and_keeps_every_record(tmp_path):
    db = tmp_path / "ldps.db"
    engine = v21_database(db)
    before = counts(engine)
    assert migrate.is_pre_v3(engine) and not migrate.is_v1(engine)
    migrate.backup(engine, ".pre-v3.bak")
    Base.metadata.create_all(engine)
    done = migrate.upgrade(engine)
    assert len(done["v3_columns_added"]) == len(migrate.V3_COLUMNS)
    assert counts(engine) == before and not migrate.is_pre_v3(engine)
    with engine.connect() as c:
        src = dict(c.execute(text("SELECT id, execution_source || '/' || media_mode || '/' || cost_status FROM executions")).fetchall())
        assert src == {"exe_mock": "mock/mock/measured", "exe_imp": "imported_report/mock/unknown",
                       "exe_live": "live_workflow/mock/unknown", "exe_full": "live_full/real/estimated"}
        tc = dict(c.execute(text("SELECT id, stage_id || '/' || validation_status FROM tool_calls")).fetchall())
        assert tc == {"tc_1": "storyboard/valid", "tc_2": "tools/failed"}
        roles = dict(c.execute(text("SELECT id, evidence_role FROM artifacts")).fetchall())
        assert roles == {"art_1": "handoff_deliverable", "art_2": "demo_media_non_scoring"}
        assert c.execute(text("SELECT stage_id || '/' || evaluation_scope FROM rubric_criteria")).scalar() == "storyboard/agent_workflow"
        sv = json.loads(c.execute(text("SELECT stage_verdicts FROM annotations")).scalar())
        assert sv["storyboard"]["status"] == "fail" and sv["storyboard"]["hard_issues"] == 1
        tiers = dict(c.execute(text("SELECT name, dataset_tier FROM datasets")).fetchall())
        assert tiers == {"V4 workflow fixtures": "regression", "Video Agent Core": "release"}
        assert c.execute(text("SELECT domain_id FROM tasks")).scalar() == "video_agent"
    again = migrate.upgrade(engine)                                      # idempotent
    assert again["v3_columns_added"] == [] and again["v3_backfilled"]["executions"] == 0
    old = sqlite3.connect(str(db) + ".pre-v3.bak")
    try:
        cols = {r[1] for r in old.execute("PRAGMA table_info(executions)")}
        assert "execution_source" not in cols and old.execute("SELECT COUNT(*) FROM executions").fetchone()[0] == 4
    finally:
        old.close()


# ------------------------------------------------------------------ provenance (§4.3, §12)
def test_new_executions_carry_source_media_cost_and_tool_stages(client, agent_dir):
    tid = make_tasks("Generate a 6-second 16:9 video of a cat sleeping on a sofa, take v3p.")[0]
    eid = client.post(f"/api/tasks/{tid}/execute", json={"agent": "mock-video-agent@2.0"}).json()["execution_id"]
    with session() as s:
        e = s.get(Execution, eid)
        assert (e.execution_source, e.media_mode, e.cost_status) == ("mock", "mock", "measured")
        roles = {a.label: a.evidence_role for a in s.scalars(select(Artifact).where(Artifact.execution_id == eid))}
        assert any(r == "handoff_deliverable" for r in roles.values())
    fixtures()
    ie = imported()
    with session() as s:
        e = s.get(Execution, ie)
        assert (e.execution_source, e.media_mode, e.cost_status) == ("imported_report", "mock", "unknown")
        calls = list(s.scalars(select(ToolCall).where(ToolCall.execution_id == ie)))
        assert calls and all(c.validation_status in domains.TOOL_VALIDATION for c in calls)
        assert any(c.stage_id for c in calls)
        run = s.scalar(select(benchmark.BenchmarkRun).where(benchmark.BenchmarkRun.name.like("small%")))
        summ = run.execution_source_summary
        assert summ["sources"] == {"imported_report": summ["sources"]["imported_report"]} and not summ["mixed_sources"]
        assert run.stage_metrics.get("stage_pass_rate")


# ------------------------------------------------------------------ evaluation boundary (§2, §3 Stage 3)
def test_advisory_rows_never_move_the_core_score():
    crits = [{"code": "C1", "type": "hard", "verification": "wf:storyboard", "dimension": "Storyboard", "description": "",
              "weight": 50, "threshold": 1.0},
             {"code": "C2", "type": "hard", "verification": "vlm:look", "dimension": "Looks", "description": "",
              "weight": 50, "threshold": 1.0, "evaluation_scope": "advisory_artifact"}]
    judged = [[{"code": "C1", "score": 1.0, "evidence": "ok", "confidence": 1.0, "judge": "wf-rules", "judge_version": "v"},
               {"code": "C2", "score": 0.0, "evidence": "ugly", "confidence": 1.0, "judge": "vlm", "judge_version": "v"}]]
    rows, _ = scoring.merge(crits, judged)
    assert rows[1]["advisory"] and rows[1]["weight"] == 0.0
    v = scoring.score(rows, "succeeded")
    assert v["hard_pass"] and v["weighted_score"] == 1.0


def test_rubric_editor_keeps_advisory_rows_at_zero_and_refuses_visual_scoring_in_workflow_rubrics(client, agent_dir):
    fixtures()
    with session() as s:
        tid = workflow._fixture_tasks(s)["movie"].id
    rb = client.get(f"/api/tasks/{tid}/rubric").json()
    crit = [dict(c) for c in rb["criteria"]]
    bad = crit + [{"dimension": "Aesthetics", "type": "soft", "weight": 10, "verification": "vlm:aesthetics"}]
    r = client.put(f"/api/rubrics/{rb['id']}", json={"criteria": bad, "editor": "e"})
    assert r.status_code == 400 and "advisory_artifact" in r.json()["detail"]
    ok = crit + [{"dimension": "Aesthetics", "type": "hard", "weight": 30, "verification": "vlm:aesthetics",
                  "evaluation_scope": "advisory_artifact"}]
    new = client.put(f"/api/rubrics/{rb['id']}", json={"criteria": ok, "editor": "e"}).json()
    row = next(c for c in new["criteria"] if c["dimension"] == "Aesthetics")
    assert row["weight"] == 0 and row["type"] == "soft" and row["evaluation_scope"] == "advisory_artifact"
    assert all(c["stage_id"] for c in new["criteria"] if c["verification"].startswith("wf:"))
    assert client.put(f"/api/rubrics/{rb['id']}", json={"criteria": crit + [{"evaluation_scope": "x"}]}).status_code == 400


# ------------------------------------------------------------------ dataset tiers (§7.1)
def test_regression_sets_are_never_frozen_and_tiers_are_validated(client, agent_dir):
    fx = fixtures()
    with session() as s:
        ds = s.get(DatasetVersion, fx["version_id"])
        assert ds is not None
    d = next(x for x in client.get("/api/datasets").json() if x["name"] == workflow.DATASET_NAME)
    assert d["dataset_tier"] == "regression" and d["domain_id"] == "video_agent"
    r = client.post(f"/api/dataset-versions/{fx['version_id']}/freeze", json={"approver": "alice"})
    assert r.status_code == 409 and "regression" in r.json()["detail"]
    assert client.post("/api/datasets", json={"name": "bad", "dataset_tier": "gold"}).status_code == 400
    assert client.post("/api/datasets", json={"name": "bad", "domain_id": "nope"}).status_code == 400
    assert client.post("/api/datasets", json={"name": "rel", "dataset_tier": "release"}).json()["dataset_tier"] == "release"


# ------------------------------------------------------------------ stage view and stage logs (§5.2, §11.4)
def test_stage_view_follows_the_pack_order_and_stage_logs_are_appended(client, agent_dir):
    fixtures()
    eid = imported()
    d = client.get(f"/api/executions/{eid}/stages").json()
    assert d["domain_id"] == "video_agent" and d["provenance"]["badge"] == "IMPORTED"
    assert [x["id"] for x in d["stages"]] == domains.get("video_agent").stage_ids()
    assert all(x["repair"]["status"] == "not_provided_by_agent" for x in d["stages"])
    ex = client.get(f"/api/executions/{eid}").json()
    names = {"": ""} | {k: domains.get("video_agent").stage_name(k) for k in domains.get("video_agent").stage_ids()}
    if ex["final"]["failure_category"] in names.values():
        assert names[d["first_failing_stage"]] == ex["final"]["failure_category"]
    with session() as s:
        n = s.scalar(select(text("count(*)")).select_from(ExecutionEvent).where(ExecutionEvent.execution_id == eid))
    assert client.post(f"/api/executions/{eid}/import-stage-logs", json={"stages": {"plot": {}}}).status_code == 400
    body = {"source": "wanjing I1", "stages": {"script": {"repair_attempts": []},
                                               "storyboard": {"repair_attempts": [{"issues": ["line_too_long"]}]}}}
    assert client.post(f"/api/executions/{eid}/import-stage-logs", json=body).json()["events_added"] == 2
    with session() as s:
        assert s.scalar(select(text("count(*)")).select_from(ExecutionEvent).where(ExecutionEvent.execution_id == eid)) == n + 2
    d = client.get(f"/api/executions/{eid}/stages").json()
    by = {x["id"]: x["repair"] for x in d["stages"]}
    assert by["storyboard"]["status"] == "provided" and by["storyboard"]["repair_attempts"] == 1
    assert by["intake"]["status"] == "not_provided_by_agent" and d["stage_logs_provided"]


# ------------------------------------------------------------------ clustering, comparison, regression gate (§8, §9)
def test_failures_cluster_by_first_stage_and_rule_and_compare_warns_on_mixed_sources(client, agent_dir):
    fx = fixtures()
    v1 = bench(fx["version_id"], "av_v1")
    clusters = client.get(f"/api/failures?runs={v1}&group_by=stage_rule").json()["stage_rule_clusters"]
    assert clusters and all(c["key"] == f"{c['stage']}:{c['rule_code']}" for c in clusters)
    with session() as s:
        imp = workflow.import_report(s, "reports/V4/eval_small.json").id
    cmp = client.get(f"/api/benchmarks/compare?ids={v1},{imp}").json()
    kinds = {w["type"] for w in cmp["warnings"]}
    assert "execution_source" in kinds
    assert cmp["stage_matrix"] and cmp["stage_matrix"][0]["stage"] == "intake"
    v2 = bench(fx["version_id"], "av_v2")
    assert not any(w["type"] == "execution_source" for w in
                   client.get(f"/api/benchmarks/compare?ids={v1},{v2}").json()["warnings"])
    rec = client.post("/api/improvements", json={"title": "fix", "before_run_id": v1}).json()
    out = client.patch(f"/api/improvements/{rec['id']}", json={"after_run_id": v2, "decided_by": "leo"}).json()["outcome"]
    assert out["gate"] in ("safe_to_release", "regressions_detected") and out["same_dataset"]
    assert out["gate"] == ("regressions_detected" if out["newly_regressed_tasks"] else "safe_to_release")
    assert set(out["stage_delta"]) >= {"intake", "storyboard"}


def test_overview_reports_sources_and_filters_by_domain(client):
    o = client.get("/api/overview").json()
    assert "by_execution_source" in o and "first_failing_stage" in o
    empty = client.get("/api/overview?domain_id=data_agent").json()       # a skeleton pack: no tasks, no runs
    assert empty["recent"] == [] and empty["domain_id"] == "data_agent" and empty["kpi"]["total_tasks"] == 0


# ------------------------------------------------------------------ repeat scoring moved to the text judge (§6.4)
def test_repeat_scoring_uses_the_text_judge_and_queues_unstable_verdicts(client, agent_dir, monkeypatch):
    fixtures()
    eid = imported()
    with session() as s:
        ids = [x["id"] for x in s.get(Execution, eid).output["workflow"]["shots"]]
    assert client.post(f"/api/executions/{eid}/rescore", json={"confirm_paid": True}).status_code == 409   # offline
    good = [True, True, False, True, True]
    per_pass = -(-len(ids) // text_judge.BATCH)              # calls per scoring pass: long storyboards come in batches
    calls = []

    def fake_chat(system, user, model=None, max_tokens=4096):
        ok = good[len(calls) // per_pass]
        calls.append(1)
        asked = [x["id"] for x in json.loads(user)["分镜"]]
        return {"shots": [{"id": i, "actions": ["a"] if ok else ["a", "b", "c"], "state_changes": []} for i in asked],
                "covers_script": True, "follows_skill": True}
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "chat_json", fake_chat)
    # isolate the semantic verdict: every hard stage passes
    monkeypatch.setattr(workflow_rules, "run", lambda snap, spec: {"tools": {"applies": True, "issues": []}})
    assert client.post(f"/api/executions/{eid}/rescore", json={}).status_code == 400                     # paid: confirm
    r = client.post(f"/api/executions/{eid}/rescore", json={"confirm_paid": True}).json()
    assert r["n"] == 5 and r["scored"] == 5 and r["agreement"] == 0.8 and r["unstable"]
    assert r["judge_version"].startswith("wf-rules") and "text:" in r["judge_version"]
    item = next(i for i in client.get("/api/reviews?status=open").json() if i["execution_id"] == eid)
    assert "unstable_verdict" in item["reasons"]


# ------------------------------------------------------------------ parallel workspace layout (PROJECT_STATUS §1)
def test_video_agent_dir_follows_the_parallel_layout(monkeypatch, tmp_path):
    monkeypatch.delenv("LDPS_VIDEO_AGENT_DIR", raising=False)
    monkeypatch.setattr(config, "ROOT", tmp_path / "Agent Eval Studio")
    (tmp_path / "Agent Eval Studio").mkdir()
    assert config._video_agent_dir() == tmp_path.resolve()                       # legacy nested layout
    (tmp_path / "Video agent").mkdir()
    assert config._video_agent_dir() == (tmp_path / "Video agent").resolve()     # parallel siblings
    monkeypatch.setenv("LDPS_VIDEO_AGENT_DIR", "../elsewhere")
    assert config._video_agent_dir() == (tmp_path / "elsewhere").resolve()       # relative to this project


def test_benchmark_summary_cards_follow_the_filters(client, agent_dir):
    fx = fixtures()
    rid = bench(fx["version_id"], "av_v1")
    full = client.get(f"/api/benchmarks/{rid}").json()
    assert full["filtered_metrics"]["tasks"] == len(full["results"]) == full["metrics"]["tasks"]
    edits = client.get(f"/api/benchmarks/{rid}", params={"category": "edit"}).json()
    n = sum(1 for r in full["results"] if r["subcategory"] == "edit")
    assert edits["filters"] == {"category": "edit"} and edits["filtered_metrics"]["tasks"] == n == 8
    rate = sum(r["success"] for r in full["results"] if r["subcategory"] == "edit") / n
    assert edits["filtered_metrics"]["success_rate"] == round(rate, 4)
