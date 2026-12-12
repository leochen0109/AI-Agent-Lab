"""Module 3: rubric generation from subtasks (rubric-template-v1), versioned edits, approval.
Weights come from the template (spec §5.5.8), never from the judge model."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.ids import new_id
from ..core.versions import RUBRIC_TEMPLATE, WORKFLOW_RUBRIC
from ..models import Rubric, RubricCriterion, Subtask, Task

TEMPLATE = {
    #  aspect        dimension            type   weight verification        evidence
    "duration":     ("Duration",          "hard", 15, "rule:duration",     "容器元数据与解码时长"),
    "aspect_ratio": ("Aspect ratio",      "hard", 10, "rule:aspect_ratio", "视频宽高"),
    "playable":     ("Playable file",     "hard", 20, "rule:playable",     "成功解码首帧、文件完整"),
    "resolution":   ("Resolution",        "hard",  5, "rule:resolution",   "视频短边像素"),
    "subtitles":    ("Subtitles",         "hard",  5, "rule:subtitles",    "字幕轨或 SRT 产物"),
    "narration":    ("Audio / narration", "hard",  5, "rule:audio",        "音频轨"),
    "subject":      ("Subject",           "soft", 15, "vlm:subject",       "抽帧画面中的主体"),
    "setting":      ("Setting",           "soft", 15, "vlm:setting",       "抽帧画面中的场景"),
    "action":       ("Action",            "soft", 15, "vlm:action",        "多帧时序变化"),
    "style":        ("Style",             "soft", 10, "vlm:style",         "整体视觉风格"),
    # workflow tasks (spec v2.1 §4.4): stage rules are hard; the state row is shown but weighs nothing
    "wf_intake":     ("Intake",            "hard",  5, "wf:intake",     "项目设置与对话"),
    "wf_script":     ("Script",            "hard", 10, "wf:script",     "剧本"),
    "wf_anchors":    ("Anchors",           "hard", 10, "wf:anchors",    "锚点列表"),
    "wf_storyboard": ("Storyboard",        "hard", 15, "wf:storyboard", "分镜"),
    "wf_prompts":    ("Prompts",           "hard", 15, "wf:prompts",    "首帧与视频提示词"),
    "wf_tools":      ("Tool Calls",        "hard", 10, "wf:tools",      "工具调用记录"),
    "wf_assembly":   ("Assembly",          "hard",  5, "wf:assembly",   "成片与台词"),
    "wf_edit":       ("Edit Consistency",  "hard", 40, "wf:edit",       "修改前后的项目"),
    "wf_state":      ("Shot state (V4)",   "soft",  0, "wf:state",      "起止状态字段"),
    "wf_semantic":   ("Semantic (text)",   "soft", 30, "wf:semantic",   "文本评审器"),
}


def generate(s: Session, task: Task, note: str = "") -> Rubric:
    subs = s.scalars(select(Subtask).where(Subtask.task_id == task.id).order_by(Subtask.order)).all()
    version = (s.scalar(select(func.max(Rubric.version)).where(Rubric.task_id == task.id)) or 0) + 1
    if (task.domain_id or "video_agent") != "video_agent":
        return _generate_domain(s, task, version, note)
    wf = bool((task.input_requirements or {}).get("workflow"))
    rb = Rubric(id=new_id("rub"), task_id=task.id, version=version, status="approved",
                generator=WORKFLOW_RUBRIC if wf else RUBRIC_TEMPLATE,
                approved_by="template: video agent V4 §2 contract" if wf else "template", note=note)
    s.add(rb)
    s.flush()
    rows = [(st, TEMPLATE[st.aspect]) for st in subs if st.aspect in TEMPLATE]
    total = sum(t[2] for _, t in rows) or 1
    for i, (st, (dim, typ, w, ver, ev)) in enumerate(rows, 1):
        c = RubricCriterion(id=new_id("crit"), rubric_id=rb.id, code=f"C{i}", dimension=dim, description=st.description,
                            expected=st.expected, verification=ver, weight=round(w * 100.0 / total, 2),
                            threshold=1.0 if typ == "hard" else (0.7 if ver == "wf:semantic" else 0.6),
                            evidence_required=ev, type=typ, stage_id=ver[3:] if ver.startswith("wf:") else "",
                            evaluation_scope="agent_workflow")
        s.add(c)
    rb.total_weight = 100.0
    s.flush()
    return rb


def _generate_domain(s: Session, task: Task, version: int, note: str) -> Rubric:
    """spec v3 §3 Stage 3: one hard row per stage of the task's Domain Pack (verification stage:<id>)."""
    from .. import domains
    pack = domains.get(task.domain_id)
    rb = Rubric(id=new_id("rub"), task_id=task.id, version=version, status="approved", generator=pack.rubric_template_version,
                approved_by=f"template: {pack.id} {pack.version}", note=note)
    s.add(rb)
    s.flush()
    crit = pack.build_rubric_criteria({"task_kind": task.task_kind})
    total = sum(c["weight"] for c in crit) or 1
    for i, c in enumerate(crit, 1):
        s.add(RubricCriterion(id=new_id("crit"), rubric_id=rb.id, code=f"C{i}", dimension=c["dimension"],
                              description=c["description"], expected="", verification=c["verification"],
                              weight=round(c["weight"] * 100.0 / total, 2), threshold=1.0, evidence_required="stage snapshot",
                              type=c["type"], stage_id=c["stage_id"], evaluation_scope=c["evaluation_scope"]))
    rb.total_weight = 100.0
    s.flush()
    return rb


def latest(s: Session, task_id: str) -> Rubric | None:
    return s.scalar(select(Rubric).where(Rubric.task_id == task_id).order_by(Rubric.version.desc()).limit(1))


def latest_approved(s: Session, task_id: str) -> Rubric | None:
    """The only rubric new scores and new dataset versions may use (spec v2 F4)."""
    return s.scalar(select(Rubric).where(Rubric.task_id == task_id, Rubric.status == "approved")
                    .order_by(Rubric.version.desc()).limit(1))


def criteria(s: Session, rubric_id: str) -> list[RubricCriterion]:
    return list(s.scalars(select(RubricCriterion).where(RubricCriterion.rubric_id == rubric_id).order_by(RubricCriterion.code)))


def as_dict(s: Session, rb: Rubric) -> dict:
    d = rb.to_dict()
    d["criteria"] = [c.to_dict() for c in criteria(s, rb.id)]
    d["versions"] = [r.version for r in s.scalars(select(Rubric).where(Rubric.task_id == rb.task_id).order_by(Rubric.version))]
    return d


def save_new_version(s: Session, rb: Rubric, items: list[dict], editor: str, note: str) -> Rubric:
    """Editing never mutates a rubric that results may already reference: it creates version n+1 (draft).
    spec v3: an advisory_artifact criterion (e.g. a look at rendered media) is kept as a soft row with zero weight,
    so it can be shown but can never move the agent's core score."""
    from .. import domains
    for it in items:
        scope = it.get("evaluation_scope") or domains.SCOPE_WORKFLOW
        if scope not in domains.SCOPES:
            raise ValueError(f"evaluation_scope must be one of {domains.SCOPES}")
        if scope == domains.SCOPE_ADVISORY:
            it["weight"], it["type"] = 0, "soft"
        # 2026-12-12 (产品优化方案 S7): picture and sound rows may carry weight when they are marked as film rows
        # (evaluation_scope "film", rubric-cat-v6). The old rule still holds for the old workflow rubrics' own rows.
        if str(it.get("verification", "")).startswith(("vlm:", "omni:")) and str(it.get("verification", "")) != "vlm:custom" \
                and scope not in (domains.SCOPE_ADVISORY, domains.SCOPE_FILM) and _is_workflow_rubric(s, rb):
            raise ValueError("a workflow rubric cannot score rendered media: mark that row advisory_artifact or film")
    version = (s.scalar(select(func.max(Rubric.version)).where(Rubric.task_id == rb.task_id)) or 0) + 1
    new = Rubric(id=new_id("rub"), task_id=rb.task_id, version=version, status="draft", generator=f"edited:{editor}",
                 note=note)
    s.add(new)
    s.flush()
    total = sum(float(it.get("weight", 0)) for it in items) or 1.0
    for i, it in enumerate(items, 1):
        typ = it.get("type", "soft")
        s.add(RubricCriterion(id=new_id("crit"), rubric_id=new.id, code=f"C{i}", dimension=it.get("dimension", "Custom"),
                              description=it.get("description", ""), expected=str(it.get("expected", "")),
                              verification=it.get("verification", "vlm:custom"),
                              weight=round(float(it.get("weight", 0)) * 100.0 / total, 2),
                              threshold=float(it.get("threshold", 1.0 if typ == "hard" else 0.6)),
                              evidence_required=it.get("evidence_required", ""), type=typ,
                              stage_id=it.get("stage_id") or (str(it.get("verification", ""))[3:]
                                                              if str(it.get("verification", "")).startswith("wf:") else ""),
                              evaluation_scope=it.get("evaluation_scope") or "agent_workflow"))
    s.flush()
    return new


def _is_workflow_rubric(s: Session, rb: Rubric) -> bool:
    return rb.generator == WORKFLOW_RUBRIC or any(c.verification.startswith(("wf:", "stage:")) for c in criteria(s, rb.id))


def approve(s: Session, rb: Rubric, who: str) -> Rubric:
    rb.status, rb.approved_by = "approved", who
    s.flush()
    return rb
