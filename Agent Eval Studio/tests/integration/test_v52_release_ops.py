"""spec v5.2 (offline, $0): E52-1 judge calibration and freeze readiness, E52-2 fault isolation and resume,
E52-3 report export, E52-4 platform 5.2.0. No scoring, rule, rubric, split, review-policy or text-judge prompt change."""
import json
import shutil
import time
from pathlib import Path

import pytest
from sqlalchemy import select

from backend.core import config
from backend.core.db import session
from backend.core.ids import new_id
from backend.core.versions import PLATFORM_VERSION
from backend.models import (Annotation, BenchmarkRun, DatasetSample, DatasetVersion, EvaluationResult, Execution,
                            HumanReview, Rubric, Task)
from backend.services import annotation, benchmark, dataset as dssvc, execution, workflow
from tests.helpers import bench, make_tasks, make_version

ROOT = Path(__file__).resolve().parents[2]
AGENT = ROOT / "tests" / "fixtures" / "agent"


# ------------------------------------------------------------------ E52-1 judge calibration
def reviewed(tag, mode, ai, human, stage=None, judge="jv-v52"):
    """One scored run plus a human review of it (same shape as the v2 agreement test's records)."""
    tid = make_tasks(f"Generate a 4-second 16:9 video of a heron by a lake, calibration {tag}.")[0]
    with session() as s:
        eid, aid = new_id("exe"), new_id("ann")
        s.add(Execution(id=eid, task_id=tid, agent_version_id="av_real" if mode == "real" else "av_v2", mode=mode,
                        origin=mode, status="succeeded"))
        rows = [{"code": "C1", "dimension": "Subject", "score": 1.0 if ai else 0.0, "verification": "wf:v52stage"}]
        s.add(Annotation(id=aid, execution_id=eid, rubric_id=s.scalar(select(Rubric.id).where(Rubric.task_id == tid)),
                         judge="x", judge_version=judge, scoring_version="scoring-v1", results=rows,
                         weighted_score=1.0 if ai else 0.0, hard_pass=True, success=ai, verdict="pass" if ai else "fail",
                         confidence=1.0))
        ov = [] if ai == human else [{"code": "C1", "from": rows[0]["score"], "to": 1.0 if human else 0.0, "reason": "r",
                                      **({"stage": stage} if stage else {})}]
        s.add(HumanReview(id=new_id("hr"), execution_id=eid, annotation_id=aid, reviewer="leo",
                          decision="override" if ov else "confirm", overrides=ov, final_success=human,
                          final_score=1.0 if human else 0.0))


def test_judge_agreement_reports_confusion_counts_stage_disagreements_and_summary(client):
    before = client.get("/api/judge-agreement").json()["summary"]
    for i, (ai, human, stage) in enumerate([(True, True, None), (True, True, None), (True, False, "v52stage"),
                                            (False, False, None), (False, True, None)]):
        reviewed(f"r{i}", "real", ai, human, stage)            # the second override has no stage tag: found by its code
    reviewed("m0", "mock", True, False, "v52stage")
    out = client.get("/api/judge-agreement").json()
    real = next(r for r in out["rows"] if r["judge_version"] == "jv-v52" and r["origin"] == "real")
    assert (real["tp"], real["tn"], real["fp"], real["fn"], real["n"], real["agreement"]) == (2, 1, 1, 1, 5, 0.6)
    for k in ("judge_version", "rules_version", "text_judge_version", "kind", "origin", "no_verdict", "score_diff",
              "conclusive", "meets_target"):
        assert k in real                                       # every existing field is kept
    mock = next(r for r in out["rows"] if r["judge_version"] == "jv-v52" and r["origin"] == "mock")
    assert (mock["tp"], mock["tn"], mock["fp"], mock["fn"]) == (0, 0, 1, 0)
    st = out["stage_disagreements"]
    assert len(st) <= 5 and [x["count"] for x in st] == sorted((x["count"] for x in st), reverse=True)
    assert {"stage": "v52stage", "count": 3} in st             # two real overrides and the mock one
    s1 = out["summary"]
    assert s1["real_n"] - before["real_n"] == 5
    assert s1["real_fp"] - before["real_fp"] == 1 and s1["real_fn"] - before["real_fn"] == 1
    assert s1["real_n"] == sum(r["n"] for r in out["rows"] if r["origin"] == "real")
    assert s1["real_agreement"] == round(sum(r["tp"] + r["tn"] for r in out["rows"] if r["origin"] == "real") / s1["real_n"], 4)
    assert s1["conclusive"] == (s1["real_n"] >= config.AGREEMENT_MIN_SAMPLES)
    assert set(s1) >= {"real_n", "real_agreement", "real_fp", "real_fn", "conclusive", "meets_target"}


# ------------------------------------------------------------------ E52-1 freeze readiness
def test_freeze_readiness_counts_reviewed_hidden_references_without_naming_them(client, monkeypatch):
    monkeypatch.setattr(config, "HIDDEN_MIN", 0)
    monkeypatch.setattr(config, "HIDDEN_MIN_FRACTION", 0.0)
    secret = "ZQSECRET lighthouse keeper hidden prompt"
    # distinct requirements, so no near-duplicate group straddles the hidden split
    tids = [make_tasks(f"Generate a 6-second 16:9 video: {secret}.")[0],
            make_tasks("Make an 8-second vertical 9:16 clip of a street market at night with subtitles, freeze readiness.")[0],
            make_tasks("Create a 5-second square 1:1 product shot of a ceramic teapot rotating, studio light, readiness.")[0],
            make_tasks("Produce a 10-second cinematic 21:9 aerial of snowy mountains at dawn, no text, readiness.")[0]]
    vid = make_version("v52-freeze", tids, hidden=tuple(tids[:2]))
    bench(vid, "av_v2")                                        # gives each hidden task an execution to reference
    with session() as s:
        did = s.get(DatasetVersion, vid).dataset_id

    def readiness():
        rows = client.get("/api/datasets").json()
        d = next(x for x in rows if x["id"] == did)
        v = next(x for x in d["versions"] if x["id"] == vid)
        one = client.get(f"/api/datasets/{did}").json()
        assert next(x for x in one["versions"] if x["id"] == vid)["freeze_readiness"] == v["freeze_readiness"]
        assert client.get(f"/api/dataset-versions/{vid}").json()["freeze_readiness"] == v["freeze_readiness"]
        assert secret not in json.dumps(v["freeze_readiness"]) and not set(tids) & set(json.dumps(v["freeze_readiness"]).split('"'))
        return v["freeze_readiness"]

    r = readiness()
    assert r == {"hidden_total": 2, "hidden_reviewed": 0, "ready": False, "frozen": False}
    with session() as s:
        v = s.get(DatasetVersion, vid)
        dssvc.prepare_hidden_review(s, v)
        refs = [x.reference_execution_id for x in s.scalars(select(DatasetSample).where(
            DatasetSample.version_id == vid, DatasetSample.split == "hidden"))]
    assert all(refs)
    with session() as s:
        annotation.submit_review(s, refs[0], "leo", "confirm", [], "ok")
    assert readiness() == {"hidden_total": 2, "hidden_reviewed": 1, "ready": False, "frozen": False}
    with session() as s:
        annotation.submit_review(s, refs[1], "leo", "reject_sample", [], "bad reference")
    assert readiness()["hidden_reviewed"] == 1                 # a rejected reference does not count (same as the gate)
    with session() as s:
        annotation.submit_review(s, refs[1], "leo", "confirm", [], "ok now")
    assert readiness() == {"hidden_total": 2, "hidden_reviewed": 2, "ready": True, "frozen": False}
    with session() as s:
        v = s.get(DatasetVersion, vid)
        dssvc.freeze(s, v, "leo")                              # the gate agrees with the pill
    assert readiness()["frozen"] is True


# ------------------------------------------------------------------ E52-2 fault isolation
def _tasks_of(vid):
    with session() as s:
        return [x.task_id for x in benchmark.samples_of(s, vid)]


def _results(rid):
    with session() as s:
        return [r.task_id for r in s.scalars(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == rid))]


def test_one_failing_task_is_recorded_and_the_rest_still_run(monkeypatch):
    vid = make_version("v52-isolate", make_tasks("Generate a 5-second 9:16 video of a paper boat in rain, isolate.", variants=True))
    tasks = _tasks_of(vid)
    assert len(tasks) >= 3
    bad = tasks[1]
    real = execution.execute

    def flaky(s, task, av, **kw):
        if task.id == bad:
            raise TimeoutError("read timed out (simulated)")
        return real(s, task, av, **kw)
    monkeypatch.setattr(execution, "execute", flaky)
    rid = bench(vid, "av_v2")
    with session() as s:
        run = s.get(BenchmarkRun, rid)
        assert run.status == "done" and run.progress == {"done": len(tasks), "total": len(tasks)}
        assert run.metrics["failed_tasks"] == [{"task_id": bad, "error": "TimeoutError: read timed out (simulated)"}]
        assert run.metrics["tasks"] == len(tasks) - 1
    got = _results(rid)
    assert sorted(got) == sorted(t for t in tasks if t != bad)


def test_version_change_still_stops_the_whole_run(monkeypatch):
    vid = make_version("v52-vchange", make_tasks("Generate a 5-second 1:1 video of a kite, version change.", variants=True))

    class Exe:
        error = {"type": "version_changed", "message": "agent version changed mid-run"}
    monkeypatch.setattr(execution, "execute", lambda s, task, av, **kw: Exe())
    rid = bench(vid, "av_v2")
    with session() as s:
        run = s.get(BenchmarkRun, rid)
        assert run.status == "failed" and "version changed" in run.metrics["error"]


# ------------------------------------------------------------------ E52-2 resume
def _wait(rid, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        with session() as s:
            st = s.get(BenchmarkRun, rid).status
        if st not in ("pending", "running") and rid not in benchmark.ACTIVE:
            return st
        time.sleep(0.1)
    raise AssertionError("run did not finish")


def test_resume_a_cancelled_run_does_only_the_missing_samples(client, monkeypatch):
    vid = make_version("v52-resume", make_tasks("Generate a 6-second 16:9 video of a fox on a hill, resume.", variants=True))
    tasks = _tasks_of(vid)
    real, calls = execution.execute, []

    def stop_after_two(s, task, av, **kw):
        calls.append(task.id)
        if len(calls) == 2:
            benchmark.CANCEL.add(rid_box[0])                  # the user presses Cancel while task 2 runs
        return real(s, task, av, **kw)
    rid_box = []
    with session() as s:
        rid_box.append(benchmark.create(s, vid, "av_v2").id)
    rid = rid_box[0]
    monkeypatch.setattr(execution, "execute", stop_after_two)
    benchmark.start(rid, background=False)
    monkeypatch.setattr(execution, "execute", real)
    with session() as s:
        assert s.get(BenchmarkRun, rid).status == "cancelled"
    first = _results(rid)
    assert 1 <= len(first) < len(tasks)
    r = client.post(f"/api/benchmarks/{rid}/resume")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["done"] == len(first) and body["total"] == len(tasks) and body["remaining"] == len(tasks) - len(first)
    assert _wait(rid) == "done"
    got = _results(rid)
    assert sorted(got) == sorted(tasks) and len(got) == len(set(got))   # every sample once, none twice
    assert set(first) <= set(got)
    with session() as s:
        run = s.get(BenchmarkRun, rid)
        assert run.progress == {"done": len(tasks), "total": len(tasks)} and run.metrics["tasks"] == len(tasks)
        assert "error" not in run.metrics
    assert client.post(f"/api/benchmarks/{rid}/resume").status_code == 409        # a finished run is not resumable
    assert client.post("/api/benchmarks/bench_missing/resume").status_code == 404


def test_resume_a_failed_run(client, monkeypatch):
    vid = make_version("v52-resume-failed", make_tasks("Generate a 4-second 16:9 video of a tram, resume failed.", variants=True))
    tasks = _tasks_of(vid)
    real = execution.execute

    def down(s, task, av, **kw):
        raise ConnectionError("agent unreachable (simulated)")
    monkeypatch.setattr(execution, "execute", down)
    rid = bench(vid, "av_v2")
    monkeypatch.setattr(execution, "execute", real)
    with session() as s:
        run = s.get(BenchmarkRun, rid)
        assert run.status == "failed" and len(run.metrics["failed_tasks"]) == len(tasks)
    assert client.post(f"/api/benchmarks/{rid}/resume").status_code == 200
    assert _wait(rid) == "done"
    got = _results(rid)
    assert sorted(got) == sorted(tasks)
    with session() as s:
        assert "failed_tasks" not in s.get(BenchmarkRun, rid).metrics           # this attempt had no errors


# ------------------------------------------------------------------ E52-3 report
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


def test_report_export_markdown_and_html(client, agent_copy):
    late = _import(agent_copy, "v52rep1", "2051-01-01 00:00:00")
    early = _import(agent_copy, "v52rep0", "2050-01-01 00:00:00")
    with session() as s:
        hidden_titles = [s.get(Task, x.task_id).title for x in s.scalars(select(DatasetSample).where(
            DatasetSample.split == "hidden"))]
        all_titles = [t.title for t in s.scalars(select(Task)) if len(t.title or "") > 12]
    r = client.get("/api/benchmarks/report", params={"ids": f"{late},{early}", "format": "md"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/markdown")
    assert r.headers["content-disposition"].startswith('attachment; filename="eval_report_') and r.headers["content-disposition"].endswith('.md"')
    md = r.text
    assert md.index("WF·v52rep0") < md.index("WF·v52rep1")                 # chronological, not in the order given
    assert "## Stage-by-stage pass rate" in md and "## AI vs human judge calibration" in md
    assert "## Executive summary" in md and f"Platform version: {PLATFORM_VERSION}" in md
    assert "| Storyboard |" in md or "| Intake |" in md
    assert not [t for t in hidden_titles if t and t in md]                 # nothing hidden, in fact no task text at all
    assert not [t for t in all_titles if t in md]
    h = client.get("/api/benchmarks/report", params={"ids": f"{early},{late}", "format": "html", "lang": "zh"})
    assert h.status_code == 200 and h.headers["content-type"].startswith("text/html")
    assert h.headers["content-disposition"].endswith('.html"')
    page = h.text
    assert page.startswith("<!DOCTYPE html>") and "<style>" in page and "@media print" in page
    assert "Agent 评测报告" in page and "分阶段通过率" in page and "AI 与人工评审校准" in page
    assert page.index("WF·v52rep0") < page.index("WF·v52rep1")
    assert any(f'class="n {tone}"' in page for tone in ("good", "warn", "bad"))     # heat-tinted stage cells
    assert not [t for t in all_titles if t in page]
    assert client.get("/api/benchmarks/report", params={"ids": early, "format": "pdf"}).status_code == 400
    assert client.get("/api/benchmarks/report", params={"ids": "", "format": "md"}).status_code == 400
    assert client.get("/api/benchmarks/report", params={"format": "md"}).status_code == 400


def test_report_on_a_hidden_split_run_masks_everything(client):
    secret = "ZQHIDDEN orchard drone secret take"
    tids = make_tasks(f"Generate a 6-second 16:9 video: {secret}.", variants=True)
    vid = make_version("v52-report-hidden", tids, hidden=tuple(tids))
    rid = bench(vid, "av_v2")
    md = client.get("/api/benchmarks/report", params={"ids": rid}).text
    assert "ZQHIDDEN" not in md and "orchard" not in md and "Hidden test samples are counted, never shown." in md


# ------------------------------------------------------------------ E52-4
def test_platform_version_is_reported_and_contract_identifiers_are_unchanged(client):
    # v5.2 shipped 5.2.0 with docs/V5.2_Spec.md; the exact current release is pinned by its own test (v5.3:
    # test_v53_closed_loop.py). The contract identifiers below must never move.
    m = client.get("/api/meta").json()
    assert m["platform_version"] == PLATFORM_VERSION and m["spec"] == m["versions"]["SPEC_DOC"]
    v = m["versions"]
    assert (v["WORKFLOW_RUBRIC"], v["WORKFLOW_SCORING"], v["SPLIT_POLICY"], v["REVIEW_POLICY"], v["STAGE_SCORING"],
            v["TAXONOMY_VERSION"], v["SCORING_VERSION"]) == \
        ("wf-rubric-v1", "wf-scoring-v1", "split-v2", "review-policy-v2", "stage-scoring-v1", "tax-v1", "scoring-v1")
    from backend.evaluation import text_judge, workflow_rules
    assert workflow_rules.RULES_VERSION == "wf-rules-v1" and text_judge.version() == f"text:{text_judge.model()}:pdcadd09c"
    assert json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))["version"] == PLATFORM_VERSION
    assert client.get("/openapi.json").json()["info"]["version"] == PLATFORM_VERSION
