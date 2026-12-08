"""2026-12-08: a model evaluation must never stay "running" when nothing runs it (restart killed the thread, every child
run already failed) and "cancel" must always end it."""
import time

from backend.core.db import session
from backend.core.ids import new_id
from backend.models import BenchmarkRun, ModelEval
from backend.services import benchmark, model_eval, recovery
from backend.services.execution import seed_agents


def _make(statuses, status="running", role="llm"):
    """One ModelEval with one child BenchmarkRun per entry of statuses."""
    with session() as s:
        seed_agents(s)
        from backend.models import AgentVersion, DatasetVersion
        av = s.query(AgentVersion).first()
        dv = s.query(DatasetVersion).first()
        if dv is None:
            from backend.services import dataset as dssvc
            ds = dssvc.create_dataset(s, "cancel-test", "t")
            dv = dssvc.create_version(s, ds, [], "t", force_split="dev")
        runs = {}
        for i, st in enumerate(statuses):
            r = BenchmarkRun(id=new_id("bench"), name=f"m{i}", dataset_version_id=dv.id, agent_version_id=av.id,
                             rubric_version="x", judge_version="x", status=st, progress={"done": 0, "total": 1})
            s.add(r)
            runs[f"model-{i}"] = r.id
        me = ModelEval(id=new_id("me"), name="t", role=role, models=list(runs), dataset_version_id=dv.id, subset="core-5",
                       status=status, run_ids=runs)
        s.add(me)
        s.flush()
        return me.id, list(runs.values())


def test_cancel_when_every_child_already_failed_ends_running(client):
    mid, _ = _make(["failed", "failed", "failed", "failed", "failed"])
    r = client.post(f"/api/model-evals/{mid}/cancel").json()
    assert r["status"] == "cancelled"
    with session() as s:
        assert s.get(ModelEval, mid).status == "cancelled"


def test_cancel_with_pending_children_cancels_them_and_the_evaluation(client):
    mid, rids = _make(["done", "pending", "pending"])
    assert client.post(f"/api/model-evals/{mid}/cancel").json()["status"] == "cancelled"
    with session() as s:
        assert s.get(ModelEval, mid).status == "cancelled"
        assert {s.get(BenchmarkRun, r).status for r in rids} == {"done", "cancelled"}


def test_cancel_leaves_a_finished_evaluation_alone(client):
    mid, _ = _make(["done", "done"], status="done")
    client.post(f"/api/model-evals/{mid}/cancel")
    with session() as s:
        assert s.get(ModelEval, mid).status == "done"


def test_listing_and_detail_close_an_orphaned_running_evaluation(client):
    mid, _ = _make(["done", "failed"])
    rows = {r["id"]: r for r in client.get("/api/model-evals").json()}
    assert rows[mid]["status"] == "failed"
    mid2, _ = _make(["done", "done"])
    assert client.get(f"/api/model-evals/{mid2}").json()["status"] == "done"


def test_a_live_evaluation_is_not_touched(client):
    mid, rids = _make(["running", "pending"])
    benchmark.ACTIVE.add(rids[0])
    try:
        assert {r["id"]: r for r in client.get("/api/model-evals").json()}[mid]["status"] == "running"
    finally:
        benchmark.ACTIVE.discard(rids[0])


def test_between_two_models_is_still_running(client):
    mid, _ = _make(["done", "pending"])                       # the thread is about to start the next model
    assert {r["id"]: r for r in client.get("/api/model-evals").json()}[mid]["status"] == "running"


def test_restart_recovery_converges_evaluations(client):
    mid, _ = _make(["running", "pending", "done"])
    with session() as s:
        n = recovery.recover(s)
    assert n["model_evals"] >= 1
    with session() as s:
        assert s.get(ModelEval, mid).status == "failed"
