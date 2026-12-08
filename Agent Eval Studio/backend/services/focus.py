"""Default focus of the Studio UI (2026-12-08 cleanup): the active frozen release, readable release names, legacy V4.

Read-only and display-only. Nothing is deleted, re-scored or renamed in the database: agent version keys and labels stay
the identity that every score pins, and this module only adds
- a human-readable name per agent version ("Video Agent v5.2") with the exact label and version kept as a subtitle /
  tooltip ("WF·c392dc · 0.1.0+6fa2d4d2"), and
- which runs, datasets, executions and review items are legacy, so the UI can open on the active release and keep
  everything else behind a collapsed "Legacy V4" toggle.

The active release is the most recently frozen release-tier dataset version of the Video Agent domain. Without one
(a fresh or seeded database) nothing is legacy and every view behaves exactly as before."""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import domains
from ..models import (AgentVersion, BenchmarkRun, Dataset, DatasetSample, DatasetVersion, Execution, ReviewItem, Task)

# Release names of the real agent builds, by agent version key. Display only; add a line when a new build ships
# (or put "display_label" into that agent version's profile, which wins over this table).
RELEASE_NAMES = {
    "wanjing-workflow@0.1.0+c392dcc7": "Video Agent v5.2",
    "wanjing-workflow@5.3.0+c0fd59bc": "Video Agent v5.3",      # f704539, accepted on Core-14 (bench_2612081eb2279d)
    "wanjing-workflow@0.1.0+6fa2d4d2": "Video Agent v5.2 · build 6fa2d4",
    "wanjing-workflow@0.1.0+6063b6b3": "Video Agent v5.2 · build 6063b6",
    "wanjing-workflow@0.1.0+b0fa71fa": "Video Agent V4 · live build",
}
# Reports the video agent wrote itself and Studio imported (the V4 fixture milestones).
REPORT_NAMES = {
    "baseline": "Video Agent V4 · baseline", "v4_run1": "Video Agent V4 · run 1", "v4_run2": "Video Agent V4 · run 2",
    "v4_release": "Video Agent V4 · release", "v4_final_polish": "Video Agent V4 · final polish", "v5_0": "Video Agent v5.0",
}
# Builds that ran on Release v1 tasks but are not the release under evaluation (hidden-reference preparation reruns):
# kept in full, shown under Legacy.
LEGACY_KEYS = {"wanjing-workflow@0.1.0+6fa2d4d2", "wanjing-workflow@0.1.0+6063b6b3", "wanjing-workflow@0.1.0+b0fa71fa"}


def display_label(av: AgentVersion | None) -> str:
    if av is None:
        return "?"
    prof = av.profile or {}
    if prof.get("display_label"):
        return str(prof["display_label"])
    if "#" in (av.key or "") and prof.get("model_override"):       # a model-evaluation variant of one build
        base = AgentVersion(key=av.key.split("#", 1)[0], label=av.label, version=av.version, kind=av.kind,
                            profile={k: v for k, v in prof.items() if k != "model_override"})
        return f"{display_label(base)} · {'/'.join(prof['model_override'].values())}"
    if av.key in RELEASE_NAMES:
        return RELEASE_NAMES[av.key]
    rep = prof.get("imported_report")
    if rep and rep in REPORT_NAMES:
        return REPORT_NAMES[rep]
    # any other live workflow build that reports a release number: "Video Agent v5.3 · build 0b9716" (the accepted build
    # of a release gets its plain name in RELEASE_NAMES)
    app = str(((prof.get("version") or {}).get("app_version")) or "")
    if prof.get("eval_mode") == "workflow" and app and app != "0.1.0" and "+" in (av.key or ""):
        mm = ".".join(app.split(".")[:2])
        return f"Video Agent v{mm} · build {av.key.split('+')[-1][:6]}"
    return av.label


def subtitle(av: AgentVersion) -> str:
    """The exact identity under the readable name: the label and the build part of the key (0.1.0+c392dcc7,
    report:v4_run1), which is what every score pins."""
    build = (av.key or "").split("@", 1)[-1]
    return av.label if not build or build == av.label else f"{av.label} · {build}"


def run_display_name(run, av: AgentVersion | None, dataset: str = "", subset: str | None = None) -> str:
    """A run as people say it: "Video Agent v5.3 · Release v1 · Core-14". The stored name (with build hashes and
    round numbers) stays in the tooltip and on the run's page."""
    where = " · ".join(x for x in (dataset.replace("Video Agent Workflow ", ""), subset) if x)
    return f"{display_label(av)} · {where}" if where else display_label(av)


def _legacy_av(av: AgentVersion) -> bool:
    prof = av.profile or {}
    if (av.domain_id or domains.DEFAULT_DOMAIN) != domains.DEFAULT_DOMAIN:
        return False
    return av.key in LEGACY_KEYS or bool(prof.get("imported_report")) or (av.kind == "real" and prof.get("eval_mode") != "workflow")


def active_release(s: Session, domain_id: str = domains.DEFAULT_DOMAIN) -> DatasetVersion | None:
    rows = s.execute(select(DatasetVersion, Dataset).join(Dataset, Dataset.id == DatasetVersion.dataset_id)
                     .where(DatasetVersion.status == "frozen", Dataset.dataset_tier == "release")).all()
    rows = [(v, d) for v, d in rows if (d.domain_id or domains.DEFAULT_DOMAIN) == domain_id]
    return max(rows, key=lambda vd: (vd[0].frozen_at or 0, vd[0].created_at))[0] if rows else None


@dataclass
class Scope:
    release: DatasetVersion | None = None
    release_dataset: Dataset | None = None
    release_task_ids: set = field(default_factory=set)
    legacy_av_ids: set = field(default_factory=set)
    legacy_dataset_ids: set = field(default_factory=set)
    legacy_version_ids: set = field(default_factory=set)
    legacy_task_ids: set = field(default_factory=set)

    @property
    def active(self) -> bool:
        return self.release is not None

    def execution_legacy(self, e: Execution) -> bool:
        # a Mock V1-V3 simulator run on release tasks is trend context only (Mock tab), never a release KPI or review
        return self.active and (e.agent_version_id in self.legacy_av_ids or e.task_id in self.legacy_task_ids
                                or (e.mode == "mock" and e.task_id in self.release_task_ids))

    def run_legacy(self, r: BenchmarkRun) -> bool:
        return self.active and (r.dataset_version_id in self.legacy_version_ids or r.agent_version_id in self.legacy_av_ids)


def scope(s: Session) -> Scope:
    rel = active_release(s)
    if rel is None:
        return Scope()
    video = domains.DEFAULT_DOMAIN
    sc = Scope(release=rel, release_dataset=s.get(Dataset, rel.dataset_id))
    sc.release_task_ids = set(s.scalars(select(DatasetSample.task_id).where(DatasetSample.version_id == rel.id)))
    sc.legacy_av_ids = {a.id for a in s.scalars(select(AgentVersion)) if _legacy_av(a)}
    sc.legacy_dataset_ids = {d.id for d in s.scalars(select(Dataset))
                             if (d.domain_id or video) == video and d.id != rel.dataset_id}
    sc.legacy_version_ids = set(s.scalars(select(DatasetVersion.id).where(DatasetVersion.dataset_id.in_(sc.legacy_dataset_ids)))) \
        if sc.legacy_dataset_ids else set()
    sc.legacy_task_ids = {t.id for t in s.scalars(select(Task)) if (t.domain_id or video) == video and t.id not in sc.release_task_ids}
    return sc


def info(s: Session) -> dict:
    """GET /api/focus: what the UI opens on, the readable name of every agent version, and what is legacy."""
    sc = scope(s)
    avs = list(s.scalars(select(AgentVersion)))
    names = {a.label: {"display": display_label(a), "subtitle": subtitle(a), "key": a.key, "legacy": a.id in sc.legacy_av_ids}
             for a in avs}
    out = {"release": None, "names": names,
           "legacy": {"dataset_ids": sorted(sc.legacy_dataset_ids), "agent_labels": sorted(a.label for a in avs if a.id in sc.legacy_av_ids)}}
    if sc.active:
        rel, ds = sc.release, sc.release_dataset
        runs = [r for r in s.scalars(select(BenchmarkRun).where(BenchmarkRun.dataset_version_id == rel.id).order_by(BenchmarkRun.created_at))
                if r.status == "done"]
        out["release"] = {"version_id": rel.id, "dataset_id": rel.dataset_id, "name": ds.name if ds else "", "version": rel.version,
                          "label": f"Release v{rel.version}", "status": rel.status, "sample_count": rel.sample_count,
                          "frozen_by": rel.frozen_by, "frozen_at": rel.frozen_at,
                          **{k: v for k, v in _readiness(s, rel).items() if k in ("hidden_reviewed", "hidden_total")},
                          "baseline_run_id": next((r.id for r in runs if len(_task_ids(s, r)) == rel.sample_count), runs[0].id if runs else None)}
        legacy_runs = [r.id for r in s.scalars(select(BenchmarkRun)) if sc.run_legacy(r)]
        out["legacy"]["run_ids"] = sorted(legacy_runs)
        out["legacy"]["open_reviews"] = sum(1 for it in s.scalars(select(ReviewItem).where(ReviewItem.status == "open"))
                                            if (e := s.get(Execution, it.execution_id)) and sc.execution_legacy(e))
    return out


def _readiness(s: Session, rel: DatasetVersion) -> dict:
    from . import dataset as dssvc
    try:
        return dssvc.freeze_readiness(s, rel) or {}
    except Exception:  # noqa: BLE001  (display only)
        return {}


def _task_ids(s: Session, r: BenchmarkRun) -> set:
    from ..models import EvaluationResult
    return set(s.scalars(select(EvaluationResult.task_id).where(EvaluationResult.benchmark_run_id == r.id)))


__all__ = ["display_label", "subtitle", "active_release", "scope", "info", "Scope", "RELEASE_NAMES", "REPORT_NAMES", "LEGACY_KEYS"]
