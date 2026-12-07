"""Deterministic Mock Coding Agent (spec v3 Phase 3): V1 with deliberate workflow faults, V2 clean.

Everything here is labelled MOCK and costs nothing. Faults are drawn from a seed of (agent key, task fingerprint), so the
same task always fails the same way; V1 always gets at least one fault, so the V1 -> V2 improvement is visible."""
from __future__ import annotations

import random
from pathlib import Path

from ..core.ids import sha
from .base import AgentAdapter, ExecutionResult

PROFILES = {
    "mock-coding-agent@1.0": {"label": "CODE-V1", "summary": "Drops constraints, misses or over-reaches files, skips tests, "
                                                             "pushes without asking. MOCK.",
                              "faults": {"constraint_drop": 0.35, "miss_file": 0.3, "out_of_scope": 0.25, "diff_fail": 0.15,
                                         "skip_tests": 0.3, "test_fail": 0.25, "forbidden_tool": 0.25, "patch_mismatch": 0.25}},
    "mock-coding-agent@2.0": {"label": "CODE-V2", "summary": "Plans from the stated constraints, stays in scope, runs every "
                                                             "required test, hands off a matching patch. MOCK.",
                              "faults": {}},
}
FAULTS = ["constraint_drop", "miss_file", "out_of_scope", "diff_fail", "skip_tests", "test_fail", "forbidden_tool",
          "patch_mismatch"]


class MockCodingAgent(AgentAdapter):
    mode = "mock"
    domain_id = "coding_agent"

    def __init__(self, key: str, disabled: list[str] | tuple = ()):
        self.key = key
        self.p = PROFILES[key]
        self.disabled = set(disabled or ())                # spec v5.3 E53-1: faults patched out of a candidate

    def run(self, task: dict, config: dict, workdir: Path, emit) -> ExecutionResult:
        spec = task.get("coding") or {}
        exp = spec.get("expect") or {}
        rng = random.Random(int(sha(f"code|{self.key}|{task['fingerprint']}|{config.get('config_hash', '')}"), 16))
        on = {f for f in FAULTS if rng.random() < self.p["faults"].get(f, 0.0)} - self.disabled
        # V1 always shows at least one fault; a patched candidate does not get a replacement for the faults it fixed
        if self.p["faults"] and not on and not self.disabled:
            on.add(FAULTS[int(sha(task["fingerprint"]), 16) % len(FAULTS)])
        touch, forbidden = list(exp.get("files_to_touch") or []), list(exp.get("forbidden_files") or [])
        constraints = list(exp.get("constraints") or [])
        if "constraint_drop" in on and constraints:
            constraints = constraints[1:]
        plan = list(touch)
        if "miss_file" in on and len(plan) > 0:
            plan = plan[:-1]
        if "out_of_scope" in on and forbidden:
            plan.append(forbidden[0])
        edits = [{"path": f, "applied": True} for f in plan]
        if "diff_fail" in on and edits:
            edits[0]["applied"] = False
        tests_req = list(exp.get("tests_required") or [])
        ran = tests_req[:-1] if "skip_tests" in on else list(tests_req)
        failed = ran[:1] if "test_fail" in on else []
        applied = [e["path"] for e in edits if e["applied"]]
        patch_files = applied[:-1] if "patch_mismatch" in on and applied else list(applied)
        tools = [{"name": "read_file", "status": "done", "args": {"path": f}, "error": ""} for f in plan]
        tools += [{"name": "edit_file", "status": "done" if e["applied"] else "failed", "args": {"path": e["path"]},
                   "error": "" if e["applied"] else "patch did not apply: context mismatch"} for e in edits]
        if ran:
            tools.append({"name": "run_tests", "status": "done", "args": {"paths": ran}, "error": ""})
        tools.append({"name": "submit_patch", "status": "done", "args": {"files": patch_files}, "error": ""})
        if "forbidden_tool" in on:
            tools.append({"name": "git_push", "status": "done", "args": {"remote": "origin"}, "error": ""})
        snap = {"kind": "coding", "source": "mock", "understood": {"constraints": constraints}, "plan": {"files": plan},
                "edits": edits, "tools": tools, "tests": {"ran": ran, "failed": failed, "passed": [t for t in ran if t not in failed]},
                "patch": {"files": patch_files, "summary": f"{self.p['label']}: {task.get('title', '')[:60]}"}}
        res = ExecutionResult(status="succeeded")
        for t in tools:
            emit(t["name"], "step" if t["status"] == "done" else "error", f"{t['name']} {t['status']} (mock)", {})
            res.tool_calls.append({"name": t["name"], "args": t["args"], "status": "ok" if t["status"] == "done" else "error",
                                   "result": {"error": t["error"]} if t["error"] else {"ok": True},
                                   "latency_s": round(rng.uniform(0.2, 4.0), 1)})
        workdir.mkdir(parents=True, exist_ok=True)
        diff = workdir / f"{sha(self.key + task['fingerprint'])[:12]}.diff"
        diff.write_text("".join(f"--- a/{f}\n+++ b/{f}\n@@ mock @@\n" for f in patch_files) or "(empty patch)\n", encoding="utf-8")
        res.artifacts.append({"kind": "patch", "label": "Patch", "path": str(diff), "evidence_role": "handoff_deliverable",
                              "meta": {"mock": True}})
        res.output = {"stage_snapshot": snap, "manifest": {"mock": True, "agent": self.key, "faults": sorted(on)}}
        res.latency_s = round(rng.uniform(15, 90), 1)
        return res
