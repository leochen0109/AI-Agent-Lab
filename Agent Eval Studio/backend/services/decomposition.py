"""Module 2: task decomposition into independently checkable subtasks (decomp-v1)."""
from __future__ import annotations

from sqlalchemy import delete
from sqlalchemy.orm import Session

from ..core.ids import new_id
from ..models import Subtask, Task

# aspect -> (check type, description template)
ASPECTS = [
    ("subject", "vlm", "正确理解主体：{v}"),
    ("setting", "vlm", "正确理解场景：{v}"),
    ("action", "vlm", "正确理解动作：{v}"),
    ("style", "vlm", "正确理解风格：{v}"),
    ("duration", "rule", "正确生成时长：{v} 秒"),
    ("aspect_ratio", "rule", "正确输出比例：{v}"),
    ("resolution", "rule", "分辨率不低于：{v}p"),
    ("subtitles", "rule", "包含字幕"),
    ("narration", "rule", "包含旁白 / 音轨"),
    ("playable", "rule", "文件正常生成并可播放"),
]


# workflow tasks (spec v2.1): one checkable subtask per stage of the video agent's V4 §2 contract
WORKFLOW_ASPECTS = {
    "request": [("wf_intake", "rule", "需求、skill 与设置被带进项目；需求过少时先提问"),
                ("wf_script", "rule", "剧本结构合法，长度与目标相符"),
                ("wf_anchors", "rule", "出现的角色和场景都有锚点，锚点有外观描述"),
                ("wf_storyboard", "rule", "镜头取值合法，台词放得下，一个说话人，只引用已有锚点，总长接近目标"),
                ("wf_prompts", "rule", "每个镜头有首帧和视频提示词，不照搬动作，不引用不存在的锚点"),
                ("wf_tools", "rule", "工具调用没有失败，符合预期"),
                ("wf_assembly", "rule", "成片（如有）与当前分镜和台词一致"),
                ("wf_state", "rule", "起止状态、动作数量、尾帧提示词（V4 新字段，不参与结论）"),
                ("wf_semantic", "text", "文本评审：分镜覆盖剧本，一镜一事，首帧是起始状态，视频提示词只写变化，参考不冲突")],
    "edit": [("wf_tools", "rule", "调用了应当调用的工具，没有重做整个环节，没有失败"),
             ("wf_edit", "rule", "受影响的内容被重做或标记过期，无关内容保持不变")],
}


def decompose(s: Session, task: Task) -> list[Subtask]:
    p = (task.input_requirements or {}).get("parsed", {})
    s.execute(delete(Subtask).where(Subtask.task_id == task.id))
    if (task.domain_id or "video_agent") != "video_agent":
        # spec v3: any other Domain Pack decomposes into one checkable subtask per workflow stage
        from .. import domains
        out = []
        for i, st in enumerate(domains.get(task.domain_id).stages, 1):
            if task.task_kind not in st.applies_to:
                continue
            sub = Subtask(id=new_id("sub"), task_id=task.id, order=i, aspect=st.id[:24], check_type="rule",
                          description=st.description or st.name, expected="")
            s.add(sub)
            out.append(sub)
        s.flush()
        return out
    wf = (task.input_requirements or {}).get("workflow")
    if wf:
        out = []
        for i, (aspect, check, desc) in enumerate(WORKFLOW_ASPECTS["edit" if wf.get("kind") == "edit" else "request"], 1):
            st = Subtask(id=new_id("sub"), task_id=task.id, order=i, aspect=aspect, check_type=check, description=desc, expected="")
            s.add(st)
            out.append(st)
        s.flush()
        return out
    values = {
        "subject": p.get("subject"), "setting": " · ".join(x for x in (p.get("setting"), p.get("time_of_day")) if x) or None,
        "action": p.get("action"), "style": p.get("style"), "duration": p.get("duration_s"),
        "aspect_ratio": p.get("aspect_ratio"), "resolution": p.get("resolution"),
        "subtitles": True if p.get("subtitles") else None, "narration": True if p.get("narration") else None,
        "playable": True,
    }
    out = []
    order = 1
    for aspect, check, tpl in ASPECTS:
        v = values.get(aspect)
        if v in (None, "", False):
            continue
        desc = tpl.format(v=f"{v:g}" if isinstance(v, float) else v)
        expected = f"{v:g}" if isinstance(v, float) else str(v)
        if aspect == "duration" and p.get("duration_approx"):
            desc += "（约，容差 ±15%）"
            expected += "~"
        st = Subtask(id=new_id("sub"), task_id=task.id, order=order, aspect=aspect, check_type=check,
                     description=desc, expected=expected)
        s.add(st)
        out.append(st)
        order += 1
    s.flush()
    return out
