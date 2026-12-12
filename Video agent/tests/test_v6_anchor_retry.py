"""V6.1 (2026-12-12, Leo): anchor pictures that failed only because of rate limiting are drawn again before the film
goes on; other failures are left for the user. Housekeeping edits that change nothing no longer touch updated_at."""
import time

from app import pipeline, store

ANCHORS = [
    {"id": "char_1", "type": "character", "name": "林夏", "visual_prompt": "齐肩黑短发"},
    {"id": "scene_1", "type": "scene", "name": "旧书店", "visual_prompt": "雨天傍晚的旧书店"},
    {"id": "prop_1", "type": "prop", "name": "旧照片", "visual_prompt": "泛黄的黑白照片"},
]


def _project():
    p = store.new_project("雨天书店里的旧照片")
    with store.edit(p["id"]) as px:
        px["anchors"] = [dict(a, status={}) for a in ANCHORS]
    return p["id"]


def _flaky(monkeypatch, fail_names, times, message):
    real = pipeline.Media.image
    seen = {}

    def image(self, prompt, out, size, *a, title="", **k):
        name = title.split(" · ")[0]
        seen[name] = seen.get(name, 0) + 1
        if name in fail_names and seen[name] <= times:
            raise pipeline.DashScopeError(message, category="Rate Limit")
        return real(self, prompt, out, size, *a, title=title, **k)
    monkeypatch.setattr(pipeline.Media, "image", image)
    monkeypatch.setattr(pipeline, "RATE_LIMIT_WAITS", (0, 0, 0))
    return seen


def test_rate_limited_anchors_are_redrawn_until_all_done(monkeypatch):
    pid = _project()
    seen = _flaky(monkeypatch, {"林夏", "旧照片"}, 2,
                  "qwen-image-3.0-pro 生成失败 Throttling.RateQuota: Requests rate limit exceeded")
    r = pipeline.render_anchors(pid)
    assert r["failed"] == 0 and r["rendered"] == 3 and r["rate_limit_retries"] == 4
    assert seen["林夏"] == 3 and seen["旧书店"] == 1
    assert all(a["status"]["image"] == "done" and a.get("image") for a in store.get(pid)["anchors"])


def test_other_failures_are_not_retried(monkeypatch):
    pid = _project()
    seen = _flaky(monkeypatch, {"林夏"}, 9, "InvalidParameter: prompt too long")
    r = pipeline.render_anchors(pid)
    assert r["failed"] == 1 and r["rate_limit_retries"] == 0 and seen["林夏"] == 1
    assert "林夏" in r["errors"][0]


def test_rate_limit_that_never_clears_is_reported_after_the_last_round(monkeypatch):
    pid = _project()
    seen = _flaky(monkeypatch, {"旧书店"}, 99, "HTTP 429 Throttling")
    r = pipeline.render_anchors(pid)
    assert r["failed"] == 1 and seen["旧书店"] == 4


def test_is_rate_limited():
    assert pipeline.is_rate_limited("Throttling.RateQuota: Requests rate limit exceeded")
    assert pipeline.is_rate_limited("HTTP 429")
    assert not pipeline.is_rate_limited("DataInspectionFailed")


def test_noop_edit_keeps_updated_at():
    pid = _project()
    before = store.get(pid)["updated_at"]
    time.sleep(0.02)
    with store.edit(pid):
        pass
    pipeline.migrate_statuses(pid)
    assert store.get(pid)["updated_at"] == before
    with store.edit(pid) as px:
        px["title"] = "改名"
    assert store.get(pid)["updated_at"] > before


def test_project_list_carries_made_at():
    pid = _project()
    with store.edit(pid) as px:
        px["output"] = {"video": "x.mp4", "made_at": 123.0}
    row = next(r for r in store.list_projects() if r["id"] == pid)
    assert row["made_at"] == 123.0
