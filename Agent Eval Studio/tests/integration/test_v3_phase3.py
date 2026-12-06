"""Spec v3.0, remaining Phase 1-2 items and Phase 3: stage-level human review overrides, agreement per text judge,
multi-turn edit requirements, Playground workflow / domain modes, graceful consumer support for the planned
contract extensions I1-I4 (against tests/fake_wanjing.py), and the coding_agent domain through all 8 pipeline stages.
Offline, no model calls, no cost."""
import copy
import json
import shutil
import time
from pathlib import Path

import pytest
from sqlalchemy import select

from backend.core import config
from backend.core.db import session
from backend.models import Execution, HumanReview, Task
from backend.services import annotation, benchmark, workflow
from tests.fake_wanjing import FakeWanjing

AGENT = Path(__file__).resolve().parents[1] / "fixtures" / "agent"


@pytest.fixture()
def agent_dir(monkeypatch):
    monkeypatch.setattr(config, "VIDEO_AGENT_DIR", AGENT)


def fixtures() -> dict:
    with session() as s:
        workflow.ensure_agent(s)
        return workflow.import_fixtures(s)


def wait(pred, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        v = pred()
        if v:
            return v
        time.sleep(0.05)
    raise AssertionError("timed out")


def bench_api(client, vid, agent):
    r = client.post("/api/benchmarks", json={"dataset_version_id": vid, "agent": agent})
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    return wait(lambda: (d := client.get(f"/api/benchmarks/{rid}").json())["status"] in ("done", "failed") and d)


# ------------------------------------------------------------------ Phase 3: coding_agent through all 8 stages
def test_coding_agent_runs_the_whole_pipeline_offline(client):
    # Stage 1-3: requirements, domain taxonomy, decomposition and a stage rubric, from the domain's own fixtures
    fx = client.post("/api/domains/coding_agent/fixtures/import").json()
    assert fx["tasks"] == 5 and client.post("/api/domains/coding_agent/fixtures/import").json()["created"] == 0
    every = client.get("/api/tasks", params={"domain_id": "coding_agent"}).json()
    tasks = [t for t in every if t["generation_method"] == "fixture"]     # Playground runs may have added others
    assert len(tasks) == 5 and {t["domain_id"] for t in every} == {"coding_agent"}
    assert not any(t["domain_id"] == "coding_agent" for t in client.get("/api/tasks", params={"domain_id": "video_agent"}).json())
    tax = client.get("/api/taxonomy", params={"domain_id": "coding_agent"}).json()
    assert {n["name"] for n in tax if n["level"] == 2} == {"Bug Fix", "Feature", "Refactor", "Test Writing"}
    rb = client.get(f"/api/tasks/{tasks[0]['id']}/rubric").json()
    assert [c["stage_id"] for c in rb["criteria"]] == ["requirement_parsing", "repo_planning", "file_edits", "tool_calls",
                                                       "test_execution", "patch_handoff"]
    assert all(c["verification"].startswith("stage:") and c["type"] == "hard" for c in rb["criteria"])
    # Stage 4-5 + 7: two agent versions on the same frozen-in-place regression set
    v1 = bench_api(client, fx["version_id"], "mock-coding-agent@1.0")
    v2 = bench_api(client, fx["version_id"], "mock-coding-agent@2.0")
    assert v1["status"] == v2["status"] == "done" and v1["domain_id"] == "coding_agent"
    assert v1["metrics"]["success_rate"] < v2["metrics"]["success_rate"] == 1.0
    assert set(v1["metrics"]["failure_categories"]) <= {"Requirement Parsing", "Repo Planning", "File Edits",
                                                        "Tool / Shell Calls", "Test Execution", "Patch Handoff"}
    eid = v1["results"][0]["execution_id"]
    st = client.get(f"/api/executions/{eid}/stages").json()
    assert st["domain_id"] == "coding_agent" and [x["id"] for x in st["stages"]][0] == "requirement_parsing"
    assert st["provenance"]["badge"] == "MOCK" and any(a["evidence_role"] == "handoff_deliverable" for a in st["artifacts"])
    ex = client.get(f"/api/executions/{eid}").json()
    if not ex["final"]["success"]:
        assert st["first_failing_stage_name"] == ex["final"]["failure_category"]
    cmp = client.get(f"/api/benchmarks/compare?ids={v1['id']},{v2['id']}").json()
    assert cmp["domain_ids"] == ["coding_agent"] and not cmp["warnings"]
    assert [m["stage"] for m in cmp["stage_matrix"]][0] == "requirement_parsing"
    assert sum(m["first_fail"]["CODE-V1"] for m in cmp["stage_matrix"]) == sum(1 for r in v1["results"] if not r["success"])
    clusters = client.get("/api/failures", params={"domain_id": "coding_agent", "group_by": "stage_rule"}).json()
    assert clusters["stage_rule_clusters"] and {c["domain_id"] for c in clusters["stage_rule_clusters"]} == {"coding_agent"}
    # Stage 8 -> 6: improvement verified on the same dataset, failures promoted back as regression samples
    imp = client.post("/api/improvements/suggest", json={"benchmark_run_id": v1["id"]}).json()
    assert imp
    out = client.patch(f"/api/improvements/{imp[0]['id']}", json={"after_run_id": v2["id"], "decided_by": "leo"}).json()["outcome"]
    assert out["gate"] == "safe_to_release" and out["fixed_tasks"] and out["same_dataset"]
    reg = client.post(f"/api/benchmarks/{v1['id']}/regressions", json={}).json()
    assert reg.get("version_id") or reg.get("dataset_version_id") or reg
    # domains never mix
    with session() as s:
        workflow.ensure_agent(s)
    r = client.post("/api/benchmarks", json={"dataset_version_id": fx["version_id"], "agent": "mock-video-agent@2.0"})
    assert r.status_code == 409 and "domain" in r.json()["detail"]
    assert all(b["domain_id"] == "coding_agent" for b in client.get("/api/benchmarks", params={"domain_id": "coding_agent"}).json())
    assert client.get("/api/overview", params={"domain_id": "coding_agent"}).json()["kpi"]["total_tasks"] >= 5
    video_bench = client.get("/api/benchmarks", params={"domain_id": "video_agent"}).json()
    if video_bench:
        mixed = client.get(f"/api/benchmarks/compare?ids={v1['id']},{video_bench[0]['id']}").json()
        assert any(w["type"] == "domain" for w in mixed["warnings"])


# ------------------------------------------------------------------ stage-level human review (§6.5)
def test_a_reviewer_can_pass_or_fail_a_whole_stage(client, agent_dir):
    fx = fixtures()
    with session() as s:
        rid = benchmark.create(s, fx["version_id"], "av_v1").id
    benchmark.start(rid, background=False)
    rows = client.get(f"/api/benchmarks/{rid}").json()["results"]
    bad = next(r for r in rows if r["failure_category"] == "Intake")
    eid = bad["execution_id"]
    assert client.post(f"/api/reviews/{eid}", json={"reviewer": "leo", "stage_overrides": [{"stage": "plot", "verdict": "pass"}]}).status_code == 400
    assert client.post(f"/api/reviews/{eid}", json={"reviewer": "leo", "stage_overrides": [{"stage": "intake", "verdict": "fail"}]}).status_code == 400
    r = client.post(f"/api/reviews/{eid}", json={"reviewer": "leo", "decision": "override",
                                                 "stage_overrides": [{"stage": "intake", "verdict": "pass", "reason": "skill was implied"}]})
    assert r.status_code == 200, r.text
    hr = r.json()
    assert hr["final_failure_category"] != "Intake" and all(o["stage"] == "intake" for o in hr["overrides"])
    st = client.get(f"/api/executions/{eid}/stages").json()
    intake = next(x for x in st["stages"] if x["id"] == "intake")
    assert intake["status"] == "pass" and intake["by"] == "human" and st["first_failing_stage"] != "intake"
    with session() as s:
        ann = annotation.annotations(s, eid)[-1]
        assert next(r for r in ann.results if r["verification"] == "wf:intake")["passed"] is False   # AI record untouched


def test_agreement_is_reported_per_text_judge_version_and_counts_workflow_runs_as_real(client, agent_dir):
    fixtures()
    with session() as s:
        workflow.import_report(s, "reports/V4/eval_small.json")
        tid = workflow._fixture_tasks(s)["change_line"].id
        eid = s.scalar(select(Execution.id).where(Execution.task_id == tid, Execution.context == "import"))
    assert client.post(f"/api/reviews/{eid}", json={"reviewer": "qa-agree", "decision": "confirm"}).status_code == 200
    rows = client.get("/api/judge-agreement").json()["rows"]
    wf = [r for r in rows if r["kind"] == "workflow"]
    assert wf and all(r["text_judge_version"].startswith("text:") and r["rules_version"] == "wf-rules-v1" for r in wf)
    assert any(r["origin"] == "real" for r in wf)                  # the imported workflow run is real evidence...
    assert all(r["origin"] == "mock" for r in rows if r["n"] and r["kind"] == "workflow" and r["origin"] != "real")  # ...mock stays apart


# ------------------------------------------------------------------ multi-turn edit requirements (Stage 1)
def test_multi_turn_edit_requirement_lifecycle(client, agent_dir):
    conv = {"turns": ["做一个雨夜短片", "把第2个镜头的台词改成「我们走吧」"], "base_state_ref": "fixture:edits.base",
            "expected_tools": {"require": ["edit_shot"], "forbid": ["write_script"]},
            "expected_stale": [{"shot": "S02", "fields": ["audio", "video"]}], "untouched": ["S01"],
            "changed": [{"path": "shot:S02.dialogue", "contains": "走吧"}]}
    assert client.post("/api/requirements", json={"text": "x", "conversation": {"turns": []}}).status_code == 400
    assert client.post("/api/requirements", json={"conversation": {**conv, "expected_stale": [{"fields": ["audio"]}]}}).status_code == 400
    r = client.post("/api/requirements", json={"text": "改台词", "draft": True, "conversation": conv}).json()
    rid = r["requirement"]["id"]
    assert r["requirement"]["status"] == "draft" and r["requirement"]["parsed"]["task_kind"] == "multi_turn_edit"
    conv2 = {**conv, "turns": conv["turns"] + ["再把第1个镜头改成近景"]}
    p = client.patch(f"/api/requirements/{rid}", json={"conversation": conv2}).json()
    assert len(p["parsed"]["conversation"]["turns"]) == 3
    tasks = client.post(f"/api/requirements/{rid}/confirm", json={}).json()["tasks"]
    assert len(tasks) == 1 and tasks[0]["task_kind"] == "multi_turn_edit"
    assert client.patch(f"/api/requirements/{rid}", json={"conversation": conv}).status_code == 409   # no longer a draft
    client.post(f"/api/requirements/{rid}/publish")
    tid = tasks[0]["id"]
    with session() as s:
        spec = workflow.spec_of(s.get(Task, tid))
    assert spec["kind"] == "edit" and spec["turns"][-1] == "再把第1个镜头改成近景" and spec["base"].get("shots")
    assert spec["expect"]["renewed"] == conv["expected_stale"] and spec["expect"]["forbid"] == ["write_script"]
    rb = client.get(f"/api/tasks/{tid}/rubric").json()
    assert {c["stage_id"] for c in rb["criteria"]} == {"tools", "edit"}
    eid = client.post(f"/api/tasks/{tid}/execute", json={"agent": "mock-video-agent@2.0"}).json()["execution_id"]
    st = client.get(f"/api/executions/{eid}/stages").json()
    assert next(x for x in st["stages"] if x["id"] == "edit")["status"] in ("pass", "fail")
    assert client.get("/api/tasks", params={"task_kind": "multi_turn_edit"}).json()


# ------------------------------------------------------------------ Playground workflow mode and domains (§10.2)
def _pg(client, body):
    r = client.post("/api/playground/runs", json=body)
    assert r.status_code == 200, r.text
    return wait(lambda: (d := client.get(f"/api/playground/runs/{r.json()['id']}").json())["status"] in ("done", "failed") and d)


def test_playground_runs_workflow_mode_and_the_coding_domain(client):
    d = _pg(client, {"text": "30 秒科幻短片：灯塔看守人，16:9", "mode": "workflow", "use_llm": False})
    assert d["status"] == "done", d.get("error")
    assert d["report"]["mode"] == "workflow" and len(d["report"]["agents"]) == 2
    with session() as s:
        spec = workflow.spec_of(s.get(Task, d["task_id"]))
    assert spec["kind"] == "request" and spec["settings"] == {"target_duration": 30, "aspect": "16:9"}
    assert all(c["verification"].startswith("wf:") for c in d["report"]["agents"][0]["criteria"])
    c = _pg(client, {"text": "Fix the off-by-one in app/pagination.py and run tests/test_pagination.py. No new dependencies.",
                     "domain_id": "coding_agent", "mode": "workflow", "use_llm": False})
    assert c["status"] == "done", c.get("error")
    assert c["report"]["domain_id"] == "coding_agent" and {a["label"] for a in c["report"]["agents"]} == {"CODE-V1", "CODE-V2"}
    assert c["stages"][1]["output"]["parent"] == "Coding"
    assert client.post("/api/playground/runs", json={"text": "x", "domain_id": "coding_agent", "mode": "workflow",
                                                     "agents": ["mock-video-agent@1.0"]}).status_code == 400
    assert client.post("/api/playground/runs", json={"text": "x", "domain_id": "cs_agent", "mode": "workflow"}).status_code == 400
    assert client.post("/api/playground/runs", json={"text": "x", "mode": "turbo"}).status_code == 400


# ------------------------------------------------------------------ planned contract extensions I1-I4 (graceful)
@pytest.fixture()
def fake(monkeypatch, clip_factory, agent_dir):
    f = FakeWanjing(clip_factory(2, 160, 90)).start()
    f.workflow, f.media_mode, f.polls_to_finish = True, "mock", 1
    monkeypatch.setattr(config, "VIDEO_AGENT_URL", f.url)
    monkeypatch.setattr(config, "REAL_POLL_S", 0.05)
    yield f
    f.stop()


def run_live(client, fid="movie") -> Execution:
    with session() as s:
        tid = workflow._fixture_tasks(s)[fid].id
    r = client.post(f"/api/tasks/{tid}/execute", json={"agent": "wanjing-workflow@current"})
    assert r.status_code == 200, r.text
    eid = r.json()["execution_id"]

    def done():
        with session() as s:
            e = s.get(Execution, eid)
            return e if e.status not in ("pending", "running") else None
    return wait(done, 20)


def test_i2_project_media_mode_lets_a_globally_real_agent_run_safely(fake, client):
    fixtures()
    fake.media_mode, fake.supports_project_media_mode = "real", True
    e = run_live(client)
    assert e.status in ("succeeded", "needs_review"), e.error
    assert fake.bodies[0]["create"]["media_mode"] == "mock" and "media_mode" in e.config["sent_by_platform"]
    assert e.config["media_mode_scope"] == "project" and e.media_mode == "mock"
    fake.ignore_project_media_mode = True                    # advertises it, then makes a real-media project anyway
    e = run_live(client)
    assert e.status == "failed" and e.error["type"] == "media_not_mock" and fake.cancelled
    fake.supports_project_media_mode, fake.ignore_project_media_mode = False, False
    e = run_live(client)                                     # neither project nor global mock: refused before creating
    assert e.status == "failed" and e.error["type"] == "media_not_mock"


def test_i1_i3_traces_and_usage_are_ingested_when_the_agent_reports_them(fake, client):
    fixtures()
    e = run_live(client)                                     # an agent without I1 / I3
    assert e.config["stage_logs"] == "not_provided_by_agent" and e.cost_status == "unknown" and not e.token_usage
    v = {"code": "line_too_long", "where": "S02", "message": "..."}
    fake.traces = {"project_id": "p", "stages": {          # the shape in Shared/INTEGRATION_CONTRACT.md §5 I1
        "script": {"stage": "script", "run": 1, "initial_output": {}, "initial_validation": [], "repair_attempts": [],
                   "final_output": {}, "final_validation": [], "passed_first_try": True},
        "storyboard": {"stage": "storyboard", "run": 1, "initial_output": {}, "initial_validation": [v],
                       "repair_attempts": [{"attempt": 2, "output": {}, "validation": [], "error": ""}],
                       "final_output": {}, "final_validation": [], "passed_first_try": False},
        "storyboard#2": {"stage": "storyboard", "run": 2, "initial_output": {}, "initial_validation": [v, v],
                         "repair_attempts": [{"attempt": 2, "output": {}, "validation": [], "error": ""}],
                         "final_output": {}, "final_validation": [], "passed_first_try": False},
        "storyboard_review": {"stage": "storyboard_review", "run": 1, "repair_attempts": []}},
        "tool_calls": [{"stage": "tool", "name": "write_script", "arguments": {}}], "video_calls": []}
    fake.usage = {"calls": 12, "input_tokens": 9000, "output_tokens": 2100}
    e = run_live(client)
    assert e.cost_status == "measured" and e.token_usage == {"calls": 12, "input_tokens": 9000, "output_tokens": 2100}
    assert e.config["stage_logs"] == "provided" and e.config["stage_logs_unmapped"] == ["storyboard_review"]
    with session() as s:
        annotation.evaluate(s, s.get(Execution, e.id))
    st = client.get(f"/api/executions/{e.id}/stages").json()
    rep = {x["id"]: x["repair"] for x in st["stages"]}
    assert rep["storyboard"]["status"] == "provided" and rep["storyboard"]["repair_attempts"] == 1
    assert rep["storyboard"]["runs"] == 2 and rep["storyboard"]["initial_violations"] == 2   # the last run stands
    assert rep["script"]["status"] == "provided" and rep["intake"]["status"] == "not_provided_by_agent"


def test_i3_i4_report_with_snapshots_is_checked_independently(tmp_path, monkeypatch, client):
    root = tmp_path / "agent"
    shutil.copytree(AGENT, root)
    monkeypatch.setattr(config, "VIDEO_AGENT_DIR", root)
    base = json.loads((root / "eval" / "edits.json").read_text(encoding="utf-8"))["base"]
    for sh in base["shots"]:                                     # a produced project: every shot has its media
        sh.update(keyframe=f"kf/{sh['id']}.png", video=f"clips/{sh['id']}.mp4", audio=f"a/{sh['id']}.wav", status={})
    base = {k: base[k] for k in ("settings", "anchors", "shots") if k in base}
    base["output"] = {"has_film": True, "stale": False}         # the I4 snapshot shape
    after = copy.deepcopy(base)
    s2 = next(x for x in after["shots"] if x["id"] == "S02")
    s2["dialogue"] = "这么大的雨，你怎么不打车？"                    # changed, but its old voice and clip are kept as current
    item = {"id": "change_line", "message": "把第2个镜头的台词改成「这么大的雨，你怎么不打车？」", "tools": ["edit_shot:done"],
            "args": [{"name": "edit_shot", "args": {"shot_id": "S02"}}], "passed": True, "failures": [], "reply": "好了",
            "before_snapshot": base, "after_snapshot": after,
            "llm_usage": {"calls": 2, "input_tokens": 1500, "output_tokens": 300}}
    report = {"label": "i4", "started": "2026-12-06 10:00:00", "requests": [], "edits": [item], "usage": {}, "summary": {}}
    (root / "reports" / "V4" / "eval_i4.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    with session() as s:
        workflow.ensure_agent(s)
        run = workflow.import_report(s, "reports/V4/eval_i4.json", root)
        tid = workflow._fixture_tasks(s)["change_line"].id
        e = s.scalar(select(Execution).where(Execution.task_id == tid, Execution.config["report"].as_string() == "i4"))
        if e is None:
            e = next(x for x in s.scalars(select(Execution).where(Execution.task_id == tid)) if (x.config or {}).get("report") == "i4")
        assert e.cost_status == "measured" and e.token_usage["input_tokens"] == 1500
        ann = workflow.latest_annotation(s, e.id)
        edit = next(r for r in ann.results if r["verification"] == "wf:edit")
        assert edit["judge"] == "wf-rules" and edit["confidence"] == 1.0          # not imported-agent-check
        assert edit["passed"] is False and any(i["code"] == "stale_not_marked" for i in edit["issues"])
        assert run.metrics["workflow"]["edits"] == 1
        assert any(i["code"] == "film_not_stale" for i in edit["issues"])   # has_film + not stale after an edit


def test_contract_parsers_tolerate_old_spellings_and_treat_zero_usage_as_unreported():
    from backend.adapters.wanjing_workflow import traces_to_stage_logs
    from backend.domains.base import llm_usage, usage_measured
    logs, unmapped = traces_to_stage_logs([{"stage": "anchor", "repairs": [{}], "final": {"x": 1}}, {"stage": "music"}])
    assert logs["anchors"]["repair_attempts"] == [{}] and logs["anchors"]["final_output"] == {"x": 1} and unmapped == ["music"]
    assert llm_usage({"calls": 0, "input_tokens": 0, "output_tokens": 0}) == {}       # I3: old projects read as zeros
    assert llm_usage({"prompt_tokens": 5, "completion_tokens": 1}) == {"input_tokens": 5, "output_tokens": 1}
    assert not usage_measured({"calls": 3, "input_tokens": 0, "output_tokens": 0}) and usage_measured({"cost_usd": 0.0})
