"""Guided Demo evidence and real-first failure analysis (2026-12-07, offline, $0)."""
from sqlalchemy import select

from backend.core.db import session
from backend.models import BenchmarkRun, EvaluationResult, Execution
from backend.services import demo_evidence, visibility


def test_demo_evidence_is_read_only_and_points_at_real_records(client):
    before = client.get("/api/benchmarks").json()
    e = client.get("/api/demo/evidence").json()
    assert e["cost_usd"] == 0.0 and set(e) >= {"real_run_id", "compare_ids", "failed_execution_id", "review_execution_id",
                                              "dataset_version_id", "cycle_id", "real_task_id", "coding_run_ids"}
    assert client.get("/api/benchmarks").json() == before                       # nothing was written
    with session() as s:
        hidden = visibility.hidden_task_ids(s)
        if e["real_run_id"]:
            assert demo_evidence._real(s.get(BenchmarkRun, e["real_run_id"]))     # never a mock run
        for rid in e["compare_ids"] or []:
            r = s.get(BenchmarkRun, rid)
            assert demo_evidence._real(r)
        if e["compare_ids"]:
            a, b = (s.get(BenchmarkRun, x) for x in e["compare_ids"])
            assert a.dataset_version_id == b.dataset_version_id and a.id != b.id
        if e["failed_execution_id"]:
            x = s.get(Execution, e["failed_execution_id"])
            assert x.mode == "real" and x.task_id not in hidden
            res = s.scalars(select(EvaluationResult).where(EvaluationResult.execution_id == x.id)).first()
            assert res.success is False and res.failure_category == e["failure_stage"]
        if e["review_execution_id"]:
            x = s.get(Execution, e["review_execution_id"])
            assert x.mode == "real" and x.task_id not in hidden
    assert not any(isinstance(v, str) and v.startswith("sk-") for v in e.values())


def test_failures_can_be_limited_to_real_or_mock_runs(client):
    both = client.get("/api/failures").json()
    real = client.get("/api/failures", params={"mode": "real"}).json()
    mock = client.get("/api/failures", params={"mode": "mock"}).json()
    assert real["total"] + mock["total"] == both["total"] and real["failed"] + mock["failed"] == both["failed"]
    assert client.get("/api/failures", params={"mode": "x"}).json()["total"] == both["total"]    # unknown mode: unfiltered
