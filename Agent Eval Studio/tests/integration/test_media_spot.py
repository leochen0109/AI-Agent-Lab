"""2026-12-08 Media Spot Check: nothing is spent without the estimate and a confirmation, delivery rules and the Omni
continuity questions flag what the agent delivered, flagged shots land in a queue. Offline, $0: runner and asker are fakes."""
import time

from backend.services import media_spot


def _project(voice_ok=True):
    return {"id": "20261208-x", "script": {"scenes": [{"lines": [{"type": "dialogue", "text": "你好"},
                                                                 {"type": "action", "text": "【闪回0.5秒】十五年前雨夜"}]}]},
            "anchors": [{"id": "p1", "type": "prop", "name": "半月玉坠", "description": "半块月牙形玉坠，断口可见", "image": "anchors/p1.png"}],
            "shots": [{"id": "S01", "duration": 3, "action": "特写：玉坠", "dialogue": "你好", "audio": "audio/a.wav" if voice_ok else "",
                       "props": ["半月玉坠"], "keyframe": "keyframes/S01.png", "status": {}}],
            "output": {"video": "render/f.mp4"}, "chat": [{"role": "assistant", "text": "配音混音字幕合成完毕"}]}


def test_estimate_is_free_and_capped(client):
    d = client.get("/api/media-spot/estimate?n=3").json()
    assert d["tasks"] == 3 and d["cny"] > 0 and d["usd"] > 0 and d["cap_cny_per_task"] == 60.0 and d["has_key"] is False
    assert len(set(d["task_ids"])) == 3 and client.get("/api/media-spot/estimate?n=9").json()["tasks"] == 3
    assert media_spot.pick_tasks(2) == media_spot.pick_tasks(3)[:2]


def test_nothing_starts_without_confirmation_and_key(client):
    est = media_spot.estimate()
    r = client.post("/api/media-spot", json={})
    assert r.status_code == 400 and r.json()["detail"]["estimate"]["cny"] == est["cny"]
    r = client.post("/api/media-spot", json={"confirm_real": True, "confirm_cny": est["cny"] - 1})
    assert r.status_code == 400                                  # confirmed less than the estimate
    r = client.post("/api/media-spot", json={"confirm_real": True, "confirm_cny": est["cny"]})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "no_key"
    assert client.get("/api/media-spot").json() == []


def test_checks_flag_missing_voice_dishonest_reply_dropped_beat_and_omni_failures():
    calls = []

    def asker(model, image, q):
        calls.append(q)
        return {"answer": "no", "reason": "画成了完整的一块"}

    out = media_spot.check_project(_project(voice_ok=False), asker=asker, fetch=lambda pid, rel: b"png")
    codes = {f["code"] for f in out["flags"]}
    assert {"dialogue_without_voice", "reply_claims_done_with_gaps", "beat_not_in_shots", "half_prop_whole"} <= codes
    assert out["omni_calls"] == 2 and all("残缺的一半" in q for q in calls)           # anchor image + the shot's keyframe
    assert any(f["kind"] == "omni" and f["hard"] and "画成了完整的一块" in f["message"] for f in out["flags"])


def test_a_clean_delivery_has_no_flags_and_a_failed_omni_call_is_not_a_pass():
    p = _project()
    p["chat"] = [{"role": "assistant", "text": "配音 1/1，成片已合成"}]
    p["shots"][0]["action"] += "，插入闪回0.5秒"
    ok = media_spot.check_project(p, asker=lambda m, i, q: {"answer": "yes", "reason": "断口可见"}, fetch=lambda a, b: b"x")
    assert ok["flags"] == []

    def boom(m, i, q):
        raise RuntimeError("HTTP 500")
    bad = media_spot.check_project(p, asker=boom, fetch=lambda a, b: b"x")
    assert bad["flags"] and all(f["kind"] == "omni" and "没有完成" in f["message"] and not f["hard"] for f in bad["flags"])


def test_omni_budget_per_task_is_capped():
    p = _project()
    p["shots"] += [{"id": f"S0{i}", "props": ["半月玉坠"], "keyframe": f"k{i}.png", "action": "x", "status": {}} for i in range(2, 9)]
    n = []
    media_spot.check_project(p, asker=lambda m, i, q: n.append(1) or {"answer": "yes"}, fetch=lambda a, b: b"x")
    assert len(n) == media_spot.OMNI_CALLS_PER_TASK


def test_run_stores_a_queue_cancel_and_retry_only_unfinished(client):
    from backend.core.db import session
    ids = media_spot.pick_tasks(2)
    with session() as s:
        mid = media_spot.create(s, ids).id
    seen = []

    def runner(tid):
        seen.append(tid)
        if tid == ids[1] and len(seen) == 2:
            raise RuntimeError("agent down")
        return {"project": _project(voice_ok=False), "execution_id": "exe_x", "cost_usd": 1.5}

    chk = lambda p: media_spot.check_project(p, asker=lambda m, i, q: {"answer": "yes"}, fetch=lambda a, b: b"x")
    media_spot.run_real(mid, runner=runner, checker=chk)
    d = client.get(f"/api/media-spot/{mid}").json()
    assert d["status"] == "failed" and d["progress"] == {"done": 1, "total": 2}
    assert d["items"][ids[1]]["status"] == "failed" and d["hard_flags"] >= 1
    assert d["queue"][0]["hard"] is True and d["queue"][0]["task_id"] == ids[0]
    media_spot.run_real(mid, runner=runner, checker=chk)          # retry: the finished task is not run again
    assert seen == [ids[0], ids[1], ids[1]]
    assert client.get(f"/api/media-spot/{mid}").json()["status"] == "done"
    assert client.get("/api/media-spot").json()[0]["queue"] >= 2
    assert client.post(f"/api/media-spot/{mid}/cancel").json()["status"] == "cancelled"


def test_the_agent_must_report_real_media(monkeypatch):
    from backend.adapters import wanjing
    monkeypatch.setattr(wanjing, "health", lambda: {"ok": True, "media_mode": "mock"})
    try:
        media_spot.default_runner("task_x")
        raise AssertionError("must refuse")
    except RuntimeError as e:
        assert "real media" in str(e)
