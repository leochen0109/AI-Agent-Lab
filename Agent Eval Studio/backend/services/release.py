"""Video Agent Workflow Release v1 (spec v4 R2): an offline-seedable, release-tier benchmark dataset.

54 distinct workflow requirements from backend/domains/fixtures/video_release_v1.json (36 skill requests covering the 9
built-in skills, 8 edge cases, 10 multi-turn edits against the embedded base project). Self-contained: it does not read
the video agent's eval/ folder, so it also loads in Docker or CI.

split-v2 assigns whole leakage groups by hashing the requirement id. Release requirements get deterministic ids
(req_vrel_<fixture id>), so every database gets the same dev / val / hidden assignment; the fixture is checked to meet
the hidden gate (>= 10 and >= 15 %) by tests/integration/test_v4_release.py. Import is idempotent."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.ids import sha
from ..models import Dataset, DatasetSample, Requirement, Task
from . import dataset as dssvc, workflow

FIXTURE = Path(__file__).resolve().parents[1] / "domains" / "fixtures" / "video_release_v1.json"
DATASET_NAME = "Video Agent Workflow Release v1"
SOURCE_FILE = "domains/fixtures/video_release_v1.json"
REQ_PREFIX = "req_vrel_"
FX_PREFIX = "rel_"


def load(path: Path = FIXTURE) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def spec_of_item(item: dict, base: dict) -> dict:
    kind = item["kind"]
    spec = {"kind": kind, "fixture_id": FX_PREFIX + item["id"], "prompt": item["prompt"], "skill": item.get("skill") or "",
            "settings": {k: v for k, v in (item.get("settings") or {}).items() if k in ("aspect", "target_duration", "narrative_mode")},
            "expect": item.get("expect") or {}, "turns": item.get("turns") or ([] if kind == "request" else [item["prompt"]])}
    if kind == "edit":
        spec["base"] = base
    return spec


def _digest(spec: dict) -> str:
    return sha(json.dumps({k: spec[k] for k in ("kind", "prompt", "skill", "settings", "expect")}, sort_keys=True,
                          ensure_ascii=False))[:16]


def _requirement(s: Session, item: dict, digest: str) -> Requirement:
    rid = REQ_PREFIX + item["id"]
    req = s.get(Requirement, rid)
    if req is None:
        text = item["prompt"] if item["kind"] == "request" else " / ".join(item.get("turns") or [item["prompt"]])
        req = Requirement(id=rid, text=text, language="zh" if re.search(r"[一-鿿]", text) else "en", source="expert",
                          origin="edge_case" if item.get("category") == "edge_case" else "expert",
                          intent=f"{item['kind']}: {item.get('category')}", scenario=item.get("category") or item["kind"],
                          parsed={"task_kind": "multi_turn_edit" if item["kind"] == "edit" else "single_turn"},
                          missing_info=[], ambiguities=[], parser="manual", parser_version="release-fixture-v1",
                          provenance={"fixture_id": item["id"], "fixture_file": SOURCE_FILE, "fixture_sha": digest},
                          status="published", domain_id="video_agent")
        s.add(req)
        s.flush()
    return req


def import_release(s: Session, path: Path = FIXTURE) -> dict:
    """Create or update the release dataset. Re-importing the same fixture changes nothing."""
    doc = load(path)
    workflow.ensure_agent(s)
    have = {}
    for t in s.scalars(select(Task).where(Task.parent_category == workflow.PARENT).order_by(Task.created_at)):
        fid = workflow.spec_of(t).get("fixture_id") or ""
        if fid.startswith(FX_PREFIX):
            have[fid] = t
    tasks, created = [], 0
    for item in doc["requirements"]:
        spec = spec_of_item(item, doc.get("base") or {})
        digest = _digest(spec)
        t = have.get(spec["fixture_id"])
        if not t or workflow.spec_of(t).get("fixture_sha") != digest:
            req = _requirement(s, item, digest)
            t = workflow._make_task(s, spec, SOURCE_FILE, req=req, source="edge_case" if item.get("category") == "edge_case" else "expert")
            t.generation_method, t.difficulty = "fixture", item.get("difficulty") or t.difficulty
            if item.get("category") == "edge_case":
                t.subcategory = "edge_case"
            created += 1
        tasks.append(t)
    s.flush()
    ds = s.scalar(select(Dataset).where(Dataset.name == DATASET_NAME))
    if not ds:
        ds = dssvc.create_dataset(s, DATASET_NAME, "Release-tier benchmark for the Video Agent workflow (spec v4 R2): 54 distinct "
                                                   "requirements, split-v2 with a hidden test split. Freeze needs human-reviewed "
                                                   "references for every hidden sample and a named approver.",
                                  tier="release", domain_id="video_agent")
    v = dssvc.latest_version(s, ds.id)
    ids = sorted(t.id for t in tasks)
    if not v or sorted(dssvc.tasks_of(s, v.id)[0]) != ids:
        v = dssvc.create_version(s, ds, ids, f"{doc.get('version')} imported {time.strftime('%Y-%m-%d %H:%M')}")
        dssvc.publish(s, v)
    splits: dict[str, int] = {}
    for smp in s.scalars(select(DatasetSample).where(DatasetSample.version_id == v.id)):
        splits[smp.split] = splits.get(smp.split, 0) + 1
    return {"dataset_id": ds.id, "version_id": v.id, "version": v.version, "status": v.status, "tasks": len(tasks),
            "created": created, "splits": splits, "checks": {k: v.checks.get(k) for k in ("ok", "leaking_groups", "duplicates", "groups")},
            "hidden_gate": dssvc.hidden_gate(s, v), "fixture_version": doc.get("version")}
