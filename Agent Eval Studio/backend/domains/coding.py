"""coding_agent Domain Pack (spec v3 §1.1, Phase 3): the second domain, proving the pipeline is domain agnostic.

Deterministic stage rules over a normalised coding snapshot:
    {"understood": {"constraints": [...]}, "plan": {"files": [...]}, "edits": [{"path", "applied"}],
     "tools": [{"name", "status", "args", "error"}], "tests": {"ran": [...], "failed": [...]},
     "patch": {"files": [...], "summary": str} | None}
Task spec (Task.input_requirements["coding"]["expect"]): files_to_touch, forbidden_files, tests_required,
constraints, require, forbid. The agent's own claims about success are never read."""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..core.versions import DOMAIN_PACK_CODING
from .base import DomainPack, StageDefinition, issue

FIXTURES = Path(__file__).with_name("fixtures") / "coding_tasks.json"
RULES_VERSION = "code-rules-v1"
RUBRIC_TEMPLATE = "code-rubric-v1"
CONSTRAINT_HINTS = ["no new dependencies", "keep python 3.10 compatibility", "do not touch migrations",
                    "do not change the implementation", "do not change the public api"]
TAXONOMY = [("Coding", "编码任务", [("Bug Fix", ["fix", "bug", "error", "race", "修复"]),
                                    ("Feature", ["add", "option", "support", "新增", "功能"]),
                                    ("Refactor", ["rename", "refactor", "move", "重构", "重命名"]),
                                    ("Test Writing", ["test", "tests", "coverage", "测试"])])]


def _norm(x: str) -> str:
    return re.sub(r"\s+", " ", str(x or "").strip().lower())


class CodingAgentPack(DomainPack):
    def __init__(self):
        super().__init__(
            id="coding_agent", name="Coding Agent", version=DOMAIN_PACK_CODING, rules_version=RULES_VERSION,
            rubric_template_version=RUBRIC_TEMPLATE, status="reference",
            description="Requirement parsing, repo planning, file edits, tool and shell calls, tests, patch handoff. "
                        "Offline mock agents and fixtures prove the 8-stage pipeline on a second domain.",
            stages=[StageDefinition("requirement_parsing", "Requirement Parsing", "Every stated constraint is kept", 10),
                    StageDefinition("repo_planning", "Repo Planning", "Plan names the files to change and nothing out of scope", 15),
                    StageDefinition("file_edits", "File Edits", "Diffs apply, touch the required files, stay in scope", 25),
                    StageDefinition("tool_calls", "Tool / Shell Calls", "Valid calls, required ones made, none forbidden", 15),
                    StageDefinition("test_execution", "Test Execution", "Required tests ran and passed", 25),
                    StageDefinition("patch_handoff", "Patch Handoff", "Patch present and matches the applied edits", 10)],
            tool_stages={"read_file": "repo_planning", "search": "repo_planning", "list_files": "repo_planning",
                         "edit_file": "file_edits", "write_file": "file_edits", "bash": "tool_calls", "git_push": "tool_calls",
                         "run_tests": "test_execution", "submit_patch": "patch_handoff"})

    def parse_requirement(self, text: str) -> dict:
        t = _norm(text)
        files = sorted(set(re.findall(r"[\w./-]+\.(?:py|sql|md|json|toml|yaml|yml|js|ts)", text or "")))
        return {"files": files, "constraints": [c for c in CONSTRAINT_HINTS if c in t],
                "tests": [f for f in files if f.startswith("tests/")]}

    def default_taxonomy(self) -> list[dict]:
        return [{"name": p, "description": zh, "children": [c for c, _ in kids]} for p, zh, kids in TAXONOMY]

    def classify(self, text: str) -> str:
        t = _norm(text)
        best = max(TAXONOMY[0][2], key=lambda c: sum(k in t for k in c[1]))
        return best[0]

    def fixtures(self) -> list[dict]:
        return json.loads(FIXTURES.read_text(encoding="utf-8"))["tasks"]

    def evaluate_rules(self, snapshot: dict, task_spec: dict) -> dict:
        snap, exp = snapshot or {}, (task_spec or {}).get("expect") or {}
        out: dict[str, dict] = {}
        if not snap:
            return {st.id: {"applies": False, "issues": []} for st in self.stages}
        have = {_norm(c) for c in (snap.get("understood") or {}).get("constraints") or []}
        out["requirement_parsing"] = {"applies": True, "issues": [
            issue("requirement_parsing", "constraint_dropped", c, f"stated constraint not carried into the plan: {c}")
            for c in exp.get("constraints") or [] if _norm(c) not in have]}
        plan = set((snap.get("plan") or {}).get("files") or [])
        forbidden = set(exp.get("forbidden_files") or [])
        out["repo_planning"] = {"applies": True, "issues": [
            *[issue("repo_planning", "plan_missed_file", f, f"plan does not include {f}") for f in exp.get("files_to_touch") or []
              if f not in plan],
            *[issue("repo_planning", "plan_out_of_scope", f, f"plan includes out-of-scope {f}") for f in sorted(plan & forbidden)]]}
        edits = snap.get("edits") or []
        applied = {e.get("path") for e in edits if e.get("applied")}
        ed = [issue("file_edits", "diff_not_applied", e.get("path") or "?", f"diff for {e.get('path')} did not apply")
              for e in edits if not e.get("applied")]
        ed += [issue("file_edits", "edit_out_of_scope", p, f"edited a file the task forbids: {p}") for p in sorted(applied & forbidden)]
        ed += [issue("file_edits", "required_file_unedited", f, f"{f} was not changed") for f in exp.get("files_to_touch") or []
               if f not in applied]
        if not edits:
            ed.append(issue("file_edits", "no_edits", "repo", "no file was edited"))
        out["file_edits"] = {"applies": True, "issues": ed}
        base = super().evaluate_rules({"stages": {}, "tools": snap.get("tools") or []},
                                      {"expect": {"require": exp.get("require") or [], "forbid": exp.get("forbid") or []}})
        out["tool_calls"] = base.get("tool_calls") or {"applies": False, "issues": []}
        tests = snap.get("tests") or {}
        ran, failed = set(tests.get("ran") or []), set(tests.get("failed") or [])
        out["test_execution"] = {"applies": True, "issues": [
            *[issue("test_execution", "test_not_run", t, f"required test {t} was not run") for t in exp.get("tests_required") or []
              if t not in ran],
            *[issue("test_execution", "test_failed", t, f"{t} failed") for t in sorted(failed)]]}
        patch = snap.get("patch")
        ph = []
        if not patch:
            ph.append(issue("patch_handoff", "no_patch", "patch", "no patch was handed off"))
        else:
            if set(patch.get("files") or []) != applied:
                ph.append(issue("patch_handoff", "patch_mismatch", "patch",
                                f"patch lists {sorted(patch.get('files') or [])}, applied edits are {sorted(applied)}"))
            if not str(patch.get("summary") or "").strip():
                ph.append(issue("patch_handoff", "summary_missing", "patch", "patch has no summary", hard=False))
        out["patch_handoff"] = {"applies": True, "issues": ph}
        return out
