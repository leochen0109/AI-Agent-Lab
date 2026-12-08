"""Live workflow evaluation of the 万镜 Agent over HTTP (spec v2.1 E1 to E5): real LLM, mock media.

Differences from the film adapter (wanjing.py):
- refuses to run unless the agent reports media mode "mock", so it can never start paid image or video calls;
- sends the task text unchanged; skill and settings only when the task states them (recorded in the config);
- a task can have several turns (edit conversations); the project is read before the last turn and after it;
- it never presses "run production" on its own: what the agent does with the request is what is evaluated;
- it keeps the stage outputs (script, anchors, storyboard, prompts, tool calls) instead of downloading media."""
from __future__ import annotations

import time
from pathlib import Path

import requests

from ..core import config
from . import wanjing
from .base import AgentAdapter, ExecutionResult

PREFIX = "wanjing-workflow@"


def live_runnable(h: dict) -> bool:
    """spec v4 R1: a WF-LIVE run can start when the agent is reachable and media will be mock, either globally or per
    project (contract I2). This only decides what the UI offers: run() below still refuses unless one of the two holds,
    and verifies the created project reports media_mode == "mock" before any chat turn is sent."""
    return bool(h.get("ok") and (h.get("media_mode") == "mock" or h.get("supports_project_media_mode")))


def media_scope(h: dict) -> str:
    """"global" (the agent itself is in mock mode), "project" (I2 per-project mock under a global real mode), or ""."""
    if not h.get("ok"):
        return ""
    return "global" if h.get("media_mode") == "mock" else ("project" if h.get("supports_project_media_mode") else "")


class WanjingWorkflowAgent(AgentAdapter):
    mode = "real"

    def health(self) -> dict:
        return wanjing.health()

    def run(self, task: dict, cfg: dict, workdir: Path, emit) -> ExecutionResult:
        from ..services import workflow
        res = ExecutionResult(status="running", origin="workflow")
        spec = task.get("workflow") or {"kind": "request", "prompt": task["prompt"]}
        h = wanjing.health()
        if not h["ok"]:
            res.status, res.error = "failed", {"type": "unavailable", "message": h.get("error", "video agent not reachable")}
            emit("connect", "error", res.error["message"], {})
            return res
        project_mock = media_scope(h) == "project"                     # contract I2: only when the global mode is not mock
        if h.get("media_mode") != "mock" and not project_mock:
            msg = (f"the video agent reports media mode {h.get('media_mode')!r}: workflow evaluation runs only against "
                   "mock media, so no image or video is ever paid for. Switch the agent to demo/mock media first "
                   "(or update it to accept a per-project media mode).")
            res.status, res.error = "failed", {"type": "media_not_mock", "message": msg}
            emit("connect", "error", msg, {})
            return res
        if self.expected_version and h["version_tag"] != self.expected_version:
            msg = f"video agent version changed: expected {self.expected_version}, it now reports {h['version_tag']}"
            res.status, res.error = "failed", {"type": "version_changed", "message": msg}
            emit("connect", "error", msg, {})
            return res
        has_base = isinstance(spec.get("base"), dict) and bool(spec.get("base"))
        if spec.get("base") and not (has_base and h.get("supports_project_seed")):
            msg = ("this edit conversation starts from a prepared project that only the agent's own runner can build "
                   "(python -m app.tools.eval_workflow); import that runner's report instead")
            res.status, res.error = "failed", {"type": "unsupported", "message": msg}
            emit("connect", "error", msg, {})
            return res
        res.config = {"agent_version": h["version"] or {}, "media_mode": h["media_mode"], "text": "real", "media": "mock",
                      "cost_known": False}
        if self.cancelled():
            res.status, res.error = "cancelled", {"type": "cancelled", "message": "cancelled by a user"}
            return res
        B = config.VIDEO_AGENT_URL
        body = {"brief": task["prompt"]}
        sent = []
        if spec.get("skill"):
            body["skill"] = spec["skill"]
            sent.append("skill")
        for k, v in (spec.get("settings") or {}).items():
            if k in ("aspect", "target_duration", "narrative_mode"):
                body[k] = v
                sent.append(k)
        if project_mock:
            body["media_mode"] = "mock"
            sent.append("media_mode")
        if cfg.get("model_override"):                     # contract I6: this project's own text models
            if not h.get("supports_project_models") and not (h.get("version") or {}).get("supports_project_models"):
                res.status, res.error = "failed", {"type": "unsupported", "message": "the video agent cannot set models per project (contract I6)"}
                return res
            body["models"] = dict(cfg["model_override"])
            sent.append("models")
        if has_base:
            body["seed_project"] = spec["base"]
            sent.append("seed_project")
        res.config["sent_by_platform"] = sent
        res.config["media_mode_scope"] = "project" if project_mock else "global"
        harness = str(cfg.get("harness_note") or "")
        if harness:
            res.config["harness_note"] = harness          # part of the config hash, so it versions the runs
        t0 = time.time()
        pid = requests.post(f"{B}/api/projects", json=body, timeout=120).json()["id"]
        self.on_project(pid)
        if project_mock:
            # trust, but verify: the project itself must say mock (or, if it says nothing, the global mode must)
            try:
                p0 = requests.get(f"{B}/api/projects/{pid}", timeout=30).json()
            except (requests.RequestException, ValueError):
                p0 = {}
            eff = p0.get("media_mode") or (p0.get("settings") or {}).get("media_mode")
            if (eff or h.get("media_mode")) != "mock":
                wanjing.cancel_project(pid)
                msg = (f"the project was created with media mode {eff!r} (global {h.get('media_mode')!r}), not mock: "
                       "stopped before any generation")
                res.status, res.error = "failed", {"type": "media_not_mock", "message": msg}
                emit("connect", "error", msg, {})
                return res
        emit("create_project", "step", f"video agent project {pid} (platform sent: {', '.join(sent) or 'text only'})",
             {"project_id": pid})
        timeout = float(cfg.get("timeout_s", 1800))

        def fetch() -> dict:
            r = requests.get(f"{B}/api/projects/{pid}", timeout=60)
            r.raise_for_status()
            return r.json()

        def stop(error: dict) -> None:
            wanjing.cancel_project(pid)
            res.status, res.error = "cancelled" if error["type"] == "cancelled" else "timeout", error
            emit("cancel", "error", error["message"], {})

        def wait() -> dict | None:
            errors = 0
            while True:
                if self.cancelled():
                    stop({"type": "cancelled", "message": "cancelled by a user"})
                    return None
                if time.time() - t0 > timeout:
                    stop({"type": "timeout", "message": f"no answer after {timeout:.0f} s"})
                    return None
                time.sleep(config.REAL_POLL_S)
                try:
                    pj = fetch()
                    errors = 0
                except (requests.RequestException, ValueError):
                    errors += 1
                    if errors >= wanjing.POLL_ERRORS:
                        wanjing.cancel_project(pid)
                        raise
                    continue
                if not pj.get("running"):
                    return pj

        turns = spec.get("turns") or [task["prompt"]]
        before = workflow.snapshot_from_project(fetch(), "request") if has_base else None
        p = None
        for i, text in enumerate(turns, 1):
            if not has_base and i == len(turns) and len(turns) > 1:
                before = workflow.snapshot_from_project(fetch(), "request")
            requests.post(f"{B}/api/projects/{pid}/chat", json={"text": text + (("\n" + harness) if harness else "")},
                          timeout=30).raise_for_status()
            emit("chat", "step", f"turn {i}/{len(turns)} sent", {"live": True})
            p = wait()
            if p is None:
                break
        res.latency_s = round(time.time() - t0, 1)
        p = p or fetch()
        res.events, res.tool_calls = wanjing.trajectory(p)
        kind = spec.get("kind") or ("edit" if before else "request")
        snap = workflow.snapshot_from_project(p, kind)
        if before is not None:
            snap["edit"] = {"before": before}
        if res.status == "running":
            res.status = "succeeded"
        res.output = {"project_id": pid, "workflow": snap, "title": p.get("title")}
        res.config["project_settings"] = p.get("settings") or {}
        res.est_cost_usd = 0.0           # LLM only; unless the agent reports its own usage (I3), the price is unknown
        from ..domains.base import llm_usage, usage_measured
        usage = llm_usage(p.get("llm_usage") or p.get("usage"))       # contract I3
        if usage:
            res.token_usage = usage
            if usage.get("cost_usd") is not None:
                res.est_cost_usd = float(usage["cost_usd"])
            res.config["cost_known"] = usage_measured(usage)
        res.stage_logs, unmapped = fetch_stage_logs(B, pid)     # contract I1
        res.config["stage_logs"] = "provided" if res.stage_logs else "not_provided_by_agent"
        if unmapped:
            res.config["stage_logs_unmapped"] = unmapped
        return res


# Text-stage trace names (contract I1) onto the video pack's workflow stages. storyboard_review is the agent's own
# reviewer pass, not a workflow stage of ours: it is reported as unmapped, never merged into storyboard.
STAGE_ALIASES = {"intake": "intake", "settings": "intake", "script": "script", "anchor": "anchors", "anchors": "anchors",
                 "storyboard": "storyboard", "shots": "storyboard", "prompt": "prompts", "prompts": "prompts",
                 "tool": "tools", "tools": "tools", "edit": "edit", "assembly": "assembly", "film": "assembly"}


def _run_no(key: str) -> int:
    base, _, n = str(key).partition("#")
    return int(n) if n.isdigit() else 1


def traces_to_stage_logs(payload) -> tuple[dict, list]:
    """Contract I1 (Shared/INTEGRATION_CONTRACT.md §5): {"stages": {"storyboard": rec, "storyboard#2": rec, ...}}.
    A stage that ran again is "name#2", "name#3": the last run is the one that stands, and the number of runs is kept.
    A list form and older field spellings are tolerated. Returns (stage_logs, unmapped stage names)."""
    items = payload.get("stages") if isinstance(payload, dict) else payload
    if isinstance(items, dict):
        items = [{**(v if isinstance(v, dict) else {}), "_key": k} for k, v in items.items()]
    out, runs, unmapped = {}, {}, []
    for rec in items or []:
        if not isinstance(rec, dict):
            continue
        key = str(rec.get("_key") or rec.get("stage") or rec.get("name") or "").lower()
        base = key.split("#", 1)[0] or str(rec.get("stage") or "").lower()
        sid = STAGE_ALIASES.get(base)
        if not sid:
            if base not in unmapped:
                unmapped.append(base)
            continue
        n = _run_no(key)
        runs[sid] = runs.get(sid, 0) + 1
        if sid in out and out[sid]["run"] > n:
            continue
        out[sid] = {"run": n, "initial_output": rec.get("initial_output", rec.get("raw_output", rec.get("initial"))),
                    "initial_validation": rec.get("initial_validation") or [],
                    "repair_attempts": rec.get("repair_attempts") or rec.get("repairs") or rec.get("attempts") or [],
                    "final_output": rec.get("final_output", rec.get("final", rec.get("output"))),
                    "final_validation": rec.get("final_validation") or [],
                    "passed_first_try": rec.get("passed_first_try")}
    for sid in out:
        out[sid]["runs"] = runs[sid]
    return out, unmapped


def fetch_stage_logs(base: str, pid: str) -> tuple[dict, list]:
    """GET /api/projects/{pid}/traces when the agent has it; any other answer means "not provided"."""
    try:
        r = requests.get(f"{base}/api/projects/{pid}/traces", timeout=30)
        if r.status_code != 200:
            return {}, []
        return traces_to_stage_logs(r.json())
    except (requests.RequestException, ValueError):
        return {}, []
