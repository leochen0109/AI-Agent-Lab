"""Bug-ledger fixes on the closed loop and model selection (OBS-02, OBS-03, OBS-05, OBS-06 backend side).
Named so it runs after test_v4_release: building a release baseline creates the release dataset, which R2 expects absent.
Offline and $0: the improver model call is a monkeypatch."""
import pytest

from backend.core import config
from backend.core.db import session
from backend.models import BenchmarkRun
from backend.services import improver, llm, models_catalog

EV = {"clusters": [{"stage": "storyboard", "rule_code": "R1", "tasks": 3}], "failed_tasks": {}, "dev_tasks": 3, "dev_failed": 3,
      "dev_success": 0.0}


@pytest.fixture()
def online(monkeypatch):
    monkeypatch.setattr(config, "OFFLINE", False)
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(improver, "FAULT_FOR_CODE", {"video_agent": {"R1": "fault_a", "stage:storyboard": "fault_a"}})
    monkeypatch.setattr(improver, "_patch_text", lambda d, f: ("rule_change", f"disable {f}", "why"))


def test_obs02_a_failed_improver_call_is_not_billed_a_successful_one_is(online, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("qwen4-max HTTP 500")
    monkeypatch.setattr(llm, "chat_json", boom)
    patch, cost = improver.propose(EV, "video_agent", [], "mock", "qwen4-max")
    assert patch is not None and patch["model_used"] == improver.OFFLINE_RULES and cost == 0.0   # rule fallback, no charge
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: {"fault": "fault_a", "rationale": "ok"})
    patch, cost = improver.propose(EV, "video_agent", [], "mock", "qwen4-max")
    assert patch["model_used"] == "qwen4-max" and cost == improver.LLM_CALL_USD


def test_obs03_the_rationale_is_requested_in_the_ui_language(online, monkeypatch):
    seen = []
    monkeypatch.setattr(llm, "chat_json", lambda system, user, **k: seen.append(system) or {"fault": "fault_a", "rationale": "x"})
    improver.propose(EV, "video_agent", [], "mock", "qwen4-max", "zh")
    improver.propose(EV, "video_agent", [], "mock", "qwen4-max")
    assert "Simplified Chinese" in seen[0] and "English" in seen[1]
    assert '"fault"' in seen[0] and "exactly as given" in seen[0]                       # keys and fault names stay English


def test_obs03_lang_is_validated_and_stored_with_the_cycle(client):
    from tests.integration.test_v53_closed_loop import _release_baseline
    rid, _ = _release_baseline("av_v1")
    assert client.post("/api/improvements/auto-cycle", json={"benchmark_run_id": rid, "lang": "fr"}).status_code == 400
    out = client.post("/api/improvements/auto-cycle", json={"benchmark_run_id": rid, "max_iters": 1, "lang": "zh"})
    assert out.status_code == 200, out.text
    c = out.json()
    assert c["lang"] == "zh" and set(c["splits"]) == {"dev", "val"}                        # OBS-05: the real splits are exposed
    assert client.get("/api/improvements/cycles").json()[0]["lang"] == "zh"


def test_obs02_the_catalog_is_filtered_per_role_without_duplicates(monkeypatch):
    chat = [m["id"] for g in models_catalog.catalog("improver_model")["groups"] for m in g["models"]]
    assert len(chat) == len(set(chat)) and "qwen4-max" in chat and "qwen3.8-flash" in chat
    assert [g["tier"] for g in models_catalog.catalog("improver_model")["groups"]] == ["flagship", "plus_flash", "reasoning", "third_party"]
    vlm = models_catalog.catalog("vlm_model")["groups"]
    assert [g["tier"] for g in vlm] == ["vision"] and "qwen3.8-flash" not in [m["id"] for m in vlm[0]["models"]]
    full = [m["id"] for g in models_catalog.catalog()["groups"] for m in g["models"]]
    assert len(full) > len(set(full))                                                    # the unfiltered catalog is unchanged
    with pytest.raises(ValueError):
        models_catalog.catalog("nope")
    monkeypatch.setattr(models_catalog, "live_models", lambda: {"ok": True, "error": None, "models": [
        "qwen4-max", "text-embedding-v4", "qwen3-tts-flash", "wan2.6-t2v", "qwen-image-plus", "paraformer-v2", "qwen-new-chat",
        "qwen-vl-future", "qwen3-asr-flash"]})
    extra = lambda role: [m["id"] for g in models_catalog.catalog(role)["groups"] if g["tier"] == "live_other" for m in g["models"]]
    assert extra("improver_model") == ["qwen-new-chat", "qwen-vl-future"]
    assert extra("vlm_model") == ["qwen-vl-future"]
    assert "text-embedding-v4" in extra(None)                                            # no role: nothing is hidden


def test_obs02_the_catalog_route_takes_a_role(client):
    r = client.get("/api/models/catalog", params={"role": "text_judge_model"}).json()
    assert r["role"] == "text_judge_model" and "vision" not in [g["tier"] for g in r["groups"]]
    assert client.get("/api/models/catalog", params={"role": "x"}).status_code == 400


def test_verification_subset_run_is_comparable_task_by_task(client):
    """2026-12-07: a benchmark can cover a task subset of one dataset version (the 8-task WF-LIVE verification);
    verify() then reports success on the shared tasks, never 54 tasks against 8."""
    from backend.services import benchmark
    from tests.integration.test_v53_closed_loop import _release_baseline, _split_tasks
    rid, vid = _release_baseline("av_v1")
    sp = _split_tasks(vid)
    pick = sorted(sp["dev"])[:5] + sorted(sp["val"])[:3]
    bad = client.post("/api/benchmarks", json={"agent": "mock-video-agent@2.0", "dataset_version_id": vid, "splits": ["dev", "val"],
                                                "task_ids": pick + ["task_nope"]})
    assert bad.status_code == 400 and "task_nope" in bad.text
    hidden = sorted(sp["hidden"])[:1]
    assert client.post("/api/benchmarks", json={"agent": "mock-video-agent@2.0", "dataset_version_id": vid, "splits": ["dev", "val"],
                                                "task_ids": hidden}).status_code == 400          # hidden is outside dev + val
    r = client.post("/api/benchmarks", json={"agent": "mock-video-agent@2.0", "dataset_version_id": vid, "splits": ["dev", "val"],
                                              "task_ids": pick, "baseline_run_id": rid, "name": "subset"})
    assert r.status_code == 200, r.text
    sub = r.json()["id"]
    import time
    for _ in range(600):                                   # the route starts the run in the background
        run = client.get(f"/api/benchmarks/{sub}").json()
        if run["status"] in ("done", "failed", "cancelled"):
            break
        time.sleep(0.1)
    assert run["status"] == "done" and {x["task_id"] for x in run["results"]} == set(pick)
    assert run["config"]["task_ids"] == pick
    with session() as s:
        from backend.models import EvaluationResult, Execution
        from sqlalchemy import select
        for er in s.scalars(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == sub)):
            assert "task_ids" not in (s.get(Execution, er.execution_id).config or {})   # never sent to the agent
    rec = client.post("/api/improvements", json={"title": "subset verify", "before_run_id": rid}).json()
    out = client.patch(f"/api/improvements/{rec['id']}", json={"after_run_id": sub, "decided_by": "t"}).json()["outcome"]
    same = out["same_tasks"]
    assert same["tasks"] == 8 and same["subset"] is True and same["success_after"] is not None


def test_unlocked_hidden_workflow_sample_carries_its_stage_verdicts(client):
    """/reviews/ bug 3 (2026-12-07): a hidden workflow sample opened through hidden review needs its stage verdicts for the
    Stage verdicts panel; /executions/{eid}/stages stays masked, the logged open carries them."""
    from backend.models import AccessLog, EvaluationResult
    from sqlalchemy import func, select
    from tests.integration.test_v53_closed_loop import _release_baseline, _split_tasks
    rid, vid = _release_baseline("av_v1")
    hidden = _split_tasks(vid)["hidden"]
    with session() as s:
        eid = next(r.execution_id for r in s.scalars(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == rid))
                   if r.task_id in hidden)
        logs = s.scalar(select(func.count()).select_from(AccessLog))
    assert client.get(f"/api/executions/{eid}/stages").status_code == 403
    d = client.get(f"/api/hidden-review/{eid}", params={"reviewer": "t"}).json()
    rows = [x for x in d["stages"]["stages"] if x["status"] in ("pass", "fail")]
    assert d["hidden"] is True and rows and d["stages"]["domain_id"] == "video_agent"
    wf = d["workflow"]                                                                   # the output preview payload
    assert wf and wf["execution_id"] == eid and wf["shots"] and {"script", "anchors", "tools", "stages"} <= set(wf)
    assert client.get(f"/api/executions/{eid}/workflow").status_code == 403              # still masked outside the open
    with session() as s:
        assert s.scalar(select(func.count()).select_from(AccessLog)) == logs + 1          # the open is still logged once
