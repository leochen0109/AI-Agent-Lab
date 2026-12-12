"""Domain Pack protocol (spec v3 §11.2).

A Domain Pack holds everything domain specific: the ordered workflow stages used for first-failing-stage
attribution, the requirement parser hook, the default taxonomy, the rubric template, the deterministic rules and
the text judge prompt. The platform core (requirements, tasks, executions, annotations, datasets, benchmarks,
improvements) stays domain agnostic and asks the pack."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

# Every core score is about the agent's workflow. Anything judged from rendered media is advisory evidence only.
SCOPE_WORKFLOW = "agent_workflow"
SCOPE_ADVISORY = "advisory_artifact"
# 2026-12-12 (产品优化方案 S7): the evaluation boundary now includes the real film (picture + native sound); rubric-cat-v6 rows
# with this scope carry weight. Older rubrics keep their scopes and meaning.
SCOPE_FILM = "film"
SCOPES = (SCOPE_WORKFLOW, SCOPE_ADVISORY, SCOPE_FILM)

# The four execution sources (spec v3 §4.3, §5.3) and the provenance badge each one shows.
EXECUTION_SOURCES = {"live_workflow": "WORKFLOW", "live_full": "REAL", "mock": "MOCK", "imported_report": "IMPORTED", "local_creation": "LOCAL"}
MEDIA_MODES = ("mock", "real", "none")
COST_STATUSES = ("measured", "estimated", "unknown")
TIERS = ("regression", "release")
EVIDENCE_ROLES = ("workflow_input", "workflow_stage_output", "handoff_deliverable", "demo_media_non_scoring")
TOOL_VALIDATION = ("valid", "invalid_args", "failed", "dropped")
OK_STATUSES = {"done", "ok", "succeeded", "success", ""}


@dataclass(frozen=True)
class StageDefinition:
    id: str
    name: str
    description: str = ""
    weight: float = 10.0          # default rubric weight of this stage's hard rules
    applies_to: tuple = ("single_turn", "multi_turn_edit")

    def to_dict(self) -> dict:
        d = asdict(self)
        d["applies_to"] = list(self.applies_to)
        return d


def issue(stage: str, code: str, where: str, message: str, hard: bool = True) -> dict:
    return {"stage": stage, "code": code, "where": where, "message": message, "hard": hard}


@dataclass
class DomainPack:
    """Base pack. Subclasses override what their domain needs; the defaults are generic and deterministic."""
    id: str
    name: str
    stages: list[StageDefinition]
    version: str
    rules_version: str
    rubric_template_version: str
    description: str = ""
    status: str = "skeleton"                  # "full" = flagship pack, "skeleton" = reference only
    tool_stages: dict = field(default_factory=dict)    # tool name -> stage id

    # ---------------------------------------------------------------- stages
    def stage_ids(self) -> list[str]:
        return [s.id for s in self.stages]

    def stage_name(self, stage_id: str) -> str:
        return next((s.name for s in self.stages if s.id == stage_id), stage_id)

    def stage_for_tool(self, name: str) -> str:
        return self.tool_stages.get(str(name or ""), "")

    def first_failing_stage(self, verdicts: dict) -> str:
        """The earliest stage in workflow order whose verdict is fail (spec v3 §8.2). '' when none failed."""
        for sid in self.stage_ids():
            if (verdicts.get(sid) or {}).get("status") == "fail":
                return sid
        return ""

    # ---------------------------------------------------------------- pipeline hooks
    def parse_requirement(self, text: str) -> dict:
        return {}

    def default_taxonomy(self) -> list[dict]:
        return [{"name": s.name, "stage": s.id} for s in self.stages]

    def build_rubric_criteria(self, task: dict) -> list[dict]:
        kind = (task or {}).get("task_kind") or "single_turn"
        out = []
        for st in self.stages:
            if kind in st.applies_to:
                out.append({"dimension": st.name, "type": "hard", "weight": st.weight, "verification": f"stage:{st.id}",
                            "stage_id": st.id, "evaluation_scope": SCOPE_WORKFLOW, "description": st.description})
        return out

    def evaluate_rules(self, snapshot: dict, task_spec: dict) -> dict:
        """Generic stage rules for a normalised snapshot:
            {"stages": {stage_id: {"status": "done"|"failed"|"skipped", "issues": [...]}}, "tools": [...]}
        Returns {stage_id: {"applies": bool, "issues": [issue, ...]}} like the video pack."""
        stages = (snapshot or {}).get("stages") or {}
        out: dict[str, dict] = {}
        for st in self.stages:
            got = stages.get(st.id)
            if got is None:
                out[st.id] = {"applies": False, "issues": []}
                continue
            issues = [dict(i, stage=st.id) for i in got.get("issues") or []]
            if str(got.get("status") or "").lower() == "failed" and not any(i.get("hard", True) for i in issues):
                issues.append(issue(st.id, "stage_failed", st.id, f"{st.name} did not complete"))
            out[st.id] = {"applies": str(got.get("status") or "") != "skipped", "issues": issues}
        tool_stage = next((sid for sid in self.stage_ids() if "tool" in sid), None)
        if tool_stage:
            bad = [t for t in (snapshot or {}).get("tools") or [] if str(t.get("status") or "").lower() not in OK_STATUSES]
            exp = (task_spec or {}).get("expect") or {}
            used = [t.get("name") for t in (snapshot or {}).get("tools") or []]
            row = out.setdefault(tool_stage, {"applies": True, "issues": []})
            row["applies"] = row["applies"] or bool((snapshot or {}).get("tools"))
            row["issues"] += [issue(tool_stage, "tool_failed", t.get("name") or "?", f"tool {t.get('name')} {t.get('status')}")
                              for t in bad]
            row["issues"] += [issue(tool_stage, "tool_not_called", n, f"expected a call to {n}") for n in exp.get("require") or []
                              if n not in used]
            row["issues"] += [issue(tool_stage, "tool_not_allowed", n, f"{n} must not be called") for n in exp.get("forbid") or []
                              if n in used]
        return out

    def stage_verdicts(self, rule_results: dict) -> dict:
        """{stage_id: {status, hard_issues, soft_issues, repair_used}} from evaluate_rules output."""
        out = {}
        for sid in self.stage_ids():
            r = rule_results.get(sid)
            if r is None:
                continue
            hard = [i for i in r.get("issues") or [] if i.get("hard")]
            out[sid] = {"status": "not_applicable" if not r.get("applies") else ("fail" if hard else "pass"),
                        "hard_issues": len(hard), "soft_issues": len([i for i in r.get("issues") or [] if not i.get("hard")]),
                        "soft_score": None, "repair_used": None}
        return out

    def build_text_judge_prompt(self, snapshot: dict, task_spec: dict) -> tuple[str, str] | None:
        return None

    def describe(self) -> dict:
        return {"id": self.id, "name": self.name, "version": self.version, "status": self.status,
                "description": self.description, "rules_version": self.rules_version,
                "rubric_template_version": self.rubric_template_version,
                "stages": [s.to_dict() for s in self.stages], "tool_stages": dict(self.tool_stages)}


# ---------------------------------------------------------------- provenance helpers shared by services and migrate
FINAL_LABELS = ("Final film", "Subtitles")
MEDIA_KINDS = ("video", "image", "audio", "keyframe", "frame")


def evidence_role(kind: str, label: str) -> str:
    """The final deliverable (film file, subtitles) is checked for structural integrity as the assembly handoff.
    Every other media file is demonstration evidence and is never a score input (spec v3 §2.3)."""
    label = str(label or "")
    if label in FINAL_LABELS or label.startswith("Mock output"):
        return "handoff_deliverable"
    if kind in MEDIA_KINDS:
        return "demo_media_non_scoring"
    return "workflow_stage_output"


def tool_validation(status: str, error: str = "") -> str:
    s = str(status or "").lower()
    if s in OK_STATUSES:
        return "valid"
    if s in ("dropped", "skipped"):
        return "dropped"
    if "argument" in str(error).lower() or "invalid" in str(error).lower() or "参数" in str(error):
        return "invalid_args"
    return "failed"


def source_of(mode: str, origin: str, context: str, cfg: dict) -> tuple[str, str, str]:
    """(execution_source, media_mode, cost_status) from what a run record says about itself."""
    cfg = cfg or {}
    if mode == "mock":
        return "mock", "mock", "measured"          # the simulator costs nothing, by construction
    imported = context == "import" or bool(cfg.get("imported"))
    if origin in ("workflow", "mock") or cfg.get("media") == "mock" or cfg.get("media_mode") == "mock":
        workflow = origin == "workflow" or cfg.get("media") == "mock"
        src = "imported_report" if imported else ("live_workflow" if workflow else "live_full")
        return src, "mock", "unknown" if workflow else "estimated"
    return ("imported_report" if imported else "live_full"), "real", "estimated"


def llm_usage(raw) -> dict:
    """Contract I3: {"calls", "input_tokens", "output_tokens"} (Shared/INTEGRATION_CONTRACT.md §5). Older spellings
    (prompt_tokens / completion_tokens) are accepted. Returns {} when nothing usable was reported."""
    if not isinstance(raw, dict):
        return {}
    out = {"calls": raw.get("calls"),
           "input_tokens": raw.get("input_tokens", raw.get("prompt_tokens")),
           "output_tokens": raw.get("output_tokens", raw.get("completion_tokens"))}
    for k in ("models", "cost_usd"):
        if k in raw:
            out[k] = raw[k]
    out = {k: v for k, v in out.items() if v is not None}
    return out if any(out.values()) else {}


def usage_measured(usage: dict) -> bool:
    """Measured only when the agent counted real tokens or a cost. Zeros mean "not reported" (I3: old projects read as 0)."""
    u = usage or {}
    return bool((u.get("input_tokens") or 0) + (u.get("output_tokens") or 0)) or u.get("cost_usd") is not None
