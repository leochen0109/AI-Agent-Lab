"""Spec v2.1: workflow evaluation end to end, against copies of the video agent's fixtures and a trimmed report
(tests/fixtures/agent) and the fake agent server. No model calls, no cost."""
import json
import time
from pathlib import Path

import pytest
from sqlalchemy import select

from backend.core import config
from backend.core.db import session
from backend.evaluation import judges, text_judge
from backend.models import (Annotation, BenchmarkRun, DatasetSample, Execution, ReviewItem, ShotReview, Task)
from backend.services import annotation, benchmark, llm, workflow
from tests.fake_wanjing import FakeWanjing

AGENT = Path(__file__).resolve().parents[1] / "fixtures" / "agent"


@pytest.fixture(autouse=True)
def agent_dir(monkeypatch):
    monkeypatch.setattr(config, "VIDEO_AGENT_DIR", AGENT)


def fixtures() -> dict:
    with session() as s:
        workflow.ensure_agent(s)
        return workflow.import_fixtures(s)


def task_of(fid: str) -> str:
    with session() as s:
        return workflow._fixture_tasks(s)[fid].id


def test_fixture_import_is_idempotent_and_visible():
    a, b = fixtures(), fixtures()
    assert a["tasks"] == 18 and b["created"] == 0 and a["version_id"] == b["version_id"]
    with session() as s:
        splits = set(s.scalars(select(DatasetSample.split).where(DatasetSample.version_id == a["version_id"])))
        assert splits == {"dev"}                           # a visible regression set (§4.6)
        t = workflow._fixture_tasks(s)["last_lamp"]
        spec = workflow.spec_of(t)
        assert spec["settings"] == {"target_duration": 50, "aspect": "16:9"} and spec["skill"] == "movie"
        edit = workflow.spec_of(workflow._fixture_tasks(s)["change_line"])
        assert edit["expect"]["renewed"] == [{"shot": "S02", "fields": ["audio", "video"]}]
        assert edit["expect"]["untouched"] == ["S01", "S03", "S04"]


def test_report_import_scores_stages_and_is_idempotent():
    with session() as s:
        run = workflow.import_report(s, "reports/V4/eval_small.json")
        rid, m = run.id, run.metrics
    assert m["tasks"] == 4 and set(m["not_in_report"]) >= {"news", "change_style"}
    wf = m["workflow"]
    assert wf["edits"] == 2 and wf["edits_passed"] == 1
    assert wf["stage_pass_rate"]["edit"] == 0.5
    with session() as s:
        again = workflow.import_report(s, "reports/V4/eval_small.json")
        assert again.id == rid
        exe = s.scalar(select(Execution).where(Execution.task_id == task_of("movie"), Execution.context == "import"))
        assert exe.origin == "workflow" and exe.mode == "real"
        ann = workflow.latest_annotation(s, exe.id)
        assert ann.judge_version == judges.workflow_version() and ann.scoring_version == "wf-scoring-v1"
        sem = workflow.stage_rows(ann)["semantic"]
        assert sem["na"] and "text judge not run" in sem["evidence"]          # never run on import: it costs money
        # waiting for the text judge does not fill the review queue
        assert not s.scalar(select(ReviewItem).where(ReviewItem.execution_id == exe.id, ReviewItem.reasons.contains("text_judge_pending")))
        v = workflow.view(s, exe)
        assert v["stages"][0]["stage"] == "intake" and v["shots"] and v["agent_judge_note"]
        assert v["shots"][0]["agent_judge"] is not None                       # the agent's own judge, shown for reference


def test_report_import_rejects_paths_outside_the_agent_folder():
    with session() as s:
        with pytest.raises(ValueError):
            workflow.import_report(s, "../../../etc/passwd")


def test_mock_agents_produce_stage_metrics_and_the_regression_shows():
    fx = fixtures()
    rates = {}
    for av in ("av_v1", "av_v2", "av_v3"):
        with session() as s:
            rid = benchmark.create(s, fx["version_id"], av).id
        benchmark.start(rid, background=False)
        with session() as s:
            m = s.get(BenchmarkRun, rid).metrics
            assert m["workflow"]["edits"] == 8
            rates[av] = m["workflow"]["stage_pass_rate"]
            assert set(m["failure_categories"]) <= set(list(m["workflow"]["first_failing_stage"]) + ["Needs review"])
    assert rates["av_v1"]["intake"] < rates["av_v2"]["intake"]                # V1 drops the requested skill
    assert rates["av_v3"]["edit"] < rates["av_v2"]["edit"]                    # V3's edit regression (MOCK)


def test_film_tasks_and_workflow_agents_do_not_mix():
    fx = fixtures()
    with session() as s:
        with pytest.raises(ValueError):
            benchmark.create(s, fx["version_id"], "av_real")


def test_text_judge_runs_only_when_asked(monkeypatch, client):
    fixtures()
    with session() as s:
        workflow.import_report(s, "reports/V4/eval_small.json")
        eid = s.scalar(select(Execution).where(Execution.task_id == task_of("movie"), Execution.context == "import")).id
    calls = []
    with session() as s:
        n_shots = len(s.get(Execution, eid).output["workflow"]["shots"])

    def fake_chat(system, user, model=None, max_tokens=4096):
        calls.append(model)
        ids = [x["id"] for x in json.loads(user)["分镜"]]          # long storyboards come in batches (v5.0 QA fix)
        return {"shots": [{"id": i, "actions": ["a"], "state_changes": []} for i in ids], "covers_script": True, "follows_skill": True}

    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "chat_json", fake_chat)
    assert client.post(f"/api/executions/{eid}/text-judge", json={}).status_code == 400
    assert not calls
    r = client.post(f"/api/executions/{eid}/text-judge", json={"confirm_paid": True})
    assert r.status_code == 200, r.text
    assert calls == [text_judge.model()] * -(-n_shots // text_judge.BATCH)
    with session() as s:
        ann = s.get(Annotation, r.json()["annotation_id"])
        sem = workflow.stage_rows(ann)["semantic"]
        assert not sem["na"] and sem["judge"] == "text" and sem["text_judge"]["shots_judged"] == n_shots


def test_spot_review_uses_reviews_and_reports_agreement(client):
    fixtures()
    with session() as s:
        run = workflow.import_report(s, "reports/V4/eval_small.json")
    d = client.get("/api/workflow/spot-review", params={"run_id": run.id}).json()
    assert d["size"] > 0 and d["meets_target"] is None
    before = d["reviewed"]                       # the browser test may have reviewed one shot of this run already
    item = next(x for x in d["items"] if not x["review"])
    url = f"/api/executions/{item['execution_id']}/shots/{item['shot_id']}/review"
    assert client.post(url, json={"reviewer": "", "verdict": "ok"}).status_code == 400
    assert client.post(url, json={"reviewer": "Leo", "verdict": "not_ok"}).status_code == 400       # a reason is required
    assert client.post(url, json={"reviewer": "Leo", "verdict": "ok"}).status_code == 200
    d = client.get("/api/workflow/spot-review", params={"run_id": run.id}).json()
    assert d["reviewed"] == before + 1 and d["ok"] >= 1
    md = client.get("/api/workflow/spot-review/export", params={"run_id": run.id}).text
    assert "OK (Leo)" in md and "—" not in md


def test_hidden_workflow_runs_are_masked(client):
    fx = fixtures()
    with session() as s:
        run = workflow.import_report(s, "reports/V4/eval_small.json")
        exe = s.scalar(select(Execution).where(Execution.task_id == task_of("movie"), Execution.context == "import"))
        smp = s.scalar(select(DatasetSample).where(DatasetSample.version_id == fx["version_id"], DatasetSample.task_id == exe.task_id))
        smp.split = "hidden"
        eid = exe.id
    try:
        assert client.get(f"/api/executions/{eid}/workflow").status_code == 403
        d = client.get(f"/api/executions/{eid}").json()
        assert d["output"] == {} and all(not r.get("issues") for a in d["annotations"] for r in a["results"])
    finally:
        with session() as s:
            s.get(DatasetSample, smp.id).split = "dev"


# ------------------------------------------------------------------ live mode against the fake agent
@pytest.fixture()
def fake(monkeypatch, clip_factory):
    f = FakeWanjing(clip_factory(2, 160, 90)).start()
    f.workflow, f.media_mode, f.polls_to_finish = True, "mock", 1
    monkeypatch.setattr(config, "VIDEO_AGENT_URL", f.url)
    monkeypatch.setattr(config, "REAL_POLL_S", 0.05)
    yield f
    f.stop()


def run_live(client, tid: str) -> Execution:
    r = client.post(f"/api/tasks/{tid}/execute", json={"agent": "wanjing-workflow@current"})
    assert r.status_code == 200, r.text
    eid = r.json()["execution_id"]
    end = time.time() + 20
    while time.time() < end:
        with session() as s:
            e = s.get(Execution, eid)
            if e.status not in ("pending", "running"):
                return e
        time.sleep(0.05)
    raise AssertionError("timed out")


def evaluate(eid: str) -> Annotation:
    with session() as s:
        return annotation.evaluate(s, s.get(Execution, eid))


def test_live_refuses_unless_media_is_mock(fake, client):
    fixtures()
    fake.media_mode = "real"
    e = run_live(client, task_of("movie"))
    assert e.status == "failed" and e.error["type"] == "media_not_mock" and fake.created == 0


def test_live_sends_only_what_the_task_states(fake, client):
    fixtures()
    e = run_live(client, task_of("movie"))
    assert e.status in ("succeeded", "needs_review") and e.origin == "workflow", e.error
    assert fake.bodies[0] == {"create": {"brief": "雨夜狐仙借伞", "skill": "movie"}}
    assert fake.bodies[1] == {"chat": "雨夜狐仙借伞"}                          # the text, unchanged
    assert e.config["sent_by_platform"] == ["skill"] and e.config["media"] == "mock"
    assert fake.actions == []                                                # never presses run_production itself
    ann = evaluate(e.id)
    rows = workflow.stage_rows(ann)
    assert rows["intake"]["passed"] and rows["tools"]["passed"] and ann.verdict == "needs_review"
    e2 = run_live(client, task_of("last_lamp"))
    assert fake.bodies[2]["create"] == {"brief": fake.bodies[2]["create"]["brief"], "skill": "movie",
                                        "target_duration": 50, "aspect": "16:9"}


def test_live_edit_from_a_prepared_base_is_refused(fake, client):
    fixtures()
    e = run_live(client, task_of("change_line"))
    assert e.status == "failed" and e.error["type"] == "unsupported" and fake.created == 0


def test_live_multi_turn_edit_checks_stale_marks(fake, client):
    with session() as s:
        workflow.ensure_agent(s)
        spec = {"kind": "edit", "fixture_id": "turns_demo", "prompt": "做一个雨夜短片", "skill": "", "settings": {},
                "turns": ["做一个雨夜短片", "第1个镜头台词改成「我们一起走吧」"],
                "expect": {"require": ["edit_shot"], "changed": [{"path": "shot:S01.dialogue", "contains": "一起走"}],
                           "renewed": [{"shot": "S01", "fields": ["audio", "video"]}], "untouched": ["S02"], "film_renewed": True}}
        tid = workflow._make_task(s, spec, "test").id
    e = run_live(client, tid)
    assert e.status in ("succeeded", "needs_review") and e.output.get("workflow"), e.error
    assert workflow.stage_rows(evaluate(e.id))["edit"]["passed"] is True
    fake.mark_stale = False
    e = run_live(client, tid)
    rows = workflow.stage_rows(evaluate(e.id))
    assert rows["edit"]["passed"] is False and any(i["code"] == "stale_not_marked" for i in rows["edit"]["issues"])


def test_placeholder_frames_are_never_sent_to_the_vlm(fake, client, monkeypatch):
    """G6: a film run where the agent only made mock media is judged like a mock run."""
    from tests.helpers import make_tasks
    fake.workflow, fake.polls_to_finish = False, 2
    called = []
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "vision_json", lambda *a, **k: called.append(1) or {"results": []})
    tid = make_tasks("Generate a 10-second 16:9 video of a cat on a roof, take g6.")[0]
    r = client.post(f"/api/tasks/{tid}/execute", json={"agent": "wanjing-video-agent@0.2"})
    eid = r.json()["execution_id"]
    end = time.time() + 20
    while time.time() < end:
        with session() as s:
            if s.get(Execution, eid).status not in ("pending", "running"):
                break
        time.sleep(0.05)
    with session() as s:
        e = s.get(Execution, eid)
        assert e.origin == "mock"
        ann = annotation.evaluate(s, e)
        assert not called and "vlm" not in ann.judge
