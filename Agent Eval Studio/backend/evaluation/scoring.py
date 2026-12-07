"""scoring-v1 (spec §5.5), failure taxonomy (Module 5) and review-policy-v1 (spec §5.8). Pure functions."""
from __future__ import annotations

from ..core.ids import bucket

SUCCESS_THRESHOLD = 0.70
NA_LIMIT = 0.30
LOW_CONF = 0.70
CONFLICT = 0.5

FAILURE_TAXONOMY = {
    "Intent Understanding": "未理解用户目标",
    "Planning": "任务拆解或执行计划错误",
    "Tool Usage": "工具调用失败",
    "Execution": "执行中断、异常或超时",
    "Quality": "最终视频质量不达标",
    "Constraint Violation": "时长、比例等要求不满足",
    "Delivery": "文件损坏、保存或交付失败",
    # workflow evaluation (spec v2.1 §4.4): the first stage that did not hold
    "Intake": "需求、skill 或设置没有带进项目，或该提问时没有提问",
    "Script": "剧本结构或长度不对",
    "Anchors": "缺少锚点，或参考与镜头冲突",
    "Storyboard": "分镜取值、时长、说话人或引用不对，或镜头过于拥挤",
    "Prompts": "提示词缺失、照搬动作、首帧不是起始状态或引用不对",
    "Tool Calls": "工具调用失败、该调用的没调用或不该调用的调用了",
    "Assembly": "成片与当前分镜或台词不一致",
    "Edit Consistency": "修改后受影响的内容没有重做或标记过期",
}

# canonical order (spec v3 §8.2); edit and assembly never apply to the same task, so their relative order is moot
WF_ORDER = ["intake", "script", "anchors", "storyboard", "prompts", "tools", "edit", "assembly"]
WF_NAMES = {"intake": "Intake", "script": "Script", "anchors": "Anchors", "storyboard": "Storyboard", "prompts": "Prompts",
            "tools": "Tool Calls", "assembly": "Assembly", "edit": "Edit Consistency"}


def is_workflow(rows: list[dict]) -> bool:
    """Workflow scoring (wf-scoring-v1 / stage-scoring-v1): video wf:<stage> rows or any Domain Pack stage:<id> rows."""
    return any(str(r.get("verification", "")).startswith(("wf:", "stage:")) for r in rows)


def _stage(r: dict) -> str:
    return str(r.get("verification", "")).split(":", 1)[-1]


def workflow_score(rows: list[dict], exec_status: str) -> dict:
    """wf-scoring-v1: success = the run finished, every applicable hard stage passed and (for requests) the text
    judge score >= its threshold. A stage that does not apply is N/A and ignored. Text judge not run: needs_review."""
    hard = [r for r in rows if r["type"] == "hard" and not r["na"]]
    hard_pass = all(r["passed"] for r in hard)
    sem = next((r for r in rows if _stage(r) == "semantic"), None)
    applicable = [r for r in rows if not r["na"] and r["weight"] > 0]
    wsum = sum(r["weight"] for r in applicable)
    weighted = sum(r["weight"] * r["score"] for r in applicable) / wsum if wsum else 0.0
    sem_na = bool(sem and sem["na"] and sem.get("evidence") == "不适用")
    pending = bool(sem and sem["na"] and not sem_na)
    success = exec_status == "succeeded" and hard_pass and (sem is None or sem_na or (not sem["na"] and sem["passed"]))
    verdict = "pass" if success else "fail"
    if exec_status == "succeeded" and hard_pass and pending:
        verdict = "needs_review"
    conf = min([r["confidence"] for r in applicable], default=1.0)
    return {"weighted_score": round(weighted, 4), "hard_pass": hard_pass, "success": success, "verdict": verdict,
            "na_weight": 0.0, "confidence": round(conf, 3), "text_judge_pending": pending}


def workflow_failure(rows: list[dict], exec_status: str, error: dict) -> tuple[str, str]:
    if exec_status != "succeeded":
        return classify_failure([], exec_status, error, None)
    if any(str(r.get("verification", "")).startswith("stage:") for r in rows):
        # Domain Pack rubric: rows are written in the pack's stage order, so the first failed hard row is the first stage
        for r in rows:
            if r["type"] == "hard" and r["passed"] is False:
                return r["dimension"], str(r.get("evidence", ""))[:600]
        return "", ""
    by = {_stage(r): r for r in rows}
    for st in WF_ORDER:
        r = by.get(st)
        if r and r["type"] == "hard" and r["passed"] is False:
            return WF_NAMES[st], str(r.get("evidence", ""))[:600]
    sem = by.get("semantic")
    if sem and sem["passed"] is False:
        counts: dict[str, int] = {}
        for stage, _msg in sem.get("problems") or []:
            counts[stage] = counts.get(stage, 0) + 1
        first = min(counts, key=lambda k: (-counts[k], WF_ORDER.index(k))) if counts else "storyboard"
        return WF_NAMES[first], str(sem.get("evidence", ""))[:600]
    return "", ""


def core(rows: list[dict]) -> list[dict]:
    """Rows that may count toward the agent's core score. advisory_artifact rows never do (spec v3 §3 Stage 3)."""
    return [r for r in rows if not r.get("advisory")]


def merge(criteria: list[dict], judged: list[list[dict]]) -> tuple[list[dict], list[dict]]:
    """Combine judges per criterion. Primary = first non-advisory judge with a non-N/A score.
    A judge result marked advisory (the VLM reading rendered frames, spec v3 §2.3) is kept as evidence and can still
    raise a conflict for human review, but never becomes the score. Returns (rows, conflicts)."""
    by_code: dict[str, list[dict]] = {}
    for results in judged:
        for r in results:
            by_code.setdefault(r["code"], []).append(r)
    rows, conflicts = [], []
    for c in criteria:
        rs = by_code.get(c["code"], [])
        scored = [r for r in rs if r["score"] is not None]
        counted = [r for r in scored if not r.get("advisory")]
        plain = [r for r in rs if not r.get("advisory")]
        main = counted[0] if counted else (plain[0] if plain else {
            "score": None, "confidence": 0.0, "judge": "none", "judge_version": "",
            "evidence": "only advisory evidence (rendered media is not scored)" if rs else "not evaluated"})
        if len(scored) >= 2 and max(r["score"] for r in scored) - min(r["score"] for r in scored) >= CONFLICT:
            conflicts.append({"code": c["code"], "judges": [(r["judge"], r["score"]) for r in scored]})
        advisory = c.get("evaluation_scope") == "advisory_artifact"
        score = main["score"]
        if score is None:
            passed = None
        elif c["type"] == "hard":
            passed = score >= 1.0
        else:
            passed = score >= c["threshold"]
        rows.append({"code": c["code"], "dimension": c["dimension"], "description": c["description"], "type": c["type"],
                     "weight": 0.0 if advisory else c["weight"], "threshold": c["threshold"], "verification": c["verification"],
                     "stage_id": c.get("stage_id", ""), "evaluation_scope": c.get("evaluation_scope", "agent_workflow"),
                     "advisory": advisory,
                     "score": score, "na": score is None, "passed": passed, "evidence": main["evidence"],
                     "confidence": main["confidence"], "judge": main["judge"], "judge_version": main["judge_version"],
                     "all_judges": [{**{k: r[k] for k in ("judge", "score", "confidence", "evidence")},
                                     **({"advisory": True} if r.get("advisory") else {})} for r in rs]})
    return rows, conflicts


def score(rows: list[dict], exec_status: str) -> dict:
    rows = core(rows)
    if is_workflow(rows):
        return workflow_score(rows, exec_status)
    applicable = [r for r in rows if not r["na"]]
    wsum = sum(r["weight"] for r in applicable)
    weighted = sum(r["weight"] * r["score"] for r in applicable) / wsum if wsum else 0.0
    na_weight = sum(r["weight"] for r in rows if r["na"]) / (sum(r["weight"] for r in rows) or 1)
    hard = [r for r in rows if r["type"] == "hard"]
    hard_pass = all(r["passed"] for r in hard if not r["na"]) and not any(r["na"] for r in hard)
    success = exec_status == "succeeded" and hard_pass and weighted >= SUCCESS_THRESHOLD
    verdict = "pass" if success else "fail"
    if na_weight > NA_LIMIT:
        verdict = "needs_review"
    conf = min([r["confidence"] for r in applicable], default=0.0)
    return {"weighted_score": round(weighted, 4), "hard_pass": hard_pass, "success": success, "verdict": verdict,
            "na_weight": round(na_weight, 3), "confidence": round(conf, 3)}


def classify_failure(rows: list[dict], exec_status: str, error: dict, manifest: dict | None) -> tuple[str, str]:
    rows = core(rows)
    if rows and is_workflow(rows):
        return workflow_failure(rows, exec_status, error)
    if exec_status == "timeout":
        return "Execution", error.get("message", "timeout")
    if exec_status in ("failed", "cancelled"):
        et = (error or {}).get("type", "")
        if et == "tool_error":
            return "Tool Usage", f"{error.get('tool')}: {error.get('message')}"
        if et in ("unavailable", "no_output", "cost_cap", "interrupted", "version_changed", "media_not_mock", "unsupported"):
            return "Execution", error.get("message", et)
        return "", (error or {}).get("message", "unknown failure")
    failed = [r for r in rows if r["passed"] is False]
    if not failed:
        return "", ""
    by_dim = {r["dimension"] for r in failed}
    if "Playable file" in by_dim:
        return "Delivery", next(r["evidence"] for r in failed if r["dimension"] == "Playable file")
    hard_fail = [r for r in failed if r["type"] == "hard"]
    if hard_fail:
        return "Constraint Violation", "；".join(f"{r['dimension']}：{r['evidence']}" for r in hard_fail)
    if manifest and manifest.get("planning_error"):
        return "Planning", "规划阶段遗漏了主体与场景（见 plan_shots 工具调用警告）"
    if by_dim & {"Subject", "Setting"}:
        return "Intent Understanding", "；".join(f"{r['dimension']}：{r['evidence']}" for r in failed if r["dimension"] in ("Subject", "Setting"))
    return "Quality", "；".join(f"{r['dimension']}：{r['evidence']}" for r in failed)


def review_reasons(execution_id: str, rows: list[dict], verdict: dict, conflicts: list, category: str,
                   exec_status: str, split: str | None = None) -> list[str]:
    reasons = []
    if any((r["confidence"] < LOW_CONF) and not r["na"] for r in rows):
        reasons.append("low_confidence")
    if conflicts:
        reasons.append("judge_conflict")
    if split == "hidden":
        reasons.append("hidden_set_gate")
    if exec_status not in ("succeeded",) and not category:
        reasons.append("unknown_failure")
    if verdict["na_weight"] > NA_LIMIT:
        reasons.append("insufficient_evidence")
    if verdict.get("text_judge_pending") and verdict.get("verdict") == "needs_review":
        reasons.append("text_judge_pending")
    if bucket(execution_id, 10) == 0:
        reasons.append("spot_check")
    return reasons
