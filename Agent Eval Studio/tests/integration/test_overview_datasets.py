"""Overview per-dataset trend (offline, $0): dataset labels are not doubled ("Release v1 v1"), trend points carry what
the dataset tabs and the single-run baseline card show, and the Workflow Impact strip compares runs on one dataset."""
import copy
import json
import shutil
import time
from pathlib import Path

import pytest

from backend.core import config
from backend.core.db import session
from backend.core.ids import new_id
from backend.models import BenchmarkRun, DatasetVersion
from backend.services import analysis, workflow
from tests.helpers import make_tasks, make_version

AGENT = Path(__file__).resolve().parents[1] / "fixtures" / "agent"
ENRICHED = ("dataset_tier", "sample_count", "by_split", "hard_pass_rate", "shots_clean_rate", "unknown_refs", "edits",
            "edits_passed", "stage_pass_rate")


@pytest.fixture()
def agent_copy(tmp_path, monkeypatch):
    root = tmp_path / "agent"
    shutil.copytree(AGENT, root)
    monkeypatch.setattr(config, "VIDEO_AGENT_DIR", root)
    return root


def _import(root: Path, label: str, started: str) -> str:
    r = json.loads((root / "reports" / "V4" / "eval_small.json").read_text(encoding="utf-8"))
    r["label"], r["started"] = label, started
    (root / "reports" / "V4" / f"eval_{label}.json").write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
    with session() as s:
        workflow.ensure_agent(s)
        return workflow.import_report(s, f"reports/V4/eval_{label}.json", root).id


def test_dataset_label_keeps_a_version_the_name_already_has():
    assert analysis.dataset_label("Video Agent Workflow Release v1", 1) == "Video Agent Workflow Release v1"
    assert analysis.dataset_label("Video Agent Workflow Release V1", 1) == "Video Agent Workflow Release V1"
    assert analysis.dataset_label("V4 workflow fixtures", 3) == "V4 workflow fixtures v3"
    assert analysis.dataset_label("Release v1", 2) == "Release v1 v2"          # a different version is still named


def test_trend_points_are_enriched_and_impact_stays_on_one_dataset(client, agent_copy):
    early = _import(agent_copy, "ovds0", "2060-01-01 00:00:00")
    late = _import(agent_copy, "ovds1", "2061-01-01 00:00:00")
    # a harder release suite with a single run, made most recently: it must not become the strip's "latest"
    vid = make_version("Overview Release Suite v1", make_tasks("Generate a 6-second 16:9 video of a ferry at dusk, overview."))
    with session() as s:
        src = s.get(BenchmarkRun, late)
        rel = BenchmarkRun(id=new_id("bench"), name="release single run", dataset_version_id=vid,
                           agent_version_id=src.agent_version_id, rubric_version=src.rubric_version,
                           judge_version=src.judge_version, scoring_version=src.scoring_version, splits=src.splits,
                           config={}, status="done", progress={"done": 1, "total": 1}, domain_id="video_agent",
                           metrics={**copy.deepcopy(src.metrics), "success_rate": 0.1, "by_split": {"dev": 0.2, "hidden": 0.0}},
                           stage_metrics=copy.deepcopy(src.stage_metrics), created_at=time.time())
        s.add(rel)
        s.flush()
        rid, fixtures_dv = rel.id, src.dataset_version_id
        assert s.get(DatasetVersion, vid).version == 1
    o = client.get("/api/overview").json()
    wf = {p["run_id"]: p for p in o["workflow_trend"]}
    assert {early, late, rid} <= set(wf)
    assert all(" v1 v1" not in p["dataset"] for p in o["trend"])
    assert wf[rid]["dataset"] == "Overview Release Suite v1"
    assert wf[early]["dataset"] and wf[early]["dataset"].count(" v") >= 1             # a name without a version gets one
    for k in ENRICHED:
        assert k in wf[early] and k in wf[rid]
    p = wf[rid]
    assert p["dataset_tier"] == "release" and p["sample_count"] == 1 and p["by_split"] == {"dev": 0.2, "hidden": 0.0}
    assert p["stage_pass_rate"] == wf[late]["stage_pass_rate"] and all(0 <= v <= 1 for v in p["stage_pass_rate"].values())
    with session() as s:
        m = s.get(BenchmarkRun, early).metrics
    e = wf[early]
    assert (e["hard_pass_rate"], e["shots_clean_rate"], e["unknown_refs"], e["edits"], e["edits_passed"]) == (
        m["hard_pass_rate"], m["workflow"]["shots_clean_rate"], m["workflow"]["unknown_refs"], m["workflow"]["edits"],
        m["workflow"]["edits_passed"])
    # the strip compares runs on one dataset version, even though the most recent run is on another
    w = o["workflow_impact"]
    assert w["same_dataset"] is True
    assert wf[w["baseline"]["run_id"]]["dataset_version_id"] == wf[w["latest"]["run_id"]]["dataset_version_id"] == fixtures_dv
    assert rid not in (w["baseline"]["run_id"], w["latest"]["run_id"])
    order = [q["run_id"] for q in o["workflow_trend"] if q["dataset_version_id"] == fixtures_dv]
    assert w["baseline"]["run_id"] == order[0] and w["latest"]["run_id"] == order[-1]


def test_impact_falls_back_across_datasets_only_when_no_dataset_has_two_runs():
    pts = [{"run_id": "a", "dataset_version_id": "d1", "created_at": 1, "label": "A", "dataset": "x", "pinned": False},
           {"run_id": "b", "dataset_version_id": "d2", "created_at": 2, "label": "B", "dataset": "y", "pinned": False}]

    class S:
        def get(self, model, rid):
            return BenchmarkRun(id=rid, metrics={"success_rate": 0.5, "workflow": {"shots_clean_rate": 0.5, "unknown_refs": 1,
                                                                                  "edits": 2, "edits_passed": 1}})
    w = analysis.workflow_impact(S(), pts)
    assert (w["baseline"]["run_id"], w["latest"]["run_id"], w["same_dataset"]) == ("a", "b", False)
    # with two datasets of two runs each, the larger group wins; equal sizes go to the dataset run most recently
    more = pts + [{**pts[0], "run_id": "c", "created_at": 3}, {**pts[1], "run_id": "d", "created_at": 4},
                  {**pts[1], "run_id": "e", "created_at": 5}]
    w = analysis.workflow_impact(S(), more)
    assert (w["baseline"]["run_id"], w["latest"]["run_id"], w["same_dataset"]) == ("b", "e", True)
    tie = pts + [{**pts[0], "run_id": "c", "created_at": 9}, {**pts[1], "run_id": "d", "created_at": 4}]
    w = analysis.workflow_impact(S(), tie)
    assert (w["baseline"]["run_id"], w["latest"]["run_id"]) == ("a", "c")
