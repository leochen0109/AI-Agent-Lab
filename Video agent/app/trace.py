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


def _clean(rec: dict, full: bool) -> dict:
    out = {k: v for k, v in rec.items() if full or k not in ("system", "input", "replies")}
    return out


def view(pid: str, stage: str = "", full: bool = False) -> dict:
    """Group the trace files of one project by stage (contract I1).

    A stage that ran more than once (a re-plan, a second prompt batch) appears as `name`, `name#2`, ...
    Attempt 1 is `initial_*`, later attempts are `repair_attempts`. `final_output` is the attempt the
    pipeline kept: the repair, unless it failed or has more rule violations than the first answer.
    Everything is scrubbed again on the way out."""
    stages: dict[str, dict] = {}
    runs_: dict[str, str] = {}
    counts: dict[str, int] = {}
    tool_calls: list[dict] = []
    video_calls: list[dict] = []
    for rec in read(pid):
        st = rec.get("stage") or ""
        if st == "tool":
            tool_calls.append(_clean(rec, full))
            continue
        if st == "video_call":
            video_calls.append(_clean(rec, full))
            continue
        if stage and st != stage:
            continue
        attempt = int(rec.get("attempt") or 1)
        if attempt <= 1 or st not in runs_:
            counts[st] = counts.get(st, 0) + 1
            key = st if counts[st] == 1 else f"{st}#{counts[st]}"
            runs_[st] = key
            issues = rec.get("validation") or []
            entry = {"stage": st, "run": counts[st], "model": rec.get("model", ""),
                     "prompt_version": rec.get("prompt_version", ""), "ts": rec.get("ts"),
                     "initial_output": rec.get("output"), "initial_validation": issues,
                     "initial_error": rec.get("error", ""), "repair_attempts": [],
                     "final_output": rec.get("output"), "final_validation": issues,
                     "passed_first_try": not issues and not rec.get("error")}
            if full:
                entry["initial"] = _clean(rec, True)
            stages[key] = entry
        else:
            entry = stages[runs_[st]]
            entry["repair_attempts"].append({"attempt": attempt, "model": rec.get("model", ""), "ts": rec.get("ts"),
                                             "output": rec.get("output"), "validation": rec.get("validation") or [],
                                             "error": rec.get("error", ""),
                                             **({"input": rec.get("input"), "replies": rec.get("replies")} if full else {})})
            issues = rec.get("validation") or []
            if (not rec.get("error") and rec.get("output") is not None
                    and len(issues) <= len(entry["initial_validation"])):
                entry["final_output"], entry["final_validation"] = rec.get("output"), issues
    body = {"project_id": pid, "stages": stages, "tool_calls": tool_calls, "video_calls": video_calls}
    return json.loads(scrub(json.dumps(body, ensure_ascii=False, default=str)))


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
