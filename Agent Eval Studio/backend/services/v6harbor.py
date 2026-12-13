"""B4 Harbor delivery (产品优化方案 S10): task packages + trajectories from a formal dataset version, a format and mock-run
validation that needs no Docker or Harbor CLI, and the four-step demo.

Package layout per task (Harbor task format, see harborframework.com):
    <task_id>/task.toml                 schema_version, [task], [metadata], [verifier], [agent], [environment]
    <task_id>/instruction.md            what the agent is asked to do
    <task_id>/environment/Dockerfile    the container the agent runs in (built by Harbor, not here)
    <task_id>/environment/data/...      read-only input
    <task_id>/tests/test.sh             verifier entry: runs test_outputs.py and writes /logs/verifier/reward.txt
    <task_id>/tests/test_outputs.py     film checks and continuous reward from trusted, film-bound annotations
    <task_id>/tests/rubric.json         the version-pinned rubric and criterion weights
    <task_id>/tests/annotation.json     frozen per-item decisions, evidence and review changes
trajectories/<execution_id>.jsonl       one JSON object per step: stage events, tool calls, the final film facts and the reward
manifest.json                           version, tasks, hidden samples excluded, the validation report

Steps 3 and 4 of the demo (a model team runs the packages; pass rate before and after) have no real training result yet: they
are generated here as demo data and labelled 演示数据 on every row (Spec rule 7).
"""
from __future__ import annotations

import hashlib
import io
import json
import random
import re
import zipfile
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import config
from ..models import Annotation, Execution, ExecutionEvent, HumanReview, Task, ToolCall
from ..core.versions import SCORING_V6
from ..skills.annotation import reward as reward_kernel
from . import rollout_export, v6line

SCHEMA = "1.4"
REQUIRED = ("tests/annotation.json", "task.toml", "instruction.md", "environment/Dockerfile", "tests/test.sh", "tests/test_outputs.py", "tests/rubric.json")
TOML_SECTIONS = ("task", "metadata", "verifier", "agent", "environment")

DOCKERFILE = """FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY data/ /app/environment/data/
RUN mkdir -p /app/output /logs/verifier
"""

TEST_SH = """#!/usr/bin/env bash
# Never read a self-reported score or annotation from the agent output directory.
set -eu
mkdir -p /logs/verifier
echo 0 > /logs/verifier/reward.txt
python3 /tests/test_outputs.py /app/output /logs/verifier/reward.txt
"""

TEST_PY = '''"""Harbor verifier for {task_id} (rubric {generator} v{version})."""
import hashlib, json, subprocess, sys
{kernel}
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
        width, height = v.get("width", 0), v.get("height", 0)
        got = "1:1" if width == height else ("16:9" if width > height else "9:16")
        res["H-ASPECT"] = got == WANT["aspect"]
    return res


def evaluate(criteria, annotation):
    results = annotation["results"]
    by_code = {{x["code"]: x for x in results}}
    if len(by_code) != len(results) or set(by_code) != {{r["code"] for r in criteria}}:
        raise ValueError("Annotation does not match rubric")
    for row in criteria:
        item = by_code[row["code"]]
        if item["type"] != row["type"] or item["weight"] != row["weight"]:
            raise ValueError("Criterion metadata does not match rubric")
        if item["verdict"] not in ("pass", "fail", "uncertain") or "score" not in item:
            raise ValueError("Invalid criterion decision")
    return reward_summary(criteria, by_code)["reward"]


def verify(out_dir, tests, probe_fn=probe):
    facts = check(out_dir, probe_fn)
    if not all(v for k, v in facts.items() if k.startswith("H-")):
        return 0.0
    annotation = json.loads((tests / "annotation.json").read_text("utf8"))
    with (Path(out_dir) / "film.mp4").open("rb") as film:
        digest = hashlib.file_digest(film, "sha256").hexdigest()
    if digest != annotation.get("film_sha256"):
        print("Missing trusted annotation for this film. Re-annotate in Studio.", file=sys.stderr)
        return 0.0
    rubric = json.loads((tests / "rubric.json").read_text("utf8"))
    return evaluate(rubric["criteria"], annotation)


if __name__ == "__main__":
    value = verify(sys.argv[1], Path(__file__).resolve().parent)
    Path(sys.argv[2]).write_text(str(value) + chr(10), encoding="utf8")
    print(json.dumps({{"reward": value}}))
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
                                     "## 评分", "", "硬性项全部通过后，Reward = Σ(w·c)/Σw。验证器只接受与成片 SHA-256 匹配的 Studio 标注。新成片需由评测方重新标注，缺少匹配标注时记 0。", ""]),
        "environment/Dockerfile": DOCKERFILE,
        "environment/data/task_input.json": json.dumps({"brief": task.prompt, "deliverables": task.expected_deliverables}, ensure_ascii=False, indent=2),
        "tests/test.sh": TEST_SH,
        "tests/test_outputs.py": TEST_PY.format(kernel=Path(reward_kernel.__file__).read_text("utf8"), task_id=task.id, generator=rb["generator"], version=rb["version"],
                                                want=json.dumps({"duration_s": want.get("duration_s") or 0, "aspect": want.get("aspect") or ""})),
        "tests/rubric.json": json.dumps({"generator": rb["generator"], "version": rb["version"], "skill": rb["skill"],
                                         "category": view["category"], "criteria": view["rows"]}, ensure_ascii=False, indent=2),
    }
    secrets = rollout_export._env_secrets()
    return {k: rollout_export.scrub_text(v, secrets) for k, v in files.items()}


def frozen_annotation(s, e, labels, rubric_id, cutoff):
    ann = s.get(Annotation, labels["annotation_id"]) if labels.get("annotation_id") else None
    if not ann or ann.execution_id != e.id or ann.rubric_id != rubric_id:
        raise ValueError(f"{e.id} 缺少与该版本匹配的标注")
    review = None
    if labels.get("review_id"):
        review = s.get(HumanReview, labels["review_id"])
        if not review:
            raise ValueError("缺少冻结的复核记录")
    elif "review_id" not in labels and labels.get("review") not in (None, "无需复核"):
        # Old releases pinned only the annotation. Never pick a review made after publication.
        review = s.scalar(select(HumanReview).where(HumanReview.annotation_id == ann.id,
            HumanReview.execution_id == e.id, HumanReview.created_at <= cutoff)
            .order_by(HumanReview.created_at.desc(), HumanReview.id.desc()))
        if not review:
            raise ValueError("找不到建版时的复核记录")
    before, final, items = v6line.annotation_scores(s, ann, review)
    film = v6line.film_path(e)
    digest = None
    if film:
        with film.open("rb") as stream:
            sha = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1024*1024), b""):
                sha.update(chunk)
            digest = sha.hexdigest()
    return {"id": ann.id, "execution_id": e.id, "rubric_id": rubric_id,
            "film_sha256": digest, "scoring_version": SCORING_V6, "original_scoring_version": ann.scoring_version,
            "judge": ann.judge, "judge_version": ann.judge_version, "confidence": ann.confidence,
            "review_reasons": ann.review_reasons, "initial": before, "results": list(items.values()),
            "original_results": ann.results, "review": None if not review else {
                "id": review.id, "decision": review.decision, "changes": review.changes, "reason": review.notes},
            **final}


def trajectory_lines(s: Session, e: Execution, labels=None, *, annotation=None) -> list[dict]:
    v = v6line._v6(e)
    if annotation is None:
        source = labels if labels is not None else v
        annotation = frozen_annotation(s, e, source, source.get("rubric_id") or v["rubric_id"], float("inf"))
    out = [{"type": "task", "execution_id": e.id, "task_id": e.task_id, "agent": "wanjing-native@6", "media_mode": e.media_mode}]
    for x in s.scalars(select(ExecutionEvent).where(ExecutionEvent.execution_id == e.id).order_by(ExecutionEvent.seq)):
        out.append({"type": "step", "seq": x.seq, "ts": x.ts, "stage": x.stage, "message": x.message})
    for x in s.scalars(select(ToolCall).where(ToolCall.execution_id == e.id).order_by(ToolCall.seq)):
        out.append({"type": "tool_call", "seq": x.seq, "name": x.name, "status": x.status, "latency_s": x.latency_s})
    out.append({"type": "result", "film": {k: (v.get("film_facts") or {}).get(k) for k in ("duration_s", "width", "height", "has_audio")},
                "reward": annotation["reward"], "score": annotation["score"], "hard_pass": annotation["hard_pass"],
                "verdict": annotation["verdict"], "scoring_version": SCORING_V6, "annotation": annotation})
    secrets = rollout_export._env_secrets()
    return [json.loads(rollout_export.scrub_text(json.dumps(x, ensure_ascii=False), secrets)) for x in out]


def export(s: Session, version_id: str = "") -> tuple[dict[str, str], dict]:
    """Files of the whole delivery (path -> text) for one formal version; hidden samples are counted, never exported."""
    vers = v6line.versions(s)
    if not vers:
        raise ValueError("还没有正式数据集版本：先在数据集版本页建版")
    ver = next((v for v in vers if v["id"] == version_id), None) if version_id else vers[0]
    if not ver:
        raise ValueError("找不到指定的数据集版本")
    files, tasks, hidden = {}, [], []
    masked = v6line.visibility.hidden_task_ids(s)
    for smp in ver["samples"]:
        if smp["split"] == "hidden" or smp["task_id"] in masked:
            hidden.append(smp["task_id"])
            continue
        t = s.get(Task, smp["task_id"])
        # One task can have multiple rollouts. Keep each verifier paired with its own evidence.
        folder = t.id if f"{t.id}/tests/annotation.json" not in files else f"{t.id}--{smp['execution_id']}"
        for k, v in task_package(s, t, smp["split"], smp.get("rubric_id")).items():
            files[f"{folder}/{k}"] = v
        e = s.get(Execution, smp["execution_id"])
        if not e or e.task_id != t.id:
            raise ValueError("数据集任务与执行记录不匹配")
        annotation = frozen_annotation(s, e, smp["labels"], smp["rubric_id"], ver["created_at"])
        lines = trajectory_lines(s, e, annotation=annotation)
        result = lines[-1]
        files[f"{folder}/tests/annotation.json"] = json.dumps(result["annotation"], ensure_ascii=False, indent=2)
        files[f"trajectories/{e.id}.jsonl"] = "\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n"
        tasks.append({"task_id": t.id, "folder": folder, "execution_id": e.id, "split": smp["split"], "reward": result["reward"],
                      "annotation_id": annotation["id"], "rubric_id": smp["rubric_id"]})
    manifest = {"schema": "studio-harbor-delivery/2", "scoring_version": SCORING_V6, "task_toml_schema_version": SCHEMA, "dataset_version": ver["id"],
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
        folder = t["folder"]
        missing = [f for f in REQUIRED if f"{folder}/{f}" not in files]
        checks.append({"task_id": tid, "check": "目录结构", "ok": not missing, "detail": "齐全" if not missing else f"缺少 {', '.join(missing)}"})
        try:
            tm = _parse_toml(files[f"{folder}/task.toml"])
            bad = [x for x in TOML_SECTIONS if x not in tm] + ([] if tm.get("schema_version") == SCHEMA else ["schema_version"])
            rub = json.loads(files[f"{folder}/tests/rubric.json"])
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
            exec(compile(files[f"{folder}/tests/test_outputs.py"], "test_outputs.py", "exec"), ns)
            traj = [json.loads(x) for x in files[f"trajectories/{t['execution_id']}.jsonl"].splitlines() if x.strip()]
            result = next(x for x in traj if x["type"] == "result")
            film = result["film"]
            ann = json.loads(files[f"{folder}/tests/annotation.json"])
            if ann != result["annotation"] or ann["execution_id"] != t["execution_id"] or ann["rubric_id"] != t["rubric_id"]:
                raise ValueError("标注与轨迹或冻结标准不一致")
            if any("verdict" not in x or "evidence" not in x or "reason" not in x for x in ann["results"]):
                raise ValueError("缺少逐项判定或证据字段")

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
            reward = ns["evaluate"](rub["criteria"], ann)
            if ann["id"] != t["annotation_id"] or any(reward != x["reward"] for x in (ann, result, t)):
                raise ValueError("逐项重算与导出 Reward 不一致")
            checks.append({"task_id": tid, "check": "Mock 运行", "ok": True,
                           "detail": f"已按逐项标注重算，文件探测 {json.dumps(r, ensure_ascii=False)}，reward = {reward}", "reward": reward})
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
    # The live execution may have been re-annotated since this version was frozen.
    rows = {row["id"]: row for row in step1["rows"]}
    step1["rows"] = []
    for task in manifest["tasks"]:
        row = rows[task["execution_id"]]
        ann = json.loads(files[f"{task['folder']}/tests/annotation.json"])
        step1["rows"].append({**row, "verdict": ann["verdict"], "reward": ann["reward"], "score": ann["score"]})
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
