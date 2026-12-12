"""Upgrade a database in place: v1.1 -> v2 -> v3. No record is deleted; only the fields listed here are filled in.

    python -m backend.migrate        # also runs by itself every time the app, or the seed script, starts

v3 (spec v3 §11.3):
1. (SQLite) before the first v3 change, the old file is copied to <name>.pre-v3.bak.
2. New table domain_packs (created by SQLAlchemy). New columns are added with safe defaults (V3_COLUMNS).
3. Back-fill, only where the new column is still empty: execution_source / media_mode / cost_status of executions,
   stage and validation status of tool calls, evidence role of artifacts, stage of workflow rubric criteria,
   stage verdicts of workflow annotations, the tier of the fixture and playground datasets.
   Every value is derived from fields the row already had; nothing else is changed.

v2:

1. (SQLite) before the first change, the old file is copied to <name>.pre-v2.bak.
2. New table access_logs (created by SQLAlchemy).
3. (PostgreSQL) the judge_version columns are widened: v2 versions are longer than v1.1 allowed.
4. Requirements that v1.1 stored as "confirmed" were usable at once, which v2 calls "published".
Old annotations and benchmark runs keep their judge version ("judges-v1"); they are never re-labelled.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

WIDEN = (("annotations", "judge_version"), ("benchmark_runs", "judge_version"),
         ("improvements", "status"), ("labels", "source"))           # v5.3: closed-loop statuses are longer than 12
WIDTH = 200


# (table, column, default as SQL literal). Types come from the model, so SQLite and PostgreSQL get the right DDL.
V3_COLUMNS = [
    ("requirements", "domain_id", "'video_agent'"), ("taxonomy_nodes", "domain_id", "'video_agent'"),
    ("tasks", "domain_id", "'video_agent'"), ("tasks", "task_kind", "'single_turn'"),
    ("rubric_criteria", "stage_id", "''"), ("rubric_criteria", "evaluation_scope", "'agent_workflow'"),
    ("agent_versions", "domain_id", "'video_agent'"), ("agent_versions", "model_config", "'{}'"),
    ("executions", "execution_source", "''"), ("executions", "media_mode", "''"), ("executions", "cost_status", "''"),
    ("executions", "token_usage", "'{}'"),
    ("tool_calls", "stage_id", "''"), ("tool_calls", "validation_status", "''"),
    ("artifacts", "evidence_role", "''"),
    ("annotations", "stage_verdicts", "'{}'"),
    ("datasets", "domain_id", "'video_agent'"), ("datasets", "dataset_tier", "'release'"),
    ("benchmark_runs", "domain_id", "'video_agent'"), ("benchmark_runs", "stage_metrics", "'{}'"),
    ("benchmark_runs", "execution_source_summary", "'{}'"),
    ("model_evals", "data", "'{}'"),                             # 2026-12-08 omni evaluation
    ("dataset_samples", "labels", "'{}'"),                       # 2026-12-08 data labeling
    ("rubric_criteria", "rationale", "''"), ("rubric_criteria", "weight_source", "''"),   # 2026-12-11 V6 rubric reasons
]
REGRESSION_DATASETS = ("V4 workflow fixtures", "Playground additions")


def is_pre_v3(engine: Engine) -> bool:
    """An existing database without the v3 columns (v1.1 and v2 databases both count)."""
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    if "executions" not in tables:
        return False
    return "execution_source" not in {c["name"] for c in insp.get_columns("executions")}


def is_v1(engine: Engine) -> bool:
    tables = set(inspect(engine).get_table_names())
    return "requirements" in tables and "access_logs" not in tables


def backup(engine: Engine, suffix: str = ".pre-v2.bak") -> Path | None:
    """A consistent copy of a SQLite database (WAL included), made once per suffix."""
    name = engine.url.database
    if engine.dialect.name != "sqlite" or not name or name == ":memory:":
        return None
    target = Path(name + suffix)
    if target.exists():
        return target
    src, dst = sqlite3.connect(name), sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return target


def upgrade(engine: Engine) -> dict:
    """Idempotent; call after the tables exist."""
    done = {"widened": [], "requirements_published": 0}
    insp = inspect(engine)
    with engine.begin() as c:
        if engine.dialect.name == "postgresql":
            for table, column in WIDEN:
                length = next((col["type"].length for col in insp.get_columns(table) if col["name"] == column), None)
                if length and length < WIDTH:
                    c.execute(text(f"ALTER TABLE {table} ALTER COLUMN {column} TYPE VARCHAR({WIDTH})"))
                    done["widened"].append(f"{table}.{column}")
        # v2 records when a person confirms; a "confirmed" row without that stamp is a v1.1 row
        rows = c.execute(text("SELECT id, provenance FROM requirements WHERE status = 'confirmed'")).fetchall()
        for rid, provenance in rows:
            if "confirmed_at" not in str(provenance or ""):
                c.execute(text("UPDATE requirements SET status = 'published' WHERE id = :id"), {"id": rid})
                done["requirements_published"] += 1
    done.update(upgrade_v3(engine))
    return done


def column_ddl(dialect, table: str, column: str, default: str) -> str:
    """Portable ADD COLUMN (spec v4 R3). The type is compiled for the dialect; JSON defaults are cast on PostgreSQL."""
    from . import models  # noqa: F401  (registers the tables)
    from .core.db import Base
    ddl = Base.metadata.tables[table].c[column].type.compile(dialect=dialect)
    lit = f"{default}::json" if dialect.name == "postgresql" and ddl.upper() == "JSON" else default
    return f"ALTER TABLE {table} ADD COLUMN {column} {ddl} NOT NULL DEFAULT {lit}"


def index_ddl(table: str, column: str) -> str | None:
    """Indexes the models declare on v3 columns. create_all only makes them on new tables, so an upgraded database
    gets them here. IF NOT EXISTS works on SQLite and PostgreSQL (>= 9.5) and keeps the step idempotent."""
    from . import models  # noqa: F401
    from .core.db import Base
    if not Base.metadata.tables[table].c[column].index:
        return None
    return f"CREATE INDEX IF NOT EXISTS ix_{table}_{column} ON {table} ({column})"


def json_param(dialect, name: str) -> str:
    """A bound JSON value in raw SQL: PostgreSQL needs an explicit cast from text; SQLite must not get one (CAST AS
    JSON has numeric affinity there and would turn the text into 0)."""
    return f"CAST(:{name} AS JSON)" if dialect.name == "postgresql" else f":{name}"


def v3_statements(dialect, missing: list[tuple[str, str, str]]) -> list[str]:
    out = [column_ddl(dialect, t, c, d) for t, c, d in missing]
    out += [x for x in (index_ddl(t, c) for t, c, _ in V3_COLUMNS) if x]
    return out


def add_v3_columns(engine: Engine) -> list[str]:
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    missing = [(t, c, d) for t, c, d in V3_COLUMNS
               if t in tables and c not in {col["name"] for col in insp.get_columns(t)}]
    with engine.begin() as c:
        for stmt in v3_statements(engine.dialect, missing):
            if stmt.startswith("CREATE INDEX") and stmt.split(" ON ")[1].split(" ")[0] not in tables:
                continue
            c.execute(text(stmt))
    return [f"{t}.{c}" for t, c, _ in missing]


def _json(v):
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v) if v else {}
    except (TypeError, ValueError):
        return {}


def source_of(mode: str, origin: str, context: str, cfg: dict) -> tuple[str, str, str]:
    from .domains.base import source_of as derive
    return derive(mode, origin, context, cfg)


def tool_stage(name: str) -> str:
    from .domains.video import TOOL_STAGES
    return TOOL_STAGES.get(name or "", "")


def evidence_role(kind: str, label: str) -> str:
    from .domains.base import evidence_role as role
    return role(kind, label)


def stage_verdicts_of(results) -> dict:
    from .domains.video import stage_verdicts_from_rows
    return stage_verdicts_from_rows(results)


def upgrade_v3(engine: Engine) -> dict:
    """Idempotent. Adds the v3 columns and back-fills them from data the rows already hold."""
    done = {"v3_columns_added": add_v3_columns(engine), "v3_backfilled": {}}
    n = done["v3_backfilled"]
    with engine.begin() as c:
        rows = c.execute(text("SELECT id, mode, origin, context, config FROM executions "
                              "WHERE execution_source = '' OR media_mode = '' OR cost_status = ''")).fetchall()
        for eid, mode, origin, context, cfg in rows:
            src, media, cost = source_of(mode, origin, context, _json(cfg))
            c.execute(text("UPDATE executions SET execution_source = :s, media_mode = :m, cost_status = :c WHERE id = :i"),
                      {"s": src, "m": media, "c": cost, "i": eid})
        n["executions"] = len(rows)
        rows = c.execute(text("SELECT id, name, status FROM tool_calls WHERE validation_status = ''")).fetchall()
        for tid, name, status in rows:
            from .domains.base import tool_validation
            c.execute(text("UPDATE tool_calls SET validation_status = :v, stage_id = :st WHERE id = :i"),
                      {"v": tool_validation(status), "st": tool_stage(name), "i": tid})
        n["tool_calls"] = len(rows)
        rows = c.execute(text("SELECT id, kind, label FROM artifacts WHERE evidence_role = ''")).fetchall()
        for aid, kind, label in rows:
            c.execute(text("UPDATE artifacts SET evidence_role = :r WHERE id = :i"), {"r": evidence_role(kind, label), "i": aid})
        n["artifacts"] = len(rows)
        rows = c.execute(text("SELECT id, verification, type FROM rubric_criteria WHERE stage_id = ''")).fetchall()
        k = 0
        for cid, ver, typ in rows:
            if str(ver).startswith("wf:"):
                c.execute(text("UPDATE rubric_criteria SET stage_id = :s WHERE id = :i"), {"s": ver[3:], "i": cid})
                k += 1
        n["rubric_criteria"] = k
        rows = c.execute(text("SELECT id, results, stage_verdicts FROM annotations WHERE scoring_version = 'wf-scoring-v1'")).fetchall()
        k = 0
        for aid, results, sv in rows:
            if _json(sv):
                continue
            c.execute(text(f"UPDATE annotations SET stage_verdicts = {json_param(engine.dialect, 'v')} WHERE id = :i"),
                      {"v": json.dumps(stage_verdicts_of(_json(results) or []), ensure_ascii=False), "i": aid})
            k += 1
        n["annotations"] = k
        for name in REGRESSION_DATASETS:
            n.setdefault("regression_datasets", 0)
            n["regression_datasets"] += c.execute(text("UPDATE datasets SET dataset_tier = 'regression' "
                                                       "WHERE name = :n AND dataset_tier <> 'regression'"), {"n": name}).rowcount or 0
    return done


def main() -> int:
    from .core.db import engine, init_db
    was_v1, was_v2 = is_v1(engine), is_pre_v3(engine)
    init_db()
    url = engine.url.render_as_string(hide_password=True)
    print(f"[migrate] {'upgraded to v3' if was_v2 else 'already v3'}: {url}")
    if engine.dialect.name == "sqlite":
        if was_v1:
            print(f"[migrate] the v1.1 file was kept as {engine.url.database}.pre-v2.bak")
        if was_v2:
            print(f"[migrate] the pre-v3 file was kept as {engine.url.database}.pre-v3.bak")
    return 0


if __name__ == "__main__":
    sys.exit(main())
