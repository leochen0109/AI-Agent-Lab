"""Unified Agent Adapter interface (spec §5.7)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable


@dataclass
class ExecutionResult:
    status: str                                  # succeeded / failed / timeout / cancelled
    events: list[dict] = field(default_factory=list)       # {stage, kind, message, data}
    tool_calls: list[dict] = field(default_factory=list)   # {name, args, result, status, latency_s}
    artifacts: list[dict] = field(default_factory=list)    # {kind, label, path, meta}
    output: dict = field(default_factory=dict)
    error: dict = field(default_factory=dict)
    latency_s: float = 0.0
    est_cost_usd: float = 0.0
    retry_count: int = 0
    config: dict = field(default_factory=dict)             # what the agent says it ran with
    origin: str = ""                                       # overrides the default origin (e.g. agent in mock media mode)
    token_usage: dict = field(default_factory=dict)        # spec v3: LLM calls / tokens / cost_usd when the agent reports them
    stage_logs: dict = field(default_factory=dict)         # spec v3 §5.2: {stage_id: {initial_output, repair_attempts, ...}} (I1)


Emit = Callable[[str, str, str, dict], None]   # (stage, kind, message, data)


class AgentAdapter:
    """spec v3 §5.1: every agent (video, coding, customer service, data analysis, mock) connects through this."""
    key: str = ""
    domain_id: str = "video_agent"
    mode: str = "mock"                           # "mock" | "workflow" | "real"
    # set by the execution service before run()
    cancelled: Callable[[], bool] = staticmethod(lambda: False)
    on_project: Callable[[str], None] = staticmethod(lambda project_id: None)
    expected_version: str = ""

    def health(self) -> dict:
        return {"ok": True}

    def run(self, task: dict, config: dict, workdir, emit: Emit) -> ExecutionResult:  # pragma: no cover
        raise NotImplementedError
