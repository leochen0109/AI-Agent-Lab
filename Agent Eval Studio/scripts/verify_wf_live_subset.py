"""Paid WF-LIVE verification run: 8 Release v1 tasks (5 failed dev + 3 val) against the running Video Agent, scored
with the text judge pinned to qwen-max (same judge as the v5.2 54-task baseline), then linked to the Stage 8
improvement record as its verification run.

Run it from `Agent Eval Studio/` while Studio (start.bat) and the Video Agent are running:

    .venv\\Scripts\\python.exe scripts\\verify_wf_live_subset.py          (Windows)
    python scripts/verify_wf_live_subset.py                                (macOS / Linux)

Options: --yes skips the confirmation prompt, --dry-run only checks and prints the estimate (no paid call),
--studio http://127.0.0.1:8790 changes the Studio URL, --reviewer NAME is recorded as the verifier.

Safety: nothing is spent before you type "yes". The judge model selection is restored afterwards (only once the run has
finished, so the judge never changes mid-run). WF-LIVE itself refuses to run unless the agent reports mock media.
Standard library only."""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

# ---- what is verified (ids from snapshots/ldps_v53_realdata.db.gz) ------------------------------------------------
DATASET_VERSION = "dsv_26120677929b0b"            # Video Agent Workflow Release v1 (54 tasks)
BASELINE_RUN = "bench_26120661cc81b8"             # WF-LIVE v5.2 · Release v1 (54 tasks), judge text:qwen-max:pdcadd09c
IMPROVEMENT = "imp_2612072e03dea0"                # Stage 8 proposed_patch on that run (storyboard crowded + total_off)
AGENT_KEY = "wanjing-workflow@current"            # WF-LIVE: the Video Agent build that is running now
JUDGE_MODEL = "qwen-max"
JUDGE_PROMPT_HASH = "pdcadd09c"
TASKS = {                                         # task id: (split, outcome in the baseline run)
    "task_261206c44f271e": ("dev", "Storyboard fail, 0.684"),
    "task_2612064457c662": ("dev", "Storyboard fail, 0.724"),
    "task_26120662400794": ("dev", "Storyboard fail, 0.769"),
    "task_2612068d031a94": ("dev", "Storyboard fail, 0.769"),
    "task_261206bb857177": ("dev", "Storyboard fail, 0.769"),
    "task_2612060f3ca6a4": ("val", "Storyboard fail, 0.900"),
    "task_261206c95a9a4e": ("val", "Storyboard fail, 0.842"),
    "task_26120602784faf": ("val", "pass, 0.968 (regression guard)"),
}
# Budget figures shown before confirming (the v5.2 run measured about 12 model calls, 30k input and 10k output tokens
# per task and a median of 158 s per task; the USD figure is an upper-bound estimate, not a published price)
EST_USD = (1.0, 1.5)
EST_MIN = (21, 35)


def call(base: str, method: str, path: str, body: dict | None = None, timeout: float = 60) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + "/api" + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


def fail(msg: str) -> None:
    print(f"\n[stop] {msg}")
    sys.exit(1)


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--studio", default="http://127.0.0.1:8790")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--reviewer", default="Leo")
    a = ap.parse_args()
    base = a.studio.rstrip("/")

    print("== 1/5 Preflight")
    try:
        st, meta = call(base, "GET", "/meta", timeout=5)
    except OSError:
        fail(f"Studio is not reachable at {base}. Start it with start.bat first.")
    print(f"   Studio {meta.get('platform_version')} at {base}")
    st, dv = call(base, "GET", f"/dataset-versions/{DATASET_VERSION}")
    if st != 200:
        fail("Release v1 is not in this database. Stop Studio, restore snapshots/ldps_v53_realdata.db.gz "
             "(one-line command in snapshots/README.md; back up data/ldps.db first), start Studio and run this again.")
    st, imp = call(base, "GET", "/improvements")
    rec = next((r for r in imp if r.get("id") == IMPROVEMENT), None) if isinstance(imp, list) else None
    if not rec:
        fail(f"Improvement {IMPROVEMENT} not found: restore snapshots/ldps_v53_realdata.db.gz first.")
    if rec.get("after_run_id"):
        print(f"   note: {IMPROVEMENT} already has a verification run ({rec['after_run_id']}); a new one replaces the link.")
    st, agents = call(base, "GET", "/agents")
    wf = next((x for x in agents if x.get("id") == "av_wf_live"), None) if isinstance(agents, list) else None
    if not wf or not wf.get("selectable"):
        h = (wf or {}).get("health") or {}
        fail("WF-LIVE is not runnable: the Video Agent must be running and able to mock media per project "
             f"(health: ok={h.get('ok')}, media_mode={h.get('media_mode')}). Start it (Video agent/start.bat).")
    st, models = call(base, "GET", "/models")
    before_sel = models.get("selected", {}) or {}
    print(f"   Video Agent reachable; current text judge: {models['active'].get('text_judge_model')}")

    print("\n== 2/5 Plan")
    for t, (sp, was) in TASKS.items():
        print(f"   {sp:<4} {t}   baseline: {was}")
    st, est = call(base, "POST", "/benchmarks", {"agent": AGENT_KEY, "dataset_version_id": DATASET_VERSION,
                                                  "splits": ["dev", "val"], "task_ids": list(TASKS), "text_judge": True})
    if st != 400 or "estimate" not in (est.get("detail") or {}):
        fail(f"unexpected answer to the estimate request ({st}): {est}")
    e = est["detail"]["estimate"]
    print(f"   Studio estimate: {e['samples']} samples, {e['new_executions']} new executions, text judge: {e['text_judge']}")
    print(f"   Budget: about ${EST_USD[0]:.1f} to ${EST_USD[1]:.1f} (upper-bound estimate), {EST_MIN[0]} to {EST_MIN[1]} minutes")
    print(f"   Judge pinned to {JUDGE_MODEL} (version text:{JUDGE_MODEL}:{JUDGE_PROMPT_HASH}); SUT: the running Video Agent build")
    if e["samples"] != len(TASKS):
        fail(f"expected {len(TASKS)} samples, Studio counted {e['samples']}")
    if e["new_executions"] < len(TASKS):
        print(f"   note: {len(TASKS) - e['new_executions']} task(s) were already run by this exact agent build and will be "
              "reused at no cost. To verify a change, restart the Video Agent with the patched code so it reports a new version.")
    if a.dry_run:
        print("\n[dry run] no paid call made.")
        return
    if not a.yes and input("\nType yes to start the paid run: ").strip().lower() != "yes":
        print("Cancelled, nothing was spent.")
        return

    print("\n== 3/5 Pin the judge and start")
    st, m = call(base, "POST", "/models", {"text_judge_model": JUDGE_MODEL})
    if st != 200 or not m.get("text_judge_version", "").endswith(JUDGE_PROMPT_HASH) or f":{JUDGE_MODEL}:" not in m["text_judge_version"]:
        fail(f"could not pin the text judge ({st}): {m}")
    restore = {"text_judge_model": before_sel.get("text_judge_model")}  # None = back to the .env default
    rid = None
    try:
        st, r = call(base, "POST", "/benchmarks", {
            "agent": AGENT_KEY, "dataset_version_id": DATASET_VERSION, "splits": ["dev", "val"], "task_ids": list(TASKS),
            "text_judge": True, "confirm_real": True, "baseline_run_id": BASELINE_RUN,
            "name": f"WF-LIVE verify {IMPROVEMENT[-6:]} · Release v1 (8 tasks: 5 dev failed + 3 val)"})
        if st != 200:
            fail(f"the run did not start ({st}): {r}")
        rid = r["id"]
        print(f"   run {rid} started; open {base}/benchmarks/?id={rid}")

        print("\n== 4/5 Running (Ctrl+C stops waiting; the run keeps going in Studio)")
        t0, last = time.time(), None
        while True:
            st, run = call(base, "GET", f"/benchmarks/{rid}")
            p = run.get("progress") or {}
            line = f"   {run.get('status')}: {p.get('done', 0)}/{p.get('total', '?')} · {int(time.time() - t0)}s"
            if line.split(" · ")[0] != last:
                print(line, flush=True)
                last = line.split(" · ")[0]
            if run.get("status") in ("done", "failed", "cancelled"):
                break
            time.sleep(10)
    except KeyboardInterrupt:
        print(f"\nStopped waiting. The run continues in Studio; the judge stays pinned to {JUDGE_MODEL} until it ends.\n"
              f"Afterwards: link it with this script's step 5 by hand: PATCH /api/improvements/{IMPROVEMENT} "
              f"{{\"after_run_id\": \"{rid}\"}}, and reset the judge on the Improvements page.")
        return
    finally:
        done = rid is None
        if rid:
            st, run_now = call(base, "GET", f"/benchmarks/{rid}")
            done = run_now.get("status") in ("done", "failed", "cancelled")
        if done:
            call(base, "POST", "/models", restore)
            print(f"   text judge selection restored ({restore['text_judge_model'] or 'default'})")

    if run.get("status") != "done":
        fail(f"run ended {run.get('status')}: {(run.get('metrics') or {}).get('error')}. "
             f"Resume it from {base}/benchmarks/?id={rid} (only missing samples run again).")
    jv = run.get("judge_version", "")
    if f"text:{JUDGE_MODEL}:{JUDGE_PROMPT_HASH}" not in jv:
        print(f"   warning: judge version is {jv}, not text:{JUDGE_MODEL}:{JUDGE_PROMPT_HASH}")

    print("\n== 5/5 Link to Stage 8 as the verification run")
    st, out = call(base, "PATCH", f"/improvements/{IMPROVEMENT}", {"after_run_id": rid, "decided_by": a.reviewer})
    if st != 200:
        fail(f"linking failed ({st}): {out}")
    o = out.get("outcome") or {}
    same = o.get("same_tasks") or {}
    m = run.get("metrics") or {}
    print(f"   {IMPROVEMENT}: status {out.get('status')}, gate {o.get('gate')}")
    print(f"   same {same.get('tasks')} tasks: success {same.get('success_before')} -> {same.get('success_after')}")
    print(f"   fixed {len(o.get('fixed_tasks', []))} · newly regressed {len(o.get('newly_regressed_tasks', []))} · "
          f"still failing {len(o.get('persistent_failures', []))}")
    print(f"   measured cost: {m.get('cost_per_task_usd')} USD per task · judge {jv}")
    print(f"\nCompare: {base}/benchmarks/?ids={BASELINE_RUN},{rid}\nStage 8: {base}/improvements/?tab=records")
    print("Then export a fresh snapshot (snapshots/README.md) if you want this run in git.")


if __name__ == "__main__":
    main()
