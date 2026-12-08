"""2026-12-08 Omni (all-modal) model evaluation and the unified launch API. Offline, $0: the live path runs against a fake
caller, never the network."""
import time

import pytest

from backend.services import omni_eval

MODELS = ["qwen3.8-omni-flash", "qwen3.5-omni-plus"]


def _wait(client, mid, want=("done", "failed", "cancelled"), timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        d = client.get(f"/api/model-evals/{mid}").json()
        if d["status"] in want:
            return d
        time.sleep(0.05)
    raise AssertionError("evaluation did not finish")


def test_omni_models_are_in_the_catalog_and_options(client):
    o = client.get("/api/model-evals/options").json()
    assert o["omni"]["models"] == MODELS and o["omni"]["subsets"][0]["key"] == "omni-5" and o["has_key"] is False
    assert set(MODELS) <= set(o["models"]) and all(m in o["prices"] for m in MODELS)


def test_local_omni_evaluation_is_free_marked_simulated_and_complete(client):
    r = client.post("/api/model-evals", json={"kind": "omni", "mode": "local", "models": MODELS})
    assert r.status_code == 200 and r.json()["mode"] == "local"
    d = client.get(f"/api/model-evals/{r.json()['id']}").json()
    assert d["status"] == "done" and d["kind"] == "omni" and d["judge_model"].startswith("rule-based")
    rows = {x["model"]: x for x in d["rows"]}
    assert all(x["source"] == "simulated" and x["tasks"] == 5 and x["ttft_p50_s"] and x["latency_p95_s"] >= x["latency_p50_s"] for x in rows.values())
    assert all(x["usd_per_task_est"] and x["tokens_in_per_task"] for x in rows.values())
    assert rows["qwen3.5-omni-plus"]["success_rate"] > rows["qwen3.8-omni-flash"]["success_rate"]
    assert set(d["by_source"]) == {"simulated"} and len(d["tasks"]) == 5
    sb = client.get(f"/api/model-evals/{d['id']}/tasks/omni_char_color").json()
    assert sb["media"] == "image" and [c["model"] for c in sb["columns"]] == MODELS and all(c["answer"] for c in sb["columns"])
    assert client.get(sb["media_url"]).headers["content-type"] == "image/png"
    assert client.get("/api/model-evals/omni-media/omni_audio_cues").headers["content-type"] == "audio/wav"
    assert any(l["id"] == d["id"] for l in client.get("/api/model-evals").json())


def test_live_modes_need_a_key_then_an_estimate_then_confirmation(client, monkeypatch):
    for body in ({"kind": "omni", "mode": "real", "models": MODELS}, {"kind": "text", "mode": "real", "models": ["qwen4-max", "qwen-max"]}):
        r = client.post("/api/model-evals", json=body)                                    # estimate first, free, tells there is no key
        assert r.status_code == 400 and r.json()["detail"]["estimate"]["usd_total"] > 0 and r.json()["detail"]["has_key"] is False
        r = client.post("/api/model-evals", json={**body, "confirm_real": True})
        assert r.status_code == 400 and r.json()["detail"]["code"] == "no_key" and r.json()["detail"]["settings_url"] == "/settings/"
    monkeypatch.setattr(omni_eval, "has_key", lambda: True)
    r = client.post("/api/model-evals", json={"kind": "omni", "mode": "real", "models": MODELS})
    assert r.status_code == 400 and r.json()["detail"]["estimate"]["usd_total"] > 0           # estimate first, nothing started
    assert client.post("/api/model-evals/probe/qwen3.5-omni-plus", json={}).status_code == 400
    assert client.post("/api/model-evals/probe/qwen-max", json={"confirm_real": True}).status_code == 400


def test_live_omni_runs_in_the_background_fails_per_item_and_retries_only_those(client, monkeypatch):
    monkeypatch.setattr(omni_eval, "has_key", lambda: True)
    calls = []
    boom = {"on": True}

    def fake(model, item, timeout=120):
        calls.append((model, item["id"]))
        if boom["on"] and model == MODELS[0] and item["id"] == "omni_audio_cues":
            raise RuntimeError("HTTP 429: rate limited")
        return {"answer": item["accept"][0], "reason": "ok", "latency_s": 1.5, "ttft_s": 0.6, "tokens_in": 1000, "tokens_out": 100,
                "error": "", "source": "real"}
    monkeypatch.setattr(omni_eval, "call_model", fake)
    r = client.post("/api/model-evals", json={"kind": "omni", "mode": "real", "models": MODELS, "confirm_real": True})
    assert r.status_code == 200
    d = _wait(client, r.json()["id"])
    assert d["status"] == "failed" and d["remaining"] == 1 and len(calls) == 10
    row = {x["model"]: x for x in d["rows"]}
    assert row[MODELS[0]]["errors"] == 1 and row[MODELS[0]]["tasks"] == 4 and row[MODELS[1]]["source"] == "real" and row[MODELS[1]]["success_rate"] == 1.0
    mid = d["id"]
    assert client.post(f"/api/model-evals/{mid}/retry", json={}).status_code == 400           # live retry asks again
    boom["on"] = False
    assert client.post(f"/api/model-evals/{mid}/retry", json={"confirm_real": True}).status_code == 200
    d = _wait(client, mid, want=("done",))
    assert d["remaining"] == 0 and len(calls) == 11                                             # only the failed item was called again


def test_a_live_omni_evaluation_can_be_cancelled(client, monkeypatch):
    monkeypatch.setattr(omni_eval, "has_key", lambda: True)

    def slow(model, item, timeout=120):
        time.sleep(0.2)
        return {"answer": item["accept"][0], "reason": "", "latency_s": 1, "ttft_s": .5, "tokens_in": 10, "tokens_out": 5, "error": "", "source": "real"}
    monkeypatch.setattr(omni_eval, "call_model", slow)
    mid = client.post("/api/model-evals", json={"kind": "omni", "mode": "real", "models": MODELS, "confirm_real": True}).json()["id"]
    assert client.post(f"/api/model-evals/{mid}/cancel").json()["status"] in ("cancel_requested", "cancelled")
    d = _wait(client, mid, want=("cancelled", "done"))
    assert d["status"] == "cancelled" and d["remaining"] > 0


def test_probe_lists_unprobed_models_until_one_is_tested(client, monkeypatch, tmp_path):
    monkeypatch.setattr(omni_eval, "has_key", lambda: True)
    monkeypatch.setattr(omni_eval, "_probe_file", lambda: tmp_path / "omni_probe.json")
    assert [(p["model"], p["status"]) for p in client.get("/api/model-evals/probes").json()["omni"]] == [(m, "unprobed") for m in MODELS]

    class R:
        status_code, text = 200, ""
        def close(self): pass
    monkeypatch.setattr(omni_eval.requests, "post", lambda *a, **k: R())
    out = client.post(f"/api/model-evals/probe/{MODELS[0]}", json={"confirm_real": True}).json()
    assert out["status"] == "ok"
    st = {p["model"]: p["status"] for p in client.get("/api/model-evals/probes").json()["omni"]}
    assert st == {MODELS[0]: "ok", MODELS[1]: "unprobed"}


def test_text_local_mode_through_the_unified_endpoint_needs_no_key(client):
    r = client.post("/api/model-evals", json={"kind": "text", "mode": "local", "models": ["qwen4-max", "qwen-max"], "subset": "core-5"})
    assert r.status_code in (200, 400)                  # a fresh test database may have no Core-5 tasks; it must not need a key
    if r.status_code == 400:
        assert "no_key" not in str(r.json())
