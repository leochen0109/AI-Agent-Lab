"""Paid WF-LIVE run of the running Video Agent on Release v1 Core-14 (14 dev + val tasks), judge pinned to qwen-max
(the v5.2 baseline's judge), compared task by task with the v5.2 Core-14 slice. Run from `Agent Eval Studio/` with
Studio and the Video Agent running:

    .venv\\Scripts\\python.exe scripts\\run_core14.py [--yes] [--dry-run] [--round N]

Nothing is spent before "yes" (or --yes). The judge selection is restored when the run has finished. Standard library."""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

DATASET_VERSION = "dsv_26120677929b0b"
AGENT_KEY = "wanjing-workflow@current"
JUDGE_MODEL, JUDGE_PROMPT_HASH = "qwen-max", "pdcadd09c"
EST_USD_PER_TASK = (0.125, 0.19)          # same upper-bound figures as verify_wf_live_subset.py ($1.0-1.5 for 8 tasks)


def call(base, method, path, body=None, timeout=60):
    req = urllib.request.Request(base + "/api" + path, data=json.dumps(body).encode() if body is not None else None,
                                 method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--studio", default="http://127.0.0.1:8790")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--round", default="1")
    a = ap.parse_args()
    base = a.studio.rstrip("/")
    for _ in range(60):
        try:
            if call(base, "GET", "/meta", timeout=3)[0] == 200:
                break
        except OSError:
            time.sleep(2)
    st, runs = call(base, "GET", "/benchmarks?domain_id=video_agent")
    core = [r for r in runs if (r.get("config") or {}).get("subset") == "core-14"]
    base_run = next((r for r in core if (r.get("config") or {}).get("derived_from") == "bench_26120661cc81b8"), None)
    if not base_run:
        sys.exit("[stop] no v5.2 Core-14 slice: run scripts/build_core14.py first")
    ids = base_run["config"]["task_ids"]
    st, agents = call(base, "GET", "/agents")
    wf = next((x for x in agents if x.get("id") == "av_wf_live"), {})
    if not wf.get("selectable"):
        sys.exit(f"[stop] WF-LIVE not runnable: {wf.get('health')}")
    tag = (wf.get("health") or {}).get("version_tag")
    st, est = call(base, "POST", "/benchmarks", {"agent": AGENT_KEY, "dataset_version_id": DATASET_VERSION,
                                                  "splits": ["dev", "val"], "task_ids": ids, "text_judge": True})
    e = (est.get("detail") or {}).get("estimate") or {}
    print(f"build {tag}; baseline {base_run['id']} (v5.2 Core-14: {base_run['metrics']['success_rate']}); "
          f"{e.get('samples')} samples, {e.get('new_executions')} new executions; "
          f"est ${EST_USD_PER_TASK[0] * len(ids):.2f}-${EST_USD_PER_TASK[1] * len(ids):.2f}")
    if a.dry_run:
        return
    if not a.yes and input("Type yes to start the paid run: ").strip().lower() != "yes":
        return
    st, models = call(base, "GET", "/models")
    restore = {"text_judge_model": (models.get("selected") or {}).get("text_judge_model")}
    st, m = call(base, "POST", "/models", {"text_judge_model": JUDGE_MODEL})
    if f":{JUDGE_MODEL}:{JUDGE_PROMPT_HASH}" not in m.get("text_judge_version", ""):
        sys.exit(f"[stop] could not pin the judge: {m}")
    try:
        st, r = call(base, "POST", "/benchmarks", {
            "agent": AGENT_KEY, "dataset_version_id": DATASET_VERSION, "splits": ["dev", "val"], "task_ids": ids,
            "text_judge": True, "confirm_real": True, "baseline_run_id": base_run["id"],
            "name": f"WF-LIVE {tag} · Release v1 Core-14 · round {a.round}"})
        if st != 200:
            sys.exit(f"[stop] run did not start ({st}): {r}")
        rid = r["id"]
        print(f"run {rid} started", flush=True)
        t0, last = time.time(), None
        while True:
            st, run = call(base, "GET", f"/benchmarks/{rid}")
            p = run.get("progress") or {}
            if (p.get("done"), run.get("status")) != last:
                print(f"  {run.get('status')}: {p.get('done', 0)}/{p.get('total', '?')} · {int(time.time() - t0)}s", flush=True)
                last = (p.get("done"), run.get("status"))
            if run.get("status") in ("done", "failed", "cancelled"):
                break
            time.sleep(10)
    finally:
        call(base, "POST", "/models", restore)
    m = run.get("metrics") or {}
    print(json.dumps({"run": rid, "status": run.get("status"), "success_rate": m.get("success_rate"),
                      "avg_quality": m.get("avg_quality"), "stage_pass_rate": (m.get("workflow") or {}).get("stage_pass_rate"),
                      "failure_categories": m.get("failure_categories"), "regression_rate": m.get("regression_rate"),
                      "regressed": m.get("regressed_tasks"), "improved": m.get("improved_tasks")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
