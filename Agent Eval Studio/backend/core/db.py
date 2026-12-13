from __future__ import annotations

from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import DATABASE_URL

_is_sqlite = DATABASE_URL.startswith("sqlite")
engine = create_engine(DATABASE_URL, future=True,
                       connect_args={"check_same_thread": False, "timeout": 30} if _is_sqlite else {},
                       pool_pre_ping=True)

if _is_sqlite:
    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)


class Base(DeclarativeBase):
    pass


@contextmanager
def session():
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def init_db() -> None:
    from .. import migrate, models  # noqa: F401  (models: register tables)
    if migrate.is_v1(engine):
        migrate.backup(engine)
    if migrate.is_pre_v3(engine):
        migrate.backup(engine, ".pre-v3.bak")
    Base.metadata.create_all(engine)
    migrate.upgrade(engine)
    from .. import domains
    with session() as s:
        domains.sync(s)
        from ..services import pdsa_env
        pdsa_env.register(s)
    with session() as s:
        from ..services import taxonomy_v2
        taxonomy_v2.tag_all(s)       # additive: level-3 nodes and tags for requirements that have none yet
    with session() as s:
        from ..services import benchmark
        benchmark.backfill_costs(s)
        benchmark.mark_debug_rounds(s)
