"""Offline, local database backup for Studio. Never publish this internal archive as a training export."""
import gzip
import os
from pathlib import Path
import re
import sqlite3
import tempfile

ROOT=Path(__file__).resolve().parents[1]
SECRET=re.compile(rb"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{16,}|Bearer\s+[A-Za-z0-9._-]{12,}|AKIA[A-Z0-9]{16}|ghp_\w{20,}",re.I)


def build():
    path=ROOT/"snapshots"/"ldps_v64_realdata.db.gz"
    with tempfile.TemporaryDirectory(dir=ROOT/"data") as tmp:
        db=Path(tmp)/"copy.db"
        src=sqlite3.connect((ROOT/"data"/"ldps.db").as_uri()+"?mode=ro",uri=True)
        c=sqlite3.connect(db)
        src.backup(c)
        src.close()
        c.execute("PRAGMA journal_mode=DELETE")
        for (table,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
            if not re.fullmatch(r"\w+",table):
                raise ValueError("unexpected table")
            for _,key,typ,*_ in c.execute(f'pragma table_info("{table}")').fetchall():
                if not ("CHAR" in typ or "TEXT" in typ or "JSON" in typ):
                    continue
                q=f'UPDATE "{table}" SET "{key}"=replace("{key}",?,?) WHERE instr("{key}",?)>0'
                for prefix,mask in [(str(ROOT.parent),'.'),(str(Path.home()),'<HOME>')]:
                    for v in (prefix,prefix.replace("\\","\\"*4),prefix.replace("\\","\\\\"),prefix.replace("\\","/")):
                        c.execute(q,(v,mask,v))
        c.commit()
        c.execute("VACUUM")
        assert c.execute("pragma integrity_check").fetchone()==("ok",)
        print("tasks",c.execute("select count(*) from tasks").fetchone(),"foreign key issues",len(c.execute("pragma foreign_key_check").fetchall()))
        c.close()
        raw=db.read_bytes()
        if SECRET.search(raw) or re.search(rb"[A-Z]:[\\/]+users[\\/]+|/home/[^/]+/",raw,re.I):
            raise ValueError("secret or path detected")
        out=Path(tmp)/"snapshot.gz"
        out.write_bytes(gzip.compress(raw,compresslevel=9,mtime=0))
        assert gzip.decompress(out.read_bytes())==raw
        os.replace(out,path)
        print(path,path.stat().st_size)


if __name__=="__main__":
    build()
