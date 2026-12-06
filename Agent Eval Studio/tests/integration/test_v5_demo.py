"""spec v5.0 (offline, $0): S5-2 milestone pinning, the milestones_only Overview view and the Workflow Impact strip;
S5-3 a human review brings finished benchmarks up to date without touching the AI annotation; S5-4 platform 5.0.0."""
import json
import shutil
from pathlib import Path

import pytest
from sqlalchemy import select

from backend.core import config
from backend.core.db import session
from backend.core.versions import PLATFORM_VERSION
from backend.models import Annotation, BenchmarkRun, EvaluationResult
from backend.services import workflow
from tests.helpers import bench, make_tasks, make_version

AGENT = Path(__file__).resolve().parents[1] / "fixtures" / "agent"


@pytest.fixture()
def agent_copy(tmp_path, monkeypatch):
    root = tmp_path / "agent"
    shutil.copytree(AGENT, root)
    monkeypatch.setattr(config, "VIDEO_AGENT_DIR", root)
    return root


def report(root: Path, label: str, started: str) -> str:
    """A relabelled copy of the small V4 report, released at `started`, so this file's runs are its own."""
    r = json.loads((root / "reports" / "V4" / "eval_small.json").read_text(encoding="utf-8"))
    r["label"], r["started"] = label, started
    (root / "reports" / "V4" / f"eval_{label}.json").write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
    return f"reports/V4/eval_{label}.json"


# ------------------------------------------------------------------ S5-2
def test_pin_toggles_and_milestones_only_filters_without_deleting(client, agent_copy):
    with session() as s:
        workflow.ensure_agent(s)
        base = workflow.import_report(s, report(agent_copy, "v5base", "2020-01-01 03:00:00"), agent_copy).id
        mid = workflow.import_report(s, report(agent_copy, "v5debug", "2020-01-01 05:00:00"), agent_copy).id
        rel = workflow.import_report(s, report(agent_copy, "v5rel", "2020-01-01 07:00:00"), agent_copy).id
    every = client.get("/api/overview").json()
    assert {base, mid, rel} <= {p["run_id"] for p in every["trend"]}
    assert all(p["pinned"] is False for p in every["trend"] if p["run_id"] in (base, mid, rel))

    # toggle on, toggle off, then set explicitly
    assert client.post(f"/api/benchmarks/{base}/pin").json() == {"run_id": base, "pinned": True}
    assert client.post(f"/api/benchmarks/{mid}/pin", json={}).json()["pinned"] is True
    assert client.post(f"/api/benchmarks/{mid}/pin", json={}).json()["pinned"] is False
    assert client.post(f"/api/benchmarks/{rel}/pin", json={"pinned": True}).json()["pinned"] is True
    assert client.post(f"/api/benchmarks/{rel}/pin", json={"pinned": True}).json()["pinned"] is True   # idempotent set
    assert client.post("/api/benchmarks/bench_missing/pin").status_code == 404
    assert client.get(f"/api/benchmarks/{base}").json()["config"]["pinned"] is True

    ms = client.get("/api/overview", params={"milestones_only": "true"}).json()
    ids = [p["run_id"] for p in ms["workflow_trend"]]
    assert base in ids and rel in ids and mid not in ids and ms["milestones_only"] is True
    assert all(p["pinned"] for p in ms["trend"]) and ms["pinned_count"] >= 2
    assert ids.index(base) < ids.index(rel)                                            # still release order
    # a view filter only: the unpinned run and its results are still there, and KPIs use every run
    allr = client.get("/api/overview").json()
    assert mid in {p["run_id"] for p in allr["workflow_trend"]} and allr["milestones_only"] is False
    assert ms["kpi"] == allr["kpi"]
    with session() as s:
        assert s.get(BenchmarkRun, mid).status == "done"
        assert s.scalars(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == mid)).first() is not None
        # the pin flag never reaches the configuration an execution is cached on
        assert s.get(BenchmarkRun, base).config.get("imported_report")


def test_workflow_impact_compares_earliest_and_latest_real_workflow_run(client, agent_copy):
    with session() as s:
        workflow.ensure_agent(s)
        first = workflow.import_report(s, report(agent_copy, "v5imp0", "2019-06-01 03:00:00"), agent_copy).id
        last = workflow.import_report(s, report(agent_copy, "v5imp9", "2099-06-01 03:00:00"), agent_copy).id
    o = client.get("/api/overview").json()
    w = o["workflow_impact"]
    assert w["baseline"]["run_id"] == o["workflow_trend"][0]["run_id"] == first
    assert w["latest"]["run_id"] == o["workflow_trend"][-1]["run_id"] == last
    for side in ("baseline", "latest"):
        for k in ("shots_clean_rate", "unknown_refs", "edits", "edits_passed", "edit_consistency", "label", "dataset"):
            assert k in w[side]
    assert set(w["delta"]) == {"shots_clean_rate", "unknown_refs", "edit_consistency"}
    with session() as s:
        wf = s.get(BenchmarkRun, first).metrics["workflow"]
    assert w["baseline"]["unknown_refs"] == wf["unknown_refs"] and w["baseline"]["shots_clean_rate"] == wf["shots_clean_rate"]
    assert w["baseline"]["edits"] == wf["edits"] and w["baseline"]["edits"] > 0                # the fixture has edit turns
    assert w["delta"]["unknown_refs"] == 0 and w["same_dataset"] is True                       # same report twice: no leap
    # the strip follows the view: with fewer than two milestones in the series there is nothing to compare
    client.post(f"/api/benchmarks/{last}/pin", json={"pinned": True})
    ms = client.get("/api/overview", params={"milestones_only": True}).json()
    if len(ms["workflow_trend"]) < 2:
        assert ms["workflow_impact"] is None
    else:
        assert ms["workflow_impact"]["latest"]["run_id"] == ms["workflow_trend"][-1]["run_id"]
    # coding_agent has no real workflow runs
    assert client.get("/api/overview", params={"domain_id": "coding_agent"}).json()["workflow_impact"] is None


# ------------------------------------------------------------------ S5-3
def test_human_review_refreshes_finished_benchmark_and_keeps_annotation(client):
    vid = make_version("v5-review", make_tasks("Generate a 6-second 16:9 video of a red fox in snow, v5 review sync.", variants=True))
    rid = bench(vid, "av_v2")
    with session() as s:
        run = s.get(BenchmarkRun, rid)
        assert run.status == "done"
        before_metrics = dict(run.metrics)
        ok = [r for r in s.scalars(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == rid)) if r.success]
        assert ok, "the V2 mock should pass at least one task"
        er = ok[0]
        eid, erid = er.execution_id, er.id
        anns = {a.id: a.to_dict() for a in s.scalars(select(Annotation).where(Annotation.execution_id == eid))}
    res = client.post(f"/api/reviews/{eid}", json={"reviewer": "leo", "decision": "reject_sample",
                                                   "failure_category": "Script", "notes": "v5 sync check"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert rid in body["refreshed_runs"] and body["final_success"] is False
    with session() as s:
        er = s.get(EvaluationResult, erid)
        assert er.success is False and er.failure_category == "Script"
        m = s.get(BenchmarkRun, rid).metrics
        assert m["success_rate"] < before_metrics["success_rate"]
        assert m["failure_categories"].get("Script", 0) >= 1
        # the AI annotations are untouched: same rows, same content, nothing added
        now = {a.id: a.to_dict() for a in s.scalars(select(Annotation).where(Annotation.execution_id == eid))}
        assert now == anns
    # the Overview latest-benchmark KPI and the benchmark page follow at once
    assert client.get(f"/api/benchmarks/{rid}").json()["metrics"]["success_rate"] == m["success_rate"]
    # a second, identical review changes nothing further
    again = client.post(f"/api/reviews/{eid}", json={"reviewer": "leo", "decision": "reject_sample", "failure_category": "Script"})
    assert again.json()["refreshed_runs"] == []


# ------------------------------------------------------------------ S5-4
def test_platform_version_is_reported_and_rule_identifiers_are_unchanged(client):
    # v5.0 shipped 5.0.0; the exact current number is pinned by the current release's test (v5.1: test_v51_ui.py)
    m = client.get("/api/meta").json()
    assert m["platform_version"] == PLATFORM_VERSION and PLATFORM_VERSION.startswith("5.")
    v = m["versions"]
    assert (v["WORKFLOW_RUBRIC"], v["WORKFLOW_SCORING"], v["SPLIT_POLICY"], v["REVIEW_POLICY"], v["STAGE_SCORING"],
            v["TAXONOMY_VERSION"], v["SCORING_VERSION"], v["SCHEMA_VERSION"]) == \
        ("wf-rubric-v1", "wf-scoring-v1", "split-v2", "review-policy-v2", "stage-scoring-v1", "tax-v1", "scoring-v1",
         "ldps-schema-v3")
    from backend.domains.coding import RULES_VERSION
    from backend.evaluation import workflow_rules
    assert workflow_rules.RULES_VERSION == "wf-rules-v1" and RULES_VERSION == "code-rules-v1"
    assert client.get("/openapi.json").json()["info"]["version"] == PLATFORM_VERSION


def test_web_build_ships_the_guided_demo():
    """S5-4: the static export in web/ was rebuilt with the v5.0 UI (the guided demo and the milestone toggle)."""
    web = Path(__file__).resolve().parents[2] / "web"
    assert (web / "index.html").exists()
    js = "".join(p.read_text(encoding="utf-8", errors="ignore") for p in (web / "_next" / "static").rglob("*.js"))
    for marker in ("demo-drawer", "demo-step-", "milestone-toggle", "impact-strip", "pin-milestone"):
        assert marker in js, marker
