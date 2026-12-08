"""Standard Rollout export (2026-12-08): Studio runs as JSONL trajectories, and Studio tasks as Harbor style task packages.

Two products:
  rollouts_jsonl()   one JSON object per line, one line per execution: task + context, the ordered trajectory
                     (stages, tool calls, artifacts), the reward signal (success, score, hard pass, stage verdicts,
                     failure category, whether a person checked it) and run metadata.
  task_package_zip() one folder per task: task.toml (schema_version 1.4), instruction.md, environment/data/,
                     tools.json, tests/ (the Rubric written out as checks) and an empty /app/output contract.

Rules that hold for both:
  * Hidden test samples are never exported (the export is a way to train or tune on a sample, which is exactly what the
    hidden split forbids). They are counted in `hidden_excluded`.
  * Nothing secret leaves: keys named like a secret are replaced, strings that look like keys or that equal the value of a
    secret environment variable are replaced, and local file paths are cut down to a file name.
"""
from __future__ import annotations

import io
import json
import os
import re
import zipfile

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (AgentVersion, Annotation, Artifact, BenchmarkRun, DatasetSample, DatasetVersion, EvaluationResult,
                      Execution, ExecutionEvent, HumanReview, Rubric, RubricCriterion, Task, ToolCall)
from . import annotation, subsets, visibility

SCHEMA_VERSION = "1.4"
REDACTED = "[REDACTED]"
OUTPUT_DIR = "/app/output"

_SECRET_KEY = re.compile(r"(api[_-]?key|secret|(^|[_-])token$|(access|auth|refresh|id|session|bearer)[_-]?token|passw(or)?d|authorization|"
                         r"credential|private[_-]?key|cookie|^env$|environ)", re.I)
_SECRET_TEXT = re.compile(r"(sk-[A-Za-z0-9_\-]{16,}|Bearer\s+[A-Za-z0-9._\-]{16,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|"
                          r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,})")
_ABS_PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|/)(?:[^\\/\n]+[\\/])+([^\\/\n]+)$")
_ENV_NAME = re.compile(r"(KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL)", re.I)


def _env_secrets() -> list[str]:
    return [v for k, v in os.environ.items() if _ENV_NAME.search(k) and len(v) >= 8]


def scrub_text(text: str, secrets: list[str] | None = None) -> str:
    for v in (_env_secrets() if secrets is None else secrets):
        if v in text:
            text = text.replace(v, REDACTED)
    return _SECRET_TEXT.sub(REDACTED, text)


def redact(obj, secrets: list[str] | None = None):
    """Deep copy of obj with secrets removed. Path-looking strings keep only their file name."""
    secrets = _env_secrets() if secrets is None else secrets
    if isinstance(obj, dict):
        return {k: (REDACTED if _SECRET_KEY.search(str(k)) and isinstance(v, (str, dict, list)) and v else redact(v, secrets))
                for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact(v, secrets) for v in obj]
    if isinstance(obj, str):
        m = _ABS_PATH.match(obj.strip()) if len(obj) < 400 else None
        return scrub_text(m.group(1) if m else obj, secrets)
    return obj


# ------------------------------------------------------------------ selection
def _subset_ids(subset: str | None) -> list[str] | None:
    if not subset:
        return None
    from . import model_eval
    key = subset.lower()
    if key == "core-5":
        return list(model_eval.CORE5)
    if key in subsets.SUBSETS:
        return list(subsets.SUBSETS[key]["task_ids"])
    raise ValueError(f"unknown subset {subset!r} (core-14, core-5)")


def _is_real(e: Execution) -> bool:
    return e.mode == "real" or e.execution_source in ("live_workflow", "live_full", "local_creation")


def select_executions(s: Session, *, dataset_version_id: str = "", run_id: str = "", subset: str = "", only_real: bool = False,
                      passed_only: bool = False, source: str = "", task_ids: list[str] | None = None, limit: int = 5000) -> tuple[list[Execution], dict]:
    hidden = visibility.hidden_task_ids(s)
    want_tasks = set(task_ids or []) or None
    sub = _subset_ids(subset)
    if sub is not None:
        want_tasks = set(sub) if want_tasks is None else want_tasks & set(sub)
    pool: set[str] | None = None
    if run_id:
        pool = set(s.scalars(select(EvaluationResult.execution_id).where(EvaluationResult.benchmark_run_id == run_id)))
    elif dataset_version_id:
        runs = list(s.scalars(select(BenchmarkRun.id).where(BenchmarkRun.dataset_version_id == dataset_version_id)))
        pool = set(s.scalars(select(EvaluationResult.execution_id).where(EvaluationResult.benchmark_run_id.in_(runs)))) if runs else set()
        in_ver = set(s.scalars(select(DatasetSample.task_id).where(DatasetSample.version_id == dataset_version_id)))
        want_tasks = in_ver if want_tasks is None else want_tasks & in_ver
    stats = {"hidden_excluded": 0, "not_real": 0, "not_passed": 0}
    out: list[Execution] = []
    for e in s.scalars(select(Execution).order_by(Execution.created_at)):
        if pool is not None and e.id not in pool:
            continue
        if want_tasks is not None and e.task_id not in want_tasks:
            continue
        if source and e.execution_source != source:
            continue
        if e.task_id in hidden:
            stats["hidden_excluded"] += 1
            continue
        if only_real and not _is_real(e):
            stats["not_real"] += 1
            continue
        if passed_only:
            fin = annotation.final_verdict(s, e.id)
            if not (fin and fin.get("success")):
                stats["not_passed"] += 1
                continue
        out.append(e)
        if len(out) >= limit:
            break
    return out, stats


# ------------------------------------------------------------------ one rollout
def _split_of(s: Session, task_id: str, version_id: str = "") -> str:
    q = select(DatasetSample).where(DatasetSample.task_id == task_id)
    if version_id:
        q = q.where(DatasetSample.version_id == version_id)
    row = s.scalar(q.order_by(DatasetSample.created_at.desc()).limit(1))
    return row.split if row else ""


def _initial_data(task: Task) -> dict:
    ir = task.input_requirements or {}
    d = {k: ir[k] for k in ("parsed", "workflow", "coding") if ir.get(k)}
    extra = {k: v for k, v in ir.items() if k not in ("parsed", "workflow", "coding") and v}
    if extra:
        d["other"] = extra
    return d


def _tokens(*sources) -> dict:
    for src in sources:
        if not isinstance(src, dict):
            continue
        t = src.get("tokens") or src.get("token_usage") or src.get("usage")
        if isinstance(t, dict) and t:
            return {"input": t.get("input") or t.get("prompt_tokens") or t.get("in") or 0,
                    "output": t.get("output") or t.get("completion_tokens") or t.get("out") or 0}
        i, o = src.get("input_tokens") or src.get("tokens_in"), src.get("output_tokens") or src.get("tokens_out")
        if i or o:
            return {"input": i or 0, "output": o or 0}
    return {}


def trajectory(s: Session, e: Execution) -> list[dict]:
    """Stages and tool calls in the order they happened."""
    steps: list[tuple[float, int, dict]] = []
    for ev in s.scalars(select(ExecutionEvent).where(ExecutionEvent.execution_id == e.id).order_by(ExecutionEvent.seq)):
        d = ev.data or {}
        steps.append((ev.ts or 0.0, ev.seq, {"type": {"step": "stage", "log": "log", "error": "error", "output": "output"}.get(ev.kind, ev.kind),
                                             "stage": ev.stage, "message": ev.message, "data": d,
                                             "model": d.get("model") or "", "tokens": _tokens(d)}))
    for tc in s.scalars(select(ToolCall).where(ToolCall.execution_id == e.id).order_by(ToolCall.seq)):
        r = tc.result or {}
        steps.append((tc.created_at or 0.0, 10_000 + tc.seq, {"type": "tool_call", "stage": tc.stage_id, "tool_name": tc.name,
                                                              "arguments": tc.args or {}, "result": r, "status": tc.status,
                                                              "validation_status": tc.validation_status, "duration_s": tc.latency_s,
                                                              "model": (r.get("model") if isinstance(r, dict) else "") or "",
                                                              "tokens": _tokens(r)}))
    steps.sort(key=lambda t: (t[0], t[1]))
    return [{"index": i, **st} for i, (_, _, st) in enumerate(steps)]


def rollout(s: Session, e: Execution, *, version_id: str = "", secrets: list[str] | None = None) -> dict:
    task = s.get(Task, e.task_id)
    av = s.get(AgentVersion, e.agent_version_id)
    ann = s.scalar(select(Annotation).where(Annotation.execution_id == e.id).order_by(Annotation.created_at.desc()).limit(1))
    hr = s.scalar(select(HumanReview).where(HumanReview.execution_id == e.id).order_by(HumanReview.created_at.desc()).limit(1))
    fin = annotation.final_verdict(s, e.id) or {}
    arts = [{"kind": a.kind, "label": a.label, "path": os.path.basename((a.path or "").replace("\\", "/")), "bytes": a.bytes,
             "sha256": a.sha256, "duration_s": a.duration_s, "has_audio": a.has_audio, "evidence_role": a.evidence_role}
            for a in s.scalars(select(Artifact).where(Artifact.execution_id == e.id))]
    row = {
        "schema": "studio-rollout/1",
        "rollout_id": e.id,
        "task_id": e.task_id,
        "title": task.title if task else "",
        "category": (task.subcategory or task.parent_category) if task else "",
        "split": _split_of(s, e.task_id, version_id),
        "instruction": task.prompt if task else "",
        "initial_data": _initial_data(task) if task else {},
        "trajectory": trajectory(s, e),
        "artifacts": arts,
        "reward": {
            "success": bool(fin.get("success")) if fin else False,
            "weighted_score": float(fin.get("weighted_score") or 0.0) if fin else 0.0,
            "hard_pass": bool(ann.hard_pass) if ann else False,
            "stage_verdicts": (ann.stage_verdicts if ann else {}) or {},
            "failure_category": (fin.get("failure_category") or "") if fin else "",
            "verdict": (ann.verdict if ann else "") or "",
            "human_verified": bool(hr),
            "reward_source": fin.get("source", "none") if fin else "none",
            "ai_success": bool(ann.success) if ann else None,
            "human_decision": hr.decision if hr else "",
        },
        "metadata": {
            "agent_version": av.key if av else "", "execution_source": e.execution_source, "media_mode": e.media_mode,
            "mode": e.mode, "status": e.status, "cost_usd": e.est_cost_usd, "cost_status": e.cost_status,
            "latency_s": e.latency_s or None, "token_usage": e.token_usage or {}, "created_at": e.created_at,
        },
    }
    return redact(row, secrets)


def rollouts_jsonl(s: Session, **filters) -> tuple[str, dict]:
    exes, stats = select_executions(s, **filters)
    secrets = _env_secrets()
    vid = filters.get("dataset_version_id") or ""
    lines = [json.dumps(rollout(s, e, version_id=vid, secrets=secrets), ensure_ascii=False) for e in exes]
    body = "\n".join(lines) + ("\n" if lines else "")
    return body, {"count": len(lines), **stats}


# ------------------------------------------------------------------ task packages
def _toml_str(v: str) -> str:
    return json.dumps(str(v), ensure_ascii=False)


def _toml_list(items: list[str]) -> str:
    return "[" + ", ".join(_toml_str(i) for i in items) + "]"


def _instruction_md(task: Task) -> str:
    dl = task.expected_deliverables or {}
    cons = task.constraints or {}
    parts = [f"# {task.title}", "", task.prompt.strip(), ""]
    parts += ["## Deliverables", ""]
    parts += [f"- `{k}`: {json.dumps(v, ensure_ascii=False)}" for k, v in dl.items()] or ["- see the task description"]
    if cons:
        parts += ["", "## Constraints", ""] + [f"- `{k}`: {json.dumps(v, ensure_ascii=False)}" for k, v in cons.items()]
    parts += ["", "## Output format", "",
              f"Write every deliverable under `{OUTPUT_DIR}/`. Use clear file names; put a `README.md` there if you need to explain how the pieces fit together.",
              "Input material is read-only and lives in `environment/data/`.", ""]
    return "\n".join(parts)


def _tools_json(s: Session, task_id: str) -> list[dict]:
    seen: dict[str, set[str]] = {}
    for tc in s.scalars(select(ToolCall).join(Execution, Execution.id == ToolCall.execution_id).where(Execution.task_id == task_id)):
        seen.setdefault(tc.name, set()).update((tc.args or {}).keys())
    return [{"name": n, "description": "", "parameters": {"type": "object", "properties": {k: {} for k in sorted(keys)}}}
            for n, keys in sorted(seen.items())]


def _rubric_rows(s: Session, task_id: str) -> tuple[Rubric | None, list[RubricCriterion]]:
    rb = s.scalar(select(Rubric).where(Rubric.task_id == task_id).order_by(Rubric.version.desc(), Rubric.created_at.desc()).limit(1))
    if not rb:
        return None, []
    return rb, list(s.scalars(select(RubricCriterion).where(RubricCriterion.rubric_id == rb.id).order_by(RubricCriterion.code)))


def task_files(s: Session, task: Task, split: str = "") -> dict[str, str]:
    """The files of one package, path -> text, secrets already removed."""
    secrets = _env_secrets()
    rb, crit = _rubric_rows(s, task.id)
    toml = "\n".join([
        f'schema_version = "{SCHEMA_VERSION}"',
        f"artifacts = {_toml_list([OUTPUT_DIR])}",
        "",
        "[task]",
        f"name = {_toml_str('studio/' + task.id)}",
        f"description = {_toml_str(task.title)}",
        f"keywords = {_toml_list([x for x in (task.parent_category, task.subcategory, task.scenario) if x])}",
        "",
        "[metadata]",
        f"difficulty = {_toml_str(task.difficulty)}",
        f"category = {_toml_str(task.subcategory or task.parent_category)}",
        f"domain = {_toml_str(task.domain_id)}",
        f"task_kind = {_toml_str(task.task_kind)}",
        f"split = {_toml_str(split)}",
        f"source = {_toml_str(task.source)}",
        f"rubric_version = {_toml_str(str(rb.version) if rb else '')}",
        f"capabilities = {_toml_list([str(c) for c in (task.required_capabilities or [])])}",
        "",
        "[verifier]",
        "timeout_sec = 600.0",
        "",
        "[agent]",
        "timeout_sec = 1800.0",
        "",
        "[environment]",
        "build_timeout_sec = 600.0",
        "cpus = 1",
        "memory_mb = 2048",
        "storage_mb = 10240",
        "",
    ])
    files = {
        "task.toml": toml,
        "instruction.md": _instruction_md(task),
        "environment/data/task_input.json": json.dumps(_initial_data(task), ensure_ascii=False, indent=2),
        "environment/data/input_requirements.json": json.dumps(task.input_requirements or {}, ensure_ascii=False, indent=2),
        "tools.json": json.dumps(_tools_json(s, task.id), ensure_ascii=False, indent=2),
        "tests/rubric.json": json.dumps({
            "rubric_version": rb.version if rb else None, "total_weight": rb.total_weight if rb else 0,
            "criteria": [{"code": c.code, "dimension": c.dimension, "type": c.type, "weight": c.weight, "threshold": c.threshold,
                          "stage_id": c.stage_id, "verification": c.verification, "description": c.description,
                          "expected": c.expected, "evidence_required": c.evidence_required} for c in crit]}, ensure_ascii=False, indent=2),
        "tests/rubric.md": "\n".join(
            [f"# Checks for {task.title}", "",
             "Studio scores a run with these criteria (hard = must pass, soft = weighted). Rule checks run in Agent Eval Studio; "
             "this file is their description, not an executable verifier.", "",
             "| code | type | weight | stage | check |", "|---|---|---|---|---|"]
            + [f"| {c.code} | {c.type} | {c.weight} | {c.stage_id or '-'} | {c.description.replace('|', '/').replace(chr(10), ' ')} |" for c in crit]) + "\n",
    }
    return {k: scrub_text(v, secrets) for k, v in files.items()}


def select_tasks(s: Session, *, task_ids: list[str] | None = None, subset: str = "", dataset_version_id: str = "", limit: int = 500) -> tuple[list[Task], dict]:
    hidden = visibility.hidden_task_ids(s)
    ids = list(task_ids or [])
    sub = _subset_ids(subset)
    if sub is not None:
        ids = [i for i in sub if not ids or i in ids]
    if dataset_version_id:
        in_ver = set(s.scalars(select(DatasetSample.task_id).where(DatasetSample.version_id == dataset_version_id)))
        ids = [i for i in ids if i in in_ver] if ids else sorted(in_ver)
    if not ids:
        return [], {"hidden_excluded": 0}
    n_hidden, out = 0, []
    for tid in ids[:limit]:
        if tid in hidden:
            n_hidden += 1
            continue
        t = s.get(Task, tid)
        if t is not None:
            out.append(t)
    return out, {"hidden_excluded": n_hidden}


def task_package_zip(s: Session, **filters) -> tuple[bytes, dict]:
    tasks, stats = select_tasks(s, **filters)
    vid = filters.get("dataset_version_id") or ""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for t in tasks:
            for path, text in task_files(s, t, _split_of(s, t.id, vid)).items():
                z.writestr(f"{t.id}/{path}", text)
            z.writestr(f"{t.id}/environment/data/.gitkeep", "")
        z.writestr("manifest.json", json.dumps({"schema": "studio-task-package/1", "task_toml_schema_version": SCHEMA_VERSION,
                                                "tasks": [t.id for t in tasks], **stats}, ensure_ascii=False, indent=2))
    return buf.getvalue(), {"count": len(tasks), **stats}
