"""Tells Agent Eval Studio (if it is running) that a project reached a milestone, so what is made here shows up in
Studio's failure analysis and shot spot-check queue. Fire and forget: never slows or breaks a run, silent when Studio
is not there. Studio reads the project from disk by id; only the id and the reason are sent. Off: studio_report=false."""
from __future__ import annotations

import json
import threading
import urllib.request

from . import settings

TRIGGERS = ("film_done", "qa_blocked", "failed", "run_finished")


def _post(url: str, body: dict) -> None:
    try:
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=3).read()
    except Exception:  # noqa: BLE001  (Studio is optional)
        pass


def enabled() -> bool:
    from . import llm
    return llm._override is None and bool(settings.load().get("studio_report", True))


def notify(pid: str, trigger: str, reason: str = "", wait: bool = False) -> threading.Thread | None:
    if not enabled():
        return None
    base = str(settings.load().get("studio_url") or "http://127.0.0.1:8790").rstrip("/")
    t = threading.Thread(target=_post, args=(f"{base}/api/local-creations/report", {"project_id": pid, "trigger": trigger, "reason": reason[:200]}), daemon=True)
    t.start()
    if wait:
        t.join(4)
    return t
