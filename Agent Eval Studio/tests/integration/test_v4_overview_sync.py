"""v4 follow-ups (offline, $0): the Overview trend keeps real workflow runs and mock simulator runs apart, and running the
text judge on an execution brings every finished benchmark that scored it up to date."""
import json
import shutil
from pathlib import Path

import pytest
from sqlalchemy import select

from backend.core import config
from backend.core.db import session
from backend.evaluation import workflow_rules
from backend.models import AgentVersion, BenchmarkRun, EvaluationResult, Execution
from backend.services import llm, workflow
from tests.helpers import bench, make_tasks, make_version

AGENT = Path(__file__).resolve().parents[1] / "fixtures" / "agent"


@pytest.fixture()
def agent_copy(tmp_path, monkeypatch):
    """A private copy of the fixture agent folder with the small report relabelled, so this file's runs are its own."""
    root = tmp_path / "agent"
    shutil.copytree(AGENT, root)
    monkeypatch.setattr(config, "VIDEO_AGENT_DIR", root)
    return root


def relabel(root: Path, label: str) -> str:
    r = json.loads((root / "reports" / "V4" / "eval_small.json").read_text(encoding="utf-8"))
    r["label"] = label
    (root / "reports" / "V4" / f"eval_{label}.json").write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
    return f"reports/V4/eval_{label}.json"


# ------------------------------------------------------------------ 1. separate trends
def test_overview_keeps_mock_and_real_workflow_trends_apart(client, agent_copy):
    mock_run = bench(make_version("trend-mock", make_tasks("Generate a 6-second 16:9 video of a fox in snow, take trend.")))
    with session() as s:
        workflow.ensure_agent(s)
        wf_run = workflow.import_report(s, relabel(agent_copy, "trendwf"), agent_copy).id
    o = client.get("/api/overview").json()
    ids = {p["run_id"] for p in o["trend"]}
    assert {mock_run, wf_run} <= ids                                           # the old field still lists every run
    wf_ids, mock_ids = {p["run_id"] for p in o["workflow_trend"]}, {p["run_id"] for p in o["mock_trend"]}
    assert wf_run in wf_ids and mock_run in mock_ids and not wf_ids & mock_ids
    with session() as s:
        kinds = {p["run_id"]: s.get(AgentVersion, s.get(BenchmarkRun, p["run_id"]).agent_version_id).kind for p in o["trend"]}
    assert all(kinds[r] == "mock" for r in mock_ids) and all(kinds[r] == "real" for r in wf_ids)
    assert all(p["series"] in ("workflow", "mock", "film") and p["dataset"] for p in o["trend"])
    wf_point = next(p for p in o["workflow_trend"] if p["run_id"] == wf_run)
    assert wf_point["dataset"].startswith(workflow.DATASET_NAME) and wf_point["label"] == "WF·trendwf"
    coding = client.get("/api/overview", params={"domain_id": "coding_agent"}).json()
    assert coding["workflow_trend"] == [] and all(p["run_id"] not in (mock_run, wf_run) for p in coding["mock_trend"])


def test_overview_trend_follows_release_order_not_import_order(client, agent_copy):
    """A historical baseline imported after a newer release still sits left of it on the X axis; the KPI stays the newest import."""
    def report(label, started):
        rel = relabel(agent_copy, label)
        f = agent_copy / rel
        r = json.loads(f.read_text(encoding="utf-8"))
        r["started"] = started
        f.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
        return rel
    with session() as s:
        workflow.ensure_agent(s)
        newer = workflow.import_report(s, report("ordrel", "2026-12-06 07:57:10"), agent_copy).id     # imported first
    with session() as s:
        older = workflow.import_report(s, report("ordbase", "2026-12-06 03:18:00"), agent_copy).id    # imported second
    o = client.get("/api/overview").json()
    order = [p["run_id"] for p in o["workflow_trend"]]
    assert order.index(older) < order.index(newer)
    rel = [p["released_at"] for p in o["trend"]]
    assert rel == sorted(rel, key=lambda x: x or 0)                                  # monotonic release order
    assert o["kpi"]["latest_benchmark"]["run_id"] == older                          # latest = most recently created run


# ------------------------------------------------------------------ 2. text judge refreshes finished benchmarks
def _metrics(run_id):
    with session() as s:
        r = s.get(BenchmarkRun, run_id)
        return dict(r.metrics), dict(r.stage_metrics or {})


def _row(run_id, eid):
    with session() as s:
        er = s.scalar(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == run_id, EvaluationResult.execution_id == eid))
        return er.success, er.weighted_score


def test_text_judge_updates_the_benchmarks_that_scored_the_execution(client, agent_copy, monkeypatch):
    # every hard stage passes, so the run waits only for the text judge (needs_review) until it is run
    monkeypatch.setattr(workflow_rules, "run", lambda snap, spec: {"tools": {"applies": True, "issues": []}})
    with session() as s:
        workflow.ensure_agent(s)
        run = workflow.import_report(s, relabel(agent_copy, "sync"), agent_copy)
        rid = run.id
        tid = workflow._fixture_tasks(s)["movie"].id
        eid = s.scalar(select(EvaluationResult.execution_id).join(Execution, Execution.id == EvaluationResult.execution_id)
                       .where(EvaluationResult.benchmark_run_id == rid, Execution.task_id == tid))
        shots = [x["id"] for x in s.get(Execution, eid).output["workflow"]["shots"]]
    before, _ = _metrics(rid)
    assert _row(rid, eid)[0] is False and before["needs_review"] >= 1 and before["not_in_report"]

    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "chat_json", lambda system, user, model=None: {
        "shots": [{"id": i, "actions": ["a"], "state_changes": []} for i in shots], "covers_script": True, "follows_skill": True})
    r = client.post(f"/api/executions/{eid}/text-judge", json={"confirm_paid": True}).json()
    assert r["verdict"] == "pass" and r["refreshed_runs"] == [rid] and r["skipped_runs"] == []

    after, stage = _metrics(rid)
    assert _row(rid, eid) == (True, r["score"])
    assert after["success_rate"] > before["success_rate"] and after["needs_review"] == before["needs_review"] - 1
    assert after["not_in_report"] == before["not_in_report"]                    # importer-added keys survive the refresh
    assert stage.get("stage_pass_rate")
    detail = client.get(f"/api/benchmarks/{rid}").json()                         # what the Benchmark page reads
    assert detail["metrics"]["success_rate"] == after["success_rate"]
    assert any(p["run_id"] == rid and p["success_rate"] == after["success_rate"]
               for p in client.get("/api/overview").json()["workflow_trend"])   # and the Overview trend


def test_a_run_pinned_to_another_judge_version_keeps_its_snapshot(client, agent_copy, monkeypatch):
    monkeypatch.setattr(workflow_rules, "run", lambda snap, spec: {"tools": {"applies": True, "issues": []}})
    with session() as s:
        workflow.ensure_agent(s)
        rid = workflow.import_report(s, relabel(agent_copy, "pinned"), agent_copy).id
        s.get(BenchmarkRun, rid).judge_version = "wf-rules-v1+text:qwen-max:pa0f3567f"   # scored before the judge changed
        tid = workflow._fixture_tasks(s)["movie"].id
        eid = s.scalar(select(EvaluationResult.execution_id).join(Execution, Execution.id == EvaluationResult.execution_id)
                       .where(EvaluationResult.benchmark_run_id == rid, Execution.task_id == tid))
        shots = [x["id"] for x in s.get(Execution, eid).output["workflow"]["shots"]]
    before = _metrics(rid)[0]
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "chat_json", lambda system, user, model=None: {
        "shots": [{"id": i, "actions": ["a"]} for i in shots], "covers_script": True, "follows_skill": True})
    r = client.post(f"/api/executions/{eid}/text-judge", json={"confirm_paid": True}).json()
    assert r["refreshed_runs"] == [] and [x["run_id"] for x in r["skipped_runs"]] == [rid]
    assert "not be comparable" in r["skipped_runs"][0]["reason"]
    assert _metrics(rid)[0] == before and _row(rid, eid)[0] is False
