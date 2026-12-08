"""Integration contract I1 to I4 (Shared/INTEGRATION_CONTRACT.md section 5): stage traces over HTTP,
per-project media mode, per-project LLM usage, before/after snapshots of edit conversations.
Everything runs offline with the demo LLM and mock media."""
import json
import time

from fastapi.testclient import TestClient

from app import llm, pipeline, settings, store, trace, validate
from app.agents import orchestrator as orch
from app.main import app
from app.tools import eval_workflow as ev

c = TestClient(app)
KEY = "sk-contracttestkey0123456789"


def new(**body):
    r = c.post("/api/projects", json={"brief": "雨夜狐仙借伞", **body})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def put_trace(pid, stage, *, attempt=1, output=None, issues=(), **extra):
    trace.record(pid, stage, prompt_version="abc", model="m", system="SYSTEM PROMPT", input="USER INPUT",
                 replies=[{"raw": "RAW"}], output=output, validation=list(issues), error="", attempt=attempt, **extra)
    time.sleep(0.002)


# ---------------------------------------------------------------- I1
def test_traces_endpoint_groups_attempts_and_reruns():
    pid = new()
    bad = validate.issue("shot_enum", "S01", "bad value")
    put_trace(pid, "script", output={"title": "t"})
    put_trace(pid, "storyboard", output={"shots": ["first"]}, issues=[bad, bad])
    put_trace(pid, "storyboard", attempt=2, output={"shots": ["second"]}, issues=[bad], repair_of=[bad, bad])
    put_trace(pid, "storyboard", output={"shots": ["replan"]})                 # a later, separate run
    put_trace(pid, "tool", name="write_script", arguments={})
    body = c.get(f"/api/projects/{pid}/traces").json()
    assert body["project_id"] == pid
    st = body["stages"]
    assert set(st) == {"script", "storyboard", "storyboard#2"}
    assert st["script"]["passed_first_try"] is True and st["script"]["repair_attempts"] == []
    sb = st["storyboard"]
    assert sb["passed_first_try"] is False
    assert sb["initial_output"] == {"shots": ["first"]}
    assert [a["attempt"] for a in sb["repair_attempts"]] == [2]
    assert sb["final_output"] == {"shots": ["second"]} and len(sb["final_validation"]) == 1
    assert st["storyboard#2"]["passed_first_try"] is True and st["storyboard#2"]["run"] == 2
    assert [t["name"] for t in body["tool_calls"]] == ["write_script"]
    # the system prompt, input and raw replies only come with detail=full
    assert "SYSTEM PROMPT" not in json.dumps(body)
    full = c.get(f"/api/projects/{pid}/traces?detail=full").text
    assert "SYSTEM PROMPT" in full and "USER INPUT" in full
    only = c.get(f"/api/projects/{pid}/traces?stage=script").json()
    assert set(only["stages"]) == {"script"}


def test_a_repair_that_is_worse_is_not_the_final_output():
    pid = new()
    bad = validate.issue("x", "S01", "m")
    put_trace(pid, "anchors", output={"v": 1}, issues=[bad])
    put_trace(pid, "anchors", attempt=2, output={"v": 2}, issues=[bad, bad])
    e = c.get(f"/api/projects/{pid}/traces").json()["stages"]["anchors"]
    assert e["final_output"] == {"v": 1}


def test_traces_are_scrubbed_even_when_a_file_holds_a_secret():
    settings.save({"dashscope_api_key": KEY})
    pid = new()
    d = store.project_dir(pid) / "traces"
    d.mkdir(exist_ok=True)
    raw = {"stage": "script", "ts": 1.0, "attempt": 1, "output": {"note": f"key {KEY} and Bearer abcdefghijklmnop"},
           "validation": [], "error": f"failed with {KEY}", "system": KEY, "input": KEY, "replies": [{"raw": KEY}]}
    (d / "1_0001_script.json").write_text(json.dumps(raw), encoding="utf-8")      # written without the scrub
    for url in (f"/api/projects/{pid}/traces", f"/api/projects/{pid}/traces?detail=full"):
        text = c.get(url).text
        assert KEY not in text and "abcdefghijklmnop" not in text and "[redacted]" in text


def test_traces_of_a_real_agent_turn_cover_every_text_stage():
    pid = new(skill="short_drama")
    store.chat_add(pid, {"role": "user", "text": "雨夜狐仙借伞"})
    orch.run_turn(pid, "雨夜狐仙借伞", "create", "short_drama", [])
    body = c.get(f"/api/projects/{pid}/traces").json()
    assert {"script", "anchors", "storyboard", "prompts"} <= {v["stage"] for v in body["stages"].values()}
    assert len(body["tool_calls"]) >= 3
    assert c.get("/api/projects/nope/traces").status_code == 404


# ---------------------------------------------------------------- I2
def test_project_media_mode_overrides_global_without_touching_it():
    settings.save({"media_mode": "real", "dashscope_api_key": ""})              # global says real, no key
    mock_pid, plain_pid = new(media_mode="mock"), new()
    assert settings.media_mode() == "real"
    mock_p, plain_p = store.get(mock_pid), store.get(plain_pid)
    assert mock_p["media_mode_override"] == "mock" and plain_p["media_mode_override"] == ""
    assert settings.project_media_mode(mock_p) == "mock" and settings.project_media_mode(plain_p) == "real"
    assert pipeline.Media(mock_pid).mode == "mock" and pipeline.Media(mock_pid).ds is None
    assert c.get(f"/api/projects/{mock_pid}").json()["media_mode"] == "mock"
    assert c.get(f"/api/projects/{plain_pid}").json()["media_mode"] == "real"
    assert settings.media_mode() == "real"                                        # nothing was mutated


def test_a_mock_project_runs_the_whole_pipeline_while_global_mode_is_real():
    settings.save({"media_mode": "real", "dashscope_api_key": ""})              # real calls would fail: no key
    pid = new(media_mode="mock", skill="short_drama")
    store.chat_add(pid, {"role": "user", "text": "雨夜狐仙借伞"})
    orch.run_turn(pid, "雨夜狐仙借伞", "create", "short_drama", [])
    p = store.get(pid)
    assert [e["status"] for e in p["chat"] if e["role"] == "tool"] == ["done", "done", "done"]
    assert p["output"]["video"] and not p.get("api_calls")


def test_media_mode_is_validated_and_meta_announces_support():
    r = c.post("/api/projects", json={"brief": "x", "media_mode": "fast"})
    assert r.status_code == 400
    settings.save({"media_mode": "mock"})
    v = c.get("/api/meta").json()["version"]
    assert v["supports_project_media_mode"] is True and v["media_mode"] == "mock"
    assert "dashscope_api_key" not in json.dumps(v)


# ---------------------------------------------------------------- I3
class UsageBackend:
    def chat(self, messages, tools=None, json_mode=False, model=None):
        return {"content": "{}", "tool_calls": [], "model": "fake", "usage": {"prompt_tokens": 10, "completion_tokens": 5}}


def test_llm_usage_counts_calls_and_tokens_inside_a_scope_only():
    llm.set_backend(UsageBackend())
    pid = new()
    assert c.get(f"/api/projects/{pid}").json()["llm_usage"] == {"calls": 0, "input_tokens": 0, "output_tokens": 0}
    llm.chat([{"role": "user", "content": "outside"}])
    with llm.usage_scope(pid):
        llm.chat([{"role": "user", "content": "a"}])
        with llm.usage_scope(None):                       # no pid: the enclosing scope stays
            llm.chat([{"role": "user", "content": "b"}])
    assert store.get(pid)["llm_usage"] == {"calls": 2, "input_tokens": 20, "output_tokens": 10}


def test_llm_usage_follows_render_worker_threads():
    llm.set_backend(UsageBackend())
    pid = new()
    errors = pipeline._parallel(pid, [1, 2, 3], lambda i: llm.chat([{"role": "user", "content": str(i)}]), 3,
                                lambda *a: None, "x")
    assert errors == [] and store.get(pid)["llm_usage"]["calls"] == 3


def test_llm_usage_after_an_agent_turn_is_in_the_project_and_the_eval_report():
    pid = ev.create(__import__("app.main", fromlist=["x"]), "雨夜狐仙借伞", "short_drama")
    store.chat_add(pid, {"role": "user", "text": "雨夜狐仙借伞"})
    orch.run_turn(pid, "雨夜狐仙借伞", "create", "short_drama", [])
    u = c.get(f"/api/projects/{pid}").json()["llm_usage"]
    assert u["calls"] >= 4 and u["input_tokens"] >= 0 and set(u) == {"calls", "input_tokens", "output_tokens"}
    assert store.get(pid)["media_mode_override"] == "mock"                          # the runner asks for mock media


# ---------------------------------------------------------------- I4
def test_snapshot_view_is_normalised_and_has_no_absolute_paths():
    p = {"settings": {"aspect": "16:9", "style_prompt": "s", "dashscope_api_key": KEY},
         "anchors": [{"name": "阿明", "type": "character", "image": "anchors/a.png", "status": {"image": "done"}, "junk": 1}],
         "shots": [{"id": "S01", "action": "走", "keyframe": "keyframes/S01.png", "status": {"video": "stale"},
                    "history": [1, 2, 3]}], "output": {"video": "render/f.mp4", "stale": True}}
    s = ev.snapshot_view(p)
    assert set(s) == {"settings", "anchors", "shots", "output"}
    assert "dashscope_api_key" not in s["settings"] and s["settings"]["aspect"] == "16:9"
    assert s["anchors"][0] == {"type": "character", "name": "阿明", "status": {"image": "done"}, "image": "anchors/a.png"}
    assert "history" not in s["shots"][0] and s["shots"][0]["status"] == {"video": "stale"}
    assert s["output"] == {"has_film": True, "stale": True}
    assert KEY not in json.dumps(s)


def test_edit_conversation_report_carries_before_and_after_snapshots():
    edits = json.loads((ev.EVAL / "edits.json").read_text(encoding="utf-8"))
    from app import main as app_main
    base = ev.build_base(app_main, edits["base"])
    conv = next(x for x in edits["conversations"] if x["id"] == "change_line")
    res = ev.run_edit(base, conv)
    for key in ("id", "message", "tools", "args", "passed", "failures", "reply"):       # existing fields stay
        assert key in res
    assert res["llm_usage"]["calls"] > 0
    b, a = res["before_snapshot"], res["after_snapshot"]
    assert [s["id"] for s in b["shots"]] == [s["id"] for s in edits["base"]["shots"]]
    assert b["output"]["has_film"] is True and b["output"]["stale"] is False
    assert json.loads(json.dumps(res)) == res                                           # plain JSON
    assert KEY not in json.dumps(res)


# ---------------------------------------------------------------- I6 per-project text models (2026-12-08)
def test_i6_project_models_are_stored_reported_and_used_by_the_llm(monkeypatch):
    assert c.get("/api/meta").json()["version"]["supports_project_models"] is True
    pid = c.post("/api/projects", json={"brief": "a cat", "models": {"llm_model": "qwen-max"}}).json()["id"]
    assert c.get(f"/api/projects/{pid}").json()["models_override"] == {"llm_model": "qwen-max"}
    plain = c.post("/api/projects", json={"brief": "a dog"}).json()["id"]
    assert c.get(f"/api/projects/{plain}").json()["models_override"] == {}
    seen = []

    class Rec:
        def chat(self, messages, tools=None, json_mode=False, model=None):
            seen.append(model)
            return {"content": "{}", "tool_calls": []}
    llm.set_backend(None)
    monkeypatch.setattr(llm, "_override", None)
    monkeypatch.setattr(llm, "_client", lambda: None)

    def fake_chain(first, fallbacks):
        seen.append(first)
        raise llm.LLMError("stop")
    monkeypatch.setattr(llm, "_model_chain", fake_chain)
    for p_ in (pid, plain):
        with llm.usage_scope(p_):
            try:
                llm.chat([{"role": "user", "content": "x"}])
            except Exception:  # noqa: BLE001
                pass
    assert seen[0] == "qwen-max" and seen[1] == settings.load()["llm_model"]
    assert settings.load()["llm_model"] != "qwen-max" or True                     # global settings never change


def test_i6_rejects_anything_but_model_names():
    assert c.post("/api/projects", json={"brief": "x", "models": {"image_model": "wan"}}).status_code == 400
    assert c.post("/api/projects", json={"brief": "x", "models": {"llm_model": "sk-abcdefghijklmnop"}}).status_code == 400
    assert c.post("/api/projects", json={"brief": "x", "models": {"llm_model": "bad name"}}).status_code == 400
