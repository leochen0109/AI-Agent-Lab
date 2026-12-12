"""spec v5.1 (offline, $0): the backend side of the UI polish. No scoring, rule, judge or table changes."""
import json
import re
import shutil
from pathlib import Path

import pytest

from backend.core import config
from backend.core.db import session
from backend.core.versions import PLATFORM_VERSION
from backend.models import BenchmarkRun
from backend.services import benchmark, workflow

ROOT = Path(__file__).resolve().parents[2]
AGENT = ROOT / "tests" / "fixtures" / "agent"


@pytest.fixture()
def agent_copy(tmp_path, monkeypatch):
    root = tmp_path / "agent"
    shutil.copytree(AGENT, root)
    monkeypatch.setattr(config, "VIDEO_AGENT_DIR", root)
    return root


def report(root: Path, label: str, started: str) -> str:
    r = json.loads((root / "reports" / "V4" / "eval_small.json").read_text(encoding="utf-8"))
    r["label"], r["started"] = label, started
    (root / "reports" / "V4" / f"eval_{label}.json").write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
    return f"reports/V4/eval_{label}.json"


def two_runs(agent_copy, a: str, b: str) -> tuple[str, str]:
    """Two imports of the same report, `a` released before `b`."""
    with session() as s:
        workflow.ensure_agent(s)
        late = workflow.import_report(s, report(agent_copy, b, "2031-01-01 09:00:00"), agent_copy).id
        early = workflow.import_report(s, report(agent_copy, a, "2030-01-01 09:00:00"), agent_copy).id
    return early, late


# ------------------------------------------------------------------ UI51-1
def test_no_capability_gap_when_state_fields_match(client, agent_copy):
    early, late = two_runs(agent_copy, "u51same0", "u51same1")
    with session() as s:
        same = {s.get(BenchmarkRun, r).metrics["workflow"]["state_fields_provided"] for r in (early, late)}
    assert len(same) == 1
    c = client.get("/api/benchmarks/compare", params={"ids": f"{late},{early}"}).json()
    assert "capability_gap" not in {w["type"] for w in c["warnings"]}
    # a run whose metrics predate the field says nothing either way
    with session() as s:
        r = s.get(BenchmarkRun, late)
        m = json.loads(json.dumps(r.metrics))
        m["workflow"].pop("state_fields_provided", None)
        r.metrics = m
    c = client.get("/api/benchmarks/compare", params={"ids": f"{late},{early}"}).json()
    assert "capability_gap" not in {w["type"] for w in c["warnings"]}


def test_real_capability_gap_names_the_versions_on_each_side(client, agent_copy):
    early, late = two_runs(agent_copy, "u51gap0", "u51gap1")
    with session() as s:
        for rid, flag in ((early, False), (late, True)):
            r = s.get(BenchmarkRun, rid)
            m = json.loads(json.dumps(r.metrics))
            m["workflow"]["state_fields_provided"] = flag
            r.metrics = m
    w = next(x for x in client.get("/api/benchmarks/compare", params={"ids": f"{early},{late}"}).json()["warnings"]
             if x["type"] == "capability_gap")
    assert w["provided"] == ["WF·u51gap1"] and w["not_provided"] == ["WF·u51gap0"]
    assert w["values"] == ["provided: WF·u51gap1", "not provided: WF·u51gap0"]
    assert " | ".join(w["values"]) != "provided | provided"


def test_compare_columns_follow_release_order(client, agent_copy):
    early, late = two_runs(agent_copy, "u51ord0", "u51ord1")
    for ids in (f"{late},{early}", f"{early},{late}"):                  # whatever order they were ticked in
        c = client.get("/api/benchmarks/compare", params={"ids": ids}).json()
        assert c["labels"] == ["WF·u51ord0", "WF·u51ord1"] and [r["id"] for r in c["runs"]] == [early, late]
        assert list(c["stage_matrix"][0]["rates"]) == c["labels"]
    rows = {r["id"]: r for r in client.get("/api/benchmarks").json()}
    assert rows[early]["released_at"] < rows[late]["released_at"]       # the Workflow page sorts its columns with this


# ------------------------------------------------------------------ UI51-3
def test_failure_categories_never_share_a_chinese_label():
    """Tool Usage (film runs) and Tool Calls (workflow stage) both read 工具调用, which drew two identical bars."""
    from backend import domains
    from backend.evaluation import scoring
    zh = dict(re.findall(r'"((?:[^"\\]|\\.)*)":\s*"((?:[^"\\]|\\.)*)"', (ROOT / "frontend/src/lib/zh.ts").read_text(encoding="utf-8")))
    names = {"Unclassified", "Needs review"}
    for v in vars(scoring).values():
        if isinstance(v, dict) and "Tool Usage" in v:
            names |= set(v)
    for p in domains.all_packs():
        names |= {p.stage_name(sid) for sid in p.stage_ids()}
    seen: dict[str, str] = {}
    for n in sorted(names):
        label = zh.get(n, n)
        assert label not in seen, f"{n!r} and {seen.get(label)!r} both translate to {label!r}"
        seen[label] = n
    assert zh["Tool Usage"] != zh["Tool Calls"]


# ------------------------------------------------------------------ UI51-4
def test_workflow_status_shows_the_agent_folder_without_the_host_path(client, agent_copy):
    st = client.get("/api/workflow/status").json()
    assert st["agent_dir"] == str(agent_copy)                       # full path kept for the tooltip only
    assert st["agent_dir_display"] == "agent" and str(Path.home()) not in st["agent_dir_display"]
    assert workflow.display_dir(ROOT.parent / "Video agent") == "../Video agent"
    assert workflow.display_dir(ROOT / "tests" / "fixtures" / "agent") == "tests/fixtures/agent"
    assert workflow.display_dir(Path("/home/someone/projects/deep/Video agent")) == "Video agent"


# ------------------------------------------------------------------ UI51-5
def test_platform_version_is_reported_and_rule_identifiers_are_unchanged(client):
    # v5.1 shipped 5.1.0; the exact current number is pinned by the current release's test (v5.2: test_v52_release_ops.py)
    m = client.get("/api/meta").json()
    assert m["platform_version"] == PLATFORM_VERSION and (m["spec"].startswith("docs/V5.") or m["spec"] == "../V6_Spec.md")
    v = m["versions"]
    assert (v["WORKFLOW_RUBRIC"], v["WORKFLOW_SCORING"], v["SPLIT_POLICY"], v["REVIEW_POLICY"], v["STAGE_SCORING"],
            v["TAXONOMY_VERSION"], v["SCORING_VERSION"], v["SCHEMA_VERSION"]) == \
        ("wf-rubric-v1", "wf-scoring-v1", "split-v2", "review-policy-v2", "stage-scoring-v1", "tax-v1", "scoring-v1",
         "ldps-schema-v3")
    from backend.evaluation import text_judge, workflow_rules
    assert workflow_rules.RULES_VERSION == "wf-rules-v1" and text_judge.version().startswith("text:")
    assert client.get("/openapi.json").json()["info"]["version"] == PLATFORM_VERSION


def test_web_build_ships_the_v51_ui():
    static = ROOT / "web" / "_next" / "static"       # delta-pill is a stylesheet class now, so look in the css as well
    js = "".join(p.read_text(encoding="utf-8", errors="ignore") for pat in ("*.js", "*.css") for p in static.rglob(pat))
    for marker in ("demo-focus", "data-demo-target", "pipe-step", "bench-milestones", "reports-toggle", "agent_dir_display", "delta-pill"):
        assert marker in js, marker
