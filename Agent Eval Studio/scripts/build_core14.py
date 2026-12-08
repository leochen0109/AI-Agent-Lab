"""Build the Core-14 trend data in a Studio database, offline and at $0 (2026-12-08).

1. v5.2 on Core-14: the 54-task WF-LIVE baseline (bench_26120661cc81b8) re-read on the 14 Core tasks (no execution).
2. Mock V1 / V2 / V3 on Core-14: the deterministic workflow simulator, labelled MOCK everywhere (Mock Demo tab only;
   never in release KPIs or the review queue). The real V1-V3 builds predate the monorepo and were never scored.

Stop Studio first. Usage (from Agent Eval Studio/):  python scripts/build_core14.py [path/to/ldps.db]
Idempotent: an existing slice or mock run on Core-14 is reused."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if len(sys.argv) > 1:
    os.environ["LDPS_DATA_DIR"] = str(Path(sys.argv[1]).resolve().parent)
os.environ.setdefault("LDPS_OFFLINE", "1")
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from backend.core import config  # noqa: E402
from backend.core.db import session  # noqa: E402
from backend.models import AgentVersion, BenchmarkRun  # noqa: E402
from backend.services import benchmark, subsets  # noqa: E402

BASELINE = "bench_26120661cc81b8"
MOCKS = ("av_v1", "av_v2", "av_v3")


def main() -> None:
    assert config.OFFLINE, "run offline: LDPS_OFFLINE=1"
    spec = subsets.SUBSETS[subsets.CORE]
    with session() as s:
        sl = subsets.slice_run(s, BASELINE)
        print(f"v5.2 slice {sl.id}: success {sl.metrics['success_rate']}, quality {sl.metrics['avg_quality']}")
        have = {(r.agent_version_id, (r.config or {}).get("subset")) for r in s.scalars(select(BenchmarkRun))}
        todo = []
        for av_id in MOCKS:
            av = s.get(AgentVersion, av_id)
            if av is None or (av_id, subsets.CORE) in have:
                continue
            run = benchmark.create(s, spec["dataset_version_id"], av_id, splits=["dev", "val"],
                                   name=f"Mock {av.label} · Release v1 {spec['label']} (MOCK simulator)",
                                   config={"task_ids": list(spec["task_ids"]), "subset": subsets.CORE, "pinned": True})
            todo.append(run.id)
    for rid in todo:
        benchmark.start(rid, background=False)
        with session() as s:
            r = s.get(BenchmarkRun, rid)
            print(f"{r.name}: {r.status}, success {(r.metrics or {}).get('success_rate')}")


if __name__ == "__main__":
    main()
