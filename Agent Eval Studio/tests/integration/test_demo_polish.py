"""2026-12-08 demo polish: local-mode model evaluation, demo-seed labels, improvement iteration 2, cost backfill, debug
rounds. Offline, $0. Reads a copy of snapshots/ldps_v53_realdata.db.gz; the shared test database is not touched."""
import gzip
import shutil
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.models import BenchmarkRun, ImprovementRecord, Label, ModelEval
from backend.services import analysis, benchmark, improver, labeling, model_eval

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "snapshots" / "ldps_v53_realdata.db.gz"
ITER1, CYCLE = "imp_2612072e03dea0", "cyc_261207d3ee4e76"


@pytest.fixture(scope="module")
def snap(tmp_path_factory):
    if not SNAPSHOT.exists():
        pytest.skip("no real-data snapshot in this checkout")
    db = tmp_path_factory.mktemp("polish") / "ldps.db"
    with gzip.open(SNAPSHOT, "rb") as src, open(db, "wb") as dst:
        shutil.copyfileobj(src, dst)
    from backend import migrate
    from backend.core.db import Base
    eng = create_engine(f"sqlite:///{db.as_posix()}")
    Base.metadata.create_all(eng)
    migrate.upgrade(eng)
    with Session(eng) as s:
        yield s
    eng.dispose()


def test_preset_model_evaluation_mixes_real_and_simulated_but_never_compares_them(snap):
    me = snap.scalar(select(ModelEval).where(ModelEval.estimate["mode"].as_string() == "local"))
    assert me and me.status == "done" and set(me.models) == {"qwen4-max", "qwen-max", "qwen3.8-flash"}
    d = model_eval.detail(snap, me.id)
    src = {r["model"]: r["source"] for r in d["rows"]}
    assert src == {"qwen4-max": "real", "qwen-max": "simulated", "qwen3.8-flash": "simulated"}
    real = next(r for r in d["rows"] if r["source"] == "real")
    assert real["tasks"] == 5 and snap.get(BenchmarkRun, real["run_id"]).config["derived_from"] == "bench_2612081eb2279d"
    # badges only inside one source: a group of one real column gets none, the two simulated columns are compared with each other
    assert set(d["by_source"]) == {"simulated"} and set(d["by_source"]["simulated"].values()) <= {"qwen-max", "qwen3.8-flash"}
    assert all(r["tasks"] == 5 and (r["success_rate"] or 0) > 0 for r in d["rows"])
    sims = [snap.get(BenchmarkRun, r["run_id"]) for r in d["rows"] if r["source"] == "simulated"]
    assert all(b.config["model_source"] == "simulated" for b in sims)


def test_demo_seed_labels_are_not_human_and_never_count_as_agreement(snap):
    n = {t: len({(r.target_id, r.stage) for r in snap.scalars(select(Label).where(Label.source == "demo-seed", Label.target_type == t))})
         for t in ("task", "stage")}
    assert n == {"task": 10, "stage": 30}
    assert not snap.scalars(select(Label).where(Label.source == "human")).first()
    a = labeling.agreement(snap)
    assert a["labeled"] == 0 and a["overall"] is None and a["seeded"] >= 20
    assert a["hidden_review"] == {"n": 20, "confirmed": 20, "rate": 1.0}
    q = {x["name"]: x for x in labeling.queues(snap)}
    assert q["Core-14 tasks"]["seeded"] == 10 and q["Core-14 tasks"]["done"] == 0 and q["Core-14 tasks"]["pending"] == 4
    assert labeling.seed_demo(snap) == {"seeded": 0, "already": True}          # idempotent


def test_improvement_iteration_two_extends_the_cycle_and_leaves_iteration_one_alone(snap):
    it1 = snap.get(ImprovementRecord, ITER1)
    assert it1.status == "verified" and it1.outcome["success_rate"] == [0.6667, 0.125] and "small_sample" not in it1.evidence
    c = next(c for c in improver.cycles(snap) if c["cycle_id"] == CYCLE)
    kinds = [(i["iteration"], i["status"], i.get("origin")) for i in c["iterations"]]
    assert kinds == [(0, "baseline", None), (1, "verified", "auto"), (2, "promoted", "engineering")]
    assert c["iterations"][1]["small_sample"] and not c["iterations"][2]["small_sample"]
    assert c["promoted_run_id"] == "bench_2612081eb2279d"
    it2 = snap.scalar(select(ImprovementRecord).where(ImprovementRecord.proposed_by == "engineering"))
    assert it2.outcome["gate"] == "safe_to_release" and it2.outcome["newly_regressed_tasks"] == []
    assert it2.outcome["success_rate"] == [0.7143, 0.9286]


def test_cost_estimate_backfill_and_debug_rounds(snap):
    v53 = snap.get(BenchmarkRun, "bench_2612081eb2279d")
    m = benchmark.metrics(snap, v53.id) if hasattr(benchmark, "metrics") else v53.metrics
    assert (m.get("cost_per_task_est_usd") or 0) > 0 and m.get("cost_basis")
    flags = {r.id: bool((r.config or {}).get("debug_round")) for r in snap.scalars(select(BenchmarkRun))}
    assert flags["bench_26120894c0a326"] and flags["bench_261208c9d52f33"] and not flags["bench_2612081eb2279d"]
    o = analysis.overview(snap, "video_agent")
    assert o["debug_rounds"] >= 2


def test_omni_preset_opens_with_a_full_simulated_matrix(snap):
    from backend.services import omni_eval
    me = snap.scalar(select(ModelEval).where(ModelEval.role == "omni"))
    assert me and me.status == "done" and list(me.models) == list(omni_eval.OMNI_MODELS)
    d = omni_eval.detail(snap, me.id)
    assert all(r["source"] == "simulated" and r["tasks"] == 5 for r in d["rows"]) and set(d["by_source"]) == {"simulated"}
