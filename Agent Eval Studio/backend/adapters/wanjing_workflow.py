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
        if h.get("media_mode") != "mock":
            msg = (f"the video agent reports media mode {h.get('media_mode')!r}: workflow evaluation runs only against "
                   "mock media, so no image or video is ever paid for. Switch the agent to demo/mock media first.")
            res.status, res.error = "failed", {"type": "media_not_mock", "message": msg}
            emit("connect", "error", msg, {})
            return res
        if self.expected_version and h["version_tag"] != self.expected_version:
            msg = f"video agent version changed: expected {self.expected_version}, it now reports {h['version_tag']}"
            res.status, res.error = "failed", {"type": "version_changed", "message": msg}
            emit("connect", "error", msg, {})
            return res
        if spec.get("base"):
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
        res.config["sent_by_platform"] = sent
        harness = str(cfg.get("harness_note") or "")
        if harness:
            res.config["harness_note"] = harness          # part of the config hash, so it versions the runs
        t0 = time.time()
        pid = requests.post(f"{B}/api/projects", json=body, timeout=30).json()["id"]
        self.on_project(pid)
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
        before = None
        p = None
        for i, text in enumerate(turns, 1):
            if i == len(turns) and len(turns) > 1:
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
        res.est_cost_usd = 0.0           # LLM only; the agent does not report its token use over HTTP (spec v2.1 E11)
        return res
