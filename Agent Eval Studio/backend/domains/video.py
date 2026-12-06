"""video_agent Domain Pack: the flagship pack (spec v3 §2, §6.2). It wraps the V2.1 implementation unchanged:
evaluation/workflow_rules.py (wf-rules-v1), evaluation/text_judge.py, the wf-rubric-v1 template and wf-scoring-v1.

Evaluation boundary: only the agent's workflow (intake, script, anchors, storyboard, prompts, tool calls, edit
consistency, assembly handoff) is scored. Rendered media is demonstration evidence and never scored."""
from __future__ import annotations

from ..core.versions import DOMAIN_PACK_VIDEO, WORKFLOW_RUBRIC
from .base import DomainPack, StageDefinition

# Canonical workflow order for first-failing-stage attribution (spec v3 §8.2).
STAGES = [
    StageDefinition("intake", "Intake", "Settings and skill carried into the project; asks only when under-specified", 5),
    StageDefinition("script", "Script", "Valid scenes and lines, speakers, spoken length within the target", 10),
    StageDefinition("anchors", "Anchors", "Every speaker and location has a usable anchor; valid types and variants", 10),
    StageDefinition("storyboard", "Storyboard", "Enums, 2-15 s shots, references, single speaker, speech fits the shot", 15),
    StageDefinition("prompts", "Prompts", "First-frame and motion prompts present, transformed, valid references", 15),
    StageDefinition("tools", "Tool Calls", "Right tools, valid arguments, no failed or forbidden calls", 10),
    StageDefinition("edit", "Edit Consistency", "Target changed, downstream marked stale, unrelated units untouched", 40,
                    ("multi_turn_edit",)),
    StageDefinition("assembly", "Assembly", "Handoff intact, subtitles match the current script", 5, ("single_turn",)),
]

TOOL_STAGES = {
    "get_project_state": "intake", "update_settings": "intake", "list_styles": "intake",
    "write_script": "script",
    "design_anchors": "anchors", "create_anchor_from_upload": "anchors", "edit_anchor": "anchors",
    "plan_storyboard": "storyboard", "edit_shot": "storyboard", "delete_shot": "storyboard",
    "write_prompts": "prompts",
    # calls into external generation services: the agent owns the call and its arguments, not the pixels
    "render_anchor_images": "tools", "render_keyframes": "tools", "synthesize_voice": "tools",
    "render_shot_videos": "tools", "quick_image": "tools", "quick_video": "tools",
    "assemble_film": "assembly", "run_production": "assembly", "set_bgm": "assembly", "export_file": "assembly",
}


class VideoAgentPack(DomainPack):
    def __init__(self):
        from ..evaluation import workflow_rules
        super().__init__(id="video_agent", name="Video Generation Agent", stages=list(STAGES), version=DOMAIN_PACK_VIDEO,
                         rules_version=workflow_rules.RULES_VERSION, rubric_template_version=WORKFLOW_RUBRIC,
                         description="Wanjing Agent V4 workflow evaluation: real LLM stages, external media mocked and "
                                     "never scored.", status="full", tool_stages=dict(TOOL_STAGES))

    def parse_requirement(self, text: str) -> dict:
        from ..services import requirement
        p = requirement.parse(text, use_llm=False)
        return {k: v for k, v in p.items() if not k.startswith("_")}

    def default_taxonomy(self) -> list[dict]:
        from ..services import taxonomy
        return [{"name": p, "description": zh, "children": [c[0] for c in kids]} for p, zh, kids in taxonomy.TREE]

    def build_rubric_criteria(self, task: dict) -> list[dict]:
        from ..services.rubric import TEMPLATE
        out = super().build_rubric_criteria(task)
        for c in out:
            c["verification"] = f"wf:{c['stage_id']}"
        dim, typ, w, ver, _ = TEMPLATE["wf_semantic"]
        out.append({"dimension": dim, "type": typ, "weight": w, "verification": ver, "stage_id": "semantic",
                    "evaluation_scope": "agent_workflow", "description": "Text judge: semantic workflow quality"})
        return out

    def evaluate_rules(self, snapshot: dict, task_spec: dict) -> dict:
        from ..evaluation import workflow_rules
        return workflow_rules.run(snapshot or {}, task_spec or {})

    def build_text_judge_prompt(self, snapshot: dict, task_spec: dict) -> tuple[str, str] | None:
        """(prompt template, judge version). The template is filled by text_judge.judge() at call time."""
        from ..evaluation import text_judge
        return text_judge.PROMPT, text_judge.version()


def stage_verdicts_from_rows(results) -> dict:
    """Annotation.stage_verdicts (spec v3 §4.2) from the scored workflow rubric rows."""
    out = {}
    for r in results or []:
        v = str(r.get("verification", ""))
        if not v.startswith("wf:") or v in ("wf:state", "wf:semantic"):
            continue
        hard = [i for i in r.get("issues") or [] if i.get("hard")]
        status = "not_applicable" if r.get("na") else ("pass" if r.get("passed") else "fail")
        out[v[3:]] = {"status": status, "hard_issues": len(hard),
                      "soft_issues": len([i for i in r.get("issues") or [] if not i.get("hard")]),
                      "soft_score": None, "repair_used": None}
    sem = next((r for r in results or [] if r.get("verification") == "wf:semantic"), None)
    if sem is not None:
        out["semantic"] = {"status": "needs_review" if sem.get("na") else ("pass" if sem.get("passed") else "fail"),
                           "hard_issues": 0, "soft_issues": 0, "soft_score": sem.get("score"), "repair_used": None}
    return out
