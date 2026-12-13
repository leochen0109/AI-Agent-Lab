"""Local demo entry point. Legacy endpoints also operate on a private SQLite copy."""
from contextlib import closing
import os
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from .core import config


def demo_url(root: Path) -> str:
    source = root / "ldps.db"
    target = root / "studio-workspace.db"
    if source.is_file() and not target.exists():
        with TemporaryDirectory(dir=root) as folder:
            tmp = Path(folder) / "snapshot.db"
            with closing(sqlite3.connect(source.as_uri()+"?mode=ro", uri=True)) as src, closing(sqlite3.connect(tmp)) as dst:
                src.backup(dst)
            try:
                os.link(tmp, target)
            except FileExistsError:
                pass
    return "sqlite:///" + target.as_posix()


config.DATABASE_URL = demo_url(config.DATA_DIR)
from .main import app  # noqa: E402,F401

