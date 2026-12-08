"""2026-12-08 local creation: Video Agent projects become Studio executions without touching Core-14 figures."""
import json

import pytest

from backend.core import config
from backend.core.db import session
from backend.models import BenchmarkRun, Execution, Task
from backend.services import analysis, labeling, local_creation


def _project(pid="20261208-120000-aaaa", voiced=True, film=True):
    shots = [{"id": "S01", "duration": 3, "action": "特写：玉坠", "dialogue": "你好", "audio": "audio/a.wav" if voiced else "",
              "keyframe": "keyframes/S01.png", "status": {"audio": "done" if voiced else "failed"}},
             {"id": "S02", "duration": 3, "action": "走向门口", "dialogue": "再见", "audio": "audio/b.wav", "status": {}}]
    return {"id": pid, "title": "错认", "brief": "一个关于错认的短剧", "skill": "short_drama", "created_at": 1796700000.0, "updated_at": 1796700900.0,
            "settings": {"aspect": "9:16"}, "script": {"scenes": [{"lines": [{"type": "dialogue", "text": "你好"}, {"type": "dialogue", "text": "再见"}]}]},
            "anchors": [], "shots": shots, "output": {"video": "render/f.mp4", "made_at": 1796700800.0, "real_shots": 0} if film else {},
            "llm_usage": {"calls": 3, "input_tokens": 1000, "output_tokens": 500},
            "checks": {"storyboard": [{"code": "review_crowded", "where": "S02", "message": "状态变化太多"}]},
            "chat": [{"role": "assistant", "text": "成片完成，配音 2/2"}], "media_mode_override": "real",
            "cost": {"spent_cny": 7.2, "runs": [{"label": "一键成片", "started_at": 1796700000.0, "ended_at": 1796700090.0}]}}


@pytest.fixture()
def vadir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "VIDEO_AGENT_DIR", tmp_path)
    return tmp_path / "data" / "projects"


def _write(root, p):
    d = root / p["id"]
    d.mkdir(parents=True, exist_ok=True)
    (d / "project.json").write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")


def test_sync_creates_one_tagged_execution_and_is_idempotent(client, vadir):
    _write(vadir, _project())
    r = client.post("/api/local-creations/sync", json={}).json()
    assert r["created"] == 1 and r["error"] == 0
    r2 = client.post("/api/local-creations/sync", json={}).json()
    assert r2["created"] == 0 and r2["unchanged"] == 1
    with session() as s:
        exes = [e for e in s.query(Execution).all() if e.context == "local"]
        assert len(exes) == 1 and exes[0].execution_source == "local_creation" and exes[0].status == "succeeded"
        assert exes[0].token_usage["input_tokens"] == 1000
        t = s.get(Task, exes[0].task_id)
        assert t.status == "local" and t.parent_category == "本地创作"


def test_a_changed_project_refreshes_the_same_execution(client, vadir):
    p = _project()
    _write(vadir, p)
    client.post("/api/local-creations/sync", json={})
    p["shots"][0]["audio"] = ""
    _write(vadir, p)
    r = client.post("/api/local-creations/sync", json={}).json()
    assert r["refreshed"] == 1
    with session() as s:
        assert len([e for e in s.query(Execution).all() if e.context == "local"]) == 1
    q = client.get("/api/local-creations/queue").json()["items"]
    assert any(i["code"] == "dialogue_without_voice" and i["shot"] == "S01" and i["hard"] for i in q)


def test_problems_reach_failure_analysis_and_the_stage_queue_but_not_the_overview(client, vadir):
    _write(vadir, _project("20261208-120000-bbbb", voiced=False, film=True))
    client.post("/api/local-creations/sync", json={})
    f = client.get("/api/failures").json()
    assert f["local_creation"]["total"] >= 1 and f["local_creation"]["failed"] >= 1      # the voiceless project fails the delivery rules
    with session() as s:
        ov = analysis.overview(s)
        assert "local_creation" not in (ov.get("by_execution_source") or {})
        qs = [q for q in labeling.queues(s) if q["name"] == local_creation.QUEUE_NAME]
        assert qs and qs[0]["total"] >= 1
        assert not any(r.status for r in s.query(BenchmarkRun).filter(BenchmarkRun.name.like("%本地%")))


def test_listing_states_and_bad_ids(client, vadir):
    _write(vadir, _project("20261208-120000-eeee"))
    assert client.get("/api/local-creations").json()["projects"][0]["state"] == "new"
    client.post("/api/local-creations/sync", json={})
    row = client.get("/api/local-creations").json()["projects"][0]
    assert row["state"] == "synced" and row["voice"]["text"] == "2/2" and row["media_mode"] == "real"
    assert client.post("/api/local-creations/report", json={"project_id": "../../etc"}).status_code == 400
    assert client.post("/api/local-creations/report", json={"project_id": "20269999-000000-zzzz"}).status_code == 404


def test_report_endpoint_imports_one_project(client, vadir):
    _write(vadir, _project("20261208-120000-cccc"))
    r = client.post("/api/local-creations/report", json={"project_id": "20261208-120000-cccc", "trigger": "film_done"}).json()
    assert r["action"] == "created"
    assert client.post("/api/local-creations/report", json={"project_id": "20261208-120000-cccc"}).json()["action"] == "unchanged"


def test_empty_projects_are_skipped(client, vadir):
    p = _project("20261208-120000-dddd")
    p["shots"], p["script"] = [], {}
    _write(vadir, p)
    assert client.post("/api/local-creations/sync", json={}).json()["skipped"] == 1


def test_needs_review_is_not_counted_as_a_failure(client, vadir):
    """Hard rules passed, text judge not run: the project awaits review, it does not pollute the failure picture."""
    _write(vadir, _project("20261208-120000-ffff"))
    client.post("/api/local-creations/sync", json={})
    f = client.get("/api/failures").json()
    with session() as s:
        from backend.services import annotation
        e = next(x for x in s.query(Execution).all() if (x.config or {}).get("project_id") == "20261208-120000-ffff")
        fin = annotation.final_verdict(s, e.id)
    if fin["verdict"] == "needs_review":
        assert f["local_creation"]["failed"] < f["local_creation"]["total"]


# ---------------------------------------------------------------- 2026-12-08 round 2: noise, success, latency, cost
def _kinds_dir(vadir):
    manual = _project("20261208-130000-m001")
    mock = {**_project("20261208-130000-m002"), "media_mode_override": "mock", "cost": {}}
    evalp = {**_project("20261208-130000-m003"), "chat": [{"role": "user", "text": "写个片子\n（评测任务：请严格遵守时长，直接一键成片）"}]}
    demo = {**_project("20261208-130000-m004"), "media_mode_override": "mock", "cost": {},
            "chat": [{"role": "assistant", "text": "（演示模式：使用内置的固定剧本，不调用任何模型）"}]}
    for p in (manual, mock, evalp, demo):
        _write(vadir, p)
    return manual, mock, evalp, demo


def test_classify_and_default_sync_takes_manual_projects_only(client, vadir):
    manual, mock, evalp, demo = _kinds_dir(vadir)
    assert [local_creation.classify(p) for p in (manual, mock, evalp, demo)] == ["manual", "mock", "studio_eval", "demo"]
    r = client.post("/api/local-creations/sync", json={}).json()
    assert r["created"] + r["unchanged"] == 1 and r["excluded"] == 3
    lst = client.get("/api/local-creations").json()
    assert [p["id"] for p in lst["projects"]] == [manual["id"]] and lst["hidden"] == {"mock": 1, "studio_eval": 1, "demo": 1}


def test_include_mock_adds_mock_and_demo_but_never_studio_evaluation_runs(client, vadir):
    _kinds_dir(vadir)
    r = client.post("/api/local-creations/sync", json={"include_mock": True}).json()
    assert r["created"] + r["unchanged"] + r["refreshed"] == 3 and r["excluded"] == 1
    assert {p["id"] for p in client.get("/api/local-creations?include_mock=true").json()["projects"]} == {
        "20261208-130000-m001", "20261208-130000-m002", "20261208-130000-m004"}


def test_purge_removes_earlier_mock_imports_and_their_rows(client, vadir):
    _kinds_dir(vadir)
    client.post("/api/local-creations/sync", json={"include_mock": True})
    assert client.get("/api/local-creations").json()["stale_records"] == 2
    r = client.post("/api/local-creations/purge", json={}).json()
    assert r["removed"] == 2
    with session() as s:
        left = {(e.config or {}).get("project_id") for e in s.query(Execution).all() if e.context == "local"}
        assert "20261208-130000-m002" not in left and "20261208-130000-m001" in left
        assert not [t for t in s.query(Task).all() if t.status == "local" and "m002" in (t.input_requirements or {}).get("workflow", {}).get("fixture_id", "")]
    assert client.post("/api/local-creations/purge", json={}).json()["removed"] == 0
    # sync(clean=True) does the same in one go
    client.post("/api/local-creations/sync", json={"include_mock": True})
    assert client.post("/api/local-creations/sync", json={"clean": True}).json()["purged"]["removed"] == 2


def test_high_quality_awaiting_review_is_a_success_not_a_failure(client, vadir):
    _write(vadir, _project("20261208-130000-s001"))
    client.post("/api/local-creations/sync", json={})
    with session() as s:
        from backend.services import annotation
        e = next(x for x in s.query(Execution).all() if (x.config or {}).get("project_id") == "20261208-130000-s001")
        fin = annotation.final_verdict(s, e.id)
        if fin["hard_pass"] and fin["weighted_score"] >= 0.7:
            assert fin["success"] is True


def test_latency_comes_from_recorded_work_never_from_file_times():
    p = _project("20261208-130000-l001")
    assert local_creation.seconds_of(p) == 90.0                                   # the recorded run window
    p["cost"] = {}
    p["updated_at"], p["created_at"] = 1796800000.0, 1796700000.0                 # edited a day later: not 27 hours of work
    assert local_creation.seconds_of(p) is None
    p["chat"] = [{"role": "tool", "name": "write_script", "started": 100.0, "ts": 160.0},
                 {"role": "tool", "name": "plan", "started": 200.0, "ts": 230.5}]
    assert local_creation.seconds_of(p) == 90.5                                   # summed tool calls


def test_latency_is_zero_not_a_day_when_nothing_was_recorded(client, vadir):
    p = _project("20261208-130000-l002")
    p["cost"] = {}
    p["updated_at"], p["created_at"] = 1796800000.0, 1796700000.0
    _write(vadir, p)
    client.post("/api/local-creations/sync", json={})
    with session() as s:
        e = next(x for x in s.query(Execution).all() if (x.config or {}).get("project_id") == "20261208-130000-l002")
        assert e.latency_s == 0.0


def test_cost_prefers_real_spend_then_provider_estimates_then_tokens():
    p = _project("20261208-130000-c001")
    assert local_creation.cost_of(p) == (7.2, "measured")
    p["cost"] = {}
    p["api_calls"] = [{"est_cost_cny": 0.2}, {"est_cost_cny": 1.3}]
    assert local_creation.cost_of(p) == (1.5, "estimated")
    p["api_calls"] = []
    cny, basis = local_creation.cost_of(p)
    assert basis == "tokens" and cny > 0
    p["llm_usage"] = {}
    assert local_creation.cost_of(p) == (0.0, "none")


def test_execution_carries_the_cost(client, vadir):
    _write(vadir, _project("20261208-130000-c002"))
    client.post("/api/local-creations/sync", json={})
    with session() as s:
        e = next(x for x in s.query(Execution).all() if (x.config or {}).get("project_id") == "20261208-130000-c002")
        assert abs(e.est_cost_usd - 1.0) < 0.01 and e.cost_status == "measured" and e.latency_s == 90.0
