"""Stage traces (V4 W1): what each text stage and tool call received and returned.

One JSON file per call under data/projects/<id>/traces/. Keys are scrubbed before writing,
and a failure to write a trace never stops the pipeline."""
from __future__ import annotations

import hashlib
import itertools
import json
import re
import time

from . import settings, store

_SECRET = re.compile(r"sk-[A-Za-z0-9._-]{8,}|Bearer\s+[A-Za-z0-9._-]{8,}")
_seq = itertools.count(1)


def prompt_version(system_prompt: str) -> str:
    return hashlib.sha1((system_prompt or "").encode("utf-8")).hexdigest()[:10]


def scrub(text: str) -> str:
    s = settings.load()
    for k in settings.SECRET_KEYS:
        v = s.get(k) or ""
        if len(v) >= 8:
            text = text.replace(v, "[redacted]")
    return _SECRET.sub("[redacted]", text)


def record(pid: str | None, stage: str, **data) -> None:
    if not pid:
        return
    try:
        d = store.project_dir(pid)
        if not d.exists():
            return
        d = d / "traces"
        d.mkdir(exist_ok=True)
        name = f"{int(time.time() * 1000)}_{next(_seq):04d}_{stage}.json"
        body = json.dumps({"stage": stage, "ts": time.time(), **data}, ensure_ascii=False, indent=1, default=str)
        (d / name).write_text(scrub(body), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        print(f"[trace] {stage} not recorded: {e}")


def read(pid: str, stage: str = "") -> list[dict]:
    d = store.project_dir(pid) / "traces"
    if not d.exists():
        return []
    out = []
    for f in sorted(d.glob("*.json")):
        if stage and not f.stem.endswith("_" + stage):
            continue
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            continue
    return out
