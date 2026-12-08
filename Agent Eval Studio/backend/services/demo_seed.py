"""Demo-ready presets (2026-12-08). Idempotent; never calls a paid model; touches nothing that exists (additive rows only).
  1. data labeling: AI pre-labels adopted automatically, source "demo-seed" (labeling.seed_demo)
  2. improvement loop: iteration 2 (the v5.3 engineering iteration) under the existing cycle; imp_2612072e03dea0 is untouched
  3. model evaluation: one local-mode evaluation (qwen4-max real slice + simulated qwen-max / qwen3.8-flash)
Run:  python -m backend.services.demo_seed   (uses LDPS_DATA_DIR)"""
from __future__ import annotations

from sqlalchemy import select

from ..core.db import session
from ..core.ids import new_id
from ..models import BenchmarkRun, ImprovementRecord, ModelEval
from . import analysis, labeling, model_eval, omni_eval

CYCLE = "cyc_261207d3ee4e76"
ITER1 = "imp_2612072e03dea0"
V52_RUN, V53_RUN = "bench_261208d0afe1e9", "bench_2612081eb2279d"      # Core-14: v5.2 (sliced) and v5.3 round 2


def improvement_iter2(s) -> dict:
    if s.scalar(select(ImprovementRecord.id).where(ImprovementRecord.proposed_by == "engineering")
                .where(ImprovementRecord.evidence["iteration"].as_integer() == 2).limit(1)):
        return {"added": 0}
    prev, a, b = s.get(ImprovementRecord, ITER1), s.get(BenchmarkRun, V52_RUN), s.get(BenchmarkRun, V53_RUN)
    if not (prev and a and b and b.status == "done"):
        return {"added": 0, "reason": "v5.3 evidence is not in this database"}
    rec = ImprovementRecord(
        id=new_id("imp"), title="v5.3 · engineering iteration (Core-14 +21.4%, 0 regressions)",
        problem="Iteration 1 was an 8-task exploration (small sample) and looked worse on the full set; v5.3 is the engineering "
                "iteration that fixed the regressions it exposed.",
        evidence={"cycle_id": CYCLE, "iteration": 2, "parent_improvement_id": ITER1, "baseline_run_id": prev.before_run_id,
                  "reference_run_id": V52_RUN, "agent_kind": "workflow", "small_sample": False,
                  "note": "engineering iteration by a person, not the auto-improver; compared with v5.2 on the same Core-14 tasks"},
        proposal="v5.3 (WF·c0fd59): the fixes from the debug rounds, verified on Core-14 against v5.2.",
        proposed_by="engineering", status="promoted", before_agent_version=a.config.get("agent_key", "") or "v5.2",
        before_run_id=V52_RUN, decided_by="Leo")
    s.add(rec)
    s.flush()
    analysis.verify(s, rec, V53_RUN, "Leo")
    rec.status = "promoted"
    s.flush()
    return {"added": 1, "gate": rec.outcome.get("gate")}


def model_eval_preset(s) -> dict:
    if s.scalar(select(ModelEval.id).where(ModelEval.estimate["mode"].as_string() == "local").limit(1)):
        return {"added": 0}
    me = model_eval.create_local(s, ["qwen4-max", "qwen-max", "qwen3.8-flash"], "core-5", "Core-5 · local mode demo")
    return {"added": 1, "id": me.id}


def omni_preset(s) -> dict:
    if s.scalar(select(ModelEval.id).where(ModelEval.role == "omni").limit(1)):
        return {"added": 0}
    me = omni_eval.create(s, list(omni_eval.OMNI_MODELS), "local", "Omni-5 · local mode demo")
    return {"added": 1, "id": me.id}


def apply() -> dict:
    out = {}
    with session() as s:
        out["labeling"] = labeling.seed_demo(s)
        out["improvement"] = improvement_iter2(s)
        me = model_eval_preset(s)
        out["model_eval"] = me
        om = omni_preset(s)
        out["omni"] = om
    if me.get("id"):
        model_eval.run_local(me["id"])
    if om.get("id"):
        omni_eval.run_local(om["id"])
    return out


if __name__ == "__main__":
    from ..core.db import init_db
    init_db()
    print(apply())
