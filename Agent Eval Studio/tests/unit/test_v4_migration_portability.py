"""Spec v4.0 R3 (offline, $0): the in-place migration is portable between SQLite and PostgreSQL and idempotent, and the
container files match the backend/ + prebuilt web/ layout. PostgreSQL is checked by compiling the exact DDL for its
dialect (no server needed); SQLite is checked by running the upgrade for real."""
import json
import re
from pathlib import Path

from sqlalchemy import create_mock_engine, inspect, text
from sqlalchemy.dialects import postgresql, sqlite

from backend import migrate, models  # noqa: F401
from backend.core.db import Base

ROOT = Path(__file__).resolve().parents[2]


def test_v3_column_ddl_compiles_for_both_dialects():
    for dialect in (sqlite.dialect(), postgresql.dialect()):
        stmts = migrate.v3_statements(dialect, list(migrate.V3_COLUMNS))
        adds = [s for s in stmts if s.startswith("ALTER TABLE")]
        idx = [s for s in stmts if s.startswith("CREATE INDEX IF NOT EXISTS")]
        assert len(adds) == len(migrate.V3_COLUMNS) and len(adds) + len(idx) == len(stmts)
        assert all(" NOT NULL DEFAULT " in s for s in adds)
        assert all(re.fullmatch(r"CREATE INDEX IF NOT EXISTS ix_(\w+) ON (\w+) \((\w+)\)", s) for s in idx)
        json_cols = [s for s in adds if " JSON " in s]
        assert json_cols
        if dialect.name == "postgresql":
            assert all(s.endswith("'{}'::json") for s in json_cols)
            assert all("::" not in s for s in adds if s not in json_cols)
        else:
            assert all("::" not in s for s in stmts)
    assert {"ix_executions_execution_source", "ix_tasks_domain_id"} <= {
        s.split()[5] for s in migrate.v3_statements(postgresql.dialect(), []) if s.startswith("CREATE INDEX")}


def test_json_parameters_are_cast_only_on_postgresql():
    assert migrate.json_param(postgresql.dialect(), "v") == "CAST(:v AS JSON)"
    assert migrate.json_param(sqlite.dialect(), "v") == ":v"           # CAST AS JSON would turn text into 0 on SQLite


def test_the_whole_schema_compiles_for_postgresql():
    out = []
    engine = create_mock_engine("postgresql+psycopg://", lambda sql, *a, **k: out.append(str(sql.compile(dialect=engine.dialect))))
    Base.metadata.create_all(engine, checkfirst=False)
    tables = [s for s in out if s.strip().startswith("CREATE TABLE")]
    assert len(tables) == len(Base.metadata.tables) and any("JSON" in s for s in tables)
    assert not any("AUTOINCREMENT" in s for s in out)                   # nothing SQLite-only leaked into the models


def _snapshot(engine):
    with engine.connect() as c:
        return {t: c.execute(text(f"SELECT * FROM {t} ORDER BY id")).fetchall()
                for t in ("executions", "tool_calls", "artifacts", "annotations", "datasets", "rubric_criteria")}


def test_upgrade_is_idempotent_and_keeps_every_row_and_score(tmp_path):
    from tests.integration.test_v3_platform import v21_database
    engine = v21_database(tmp_path / "ldps.db")
    with engine.connect() as c:
        scores_before = c.execute(text("SELECT id, weighted_score, verdict, success FROM annotations ORDER BY id")).fetchall()
    Base.metadata.create_all(engine)
    first = migrate.upgrade(engine)
    assert len(first["v3_columns_added"]) == len(migrate.V3_COLUMNS)
    snap = _snapshot(engine)
    for _ in range(2):                                                   # again and again: nothing changes
        Base.metadata.create_all(engine)
        again = migrate.upgrade(engine)
        assert again["v3_columns_added"] == [] and all(v == 0 for v in again["v3_backfilled"].values() if isinstance(v, int))
        assert _snapshot(engine) == snap
    with engine.connect() as c:
        assert c.execute(text("SELECT id, weighted_score, verdict, success FROM annotations ORDER BY id")).fetchall() == scores_before
        sv = json.loads(c.execute(text("SELECT stage_verdicts FROM annotations")).scalar())   # stored as JSON text, not 0
        assert sv["storyboard"]["status"] == "fail"
    names = {i["name"] for i in inspect(engine).get_indexes("executions")}
    assert "ix_executions_execution_source" in names                     # upgraded databases get the declared indexes


def test_container_files_match_the_backend_and_prebuilt_web_layout():
    df = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY backend ./backend" in df and "COPY web ./web" in df and "COPY requirements.txt" in df
    assert "psycopg" in df and "uvicorn backend.main:app" in df and "--port 8790" in df and "python -m backend.seed" in df
    assert (ROOT / "requirements.txt").exists() and (ROOT / "backend" / "main.py").exists()
    assert (ROOT / "backend" / "domains" / "fixtures" / "video_release_v1.json").exists()   # shipped with backend/
    dc = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "postgresql+psycopg://" in dc and '"8790:8790"' in dc and "service_healthy" in dc
    ignore = [x.strip() for x in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
              if x.strip() and not x.strip().startswith("#")]
    assert {".venv/", "data/", ".env", "frontend/node_modules/"} <= set(ignore) and "web/" not in ignore
