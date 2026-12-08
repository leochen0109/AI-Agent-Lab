"""2026-12-08 Studio cleanup: four primary models, readable release names, Release v1 as the default focus with legacy V4
behind a toggle, and the real-data snapshot's invariants. Offline, $0. The snapshot checks open a copy of
snapshots/ldps_v53_realdata.db.gz in its own SQLAlchemy session; the shared test database is not touched."""
import gzip
import re
import shutil
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from backend.models import (AccessLog, AgentVersion, BenchmarkRun, DatasetSample, DatasetVersion, EvaluationResult,
                            HumanReview, ImprovementRecord)
from backend.services import analysis, demo_evidence, focus, models_catalog, visibility

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "snapshots" / "ldps_v53_realdata.db.gz"
RELEASE_V1, BASELINE, STAGE8 = "dsv_26120677929b0b", "bench_26120661cc81b8", "imp_2612072e03dea0"


# ------------------------------------------------------------------ model selector
def test_the_selector_leads_with_four_primary_models_and_keeps_the_full_catalog(client):
    c = client.get("/api/models/catalog").json()
    assert [(p["id"], p["tag"]) for p in c["primary"]] == [
        ("qwen4-max", "SOTA · LLM / Improver"), ("qwen3.8-max", "SOTA · Independent Judge"),
        ("qwen-max", "Baseline Judge · v5.2"), ("qwen3.8-flash", "Fast / Low-cost")]
    assert all(p["live"] is None for p in c["primary"])                      # offline: no live list, no call
    full = {m["id"] for g in c["groups"] for m in g["models"]}
    assert {"deepseek-v4-pro", "glm-5.4", "qwen3.7-plus"} <= full             # "More models" still has everything
    # per role: the vision judge keeps only the multimodal presets
    assert [p["id"] for p in models_catalog.catalog("vlm_model")["primary"]] == ["qwen4-max", "qwen3.8-max"]
    assert [p["id"] for p in models_catalog.catalog("text_judge_model")["primary"]] == ["qwen4-max", "qwen3.8-max", "qwen-max", "qwen3.8-flash"]
    assert client.get("/api/models").json()["primary"] == ["qwen4-max", "qwen3.8-max", "qwen-max", "qwen3.8-flash"]
    # a custom name is still accepted
    assert client.post("/api/models", json={"llm_model": "qwen-custom-x"}).json()["active"]["llm_model"] == "qwen-custom-x"
    client.post("/api/models", json={"llm_model": None})


def test_without_a_frozen_release_nothing_is_legacy_and_scope_release_changes_nothing(client):
    """A fresh or seeded database keeps every view as before (the e2e suite relies on this)."""
    f = client.get("/api/focus").json()
    if f["release"] is None:
        assert f["legacy"]["dataset_ids"] == []
        a = client.get("/api/overview", params={"domain_id": "video_agent"}).json()
        b = client.get("/api/overview", params={"domain_id": "video_agent", "scope": "release"}).json()
        assert a["kpi"] == b["kpi"] and len(a["trend"]) == len(b["trend"])
    assert all("legacy" in r and "display_label" in r for r in client.get("/api/benchmarks").json())
    assert client.get("/api/overview", params={"scope": "x"}).status_code == 400


def test_display_names_keep_the_exact_identity():
    av = AgentVersion(id="av_x", agent_id="agt_wanjing", key="wanjing-workflow@0.1.0+c392dcc7", label="WF·c392dc",
                      version="0.1.0+6fa2d4d2", kind="real", profile={"eval_mode": "workflow"})
    assert focus.display_label(av) == "Video Agent v5.2" and focus.subtitle(av) == "WF·c392dc · 0.1.0+c392dcc7"
    rep = AgentVersion(id="av_y", agent_id="agt_wanjing", key="wanjing-workflow@report:v4_run1", label="WF·v4_run1",
                       version="v4_run1", kind="real", profile={"eval_mode": "workflow", "imported_report": "v4_run1"})
    assert focus.display_label(rep) == "Video Agent V4 · run 1"
    new = AgentVersion(id="av_z", agent_id="agt_wanjing", key="wanjing-workflow@0.1.0+abcdef12", label="WF·abcdef",
                       version="0.1.0+abcdef12", kind="real", profile={"eval_mode": "workflow", "display_label": "Video Agent v5.3"})
    assert focus.display_label(new) == "Video Agent v5.3"
    plain = AgentVersion(id="av_w", agent_id="agt_mock", key="mock-video-agent@1.0", label="V1", version="1.0", kind="mock", profile={})
    assert focus.display_label(plain) == "V1"


# ------------------------------------------------------------------ the real-data snapshot
def _upgraded(eng):
    """The server upgrades a snapshot's schema when it opens it; the tests do the same."""
    from backend import migrate
    from backend.core.db import Base
    Base.metadata.create_all(eng)
    migrate.upgrade(eng)
    return eng


@pytest.fixture(scope="module")
def snap(tmp_path_factory):
    if not SNAPSHOT.exists():
        pytest.skip("no real-data snapshot in this checkout")
    db = tmp_path_factory.mktemp("snap") / "ldps.db"
    with gzip.open(SNAPSHOT, "rb") as src, open(db, "wb") as dst:
        shutil.copyfileobj(src, dst)
    eng = _upgraded(create_engine(f"sqlite:///{db.as_posix()}"))
    with Session(eng) as s:
        yield s, db
    eng.dispose()


def test_snapshot_keeps_release_v1_reviews_baseline_and_stage8(snap):
    s, db = snap
    rel = s.get(DatasetVersion, RELEASE_V1)
    assert rel.status == "frozen" and rel.sample_count == 54 and rel.frozen_by == "Leon"
    hidden = set(s.scalars(select(DatasetSample.task_id).where(DatasetSample.version_id == RELEASE_V1, DatasetSample.split == "hidden")))
    assert len(hidden) == 12
    reviewed = {t for (t,) in s.execute(select(DatasetSample.task_id).join(HumanReview, HumanReview.execution_id == DatasetSample.reference_execution_id)
                                        .where(DatasetSample.version_id == RELEASE_V1, DatasetSample.split == "hidden"))}
    assert reviewed == hidden                                                 # 12/12 hidden references human-reviewed
    assert s.scalar(select(func.count()).select_from(AccessLog)) >= 70
    base = s.get(BenchmarkRun, BASELINE)
    assert base.status == "done" and base.dataset_version_id == RELEASE_V1
    assert s.scalar(select(func.count()).select_from(EvaluationResult).where(EvaluationResult.benchmark_run_id == BASELINE)) == 54
    assert s.get(ImprovementRecord, STAGE8) is not None
    assert not re.search(rb"sk-[A-Za-z0-9]{16,}", db.read_bytes())          # 0 secrets


def test_snapshot_opens_on_release_v1_with_legacy_v4_behind_the_toggle(snap):
    s, _ = snap
    sc = focus.scope(s)
    assert sc.release.id == RELEASE_V1
    info = focus.info(s)
    assert info["release"]["label"] == "Release v1" and info["release"]["baseline_run_id"] == BASELINE
    assert info["names"]["WF·c392dc"]["display"] == "Video Agent v5.2" and "c392dcc7" in info["names"]["WF·c392dc"]["subtitle"]
    assert {"WF·6fa2d4", "WF·6063b6", "WF·baseline", "WF·v4_run1"} <= set(info["legacy"]["agent_labels"])
    v4 = [r for r in s.scalars(select(BenchmarkRun)) if r.name.endswith("imported report")]
    assert v4 and all(sc.run_legacy(r) for r in v4)
    assert not sc.run_legacy(s.get(BenchmarkRun, BASELINE))
    o = analysis.overview(s, "video_agent", release_only=True)
    assert o["kpi"]["total_tasks"] == 54 and o["focus"]["release_version_id"] == RELEASE_V1
    # release KPIs only; the trend keeps the V4 fixture history as its own dataset tab (2026-12-08)
    assert all(p["dataset_version_id"] == RELEASE_V1 or p["dataset"].startswith("V4 workflow fixtures") for p in o["workflow_trend"])
    every = analysis.overview(s, "video_agent")
    assert o["kpi"]["pending_reviews"] < every["kpi"]["pending_reviews"]
    assert info["legacy"]["open_reviews"] == every["kpi"]["pending_reviews"] - o["kpi"]["pending_reviews"]
    hidden = visibility.hidden_task_ids(s)
    assert hidden and hidden <= sc.release_task_ids                         # hidden tasks are in focus, never legacy


def test_snapshot_guided_demo_evidence_has_no_nulls(snap):
    s, _ = snap
    ev = demo_evidence.evidence(s)
    assert [k for k, v in ev.items() if v is None] == []
    assert ev["dataset_version_id"] == RELEASE_V1


# ------------------------------------------------------------------ Core-14 and same-caliber trends (2026-12-08)
def test_core14_is_a_fixed_rule_based_subset_without_hidden_tasks(snap):
    from backend.services import subsets
    s, _ = snap
    spec = subsets.SUBSETS[subsets.CORE]
    rows = {x.task_id: x.split for x in s.scalars(select(DatasetSample).where(DatasetSample.version_id == RELEASE_V1))}
    assert len(spec["task_ids"]) == 14 and all(rows[t] in ("dev", "val") for t in spec["task_ids"])
    import hashlib
    from collections import defaultdict
    from backend.models import Task
    by = defaultdict(list)
    for t in s.scalars(select(Task).where(Task.id.in_([k for k, v in rows.items() if v in ("dev", "val")]))):
        by[t.subcategory].append(t.id)
    h = lambda t: hashlib.sha256((t + "core-v1").encode()).hexdigest()  # noqa: E731
    want = []
    for cat, ids in sorted(by.items()):
        ids = sorted(ids, key=h)
        if cat == "edit":
            want += [t for t in ids if rows[t] == "dev"][:2] + [t for t in ids if rows[t] == "val"][:1]
        else:
            want += ids[:2 if cat == "edge_case" else 1]
    assert sorted(want) == sorted(spec["task_ids"])                      # the rule, not a hand pick


def test_slice_reuses_the_baseline_and_trends_never_mix_task_sets(tmp_path):
    from backend.services import subsets
    db = tmp_path / "ldps.db"
    with gzip.open(SNAPSHOT, "rb") as src, open(db, "wb") as dst:
        shutil.copyfileobj(src, dst)
    eng = _upgraded(create_engine(f"sqlite:///{db.as_posix()}"))
    with Session(eng) as s:
        n_exec = s.scalar(select(func.count()).select_from(__import__("backend.models", fromlist=["Execution"]).Execution))
        sl = subsets.slice_run(s, BASELINE)
        assert subsets.slice_run(s, BASELINE).id == sl.id                 # idempotent
        assert sl.metrics["tasks"] == 14 and (sl.config or {})["derived_from"] == BASELINE
        assert s.scalar(select(func.count()).select_from(__import__("backend.models", fromlist=["Execution"]).Execution)) == n_exec
        base = {x.task_id: (x.success, x.weighted_score) for x in s.scalars(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == BASELINE))}
        for x in s.scalars(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == sl.id)):
            assert base[x.task_id] == (x.success, x.weighted_score)       # the full run's own numbers
        o = analysis.overview(s, "video_agent", release_only=True)
        groups = {}
        for p in o["workflow_trend"]:
            groups.setdefault(p["group"], set()).add(p["task_count"])
        assert all(len(v) == 1 for v in groups.values())                  # one task count per line
        assert f"{RELEASE_V1}|core-14" in groups and RELEASE_V1 in groups
        assert any(p["dataset"].startswith("V4 workflow fixtures") for p in o["workflow_trend"])   # V4 history shown
    eng.dispose()
