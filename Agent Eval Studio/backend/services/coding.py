"""coding_agent domain (spec v3 Phase 3): agents, domain-scoped taxonomy, tasks and the offline fixture dataset.

The same platform services run every stage: requirement -> taxonomy -> decomposition -> rubric -> execution ->
rules / stage verdicts -> dataset -> benchmark comparison -> improvement. Nothing here is video specific."""
from __future__ import annotations

import json
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import domains
from ..adapters.mock_coding import PROFILES
from ..core.ids import new_id, sha
from ..models import Agent, AgentVersion, Dataset, Task, TaxonomyNode

DOMAIN = "coding_agent"
DATASET_NAME = "Coding Agent fixtures"
AGENT_ID = "agt_mock_coding"


def pack():
    return domains.get(DOMAIN)


def ensure_agents(s: Session) -> None:
    if not s.get(Agent, AGENT_ID):
        s.add(Agent(id=AGENT_ID, name="Mock Coding Agent", kind="mock",
                    description="Deterministic simulated coding agent (spec v3 Phase 3). All outputs are labelled MOCK."))
        s.flush()
    for i, (key, prof) in enumerate(PROFILES.items()):
        avid = f"av_{prof['label'].lower().replace('-', '_')}"
        if not s.get(AgentVersion, avid):
            s.add(AgentVersion(id=avid, agent_id=AGENT_ID, key=key, label=prof["label"], version=key.split("@")[1],
                               kind="mock", domain_id=DOMAIN, profile={"label": prof["label"], "domain": DOMAIN,
                                                                       "summary": prof["summary"]},
                               description=prof["summary"], released_at=time.time() - (2 - i) * 86400 * 7))
    s.flush()


def ensure_taxonomy(s: Session) -> None:
    from ..domains.coding import TAXONOMY
    for i, (parent, zh, kids) in enumerate(TAXONOMY, 1):
        pid = f"tx_code_{i}"
        if not s.get(TaxonomyNode, pid):
            s.add(TaxonomyNode(id=pid, parent_id=None, name=parent, level=1, description=zh, capabilities=[], keywords=[],
                               taxonomy_version="tax-code-v1", domain_id=DOMAIN))
        for j, (name, kws) in enumerate(kids, 1):
            if not s.get(TaxonomyNode, f"{pid}_{j}"):
                s.add(TaxonomyNode(id=f"{pid}_{j}", parent_id=pid, name=name, level=2, capabilities=[name], keywords=kws,
                                   taxonomy_version="tax-code-v1", domain_id=DOMAIN))
    s.flush()


def _node(s: Session, category: str) -> TaxonomyNode | None:
    return s.scalar(select(TaxonomyNode).where(TaxonomyNode.domain_id == DOMAIN, TaxonomyNode.name == category))


def spec_from_text(text: str) -> dict:
    """A coding task typed into the Playground: expectations read from the text (files, tests, constraints)."""
    p = pack().parse_requirement(text)
    files = [f for f in p["files"] if not f.startswith("tests/")] or ["app/main.py"]
    return {"fixture_id": "", "prompt": text, "repo": p["files"],
            "expect": {"files_to_touch": files[:2], "forbidden_files": [], "tests_required": p["tests"] or ["tests/test_main.py"],
                       "constraints": p["constraints"], "require": ["run_tests", "submit_patch"], "forbid": ["git_push"]}}


def make_task(s: Session, spec: dict, category: str | None = None, difficulty: str = "medium", req=None,
              source: str = "expert") -> Task:
    from . import decomposition, requirement as reqsvc, rubric
    ensure_taxonomy(s)
    if req is None:
        req = reqsvc.create_requirement(s, spec["prompt"], source=source, use_llm=False,
                                        provenance={"fixture_id": spec.get("fixture_id"), "domain": DOMAIN})
    req.domain_id = DOMAIN
    req.parsed = {**pack().parse_requirement(spec["prompt"]), "domain": DOMAIN}
    req.missing_info, req.ambiguities = [], []
    category = category or pack().classify(spec["prompt"])
    node = _node(s, category)
    digest = sha(json.dumps(spec, sort_keys=True, ensure_ascii=False))[:16]
    t = Task(id=new_id("task"), requirement_id=req.id, title=f"[code] {spec.get('fixture_id') or 'task'}: {spec['prompt'][:60]}",
             prompt=spec["prompt"], taxonomy_node_id=node.id if node else None, parent_category="Coding", subcategory=category,
             taxonomy_version="tax-code-v1", scenario="coding", required_capabilities=[category], difficulty=difficulty,
             input_requirements={"coding": {**spec, "fixture_sha": digest}, "parsed": req.parsed},
             expected_deliverables={"type": "patch"}, constraints={"constraints": spec["expect"].get("constraints") or []},
             source=source, origin="expert" if source == "expert" else source,
             generation_method="fixture" if spec.get("fixture_id") else "manual",
             fingerprint=reqsvc.fingerprint(f"code|{spec.get('fixture_id') or spec['prompt']}|{digest}"),
             group_key=sha(f"code|{spec.get('fixture_id') or req.id}")[:32], domain_id=DOMAIN, task_kind="single_turn")
    s.add(t)
    s.flush()
    decomposition.decompose(s, t)
    rubric.generate(s, t)
    return t


def import_fixtures(s: Session) -> dict:
    """The fixture tasks become one regression dataset (visible, unfrozen), domain coding_agent. Idempotent."""
    from . import dataset as dssvc
    ensure_agents(s)
    ensure_taxonomy(s)
    have = {}
    for t in s.scalars(select(Task).where(Task.domain_id == DOMAIN).order_by(Task.created_at)):
        fid = ((t.input_requirements or {}).get("coding") or {}).get("fixture_id")
        if fid:
            have[fid] = t
    tasks, created = [], 0
    for fx in pack().fixtures():
        spec = {"fixture_id": fx["id"], "prompt": fx["prompt"], "repo": fx["repo"], "expect": fx["expect"]}
        digest = sha(json.dumps(spec, sort_keys=True, ensure_ascii=False))[:16]
        t = have.get(fx["id"])
        if not t or ((t.input_requirements or {}).get("coding") or {}).get("fixture_sha") != digest:
            t = make_task(s, spec, fx["category"], fx["difficulty"])
            created += 1
        tasks.append(t)
    ds = s.scalar(select(Dataset).where(Dataset.name == DATASET_NAME))
    if not ds:
        ds = dssvc.create_dataset(s, DATASET_NAME, "Coding Agent reference fixtures (spec v3 Phase 3): 5 tasks, all visible, "
                                                   "never frozen. Offline proof that the pipeline is domain agnostic.",
                                  tier="regression", domain_id=DOMAIN)
    v = dssvc.latest_version(s, ds.id)
    ids = sorted(t.id for t in tasks)
    if not v or sorted(dssvc.tasks_of(s, v.id)[0]) != ids:
        v = dssvc.create_version(s, ds, ids, f"coding fixtures {time.strftime('%Y-%m-%d %H:%M')}", force_split="dev")
        dssvc.publish(s, v)
    return {"dataset_id": ds.id, "version_id": v.id, "version": v.version, "tasks": len(tasks), "created": created}
