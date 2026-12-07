"""scripts/purge_mock_data.py (2026-12-07): removes Video Agent mock data, keeps real, human and coding records,
refuses to touch anything a human review points at, and is idempotent. Runs on a copy of the test database ($0)."""
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

from backend.core import config
from tests.helpers import bench, make_tasks, make_version

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("purge_mock_data", ROOT / "scripts" / "purge_mock_data.py")
purge_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(purge_mod)


def _copy(tmp_path) -> sqlite3.Connection:
    src = sqlite3.connect(config.DATABASE_URL.split("sqlite:///", 1)[1])
    dst = sqlite3.connect(tmp_path / "copy.db")
    src.backup(dst)
    src.close()
    return dst


def _clear_human_links(c) -> None:
    """Other tests in this shared database review mock runs; a real snapshot never has those (the guard test checks it)."""
    m = f"SELECT id FROM ({purge_mod.MOCK_EXEC_SQL})"
    with c:
        for t in purge_mod.PROTECTED:
            c.execute(f"DELETE FROM {t} WHERE execution_id IN ({m})")
        c.execute(f"UPDATE dataset_samples SET reference_execution_id=NULL WHERE reference_execution_id IN ({m})")


def _mock_left(c) -> int:
    return c.execute(f"SELECT COUNT(*) FROM ({purge_mod.MOCK_EXEC_SQL})").fetchone()[0]


def test_purge_removes_video_mock_data_and_keeps_the_rest(client, tmp_path):
    vid = make_version("purge-e2e", make_tasks("Generate a 6-second 16:9 video of a kite over a beach, purge test."))
    rid = bench(vid, "av_v1")
    client.post("/api/improvements", json={"title": "mock-bound", "before_run_id": rid})
    c = _copy(tmp_path)
    _clear_human_links(c)
    assert _mock_left(c) > 0
    before = purge_mod.snapshot_counts(c)
    dry = purge_mod.purge(c, dry=True)
    assert dry["executions"] > 0 and dry["benchmark_runs"] >= 1 and dry["improvements"] >= 1
    assert _mock_left(c) > 0                                                          # a dry run changes nothing
    with c:
        out = purge_mod.purge(c, dry=False)
    assert out["executions"] == dry["executions"] and _mock_left(c) == 0
    assert purge_mod.snapshot_counts(c) == before                                      # real, human, audit, coding kept
    assert c.execute("SELECT COUNT(*) FROM benchmark_runs WHERE id=?", (rid,)).fetchone()[0] == 0
    assert c.execute("SELECT COUNT(*) FROM improvements WHERE before_run_id=?", (rid,)).fetchone()[0] == 0
    orphans = c.execute("SELECT COUNT(*) FROM annotations a LEFT JOIN executions e ON e.id=a.execution_id WHERE e.id IS NULL").fetchone()[0]
    assert orphans == 0
    assert c.execute("SELECT COUNT(*) FROM agent_versions WHERE kind='mock'").fetchone()[0] >= 3   # definitions stay (Playground)
    with c:
        assert purge_mod.purge(c, dry=False) == {}                                     # idempotent


def test_purge_refuses_when_a_human_review_points_at_mock_data(client, tmp_path):
    vid = make_version("purge-guard", make_tasks("Generate a 5-second 16:9 video of a red tram, purge guard."))
    bench(vid, "av_v2")
    c = _copy(tmp_path)
    _clear_human_links(c)
    eid = c.execute(f"SELECT id FROM ({purge_mod.MOCK_EXEC_SQL}) LIMIT 1").fetchone()[0]
    c.execute("INSERT INTO human_reviews (id, execution_id, annotation_id, reviewer, decision, overrides, final_success, final_score, "
              "final_failure_category, notes, created_at, updated_at) VALUES ('hr_guard', ?, '', 'Leo', 'confirm', '[]', 1, 1.0, '', '', 0, 0)", (eid,))
    c.commit()
    n = _mock_left(c)
    with pytest.raises(SystemExit, match="human_reviews"):
        with c:
            purge_mod.purge(c, dry=False)
    assert _mock_left(c) == n                                                          # nothing written


def test_domain_filters_keep_coding_out_of_video_views(client):
    ds = client.get("/api/datasets", params={"domain_id": "video_agent"}).json()
    assert all((d.get("domain_id") or "video_agent") == "video_agent" for d in ds)
    assert len(client.get("/api/datasets").json()) >= len(ds)                          # no filter: everything, as before
    runs = {r["id"]: r.get("domain_id") or "video_agent" for r in client.get("/api/benchmarks").json()}
    for rec in client.get("/api/improvements", params={"domain_id": "video_agent"}).json():
        assert runs.get(rec["before_run_id"], "video_agent") == "video_agent"
    for rec in client.get("/api/improvements", params={"domain_id": "coding_agent"}).json():
        assert runs[rec["before_run_id"]] == "coding_agent"


def test_drop_dataset_keeps_executed_tasks_and_refuses_used_datasets(client, tmp_path):
    from backend.models import Execution
    from backend.core.db import session
    from sqlalchemy import select
    tasks = make_tasks("Generate a 6-second 16:9 video of a heron at dawn, drop test.")
    vid = make_version("drop-me", tasks)
    used = make_version("drop-used", make_tasks("Generate a 5-second 16:9 video of a ferry, drop test."))
    bench(used, "av_v1")
    with session() as s:
        executed = {e.task_id for e in s.scalars(select(Execution))}
    c = _copy(tmp_path)
    _clear_human_links(c)
    did = c.execute("SELECT d.id FROM datasets d JOIN dataset_versions v ON v.dataset_id=d.id WHERE v.id=?", (vid,)).fetchone()[0]
    mine = {r[0] for r in c.execute("SELECT task_id FROM dataset_samples WHERE version_id=?", (vid,))}
    used_ds = c.execute("SELECT dataset_id FROM dataset_versions WHERE id=?", (used,)).fetchone()[0]
    with pytest.raises(SystemExit, match="benchmark runs"):
        purge_mod.drop_dataset(c, used_ds, dry=False)
    with c:
        out = purge_mod.drop_dataset(c, did, dry=False)
    assert out["datasets"] == 1 and c.execute("SELECT COUNT(*) FROM datasets WHERE id=?", (did,)).fetchone()[0] == 0
    left = {r[0] for r in c.execute(f"SELECT id FROM tasks WHERE id IN ({','.join('?' * len(mine))})", tuple(mine))}
    assert left == mine & executed                                                    # only executed tasks survive
    assert c.execute("SELECT COUNT(*) FROM rubrics r LEFT JOIN tasks t ON t.id=r.task_id WHERE t.id IS NULL").fetchone()[0] == 0
    with c:
        assert purge_mod.drop_dataset(c, did, dry=False) == {}                         # idempotent
