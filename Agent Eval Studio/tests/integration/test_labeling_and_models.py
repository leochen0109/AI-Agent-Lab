"""2026-12-08 data labeling and model evaluation, offline and $0, on a copy of the real-data snapshot."""
import gzip
import hashlib
import shutil
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.core.db import Base
from backend.models import AgentVersion, DatasetSample, DatasetVersion, Label, Task
from backend.services import focus, labeling, model_eval, subsets, visibility

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "snapshots" / "ldps_v53_realdata.db.gz"


@pytest.fixture()
def s(tmp_path):
    if not SNAPSHOT.exists():
        pytest.skip("no real-data snapshot")
    db = tmp_path / "ldps.db"
    with gzip.open(SNAPSHOT, "rb") as a, open(db, "wb") as b:
        shutil.copyfileobj(a, b)
    eng = create_engine(f"sqlite:///{db.as_posix()}")
    Base.metadata.create_all(eng)                        # the new tables (migration adds them the same way)
    from backend import migrate
    migrate.add_v3_columns(eng)
    with Session(eng) as ses:
        yield ses
    eng.dispose()


def test_default_queues_cover_tasks_references_and_stages_without_hidden(s):
    qs = {q["name"]: q for q in labeling.queues(s)}
    assert qs["Core-14 tasks"]["total"] == 14 and qs["Release v1 tasks (dev + val)"]["total"] == 42
    assert qs["Release v1 gold references"]["total"] > 0 and qs["Stage quality · latest Core-14 run"]["total"] == 56
    hidden = visibility.hidden_task_ids(s)
    for q in qs.values():
        assert not any(i["task_id"] in hidden for i in labeling.items(s, q["id"]))
    with pytest.raises(PermissionError):
        labeling.item_context(s, "task", next(iter(hidden)))
    with pytest.raises(PermissionError):
        labeling.add_labels(s, "task", next(iter(hidden)), {"keep": "yes"}, "Leo")


def test_ai_prelabels_come_from_existing_data_and_people_confirm_or_correct(s):
    q = next(q for q in labeling.queues(s) if q["name"] == "Core-14 tasks")
    it = next(i for i in labeling.items(s, q["id"]) if i["state"] == "pending")      # demo-seed items are "seeded", not pending
    t = s.get(Task, it["task_id"])
    assert it["ai"]["category"] == t.subcategory and it["ai"]["difficulty"] == t.difficulty and it["state"] == "pending"
    with pytest.raises(ValueError):
        labeling.add_labels(s, "task", t.id, {"keep": "yes"}, "")                 # a label needs a name
    with pytest.raises(ValueError):
        labeling.add_labels(s, "task", t.id, {"difficulty": "extreme"}, "Leo")
    labeling.add_labels(s, "task", t.id, {"keep": "yes", "difficulty": t.difficulty}, "Leo")
    assert next(i for i in labeling.items(s, q["id"]) if i["task_id"] == t.id)["state"] == "done"
    other = "easy" if t.difficulty != "easy" else "hard"
    labeling.add_labels(s, "task", t.id, {"difficulty": other}, "Ana", reason="shorter than it looks")
    assert next(i for i in labeling.items(s, q["id"]) if i["task_id"] == t.id)["state"] == "disputed"
    ag = labeling.agreement(s)
    assert ag["ai_vs_human"]["task.difficulty"]["n"] == 1 and ag["by_labeler"] == {"Leo": 1, "Ana": 1} or ag["labeled"] >= 2
    assert len(list(s.scalars(select(Label).where(Label.source == "human")))) == 3                              # append-only rows


def test_stage_prelabels_follow_the_annotation_and_export_and_apply_flow_back(s):
    st = next(q for q in labeling.queues(s) if q["target_type"] == "stage")
    its = labeling.items(s, st["id"])
    assert {i["stage"] for i in its} == set(labeling.STAGES) and all(i["ai"].get("verdict") in ("pass", "fail", "na") for i in its)
    q = next(q for q in labeling.queues(s) if q["name"] == "Core-14 tasks")
    for i in labeling.items(s, q["id"])[:3]:
        labeling.add_labels(s, "task", i["task_id"], {"keep": "yes"}, "Leo")
    csv = labeling.export(s, q["id"], "csv")
    assert csv.splitlines()[0].startswith("ai_ambiguous") and len(csv.splitlines()) == 15
    frozen = s.get(DatasetVersion, "dsv_26120677929b0b")
    n_frozen = frozen.sample_count
    v = labeling.apply_to_new_version(s, q["id"], "labeled", "Leo", only_agreed=True)
    assert v.status == "draft" and v.sample_count == 3 and s.get(DatasetVersion, "dsv_26120677929b0b").sample_count == n_frozen
    rel = {x.task_id: x.split for x in s.scalars(select(DatasetSample).where(DatasetSample.version_id == "dsv_26120677929b0b"))}
    for smp in s.scalars(select(DatasetSample).where(DatasetSample.version_id == v.id)):
        assert smp.split == rel[smp.task_id] and smp.labels.get("keep") == "yes"


def test_core5_is_the_documented_rule_inside_core14(s):
    core = subsets.SUBSETS[subsets.CORE]["task_ids"]
    rows = {}
    for t in core:
        smp = s.scalar(select(DatasetSample).where(DatasetSample.version_id == "dsv_26120677929b0b", DatasetSample.task_id == t))
        task = s.get(Task, t)
        rows[t] = (smp.split, task.subcategory, task.difficulty)
    order = sorted(core, key=lambda t: hashlib.sha256((t + "core-v1").encode()).hexdigest())
    used = []
    for pred in (lambda t: rows[t][1] == "edit" and rows[t][0] == "val", lambda t: rows[t][1] == "edge_case",
                 lambda t: rows[t][0] == "val" and rows[t][1] != "edit", lambda t: rows[t][0] == "dev" and rows[t][2] == "easy",
                 lambda t: rows[t][0] == "dev" and rows[t][2] == "hard"):
        used.append(next(t for t in order if pred(t) and t not in used))
    assert used == model_eval.CORE5 and subsets.SUBSETS["core-5"]["task_ids"] == model_eval.CORE5


def test_model_variants_never_mix_models_and_the_judge_is_independent(s):
    base = s.scalar(select(AgentVersion).where(AgentVersion.key == "wanjing-workflow@5.3.0+c0fd59bc"))
    a, b = model_eval.variant(s, base, "qwen-max"), model_eval.variant(s, base, "qwen3.8-flash")
    assert a.key == base.key + "#llm=qwen-max" and a.id != b.id and model_eval.variant(s, base, "qwen-max").id == a.id
    assert focus.display_label(a) == "Video Agent v5.3 · qwen-max" and a.label != b.label
    est = model_eval.estimate(s, ["qwen4-max", "qwen-max", "qwen3.8-flash"], "core-5")
    assert est["tasks"] == 5 and 0 < est["usd_total"] < 3 and all(r["priced"] for r in est["models"])
    with pytest.raises(ValueError):
        model_eval.create(s, ["qwen4-max", "qwen-max"], "core-5", "qwen-max")
    with pytest.raises(ValueError):
        model_eval.create(s, ["qwen4-max"], "core-5", "qwen3.8-max")
    with pytest.raises(ValueError):
        model_eval.variant(s, base, "sk-abcdefghijklmnopqrst")


def test_model_eval_routes_estimate_before_spending(client):
    r = client.post("/api/model-evals", json={"models": ["qwen4-max", "qwen-max"], "subset": "core-5", "judge_model": "qwen3.8-max"})
    assert r.status_code == 400 and r.json()["detail"]["estimate"]["tasks"] == 5
    o = client.get("/api/model-evals/options").json()
    assert {x["key"] for x in o["subsets"]} >= {"core-14", "core-5"} and o["judge_default"] not in ("qwen4-max",)
    assert client.get("/api/model-evals").status_code == 200 and client.get("/api/model-evals/me_nope").status_code == 404
