"""2026-12-08 standard Rollout export: JSONL trajectories and task.toml 1.4 packages, hidden samples and secrets stay out."""
import io
import json
import zipfile

import pytest

from backend.core import config
from backend.core.db import session
from backend.core.ids import new_id
from backend.models import DatasetSample, DatasetVersion, Dataset, Execution, ExecutionEvent, HumanReview, ToolCall
from backend.services import rollout_export as rx
from tests.integration.test_local_creation import _project, _write, vadir  # noqa: F401  (fixture reuse)

SECRET = "sk-abcdefghijklmnopqrstuvwxyz0123"


_MADE: list[str] = []


@pytest.fixture(autouse=True)
def _no_leftovers(tmp_path_factory, monkeypatch):
    """The database is shared across tests: take out what this test made (hidden samples first, then the local records,
    which purge() removes once their projects read as mock)."""
    yield
    from backend.services import local_creation
    d = tmp_path_factory.mktemp("cleanup")
    monkeypatch.setattr(config, "VIDEO_AGENT_DIR", d)
    for pid in _MADE:
        (d / "data" / "projects" / pid).mkdir(parents=True)
        (d / "data" / "projects" / pid / "project.json").write_text(json.dumps({"id": pid, "media_mode_override": "mock", "chat": []}), encoding="utf-8")
    with session() as s:
        for smp in s.query(DatasetSample).filter(DatasetSample.split == "hidden").all():
            dv = s.get(DatasetVersion, smp.version_id)
            if dv is not None and s.get(Dataset, dv.dataset_id).name == "x":
                ds = s.get(Dataset, dv.dataset_id)
                s.delete(smp)
                s.flush()
                s.delete(dv)
                s.flush()
                s.delete(ds)
        s.commit()
        local_creation.purge(s)
        s.commit()
    _MADE.clear()


def _local_exec(client, vadir, pid):
    _MADE.append(pid)
    _write(vadir, _project(pid))
    assert client.post("/api/local-creations/sync", json={}).json()["error"] == 0
    with session() as s:
        e = [x for x in s.query(Execution).all() if (x.config or {}).get("project_id") == pid][0]
        s.add(ToolCall(id=new_id("tc"), execution_id=e.id, seq=0, name="gen_image", args={"prompt": "玉坠", "api_key": SECRET},
                       result={"model": "qwen-image", "tokens": {"input": 10, "output": 5}, "path": "C:\\Users\\leo\\x\\out.png"},
                       status="ok", latency_s=2.5, stage_id="keyframes"))
        s.add(ExecutionEvent(id=new_id("evt"), execution_id=e.id, seq=999, ts=9e9, stage="render", kind="log",
                             message="using key " + SECRET, data={"Authorization": "Bearer abcdefghijklmnop1234"}))
        s.commit()
        return e.id, e.task_id


def test_jsonl_has_the_full_shape_and_no_secrets(client, vadir, monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "envsecret-1234567890")
    eid, tid = _local_exec(client, vadir, "20261208-1300a1-rrrr")
    r = client.get("/api/rollouts/export", params={"task_ids": tid})
    assert r.status_code == 200 and r.headers["x-rollout-count"] == "1"
    assert SECRET not in r.text and "envsecret-1234567890" not in r.text and "abcdefghijklmnop1234" not in r.text
    assert "C:\\\\Users" not in r.text and "out.png" in r.text                       # path cut to the file name
    row = json.loads(r.text.strip().splitlines()[0])
    for k in ("task_id", "title", "category", "split", "instruction", "initial_data", "trajectory", "artifacts", "reward", "metadata"):
        assert k in row
    for k in ("success", "weighted_score", "hard_pass", "stage_verdicts", "failure_category", "human_verified"):
        assert k in row["reward"]
    for k in ("agent_version", "execution_source", "media_mode", "cost_usd", "latency_s"):
        assert k in row["metadata"]
    assert row["metadata"]["execution_source"] == "local_creation"
    tc = [x for x in row["trajectory"] if x["type"] == "tool_call"][0]
    assert tc["tool_name"] == "gen_image" and tc["duration_s"] == 2.5 and tc["model"] == "qwen-image" and tc["tokens"] == {"input": 10, "output": 5}
    assert tc["arguments"]["api_key"] == rx.REDACTED and tc["arguments"]["prompt"] == "玉坠"
    assert [x["index"] for x in row["trajectory"]] == list(range(len(row["trajectory"])))
    assert row["trajectory"][-1]["type"] == "log"                                      # time order: the late event is last


def test_filters_real_passed_and_human_flag(client, vadir):
    eid, tid = _local_exec(client, vadir, "20261208-1300b2-rrrr")
    base = {"task_ids": tid}
    assert client.get("/api/rollouts/export", params={**base, "only_real": "true"}).headers["x-rollout-count"] == "1"
    with session() as s:
        e = s.get(Execution, eid)
        e.mode, e.execution_source = "mock", "mock"
        s.commit()
    assert client.get("/api/rollouts/export", params={**base, "only_real": "true"}).headers["x-rollout-count"] == "0"
    with session() as s:
        s.add(HumanReview(id=new_id("hr"), execution_id=eid, annotation_id="a", reviewer="r", decision="override", final_success=False, final_score=0.2))
        s.commit()
    assert client.get("/api/rollouts/export", params={**base, "passed_only": "true"}).headers["x-rollout-count"] == "0"
    row = json.loads(client.get("/api/rollouts/export", params=base).text.splitlines()[0])
    assert row["reward"]["human_verified"] is True and row["reward"]["success"] is False and row["reward"]["human_decision"] == "override"
    assert client.get("/api/rollouts/export", params={"subset": "nope"}).status_code == 400


def _hide(tid):
    with session() as s:
        ds = Dataset(id=new_id("ds"), name="x")
        dv = DatasetVersion(id=new_id("dsv"), dataset_id=ds.id, version=1)
        s.add_all([ds, dv])
        s.flush()
        s.add(DatasetSample(id=new_id("dss"), version_id=dv.id, task_id=tid, split="hidden"))
        s.commit()


def test_hidden_samples_are_never_exported(client, vadir):
    eid, tid = _local_exec(client, vadir, "20261208-1300c3-rrrr")
    _hide(tid)
    r = client.get("/api/rollouts/export", params={"task_ids": tid})
    assert r.headers["x-rollout-count"] == "0" and r.headers["x-hidden-excluded"] == "1" and r.text == ""
    z = client.get("/api/task-packages/export", params={"task_ids": tid})
    assert z.headers["x-task-count"] == "0" and z.headers["x-hidden-excluded"] == "1"
    assert zipfile.ZipFile(io.BytesIO(z.content)).namelist() == ["manifest.json"]


def test_task_package_layout_and_toml(client, vadir):
    eid, tid = _local_exec(client, vadir, "20261208-1300d4-rrrr")
    z = client.get("/api/task-packages/export", params={"task_ids": tid})
    assert z.status_code == 200 and z.headers["x-task-count"] == "1"
    zf = zipfile.ZipFile(io.BytesIO(z.content))
    names = set(zf.namelist())
    for f in ("task.toml", "instruction.md", "tools.json", "tests/rubric.json", "tests/rubric.md", "environment/data/task_input.json"):
        assert f"{tid}/{f}" in names
    toml = zf.read(f"{tid}/task.toml").decode()
    assert toml.startswith('schema_version = "1.4"') and 'artifacts = ["/app/output"]' in toml
    for sec in ("[task]", "[metadata]", "[agent]", "[environment]"):
        assert sec in toml
    try:
        import tomllib
        d = tomllib.loads(toml)
        assert d["schema_version"] == "1.4" and d["artifacts"] == ["/app/output"] and d["task"]["name"] == f"studio/{tid}"
    except ImportError:
        pass
    assert "/app/output" in zf.read(f"{tid}/instruction.md").decode()
    tools = json.loads(zf.read(f"{tid}/tools.json"))
    assert [t["name"] for t in tools] == ["gen_image"] and "api_key" in tools[0]["parameters"]["properties"]
    assert SECRET not in "".join(zf.read(n).decode("utf-8", "ignore") for n in names)
    assert client.get("/api/task-packages/export").status_code == 400


def test_core_subsets_resolve(client):
    r = client.get("/api/task-packages/export", params={"subset": "core-5"})
    assert r.status_code == 200 and int(r.headers["x-task-count"]) + int(r.headers["x-hidden-excluded"]) <= 5
    assert client.get("/api/task-packages/export", params={"subset": "core-14"}).status_code == 200


def test_redact_unit():
    out = rx.redact({"api_key": "abc", "tokens": 5, "token_usage": {"in": 1}, "note": f"x {SECRET} y", "p": "/home/u/a/b.png", "n": {"password": "p"}}, [])
    assert out["api_key"] == rx.REDACTED and out["tokens"] == 5 and out["token_usage"] == {"in": 1}
    assert SECRET not in out["note"] and out["p"] == "b.png" and out["n"]["password"] == rx.REDACTED
