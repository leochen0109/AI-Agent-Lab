"""Spec v4.0 §4.1 acceptance (offline, $0): R1 WF-LIVE availability under project-level mock media, R2 the release-tier
Video Agent benchmark dataset, R3 platform version 4.0.0."""
import json
from collections import Counter

import pytest
from sqlalchemy import select

from backend.core import config
from backend.core.db import session
from backend.core.versions import PLATFORM_VERSION
from backend.models import Dataset, DatasetSample, DatasetVersion, Task
from backend.services import dataset as dssvc, release, workflow
from tests.fake_wanjing import FakeWanjing


# ------------------------------------------------------------------ R1
@pytest.fixture()
def fake(monkeypatch, clip_factory):
    f = FakeWanjing(clip_factory(2, 160, 90)).start()
    f.workflow, f.polls_to_finish = True, 1
    monkeypatch.setattr(config, "VIDEO_AGENT_URL", f.url)
    monkeypatch.setattr(config, "REAL_POLL_S", 0.05)
    yield f
    f.stop()


def live(client):
    status = client.get("/api/workflow/status").json()["live"]
    wf = next(a for a in client.get("/api/agents").json() if a["id"] == "av_wf_live")
    return status, wf


@pytest.mark.parametrize("media,supports,runnable,scope", [
    ("real", True, True, "project"),        # the case from docs/v3_evidence.md §1: global real + I2
    ("real", False, False, ""),             # no way to mock media: not offered
    ("mock", False, True, "global"),        # unchanged v2.1 behaviour
    ("mock", True, True, "global"),         # global mock wins: no per-project override needed
])
def test_r1_wf_live_is_offered_exactly_when_media_will_be_mock(fake, client, media, supports, runnable, scope):
    fake.media_mode, fake.supports_project_media_mode = media, supports
    status, wf = live(client)
    assert status["runnable"] is runnable and wf["selectable"] is runnable
    assert status["media_scope"] == scope and wf["media_scope"] == scope
    assert status["supports_project_media_mode"] is supports and status["media_mode"] == media


def test_r1_unreachable_agent_is_never_offered(client, monkeypatch):
    monkeypatch.setattr(config, "VIDEO_AGENT_URL", "http://127.0.0.1:9")
    status, wf = live(client)
    assert status["runnable"] is False and wf["selectable"] is False and status["media_scope"] == ""


def test_r1_the_server_side_guard_still_holds(fake, client, monkeypatch):
    """Offering WF-LIVE changes nothing about the adapter's own refusal and its project check (spec v4 R1)."""
    monkeypatch.setattr(config, "VIDEO_AGENT_DIR", __import__("pathlib").Path(__file__).resolve().parents[1] / "fixtures" / "agent")
    with session() as s:
        workflow.ensure_agent(s)
        workflow.import_fixtures(s)
        tid = workflow._fixture_tasks(s)["movie"].id

    def run():
        eid = client.post(f"/api/tasks/{tid}/execute", json={"agent": "wanjing-workflow@current"}).json()["execution_id"]
        import time
        from backend.models import Execution
        for _ in range(400):
            with session() as s:
                e = s.get(Execution, eid)
                if e.status not in ("pending", "running"):
                    return e
            time.sleep(0.05)
        raise AssertionError("timed out")
    fake.media_mode, fake.supports_project_media_mode, fake.ignore_project_media_mode = "real", True, True
    e = run()                                            # offered, but the project came back real: stopped, no chat sent
    assert e.status == "failed" and e.error["type"] == "media_not_mock"
    assert not any("chat" in b for b in fake.bodies)
    fake.ignore_project_media_mode = False
    e = run()
    assert e.status in ("succeeded", "needs_review") and e.config["media_mode_scope"] == "project"


# ------------------------------------------------------------------ R2
def test_r2_fixture_is_54_distinct_requirements_over_all_skills_edits_and_edges():
    doc = release.load()
    items = doc["requirements"]
    assert len(items) == 54 and len({i["id"] for i in items}) == 54 and len({i["prompt"] for i in items}) == 54
    skills = Counter(i["skill"] for i in items if i["kind"] == "request" and i["category"] != "edge_case")
    assert skills == {k: 4 for k in ("short_drama", "movie", "news", "product", "app_promo", "warm_story", "creative",
                                     "showcase", "mv")}
    assert sum(i["kind"] == "edit" for i in items) == 10 and sum(i["category"] == "edge_case" for i in items) == 8
    shots = {s["id"] for s in doc["base"]["shots"]}
    for e in (i for i in items if i["kind"] == "edit"):            # every edit expectation points at the embedded base
        refs = {r.get("shot") for r in e["expect"].get("renewed", [])} | set(e["expect"].get("untouched", []))
        assert refs - {None} <= shots, e["id"]


def test_r2_release_dataset_meets_the_gates_and_is_idempotent(client):
    others = {d["name"]: [v["id"] for v in d["versions"]] for d in client.get("/api/datasets").json()
              if d["name"] != release.DATASET_NAME}     # the e2e module may already have imported it in this session
    r = client.post("/api/domains/video_agent/release-dataset/import").json()
    assert r["tasks"] == 54 and r["status"] == "published" and r["checks"] == {"ok": True, "leaking_groups": 0, "duplicates": 0,
                                                                               "groups": 54}
    gate = r["hidden_gate"]
    assert gate["ok"] and gate["hidden"] >= 10 and gate["hidden"] / gate["total"] >= 0.15
    again = client.post("/api/domains/video_agent/release-dataset/import").json()
    assert again["created"] == 0 and again["version_id"] == r["version_id"] and again["splits"] == r["splits"]
    with session() as s:
        ds = s.get(Dataset, r["dataset_id"])
        v = s.get(DatasetVersion, r["version_id"])
        assert (ds.name, ds.dataset_tier, ds.domain_id, v.split_policy) == (release.DATASET_NAME, "release", "video_agent", "split-v2")
        tasks = [s.get(Task, x.task_id) for x in s.scalars(select(DatasetSample).where(DatasetSample.version_id == v.id))]
        assert Counter(t.task_kind for t in tasks) == {"single_turn": 44, "multi_turn_edit": 10}
        assert {t.domain_id for t in tasks} == {"video_agent"} and len({t.fingerprint for t in tasks}) == 54
        groups = dssvc.leakage_groups(s, tasks)                    # recomputed here, not taken from the stored checks
        by_group = {}
        for x in s.scalars(select(DatasetSample).where(DatasetSample.version_id == v.id)):
            by_group.setdefault(groups[x.task_id], set()).add(x.split)
        assert all(len(sp) == 1 for sp in by_group.values())
    # existing datasets are untouched
    after = {d["name"]: [x["id"] for x in d["versions"]] for d in client.get("/api/datasets").json()}
    assert {k: v for k, v in after.items() if k != release.DATASET_NAME} == others


def test_r2_split_is_the_same_in_every_database():
    """Deterministic requirement ids: the dev / val / hidden assignment does not depend on the database."""
    with session() as s:
        r = release.import_release(s)
        v = s.get(DatasetVersion, r["version_id"])
        got = {s.get(Task, x.task_id).requirement_id: x.split
               for x in s.scalars(select(DatasetSample).where(DatasetSample.version_id == v.id))}
    want = {release.REQ_PREFIX + i["id"]: dssvc.split_for(release.REQ_PREFIX + i["id"]) for i in release.load()["requirements"]}
    assert got == want


def test_r2_freeze_is_blocked_until_hidden_samples_have_reviewed_references(client):
    r = client.post("/api/domains/video_agent/release-dataset/import").json()
    res = client.post(f"/api/dataset-versions/{r['version_id']}/freeze", json={"approver": "leo"})
    assert res.status_code == 409
    detail = res.json()["detail"]
    assert detail["gate"]["ok"] and len(detail["problems"]) == r["hidden_gate"]["hidden"]
    hidden = [t for t in client.get("/api/tasks", params={"domain_id": "video_agent"}).json() if t["hidden"]]
    assert len(hidden) >= r["hidden_gate"]["hidden"] and all(t["prompt"] == "" for t in hidden)   # masked at the API


def test_r2_release_tasks_run_offline_with_mock_agents(client):
    r = client.post("/api/domains/video_agent/release-dataset/import").json()
    run = client.post("/api/benchmarks", json={"dataset_version_id": r["version_id"], "agent": "mock-video-agent@2.0"})
    assert run.status_code == 200, run.text
    import time
    for _ in range(600):
        d = client.get(f"/api/benchmarks/{run.json()['id']}").json()
        if d["status"] in ("done", "failed"):
            break
        time.sleep(0.05)
    assert d["status"] == "done" and d["metrics"]["tasks"] == 54 and d["metrics"]["workflow"]["edits"] == 10
    from backend.services.visibility import MASK
    assert all(r["title"] == MASK for r in d["results"] if r["split"] == "hidden")         # results visible, content masked


# ------------------------------------------------------------------ R3
def test_r3_platform_version_is_reported_and_rule_identifiers_are_unchanged(client):
    # the exact release number is pinned by the current release's own test (v5.0: test_v5_demo.py)
    m = client.get("/api/meta").json()
    assert m["platform_version"] == PLATFORM_VERSION
    v = m["versions"]
    assert (v["WORKFLOW_RUBRIC"], v["WORKFLOW_SCORING"], v["SPLIT_POLICY"], v["REVIEW_POLICY"], v["STAGE_SCORING"]) == \
        ("wf-rubric-v1", "wf-scoring-v1", "split-v2", "review-policy-v2", "stage-scoring-v1")
    from backend.evaluation import workflow_rules
    from backend.domains.coding import RULES_VERSION
    assert workflow_rules.RULES_VERSION == "wf-rules-v1" and RULES_VERSION == "code-rules-v1"
    assert client.get("/openapi.json").json()["info"]["version"] == PLATFORM_VERSION
