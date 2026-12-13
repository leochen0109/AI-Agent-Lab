"""Edit consistency (V4 W6): an edit marks everything built from the changed value as stale.

Pure functions on the project dict (call them inside store.edit). Nothing here calls a model:
stale prompts are rewritten by pipeline.ensure_prompts before they are used."""
from __future__ import annotations

from . import validate

# fields that change what the first frame shows
VISUAL = ("shot_size", "angle", "action", "characters", "scene", "props", "start_state", "end_state", "state_changes")
STATE_FIELDS = ("start_state", "end_state", "state_changes", "beats")
PROMPT_FIELDS = ("image_prompt", "video_prompt", "end_image_prompt")


def _mark(obj: dict, key: str, value: str = "stale") -> None:
    obj.setdefault("status", {})[key] = value


def stale_prompts(shot: dict, which=PROMPT_FIELDS) -> None:
    if not which:
        return
    shot["stale_prompts"] = sorted(set(shot.get("stale_prompts") or []) | set(which))
    _mark(shot, "prompts")


def stale_video(shot: dict) -> None:
    if shot.get("video"):
        _mark(shot, "video")


def stale_keyframe(shot: dict) -> None:
    """The first frame is out of date, and with it the end frame and the clip."""
    if shot.get("keyframe"):
        _mark(shot, "keyframe")
    shot.pop("end_keyframe", None)
    stale_video(shot)


def drop_audio(shot: dict, field: str) -> None:
    if shot.pop(field, None):
        _mark(shot, "audio")
    shot.pop(field + "_len", None)
    shot.pop(field + "_text", None)


def stale_output(p: dict) -> None:
    p["output"] = {**(p.get("output") or {}), "stale": True}


def apply_shot_changes(p: dict, shot: dict, changes: dict) -> set[str]:
    """Write `changes` into the shot and mark what no longer matches. Returns the changed keys."""
    changed = {k for k, v in changes.items() if v is not None and shot.get(k) != v}
    if not changed:
        return changed
    had_line = bool(shot.get("dialogue"))
    for k in changed:
        shot[k] = changes[k]
    if "action" in changed:             # the old states describe the old action
        for k in STATE_FIELDS:
            if k not in changed:
                shot.pop(k, None)
        shot.pop("state_change", None)
        if "end_image_prompt" not in changed:
            shot.pop("end_image_prompt", None)
    if "state_changes" in changed:
        shot["state_change"] = bool(shot.get("state_changes"))

    need: set[str] = set()
    if changed & set(VISUAL):
        need |= set(PROMPT_FIELDS)
    if "movement" in changed or "speaker" in changed or had_line != bool(shot.get("dialogue")):
        need.add("video_prompt")
    need -= changed                     # a prompt written in this same edit is kept as written
    stale_prompts(shot, need)

    if (changed & set(VISUAL)) or "image_prompt" in changed:
        stale_keyframe(shot)
    if "end_image_prompt" in changed:
        shot.pop("end_keyframe", None)
    if need or changed & {"video_prompt", "end_image_prompt", "movement", "duration"}:
        stale_video(shot)
    if changed & {"dialogue", "speaker"}:
        if shot.get("video") and shot.get("video_has_voice"):
            shot["video_voice_stale"] = True        # the clip itself speaks the old line
        drop_audio(shot, "audio")
        if shot.get("video_has_voice") or not had_line:
            stale_video(shot)
    if "narration" in changed:
        drop_audio(shot, "narr_audio")
    stale_output(p)
    return changed


def uses_anchor(shot: dict, name: str) -> bool:
    return name in [shot.get("scene"), *(shot.get("characters") or []), *(shot.get("props") or [])]


def rename_anchor(p: dict, old: str, new: str) -> None:
    swap = lambda v: new if v == old else v  # noqa: E731
    for s in p.get("shots", []):
        s["characters"] = [swap(c) for c in s.get("characters") or []]
        s["props"] = [swap(c) for c in s.get("props") or []]
        for k in ("scene", "speaker"):
            if s.get(k) == old:
                s[k] = new
        for k in PROMPT_FIELDS:
            if s.get(k):
                s[k] = s[k].replace(f"【{old}】", f"【{new}】")
    for a in p.get("anchors", []):
        if a.get("variant_of") == old:
            a["variant_of"] = new
    for sc in (p.get("script") or {}).get("scenes") or []:
        if sc.get("location") == old:
            sc["location"] = new
        for line in sc.get("lines") or []:
            if line.get("speaker") == old:
                line["speaker"] = new


def apply_anchor_change(p: dict, anchor: dict, before: dict) -> list[str]:
    """Call after changing an anchor; `before` is a copy of it from before. Returns affected shot ids."""
    old_name, name = before.get("name"), anchor.get("name")
    if old_name and name != old_name:
        rename_anchor(p, old_name, name)
    look = any((before.get(k) or "") != (anchor.get(k) or "") for k in ("visual_prompt", "description", "type", "screen_text"))
    picture = (before.get("image") or "") != (anchor.get("image") or "")
    voice = (before.get("voice") or "") != (anchor.get("voice") or "")
    affected: list[str] = []
    if look and anchor.get("image") and not anchor.get("uploaded"):
        _mark(anchor, "image")
    if look or picture:
        names = [name]
        for v in p.get("anchors", []):     # variants are drawn from the base picture
            if v.get("variant_of") == name and v.get("image") and not v.get("uploaded"):
                _mark(v, "image")
                names.append(v["name"])
        for s in p.get("shots", []):
            if any(uses_anchor(s, n) for n in names):
                affected.append(s["id"])
                if look:
                    stale_prompts(s)
                stale_keyframe(s)
    if voice:
        lead = next((a for a in p.get("anchors", []) if a.get("type") == "character" and a.get("voice")), None)
        narrates = p["settings"].get("narrative_mode") == "first_person" and lead is anchor
        for s in p.get("shots", []):
            if s.get("speaker") == name and s.get("dialogue"):
                affected.append(s["id"])
                drop_audio(s, "audio")
                if s.get("video") and s.get("video_has_voice"):
                    s["video_voice_stale"] = True
                    stale_video(s)
            if narrates and s.get("narration"):
                drop_audio(s, "narr_audio")
    if look or picture or voice or name != old_name:
        stale_output(p)
    return sorted(set(affected))


def remove_anchor(p: dict, aid: str) -> list[str]:
    anchor = next((a for a in p.get("anchors", []) if a["id"] == aid), None)
    if not anchor:
        return []
    name = anchor["name"]
    p["anchors"] = [a for a in p["anchors"] if a["id"] != aid]
    affected = []
    for s in p.get("shots", []):
        if not uses_anchor(s, name):
            continue
        affected.append(s["id"])
        s["characters"] = [c for c in s.get("characters") or [] if c != name]
        s["props"] = [c for c in s.get("props") or [] if c != name]
        if s.get("scene") == name:
            s["scene"] = ""
        stale_prompts(s)
        stale_keyframe(s)
    stale_output(p)
    return affected


def apply_settings_change(p: dict, before: dict) -> list[str]:
    """Call after changing project settings. Returns short notes about what is now out of date."""
    st, notes = p["settings"], []

    def differs(*keys) -> bool:
        return any((before.get(k) or "") != (st.get(k) or "") for k in keys)

    aspect = differs("aspect")
    style = differs("style_id", "style_prompt", "negative_prompt")
    if style:
        for a in p.get("anchors", []):
            if a.get("image") and not a.get("uploaded"):
                _mark(a, "image")
        notes.append("画风已改：主体设定图、分镜首帧和镜头视频需要重新生成")
    if aspect:
        notes.append("画幅已改：分镜首帧和镜头视频需要重新生成")
    if aspect or style:
        for s in p.get("shots", []):
            stale_keyframe(s)
    if differs("narrator_voice"):
        for s in p.get("shots", []):
            drop_audio(s, "narr_audio")
        notes.append("旁白音色已改：旁白需要重新配音")
    if differs("language") and p.get("script"):
        notes.append("语言已改：剧本、台词和配音需要用新语言重写（write_script 传 instruction）")
    if differs("narrative_mode", "target_duration") and p.get("shots"):
        p.setdefault("stale_stages", {})["storyboard"] = "时长或叙事方式已改"
        notes.append("时长或叙事方式已改：分镜需要重新规划")
    if aspect or style or differs("narrator_voice", "narrative_mode", "target_duration"):
        stale_output(p)
    return notes


def mark_script_changed(p: dict) -> None:
    if p.get("shots"):
        p.setdefault("stale_stages", {})["storyboard"] = "剧本已改，分镜还没按新剧本更新"
        stale_output(p)
    if p.get("anchors"):
        p.setdefault("stale_stages", {})["anchors"] = "剧本已改，主体锚点可能需要更新"


# ---------------------------------------------------------------- checks shown to the user
def recheck(p: dict, edited: set[str] | None = None) -> None:
    """Re-run the shot rules after edits. Reviewer findings are kept for shots that were not edited."""
    checks = p.get("checks")
    if checks is None:
        return
    shots, anchors = p.get("shots", []), p.get("anchors", [])
    ids = {s["id"] for s in shots}
    old = checks.get("storyboard") or []
    had = {i["code"] for i in old}
    found = validate.check_storyboard(
        shots, anchors, p.get("script"),
        float(p["settings"].get("target_duration") or 0) if "total_duration" in had else None,
        coverage="line_missing" in had, states=False) if shots else []
    keep = [i for i in old if i["code"].startswith("review_") and i["where"] in ids
            and edited is not None and i["where"] not in edited]
    checks["storyboard"] = found + keep
    ready = [s for s in shots if s.get("image_prompt") and (s.get("status") or {}).get("prompts") != "stale"]
    kept = [i for i in checks.get("prompts") or [] if i["code"].startswith("review_") and i["where"] in ids
            and edited is not None and i["where"] not in edited]
    checks["prompts"] = validate.check_prompts(ready, anchors) + kept


def problems(p: dict, stages=("script", "anchors", "storyboard", "prompts"), blocking_only: bool = False) -> list[dict]:
    """Unresolved findings. Reviewer opinions (review_*) are shown but never block."""
    checks = p.get("checks") or {}
    out = [i for st in stages for i in checks.get(st) or []]
    return [i for i in out if not (blocking_only and i["code"].startswith("review_"))]
