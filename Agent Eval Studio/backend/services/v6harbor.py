"""B4 Harbor delivery (产品优化方案 S10): task packages + trajectories from a formal dataset version, a format and mock-run
validation that needs no Docker or Harbor CLI, and the four-step demo.

Package layout per task (Harbor task format, see harborframework.com):
    <task_id>/task.toml                 schema_version, [task], [metadata], [verifier], [agent], [environment]
    <task_id>/instruction.md            what the agent is asked to do
    <task_id>/environment/Dockerfile    the container the agent runs in (built by Harbor, not here)
    <task_id>/environment/data/...      read-only input
    <task_id>/tests/test.sh             verifier entry: runs test_outputs.py and writes /logs/verifier/reward.txt
    <task_id>/tests/test_outputs.py     executable hard checks from the rubric (film present, duration, aspect, audio)
    <task_id>/tests/rubric.json         the full rubric-video-v2 rubric (soft items are scored by Studio, not by the verifier)
trajectories/<execution_id>.jsonl       one JSON object per step: stage events, tool calls, the final film facts and the reward
manifest.json                           version, tasks, hidden samples excluded, the validation report

Steps 3 and 4 of the demo (a model team runs the packages; pass rate before and after) have no real training result yet: they
are generated here as demo data and labelled 演示数据 on every row (Spec rule 7).
"""
from __future__ import annotations

import io
import json
import random
import re
import zipfile
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import config
from ..models import DatasetSample, DatasetVersion, Execution, ExecutionEvent, Task, ToolCall
from . import rollout_export, v6line

SCHEMA = "1.4"
REQUIRED = ("task.toml", "instruction.md", "environment/Dockerfile", "tests/test.sh", "tests/test_outputs.py", "tests/rubric.json")
TOML_SECTIONS = ("task", "metadata", "verifier", "agent", "environment")

DOCKERFILE = """FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY data/ /app/environment/data/
RUN mkdir -p /app/output /logs/verifier
"""

TEST_SH = """#!/usr/bin/env bash
# Harbor verifier entry: run the hard checks, write the reward (1 = every hard check passed, else 0).
set -u
mkdir -p /logs/verifier
if python3 /tests/test_outputs.py /app/output; then echo 1 > /logs/verifier/reward.txt; else echo 0 > /logs/verifier/reward.txt; fi
"""

TEST_PY = '''"""Hard checks of {task_id} (rubric {generator} v{version}). Soft items are scored by PDSA Studio."""
import json, subprocess, sys
from pathlib import Path

WANT = {want}


def probe(p):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
                          "-of", "json", str(p)], capture_output=True, text=True).stdout
    return json.loads(out or "{{}}")


def check(out_dir, probe_fn=probe):
    film = Path(out_dir) / "film.mp4"
    if not film.exists():
        return {{"H-PLAY": False, "reason": "film.mp4 missing"}}
    info = probe_fn(film)
    streams = info.get("streams") or []
    v = next((x for x in streams if x.get("codec_type") == "video"), {{}})
    dur = float((info.get("format") or {{}}).get("duration") or 0)
    res = {{"H-PLAY": bool(v), "H-AUDIO": any(x.get("codec_type") == "audio" for x in streams)}}
    if WANT.get("duration_s"):
        res["H-DUR"] = abs(dur - WANT["duration_s"]) <= 0.2 * WANT["duration_s"]
    if WANT.get("aspect") and v:
        got = "16:9" if v.get("width", 0) > v.get("height", 0) else "9:16"
        res["H-ASPECT"] = got == WANT["aspect"]
    return res


if __name__ == "__main__":
    r = check(sys.argv[1] if len(sys.argv) > 1 else "/app/output")
    print(json.dumps(r))
    sys.exit(0 if all(v for k, v in r.items() if k.startswith("H-")) else 1)
'''


def _toml(task: Task, split: str, rubric: dict) -> str:
    cat = v6line.task_category(task)
    q = lambda x: json.dumps(str(x), ensure_ascii=False)
    return "\n".join([
        f'schema_version = "{SCHEMA}"', 'artifacts = ["/app/output"]', "",
        "[task]", f"name = {q('studio/' + task.id)}", f"description = {q(task.title)}",
        f"keywords = [{q(v6line.tx.dim_name(cat.get('main_dim', '')))}, {q(cat.get('main_sub', ''))}]", "",
        "[metadata]", f"category = {q(cat.get('main_sub', ''))}", f"main_category = {q(v6line.tx.dim_name(cat.get('main_dim', '')))}",
        f"secondary = [{', '.join(q(x) for x in cat.get('secondary') or [])}]", f"split = {q(split)}", f"source = {q(task.source)}",
        f"rubric_generator = {q(rubric.get('generator'))}", f"rubric_version = {q(rubric.get('version'))}", f"domain = {q(task.domain_id)}", "",
        "[verifier]", "timeout_sec = 600.0", 'command = "bash /tests/test.sh"', "",
        "[agent]", "timeout_sec = 3600.0", "",
        "[environment]", "build_timeout_sec = 600.0", "cpus = 2", "memory_mb = 4096", "storage_mb = 10240", ""])


def task_package(s: Session, task: Task, split: str, rubric_id: str = "") -> dict[str, str]:
    view = v6line.rubric_view(s, task.id, rubric_id=rubric_id)
    rb = view["rubric"]
    want = (task.expected_deliverables or {}).get("film") or {}
    files = {
        "task.toml": _toml(task, split, rb),
        "instruction.md": "\n".join([f"# {task.title}", "", task.prompt.strip(), "", "## 交付", "",
                                     "- `/app/output/film.mp4`：带原生声音的成片",
                                     f"- 时长约 {want.get('duration_s') or '按需求'} 秒，画幅 {want.get('aspect') or '按需求'}", "",
                                     "## 评分", "", "硬性项由 `tests/test_outputs.py` 检查；软性项见 `tests/rubric.json`，由 PDSA Studio 评分。", ""]),
        "environment/Dockerfile": DOCKERFILE,
        "environment/data/task_input.json": json.dumps({"brief": task.prompt, "deliverables": task.expected_deliverables}, ensure_ascii=False, indent=2),
        "tests/test.sh": TEST_SH,
        "tests/test_outputs.py": TEST_PY.format(task_id=task.id, generator=rb["generator"], version=rb["version"],
                                                want=json.dumps({"duration_s": want.get("duration_s") or 0, "aspect": want.get("aspect") or ""})),
        "tests/rubric.json": json.dumps({"generator": rb["generator"], "version": rb["version"], "skill": rb["skill"],
                                         "category": view["category"], "criteria": view["rows"]}, ensure_ascii=False, indent=2),
    }
    secrets = rollout_export._env_secrets()
    return {k: rollout_export.scrub_text(v, secrets) for k, v in files.items()}


def trajectory_lines(s: Session, e: Execution, labels=None) -> list[dict]:
    v = v6line._v6(e)
    if labels:
        v.update(verdict=labels.get("verdict"),score=labels.get("score"),review_kind=labels.get("review"))
    out = [{"type": "task", "execution_id": e.id, "task_id": e.task_id, "agent": "wanjing-native@6", "media_mode": e.media_mode}]
    for x in s.scalars(select(ExecutionEvent).where(ExecutionEvent.execution_id == e.id).order_by(ExecutionEvent.seq)):
        out.append({"type": "step", "seq": x.seq, "ts": x.ts, "stage": x.stage, "message": x.message})
    for x in s.scalars(select(ToolCall).where(ToolCall.execution_id == e.id).order_by(ToolCall.seq)):
        out.append({"type": "tool_call", "seq": x.seq, "name": x.name, "status": x.status, "latency_s": x.latency_s})
    out.append({"type": "result", "film": {k: (v.get("film_facts") or {}).get(k) for k in ("duration_s", "width", "height", "has_audio")},
                "reward": {"verdict": v.get("verdict"), "score": v.get("score"), "review": v.get("review_kind")}})
    secrets = rollout_export._env_secrets()
    return [json.loads(rollout_export.scrub_text(json.dumps(x, ensure_ascii=False), secrets)) for x in out]


def export(s: Session, version_id: str = "") -> tuple[dict[str, str], dict]:
    """Files of the whole delivery (path -> text) for one formal version; hidden samples are counted, never exported."""
    vers = v6line.versions(s)
    if not vers:
        raise ValueError("还没有正式数据集版本：先在数据集版本页建版")
    ver = next((v for v in vers if v["id"] == version_id), vers[0]) if version_id else vers[0]
    files, tasks, hidden = {}, [], []
    masked = v6line.visibility.hidden_task_ids(s)
    for smp in ver["samples"]:
        if smp["split"] == "hidden" or smp["task_id"] in masked:
            hidden.append(smp["task_id"])
            continue
        t = s.get(Task, smp["task_id"])
        for k, v in task_package(s, t, smp["split"], smp.get("rubric_id")).items():
            files[f"{t.id}/{k}"] = v
        e = s.get(Execution, smp["execution_id"])
        files[f"trajectories/{e.id}.jsonl"] = "\n".join(json.dumps(x, ensure_ascii=False) for x in trajectory_lines(s, e, smp["labels"])) + "\n"
        tasks.append({"task_id": t.id, "execution_id": e.id, "split": smp["split"]})
    manifest = {"schema": "studio-harbor-delivery/1", "task_toml_schema_version": SCHEMA, "dataset_version": ver["id"],
                "version": ver["version"], "tasks": tasks, "hidden_excluded": len(hidden), "data_kind": v6line.REAL}
    files["manifest.json"] = json.dumps(manifest, ensure_ascii=False, indent=2)
    return files, manifest


def _parse_toml(text: str) -> dict:
    try:
        import tomllib  # Python 3.11+
        return tomllib.loads(text)
    except ModuleNotFoundError:
        out, cur = {}, None
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            m = re.match(r"^\[(\w+)\]$", line)
            if m:
                cur = out.setdefault(m.group(1), {})
                continue
            k, _, v = line.partition("=")
            (cur if cur is not None else out)[k.strip()] = json.loads(v.strip()) if v.strip()[:1] in '"[0123456789' else v.strip()
        return out


def validate(files: dict[str, str]) -> dict:
    """Format and mock-run validation (no Docker, no Harbor CLI): structure, schema, and every verifier run against the
    film facts recorded in its trajectory."""
    manifest = json.loads(files.get("manifest.json") or "{}")
    checks = []
    for t in manifest.get("tasks") or []:
        tid = t["task_id"]
        missing = [f for f in REQUIRED if f"{tid}/{f}" not in files]
        checks.append({"task_id": tid, "check": "目录结构", "ok": not missing, "detail": "齐全" if not missing else f"缺少 {', '.join(missing)}"})
        try:
            tm = _parse_toml(files[f"{tid}/task.toml"])
            bad = [x for x in TOML_SECTIONS if x not in tm] + ([] if tm.get("schema_version") == SCHEMA else ["schema_version"])
            rub = json.loads(files[f"{tid}/tests/rubric.json"])
            w = round(sum(c["weight"] for c in rub["criteria"]), 1)
            if w != 100:
                bad.append(f"rubric 权重合计 {w}")
            if any(not c.get("rationale") or not c.get("weight_source") for c in rub["criteria"]):
                bad.append("有评分项缺少理由")
            checks.append({"task_id": tid, "check": "schema", "ok": not bad, "detail": "task.toml 与 rubric.json 字段完整" if not bad else "；".join(bad)})
        except Exception as e:  # noqa: BLE001
            checks.append({"task_id": tid, "check": "schema", "ok": False, "detail": str(e)[:200]})
        # mock run: load the verifier as Harbor would and feed it the recorded film facts instead of a container
        try:
            ns: dict = {"__name__": "harbor_mock"}
            exec(compile(files[f"{tid}/tests/test_outputs.py"], "test_outputs.py", "exec"), ns)
            traj = [json.loads(x) for x in files[f"trajectories/{t['execution_id']}.jsonl"].splitlines() if x.strip()]
            film = next(x for x in traj if x["type"] == "result")["film"]

            def fake_probe(_p, f=film):
                streams = [{"codec_type": "video", "width": f.get("width") or 0, "height": f.get("height") or 0}] if f.get("width") else []
                if f.get("has_audio"):
                    streams.append({"codec_type": "audio"})
                return {"streams": streams, "format": {"duration": f.get("duration_s") or 0}}

            class _FakeDir:
                def __truediv__(self, _n):
                    return type("P", (), {"exists": lambda self: True})()

            ns["Path"] = lambda *_a: _FakeDir()
            r = ns["check"]("/app/output", fake_probe)
            reward = 1 if all(v for k, v in r.items() if k.startswith("H-")) else 0
            checks.append({"task_id": tid, "check": "Mock 运行", "ok": True,
                           "detail": f"校验脚本加载并跑通，硬性项 {json.dumps(r, ensure_ascii=False)}，reward = {reward}", "reward": reward})
        except Exception as e:  # noqa: BLE001
            checks.append({"task_id": tid, "check": "Mock 运行", "ok": False, "detail": str(e)[:200]})
    for f, text in files.items():
        if re.search(r"sk-[A-Za-z0-9_\-]{16,}", text):
            checks.append({"task_id": "", "check": "密钥", "ok": False, "detail": f"{f} 里像是有密钥"})
    ok = all(c["ok"] for c in checks) and bool(manifest.get("tasks"))
    return {"ok": ok, "checks": checks, "tasks": len(manifest.get("tasks") or []), "hidden_excluded": manifest.get("hidden_excluded", 0),
            "note": "当前阶段只做格式与 Mock 运行校验，不依赖本机 Docker 和 Harbor CLI；真实容器对接待产研定型后接入"}


def export_zip(s: Session, version_id: str = "") -> tuple[bytes, dict]:
    files, manifest = export(s, version_id)
    report = validate(files)
    files["validation.json"] = json.dumps(report, ensure_ascii=False, indent=2)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for k, v in files.items():
            z.writestr(k, v)
    return buf.getvalue(), {**manifest, "validation_ok": report["ok"]}


def write_dir(s: Session, out: Path, version_id: str = "") -> dict:
    files, manifest = export(s, version_id)
    report = validate(files)
    for k, v in {**files, "validation.json": json.dumps(report, ensure_ascii=False, indent=2)}.items():
        p = out / k
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(v, encoding="utf-8")
    return {"dir": str(out), **manifest, "validation": report}


def four_steps(s: Session, version_id: str = "") -> dict:
    """The B4 demo. Step 1 and 2 are real (the formal version and its export); steps 3 and 4 are demo data."""
    vers = v6line.versions(s)
    ver = (next((v for v in vers if v["id"] == version_id), None) if version_id else None) or (vers[0] if vers else None)
    step1 = {"title": "闭环走通", "data_kind": v6line.REAL, "version": ver,
             "rows": [v6line._exec_row(s, s.get(Execution, x["execution_id"])) for x in (ver or {}).get("samples", [])
                      if x.get("split") != "hidden" and x.get("execution_id")]}
    if not ver:
        return {"steps": [step1], "ready": False, "reason": "还没有正式数据集版本"}
    files, manifest = export(s, ver["id"])
    report = validate(files)
    v6line._HARBOR_LAST["summary"] = {"version": ver["version"], "tasks": report["tasks"], "ok": report["ok"],
                                      "hidden_excluded": report["hidden_excluded"]}
    step2 = {"title": "导出", "data_kind": v6line.REAL, "manifest": manifest, "validation": report,
             "files": sorted(k for k in files if k.count("/") <= 2)[:40]}
    rnd = random.Random(ver["id"])
    tasks = [t["task_id"] for t in manifest["tasks"]]
    runs = [{"task_id": tid, "agent": "下游模型（演示）", "trajectories": rnd.randint(16, 32), "data_kind": v6line.DEMO} for tid in tasks]
    step3 = {"title": "模型团队使用", "data_kind": v6line.DEMO, "runs": runs,
             "note": "演示数据：模拟模型团队在 Harbor 里用这些任务包批量运行 Agent、采集轨迹；没有真实训练结果"}
    before = [round(rnd.uniform(0.28, 0.42), 2) for _ in tasks]
    after = [round(min(0.95, b + rnd.uniform(0.12, 0.25)), 2) for b in before]
    step4 = {"title": "效果对比", "data_kind": v6line.DEMO,
             "rows": [{"task_id": tid, "before": b, "after": a} for tid, b, a in zip(tasks, before, after)],
             "before_avg": round(sum(before) / max(1, len(before)), 2), "after_avg": round(sum(after) / max(1, len(after)), 2),
             "note": "演示数据：同一批任务上使用这些数据前后的通过率，是模拟示意，不是真实训练结果"}
    return {"steps": [step1, step2, step3, step4], "ready": True}
