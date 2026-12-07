"""spec v5.3 (offline, $0): E53-1 closed-loop self-improvement with a dev-only improver and a promotion gate,
E53-2 explicit model selection, E53-3 half-batch recovery of truncated text-judge JSON, platform 5.3.0."""
import json
import shutil
from pathlib import Path

import pytest
from sqlalchemy import select

from backend.adapters import mock_workflow
from backend.core import config
from backend.core.db import session
from backend.core.versions import PLATFORM_VERSION
from backend.evaluation import text_judge
from backend.models import AgentVersion, BenchmarkRun, DatasetVersion, EvaluationResult, ImprovementRecord, Task
from backend.services import benchmark, coding, improver, llm, release, workflow
from tests.helpers import bench, make_tasks, make_version

ROOT = Path(__file__).resolve().parents[2]
AGENT = ROOT / "tests" / "fixtures" / "agent"


# ------------------------------------------------------------------ E53-2 explicit model selection
@pytest.fixture()
def clean_models():
    f = config.runtime_models_file()
    saved = f.read_text(encoding="utf-8") if f.exists() else None
    yield
    if saved is None:
        f.unlink(missing_ok=True)
    else:
        f.write_text(saved, encoding="utf-8")


def test_models_are_chosen_explicitly_and_only_names_are_stored(client, clean_models):
    m = client.get("/api/models").json()
    assert m["roles"] == ["llm_model", "text_judge_model", "vlm_model", "improver_model"]
    assert {"qwen4-max", "qwen3.8-max", "qwen3.7-plus", "qwen-max", "qwen3.6-plus"} <= set(m["presets"])
    assert m["active"]["text_judge_model"] == config.TEXT_JUDGE_MODEL and m["source"]["text_judge_model"] == "default"
    before = text_judge.version()
    r = client.post("/api/models", json={"text_judge_model": "qwen3.6-plus", "improver_model": "my-org/custom-model-1"})
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["active"]["text_judge_model"] == "qwen3.6-plus" and m["source"]["text_judge_model"] == "selected"
    assert m["active"]["improver_model"] == "my-org/custom-model-1"
    assert text_judge.model() == "qwen3.6-plus" and text_judge.version() == "text:qwen3.6-plus:pdcadd09c" != before
    assert m["text_judge_version"] == text_judge.version()
    with text_judge.using_model("qwen-plus"):                       # a per-request choice wins inside its block
        assert text_judge.model() == "qwen-plus"
    assert text_judge.model() == "qwen3.6-plus"
    stored = json.loads(config.runtime_models_file().read_text(encoding="utf-8"))
    assert stored == {"improver_model": "my-org/custom-model-1", "text_judge_model": "qwen3.6-plus"}  # names only
    assert client.post("/api/models", json={"api_key": "x"}).status_code == 400
    assert client.post("/api/models", json={"llm_model": "sk-abcdef0123456789"}).status_code == 400
    assert client.post("/api/models", json={"llm_model": "bad name with spaces"}).status_code == 400
    assert "sk-" not in config.runtime_models_file().read_text(encoding="utf-8")
    m = client.post("/api/models", json={"text_judge_model": None, "improver_model": ""}).json()
    assert m["source"]["text_judge_model"] == "default" and text_judge.version() == before
    # chat_json takes the selected parser model when the caller names none
    sent = []
    client.post("/api/models", json={"llm_model": "qwen-plus"})
    orig = llm._post
    try:
        llm._post = lambda body, **kw: sent.append(body["model"]) or {"choices": [{"message": {"content": "{}"}}]}
        llm.chat_json("s", "u")
        llm.chat_json("s", "u", model="qwen-max")
    finally:
        llm._post = orig
    assert sent == ["qwen-plus", "qwen-max"]


def test_text_judge_endpoints_take_an_explicit_model_and_stay_paid_only(client):
    vid = make_version("v53-tj", make_tasks("Generate a 5-second 16:9 video of a heron at dawn, v53 text judge."))
    rid = bench(vid, "av_v2")
    assert client.post(f"/api/benchmarks/{rid}/text-judge", json={"model": "bad name"}).status_code == 400
    assert client.post(f"/api/benchmarks/{rid}/text-judge", json={"model": "qwen-max"}).status_code == 409   # offline
    assert client.post("/api/benchmarks/bench_missing/text-judge", json={}).status_code == 404


# ------------------------------------------------------------------ E53-1 closed loop
def _release_baseline(av_id: str) -> tuple[str, str]:
    with session() as s:
        rel = release.import_release(s)
        rid = benchmark.create(s, rel["version_id"], av_id, name=f"v53 baseline {av_id}").id
    benchmark.start(rid, background=False)
    return rid, rel["version_id"]


def _split_tasks(vid: str) -> dict[str, set]:
    with session() as s:
        out: dict[str, set] = {}
        for smp in benchmark.samples_of(s, vid):
            out.setdefault(smp.split, set()).add(smp.task_id)
        return out


class Spy:
    """Stands in for the annotation module inside improver only, recording which executions the improver reads."""
    def __init__(self, real):
        self.real, self.read = real, []

    def annotations(self, s, eid):
        self.read.append(eid)
        return self.real.annotations(s, eid)

    def __getattr__(self, name):
        return getattr(self.real, name)


def test_closed_loop_reads_dev_only_promotes_and_keeps_lineage(client, monkeypatch):
    rid, vid = _release_baseline("av_v1")
    splits = _split_tasks(vid)
    assert splits.get("val") and splits.get("hidden")
    spy = Spy(improver.annotation)
    monkeypatch.setattr(improver, "annotation", spy)
    r = client.post("/api/improvements/auto-cycle", json={"benchmark_run_id": rid, "max_iters": 2, "budget_cap_usd": 2.0})
    assert r.status_code == 200, r.text
    c = r.json()
    its = c["iterations"]
    assert its[0]["status"] == "baseline" and its[0]["run_id"] == rid and len(its) >= 2
    first = its[1]
    assert first["status"] == "promoted" and first["label"].startswith("AUTO-IMP-")
    o = first["outcome"]
    assert o["dev_after"] > o["dev_before"] and o["val_regressions"] == 0 and o["gate"].startswith("dev_after > dev_before")
    p = first["patch"]
    assert {"patch_type", "target_stage", "rule_code", "changes", "rationale", "model_used"} <= set(p)
    assert p["model_used"] == improver.OFFLINE_RULES and all(ch["op"] == "disable_fault" for ch in p["changes"])
    assert c["spent_usd"] == 0.0 and c["stop_reason"]
    # strictly dev-only: every execution the improver read is a dev result of a run it worked from
    with session() as s:
        dev_exes = {e.execution_id for e in s.scalars(select(EvaluationResult).where(
            EvaluationResult.split == "dev",
            EvaluationResult.benchmark_run_id.in_([rid] + [i["run_id"] for i in its[1:] if i.get("run_id")])))}
        recs = [s.get(ImprovementRecord, i["improvement_id"]) for i in its[1:]]
        held_out = splits["val"] | splits["hidden"]
        titles = [t.title for t in s.scalars(select(Task).where(Task.id.in_(held_out)))]
        # lineage: each step names its cycle, iteration, parent and the run it improved on
        assert [x.evidence["iteration"] for x in recs] == list(range(1, len(recs) + 1))
        assert recs[0].evidence["parent_improvement_id"] is None and recs[0].before_run_id == rid
        for a, b in zip(recs, recs[1:]):
            assert b.evidence["parent_improvement_id"] == a.id and b.before_run_id == a.after_run_id
        assert all(x.evidence["cycle_id"] == c["cycle_id"] and x.evidence["dev_only"] is True for x in recs)
        cand = s.scalar(select(AgentVersion).where(AgentVersion.key == recs[0].after_agent_version))
        assert cand.kind == "mock" and cand.profile["auto_improve"]["base_key"] == "mock-video-agent@1.0"
        new_run = s.get(BenchmarkRun, recs[0].after_run_id)
        assert new_run.splits == ["dev", "val"] and new_run.baseline_run_id == rid
        assert not s.scalars(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == new_run.id,
                                                            EvaluationResult.split == "hidden")).first()
        blob = json.dumps([x.to_dict() for x in recs], ensure_ascii=False, default=str)
    assert spy.read and set(spy.read) <= dev_exes
    assert not [t for t in held_out if t in blob] and not [t for t in titles if t and t in blob]
    listed = client.get("/api/improvements/cycles").json()
    assert any(x["cycle_id"] == c["cycle_id"] and len(x["iterations"]) == len(its) for x in listed)


def test_coding_mock_improves_over_several_iterations(client):
    with session() as s:
        fx = coding.import_fixtures(s)
        # another test may have left a newer draft of this dataset: benchmark its newest published version
        vid = s.scalar(select(DatasetVersion.id).where(DatasetVersion.dataset_id == fx["dataset_id"],
                                                       DatasetVersion.status.in_(["published", "frozen"]))
                       .order_by(DatasetVersion.version.desc()))
    rid = bench(vid, "av_code_v1")
    c = client.post("/api/improvements/auto-cycle", json={"benchmark_run_id": rid, "max_iters": 3}).json()
    its = c["iterations"]
    assert [i["status"] for i in its] == ["baseline", "promoted", "promoted", "promoted"] and c["stop_reason"] == "max_iters"
    devs = [i["dev"] for i in its]
    assert devs == sorted(devs) and devs[-1] > devs[0]
    # every candidate keeps the faults its parent fixed and adds its own
    offs = [set(i["outcome"]["candidate"]["disabled_faults"]) for i in its[1:]]
    assert all(a < b for a, b in zip(offs, offs[1:]))


def test_a_patch_that_regresses_val_is_rejected_and_stops_the_loop(client, monkeypatch):
    rid, _vid = _release_baseline("av_v2")
    # a patch with a side effect: once applied, every production tool call fails (val successes regress)
    monkeypatch.setitem(mock_workflow.FAULTS, "V2", {**mock_workflow.FAULTS["V2"], "tool_fail": 1.0})
    monkeypatch.setattr(improver, "propose", lambda ev, dom, off, kind, model, lang="en": (
        {"patch_type": "validator", "target_stage": "storyboard", "rule_code": "bad_value",
         "changes": [{"op": "disable_fault", "fault": "bad_enum", "from": "enabled", "to": "disabled", "rule": "enum check"}],
         "rationale": "test", "model_used": improver.OFFLINE_RULES, "dev_tasks_affected": 1, "predicted_dev_fixes": 0}, 0.0))
    c = client.post("/api/improvements/auto-cycle", json={"benchmark_run_id": rid, "max_iters": 2}).json()
    its = c["iterations"]
    assert len(its) == 2 and its[1]["status"] == "rejected_regression"
    assert its[1]["outcome"]["val_regressions"] > 0 and c["stop_reason"] == "rejected: val regression"
    assert "val_regressed_tasks" not in its[1]["outcome"]                     # counted, never named


def test_real_agent_gets_a_proposed_patch_and_film_mocks_are_refused(client, tmp_path, monkeypatch):
    root = tmp_path / "agent"
    shutil.copytree(AGENT, root)
    monkeypatch.setattr(config, "VIDEO_AGENT_DIR", root)
    r = json.loads((root / "reports/V4/eval_small.json").read_text(encoding="utf-8"))
    r["label"] = "v53real"
    (root / "reports/V4/eval_v53real.json").write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
    with session() as s:
        workflow.ensure_agent(s)
        rid = workflow.import_report(s, "reports/V4/eval_v53real.json", root).id
    c = client.post("/api/improvements/auto-cycle", json={"benchmark_run_id": rid, "max_iters": 3}).json()
    its = c["iterations"]
    assert len(its) == 2 and its[1]["status"] == "proposed_patch" and not its[1].get("run_id")
    assert its[1]["patch"]["changes"][0]["op"] == "apply_rule" and c["stop_reason"].startswith("proposed_patch")
    film = bench(make_version("v53-film", make_tasks("Generate a 6-second 16:9 video of a red kite, v53 film.")), "av_v1")
    assert client.post("/api/improvements/auto-cycle", json={"benchmark_run_id": film}).status_code == 409
    assert client.post("/api/improvements/auto-cycle", json={"benchmark_run_id": rid, "max_iters": 5}).status_code == 400
    assert client.post("/api/improvements/auto-cycle", json={"benchmark_run_id": rid, "improver_model": "x y"}).status_code == 400
    assert client.post("/api/improvements/auto-cycle", json={"benchmark_run_id": "bench_missing"}).status_code == 404
    assert client.post("/api/improvements/auto-cycle", json={}).status_code == 400


# ------------------------------------------------------------------ E53-3 half-batch recovery
def _snap(n):
    return {"script": {"title": "t"}, "anchors": [], "shots": [{"id": f"S{i:02d}", "action": f"a{i}"} for i in range(1, n + 1)]}


def _ok(sid):
    return {"id": sid, "actions": ["a"], "state_changes": [], "first_frame_ok": True, "video_prompt_ok": True,
            "matches_shot": True, "reference_conflicts": []}


def test_truncated_json_on_a_long_batch_is_judged_in_halves(monkeypatch):
    monkeypatch.setattr(text_judge, "available", lambda: True)
    calls = []

    def chat(system, user, model=None, max_tokens=4096):
        shots = json.loads(user)["分镜"]
        calls.append(len(shots))
        if len(shots) > 3:
            raise json.JSONDecodeError("Unterminated string", "{", 1)       # the reply was cut off
        return {"shots": [_ok(x["id"]) for x in shots], "covers_script": True, "follows_skill": True}
    monkeypatch.setattr(llm, "chat_json", chat)
    r = text_judge.judge(_snap(6))
    assert calls == [6, 6, 3, 3]                                              # one retry, then the two halves
    assert r["score"] == 1.0 and r["detail"]["shots_judged"] == 6 and r["detail"]["split_batches"] == 2
    calls.clear()
    r = text_judge.judge(_snap(9))                                            # 6 + 3: only the long batch splits
    assert calls == [6, 6, 3, 3, 3] and r["detail"]["shots_judged"] == 9

    def short(system, user, model=None, max_tokens=4096):
        raise json.JSONDecodeError("Unterminated string", "{", 1)
    monkeypatch.setattr(llm, "chat_json", short)
    r = text_judge.judge(_snap(2))                                            # two shots: nothing to split
    assert r["score"] is None and r["evidence"].startswith("text judge error")

    def other(system, user, model=None, max_tokens=4096):
        raise RuntimeError("HTTP 500")
    monkeypatch.setattr(llm, "chat_json", other)
    assert text_judge.judge(_snap(6))["evidence"].startswith("text judge error")   # only truncated JSON splits


# ------------------------------------------------------------------ version
def test_platform_version_is_5_3_0(client):
    m = client.get("/api/meta").json()
    assert PLATFORM_VERSION == "5.3.0" and m["platform_version"] == "5.3.0" and m["spec"] == "docs/V5.3_Spec.md"
    assert json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))["version"] == "5.3.0"
    assert client.get("/openapi.json").json()["info"]["version"] == "5.3.0"
    assert text_judge.version() == f"text:{text_judge.model()}:pdcadd09c"
