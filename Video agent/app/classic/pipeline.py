"""Classic storyboard, voices, per-shot generation, review and assembly."""
from __future__ import annotations

import copy
import io
import json
import math
import threading
import shutil
import time
import traceback
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable

from .. import consistency, llm, media, qa, runs, settings, store, trace, v54, validate
from ..agents import crew
from ..agents import skills as sk
from ..providers.dashscope import DashScope, DashScopeError, VOICES

from ..pipeline import (AUDIO_REMOVED, Cancelled, Media, Progress, _chained_prev_frame, _check, _noop, _parallel, _set_checks, _set_shot, _status, _style, _tts_instructions, anchor_by_name, dialogue_input, end_frame_blocked, end_frame_plan, needs_new_voice, physics_negative, render_anchors, resolve_dialogue_strategy, route_model, shot_anchors)

# ====================================================================== 3. storyboard
def _shot_fields(raw: dict) -> dict:
    changes = raw.get("state_changes")
    fields = {
        "scene": raw.get("scene", ""), "characters": raw.get("characters") or [], "props": raw.get("props") or [],
        "shot_size": raw.get("shot_size", "中景"), "angle": raw.get("angle", "平视"), "movement": raw.get("movement", "固定"),
        "duration": int(max(2, min(15, round(float(raw.get("duration") or 5))))), "action": raw.get("action", ""),
        "dialogue": raw.get("dialogue") or "", "speaker": raw.get("speaker") or "",
        "narration": raw.get("narration") or "", "transition": raw.get("transition") or "切",
    }
    for k in ("beats", "start_state", "end_state"):
        if raw.get(k):
            fields[k] = raw[k]
    if isinstance(changes, list):
        fields["state_changes"] = [str(c) for c in changes if c]
    return fields


def apply_storyboard(pid: str, data: dict, prompts: dict[str, dict] | None = None) -> list[dict]:
    board_issues = data.pop("_issues", None)
    fitted = data.pop("_fitted", None)
    with store.edit(pid) as p:
        if fitted:
            p["auto_fixes"] = list(fitted)
        old = {s["id"]: s for s in p["shots"]}
        new = []
        for i, raw in enumerate(data.get("shots") or [], 1):
            keep = old.get(raw.get("keep_id") or "")
            fields = _shot_fields(raw)
            if keep:
                shot = copy.deepcopy(keep)
                if validate.norm(shot.get("action")) == validate.norm(fields["action"]):
                    fields.pop("action")            # same action reworded: keep its states and prompts
                    for k in consistency.STATE_FIELDS:
                        if k in shot:
                            fields.pop(k, None)
                consistency.apply_shot_changes(p, shot, fields)
            else:
                shot = {"status": {}, **fields}
            shot["id"] = f"S{i:02d}"
            shot["state_change"] = bool(shot.get("state_changes"))
            new.append(shot)
        p["shots"] = new
        _set_checks(p, "storyboard", board_issues)
        (p.get("stale_stages") or {}).pop("storyboard", None)
        consistency.stale_output(p)
    prompt_issues: list[dict] = []
    if prompts is None:
        need = [s for s in store.get(pid)["shots"]
                if not s.get("image_prompt") or not s.get("video_prompt") or s.get("status", {}).get("prompts") == "stale"]
        prompts = crew.engineer_prompts(store.get(pid), need, prompt_issues) if need else {}
        asked = {s["id"] for s in need}
    else:
        asked = set(prompts)
    with store.edit(pid) as p:
        for s in p["shots"]:
            if s["id"] in asked:
                _put_prompts(s, prompts.get(s["id"]))
        if board_issues is not None or prompt_issues:
            _set_checks(p, "prompts", prompt_issues)
        return p["shots"]


def _put_prompts(s: dict, pr: dict | None) -> bool:
    """Take the engineer's reply for one shot. Only stale or empty fields are written, so a prompt
    the user typed survives. A missing reply is recorded, never replaced by the action text (W9)."""
    if not pr or not pr.get("image_prompt") or not pr.get("video_prompt"):
        if not s.get("image_prompt") or not s.get("video_prompt") or s.get("status", {}).get("prompts") == "stale":
            _status(s, "prompts", "failed", "提示词工程师没有返回这个镜头的提示词")
            return False
        return True
    if "state_changes" not in s and isinstance(pr.get("state_changes"), list):
        s["state_changes"] = [str(c) for c in pr["state_changes"] if c]
    for k in ("start_state", "end_state"):
        if not s.get(k) and pr.get(k):
            s[k] = pr[k]
    s["state_change"] = bool(s.get("state_changes"))
    stale = set(s.get("stale_prompts") or [])
    for k in consistency.PROMPT_FIELDS:
        value = pr.get(k) or ""
        if k in stale or not s.get(k):
            if k == "image_prompt" and s.get(k) and value != s[k]:
                consistency.stale_keyframe(s)
            if k == "end_image_prompt" and value != s.get(k, ""):
                s.pop("end_keyframe", None)
            if k == "video_prompt" and s.get(k) and value != s[k]:
                consistency.stale_video(s)
            s[k] = value
    s["conflicts"] = pr.get("conflicts") or []
    for note in pr.get("auto_fixes") or []:
        s.setdefault("auto_fixes", []).append(note)
    for key, field in (("add_characters", "characters"), ("add_props", "props")):
        for name in pr.get(key) or []:
            if name not in (s.get(field) or []):
                s[field] = [*(s.get(field) or []), name]
                s.setdefault("auto_fixes", []).append(f"提示词里用到了【{name}】，已加入本镜头的参考")
    s.pop("stale_prompts", None)
    _status(s, "prompts", "done")
    return True


def ensure_prompts(pid: str, ids: list[str] | None = None) -> list[str]:
    """Rewrite stale or missing prompts through the prompt engineer before they are used (W6, W9).
    Returns the ids that still have none."""
    p = store.get(pid)
    need = [s for s in p["shots"] if (not ids or s["id"] in ids)
            and (s.get("status", {}).get("prompts") in ("stale", "failed")
                 or not s.get("image_prompt") or not s.get("video_prompt"))]
    if not need:
        return []
    issues: list[dict] = []
    prompts = crew.engineer_prompts(p, need, issues)
    failed = []
    done = {s["id"] for s in need}
    with store.edit(pid) as px:
        for s in px["shots"]:
            if s["id"] in done and not _put_prompts(s, prompts.get(s["id"])):
                failed.append(s["id"])
        if px.get("checks") is not None:
            kept = [i for i in px["checks"].get("prompts") or [] if i["where"] not in done]
            px["checks"]["prompts"] = kept + issues
    return failed


def _require_prompts(shot: dict) -> None:
    if shot.get("status", {}).get("prompts") in ("stale", "failed") or not shot.get("image_prompt"):
        raise RuntimeError(f"{shot['id']} 的提示词缺失或已过期，且提示词工程师没有返回新的提示词；请重试或手动填写")


def keyframe_prompt(p: dict, shot: dict, anchors: list[dict], fix: str = "", override_prompt: str = "") -> str:
    pos, _ = _style(p)
    refs = [a for a in anchors if a.get("image")]
    kinds = {"character": "角色", "scene": "场景", "prop": "道具"}
    lines = []
    if refs:
        lines.append("参考图说明：" + "；".join(f"图{i}是{kinds[a['type']]}【{a['name']}】" for i, a in enumerate(refs, 1)) +
                     "。画面中的角色、场景、道具必须与对应参考图外观保持一致（脸、发型、服装、配色）。")
    core = override_prompt or shot.get("image_prompt") or shot.get("action")
    lines.append(f"画面（{shot.get('shot_size')}，{shot.get('angle')}）：{core}")
    cons = v54.shot_constraints(shot, anchors) if settings.load().get("prop_constraints", True) else []
    if cons:
        lines.append("道具硬性要求：" + "；".join(cons))
    if fix:
        lines.append(f"修正重点：{fix}")
    lines.append(f"画幅 {p['settings']['aspect']}，电影级构图，画面中不要出现字幕和水印。")
    if pos:
        lines.append(f"画风：{pos}")
    return "\n".join(lines)


def render_keyframes(pid: str, ids: list[str] | None = None, force: bool = False, progress: Progress = _noop,
                     review: bool | None = None) -> dict:
    p = store.get(pid)
    m = Media(pid)
    review = m.s.get("keyframe_review", True) if review is None else review
    max_tries = int(m.s.get("max_retries", 3)) if (review and m.mode == "real") else 1
    threshold = float(m.s.get("qa_threshold", 80))

    missing = [a["id"] for a in p["anchors"] if not a.get("image")
               or (a.get("status", {}).get("image") == "stale" and not a.get("uploaded"))]
    if missing:
        render_anchors(pid, missing, progress=progress)
    ensure_prompts(pid, ids)
    p = store.get(pid)
    todo = [s for s in p["shots"] if (not ids or s["id"] in ids)
            and (force or not s.get("keyframe") or s.get("status", {}).get("keyframe") in ("stale", "failed"))]
    _, base_neg = _style(p)

    def one(shot):
        _check(pid)
        _set_shot(pid, shot["id"], status={**shot.get("status", {}), "keyframe": "running"}, v2_status="Generating")
        pp = store.get(pid)
        shot_now = next(x for x in pp["shots"] if x["id"] == shot["id"])
        try:
            _require_prompts(shot_now)
        except RuntimeError as e:
            with store.edit(pid) as px:
                sx = next(x for x in px["shots"] if x["id"] == shot["id"])
                sx["v2_status"] = "Failed"
                _status(sx, "keyframe", "failed", str(e))
            raise
        anchors = shot_anchors(pp, shot_now)
        valid_anchors = [a for a in anchors if a.get("image")]
        refs = [store.abspath(pid, a["image"]) for a in valid_anchors]
        ref_names = [a["name"] for a in valid_anchors]
        pdir = store.project_dir(pid)

        attempts = list(shot_now.get("attempts_keyframe") or [])
        first_new = len(attempts)        # older attempts were made for older inputs (an edit or a forced redo)
        cur_img_prompt = shot_now.get("image_prompt") or shot_now.get("action", "")
        cur_neg = physics_negative(shot_now, base_neg)
        extra_neg = v54.constraint_negative(v54.shot_constraints(shot_now, anchors)) if settings.load().get("prop_constraints", True) else ""
        if extra_neg:
            cur_neg = f"{cur_neg}，{extra_neg}".strip("，")
        chain_ref = _chained_prev_frame(pid, pp, shot_now)
        if chain_ref and chain_ref not in refs:
            refs = [*refs[:8], chain_ref]
        fix = ""
        budget_stopped = False

        try:
            for attempt_idx in range(1, max_tries + 1):
                _check(pid)
                _set_shot(pid, shot["id"], v2_status="Generating")
                out = pdir / "keyframes" / f"{shot['id']}_{int(time.time()*1000)}.png"
                full_prompt = keyframe_prompt(pp, shot_now, anchors, fix=fix, override_prompt=cur_img_prompt)
                m.image(
                    full_prompt, out, media.image_size_param(pp["settings"]["aspect"]),
                    refs=refs[:9], negative=cur_neg,
                    title=f"{shot['id']} · {shot_now.get('shot_size','')} · {shot_now.get('movement','')}",
                    mock_text=shot_now.get("action", "") + (f"\n{shot_now.get('speaker')}：{shot_now.get('dialogue')}" if shot_now.get("dialogue") else ""),
                )
                rel_out = store.rel(pid, out)
                qa_res = None
                if review and m.mode == "real":
                    _set_shot(pid, shot["id"], v2_status=qa.CHECKING)
                    shot_eval_view = {**shot_now, "image_prompt": cur_img_prompt}
                    qa_res = qa.evaluate_keyframe(pid, pp, shot_eval_view, out, refs, ref_names, threshold=threshold)

                att_rec = {
                    "attempt": len(attempts) + 1,
                    "ts": time.time(),
                    "model": m.s.get("image_model", "qwen-image-3.0-pro") if m.mode == "real" else "mock",
                    "prompt": cur_img_prompt,
                    "negative_prompt": cur_neg,
                    "path": rel_out,
                    "qa": qa_res,
                }
                attempts.append(att_rec)
                with store.edit(pid) as px:
                    sx = next(x for x in px["shots"] if x["id"] == shot["id"])
                    sx.setdefault("history", [])
                    if rel_out not in sx["history"]:
                        sx["history"].append(rel_out)
                    sx["attempts_keyframe"] = attempts

                if not qa_res or qa_res.get("passed"):
                    break
                if attempt_idx < max_tries:
                    fix = qa_res.get("fix_prompt") or "；".join(qa_res.get("issues", [])[:3])
                    if fix and fix not in cur_img_prompt:
                        cur_img_prompt = f"{cur_img_prompt}。细节要求：{fix}"
                    cur_neg = f"{base_neg}，畸形手指，乱码文字，水印".strip("，")
        except qa.BudgetExceededError as be:
            budget_stopped = True
            if not attempts:
                with store.edit(pid) as px:
                    sx = next(x for x in px["shots"] if x["id"] == shot["id"])
                    sx["v2_status"] = qa.NEEDS_REVIEW
                    _status(sx, "keyframe", "failed", str(be))
                raise
        except Exception as e:  # noqa: BLE001
            if not attempts:
                with store.edit(pid) as px:
                    for s in px["shots"]:
                        if s["id"] == shot["id"]:
                            s["v2_status"] = "Failed"
                            _status(s, "keyframe", "failed", str(e))
                raise

        best = qa.pick_best_attempt(attempts[first_new:], pdir) or attempts[-1]
        best_qa = best.get("qa")
        with store.edit(pid) as px:
            for s in px["shots"]:
                if s["id"] == shot["id"]:
                    s["keyframe"] = best["path"]
                    s["attempts_keyframe"] = attempts
                    if best_qa:
                        s["qa"] = best_qa
                        s["qa_keyframe"] = best_qa
                        if best_qa.get("passed"):
                            s["v2_status"] = qa.PASSED
                            _status(s, "keyframe", "done")
                        elif budget_stopped or (not best_qa.get("hard_fail") and best_qa.get("total_score", 0) >= 65):
                            s["v2_status"] = qa.NEEDS_REVIEW
                            _status(s, "keyframe", "done", "首帧未达80分阈值，需人工复核")
                        else:
                            s["v2_status"] = "Failed"
                            _status(s, "keyframe", "failed", "；".join(best_qa.get("issues", [])[:2]) or "首帧QA未通过")
                    else:
                        s["v2_status"] = qa.PASSED
                        _status(s, "keyframe", "done")
                    if s.get("video"):
                        _status(s, "video", "stale")
                    s.pop("end_keyframe", None)       # it belonged to the previous first frame
        _planned_end_frame(pid, m, shot["id"], cur_neg)
        runs.mark_done(pid, f"keyframe:{shot['id']}")

    errs = _parallel(pid, todo, one, m.s.get("image_workers", 3), progress, "分镜首帧")
    return {"rendered": len(todo) - len(errs), "failed": len(errs), "errors": errs[:3], "mode": m.mode}


# ====================================================================== 4. voice
def _voice_for(p: dict, shot: dict, narration: bool) -> str:
    s = settings.load()
    if narration:
        if p["settings"].get("narrative_mode") == "first_person":
            lead = next((a for a in p["anchors"] if a["type"] == "character" and a.get("voice")), None)
            if lead:
                return lead["voice"]
        v = p["settings"].get("narrator_voice") or s.get("narrator_voice", "Ethan")
        used = {a.get("voice") for a in p["anchors"] if a["type"] == "character"}
        if v in used and not p["settings"].get("narrator_voice"):
            v = next((x["id"] for x in VOICES if x["id"] not in used and x["id"] in ("Kai", "Neil", "Eldric Sage", "Elias", "Maia")), v)
        return v
    a = anchor_by_name(p, shot.get("speaker", ""))
    return (a or {}).get("voice") or "Cherry"


def _old_voice(shot: dict, field: str, text_key: str) -> bool:
    """The recorded line differs from the script line now in the shot."""
    said = shot.get(field + "_text")
    return said is not None and said != (shot.get(text_key) or "")


def _voice_floor(s: dict) -> int:
    """Shortest duration a shot can have once its voice is recorded: the recorded length(s) plus the same margin
    synth_voices adds, never below the text-based floor of the storyboard fit."""
    a, n = float(s.get("audio_len") or 0), float(s.get("narr_audio_len") or 0)
    rec = math.ceil(a + n + (0.2 if a and n else 0) + validate.VOICE_MARGIN_S) if (a or n) else 0
    return max(validate._floor_s(s), rec)


def refit_after_voice(pid: str, before_total: float) -> list[str]:
    """Release v1 dev pattern (total_off_target, verification run bench_26120894c0a326): a recorded line longer than
    the storyboard's 4-chars-per-second estimate lengthens its shot, and nothing gave that time back, so a film
    planned within the +15% budget ended over it (45 s target: planned 49 s, 53 s after voices).

    Gives back only the overflow the voices caused: when the total is now over target + 15% and higher than before
    the voices, one second at a time is taken from the shot with the most slack above its voice floor, down to the
    limit (or to the total before the voices if that was already over it). A shot whose video already exists is
    never shortened, a line is never cut, no shot is deleted, and an explicit length change by the user (no target
    rule, see crew._target) or the fixed demo story is left alone."""
    p = store.get(pid)
    target = float((p.get("settings") or {}).get("target_duration") or 0)
    if not target or llm.is_fixed_story():
        return []
    limit = target * (1 + validate.DURATION_TOLERANCE)
    with store.edit(pid) as px:
        shots = px.get("shots") or []
        try:
            total = sum(float(s.get("duration") or 0) for s in shots)
        except (TypeError, ValueError):
            return []
        goal = max(limit, before_total)
        if total <= goal:
            return []
        start = total
        for s in shots:
            s["duration"] = int(round(float(s.get("duration") or 0)))
        total = sum(s["duration"] for s in shots)
        floors = [_voice_floor(s) for s in shots]
        while total > goal:
            room = [(s["duration"] - f, -i) for i, (s, f) in enumerate(zip(shots, floors))
                    if s["duration"] > f and not s.get("video")]
            if not room:
                break
            i = -max(room)[1]
            shots[i]["duration"] -= 1
            total -= 1
    if total >= start:
        return []
    note = f"配音后镜头总时长 {start:.0f}s → {total:.0f}s（目标 {target:.0f}s，从画面余量里还回配音多占的时间，不动台词）"
    print(f"[voices] {note}")
    return [note]


VOICE_MAX_TRIES = 3


def _has_audio(pid: str, shot: dict, field: str = "audio") -> bool:
    rel = shot.get(field)
    if not rel:
        return False
    try:
        f = store.abspath(pid, rel)
        return f.exists() and f.stat().st_size >= 1000
    except Exception:  # noqa: BLE001
        return False


def shot_has_voice(pid: str, shot: dict) -> bool:
    """A dialogue shot is voiced when its .wav exists and is not empty, or the video model baked the voice in."""
    return bool(shot.get("video_has_voice")) or _has_audio(pid, shot)


def missing_dialogue_voice(p: dict) -> list[str]:
    pid = p["id"]
    return [s["id"] for s in p.get("shots") or [] if (s.get("dialogue") or "").strip() and not shot_has_voice(pid, s)]


def voice_stats(p: dict) -> dict:
    """Real numbers for the report: how many dialogue shots have a voice, which ones do not."""
    pid = p["id"]
    dlg = [s for s in p.get("shots") or [] if (s.get("dialogue") or "").strip()]
    miss = [s["id"] for s in dlg if not shot_has_voice(pid, s)]
    return {"dialogue_shots": len(dlg), "voiced": len(dlg) - len(miss), "missing": miss,
            "shots": len(p.get("shots") or [])}


def voice_summary(st: dict) -> str:
    base = f"配音 {st['voiced']}/{st['dialogue_shots']}"
    return base + (f"，缺 {'、'.join(st['missing'])}" if st["missing"] else "")


def synth_voices(pid: str, ids: list[str] | None = None, force: bool = False, progress: Progress = _noop) -> dict:
    p = store.get(pid)
    m = Media(pid)
    try:
        before_total = sum(float(s.get("duration") or 0) for s in p.get("shots") or [])
    except (TypeError, ValueError):
        before_total = 0.0
    todo = []
    for s in p["shots"]:
        if ids and s["id"] not in ids:
            continue
        if s.get("dialogue") and (force or not s.get("audio") or _old_voice(s, "audio", "dialogue")):
            todo.append((s, "dialogue"))
        if s.get("narration") and (force or not s.get("narr_audio") or _old_voice(s, "narr_audio", "narration")):
            todo.append((s, "narration"))

    def one(item):
        shot, kind = item
        _check(pid)
        text = shot["dialogue"] if kind == "dialogue" else shot["narration"]
        voice = _voice_for(p, shot, kind == "narration")
        instr = _tts_instructions(p, shot, kind == "narration")
        out = store.project_dir(pid) / "audio" / f"{shot['id']}_{kind}_{int(time.time()*1000)}.wav"
        last_exc: Exception | None = None
        dur = 0.0
        for attempt in range(VOICE_MAX_TRIES):
            _check(pid)
            try:
                m.tts(text, out, voice, instructions=instr, language=(p.get("settings") or {}).get("language", "zh"))
                dur = media.wav_duration(out)
                if not out.exists() or out.stat().st_size < 1000 or dur <= 0.05:
                    raise RuntimeError("配音文件为空")
                last_exc = None
                break
            except Cancelled:
                raise
            except Exception as e:  # noqa: BLE001
                last_exc = e
                out.unlink(missing_ok=True)
                if attempt + 1 < VOICE_MAX_TRIES:
                    time.sleep(min(4.0, 0.8 * (2 ** attempt)) if m.mode == "real" else 0)
        if last_exc is not None:
            with store.edit(pid) as px:
                for s in px["shots"]:
                    if s["id"] == shot["id"]:
                        _status(s, "audio" if kind == "dialogue" else "narr_audio", "failed",
                                f"配音失败（已重试 {VOICE_MAX_TRIES} 次）：{str(last_exc)[:120]}")
            raise RuntimeError(f"{shot['id']} 配音失败：{str(last_exc)[:120]}")
        field = "audio" if kind == "dialogue" else "narr_audio"
        with store.edit(pid) as px:
            for s in px["shots"]:
                if s["id"] == shot["id"]:
                    s[field] = store.rel(pid, out)
                    s[field + "_len"] = round(dur, 2)
                    s[field + "_text"] = text
                    other = s.get("narr_audio_len", 0) if kind == "dialogue" else s.get("audio_len", 0)
                    need = math.ceil(dur + (other + 0.2 if other else 0) + validate.VOICE_MARGIN_S)
                    if need > s["duration"]:
                        s["duration"] = min(15, need)
                    _status(s, "audio", "done")
                    if kind == "dialogue" and s.get("video") and s.get("video_has_voice"):
                        _status(s, "video", "stale")

    errs = _parallel(pid, todo, one, 4, progress, "配音")
    fitted = refit_after_voice(pid, before_total) if todo else []
    return {"lines": len(todo) - len(errs), "failed": len(errs), "errors": errs[:3], "fitted": fitted,
            "voice": voice_stats(store.get(pid))}


# ====================================================================== 5. video (with V2 multi-frame QA & retry)
def _generate_end_keyframe(pid: str, m: Media, pp: dict, shot: dict, anchors: list[dict],
                           first_kf: Path | None, end_prompt: str, neg: str) -> Path:
    """Generate a geometrically consistent ending keyframe conditioned on the first keyframe + scene anchors."""
    pdir = store.project_dir(pid)
    out = pdir / "keyframes" / f"{shot['id']}_end_{int(time.time()*1000)}.png"
    refs: list[Path] = []
    if first_kf and first_kf.exists():
        refs.append(first_kf)
    for a in anchors:
        if a.get("image"):
            ap = store.abspath(pid, a["image"])
            if ap.exists() and ap not in refs:
                refs.append(ap)
    pos, _ = _style(pp)
    lines = []
    if first_kf and first_kf.exists():
        lines.append("参考图1是本镜头的起始首帧，请严格保持完全一致的摄影机机位、焦距、透视角度与建筑/环境主体位置结构不变，仅改变光线和状态！")
    lines.append(f"镜头结束瞬间画面（{shot.get('shot_size')}，{shot.get('angle')}）：{end_prompt}")
    lines.append(f"画幅 {pp['settings']['aspect']}，电影级写实画面，不要出现任何文字、字幕或水印。")
    if pos:
        lines.append(f"画风：{pos}")
    m.image("\n".join(lines), out, media.image_size_param(pp["settings"]["aspect"]), refs=refs[:6], negative=neg)
    return out


def _planned_end_frame(pid: str, m: Media, sid: str, neg: str) -> None:
    """Generate the end frame planned with the storyboard (W4). A failure is recorded and the shot
    continues from its first frame only."""
    pp = store.get(pid)
    shot = next(x for x in pp["shots"] if x["id"] == sid)
    wanted, reason = end_frame_plan(shot, m.s, m.s.get("video_mode", "i2v"))
    if reason:
        with store.edit(pid) as px:
            sx = next(x for x in px["shots"] if x["id"] == sid)
            sx["notes"] = [n for n in sx.get("notes") or [] if "尾帧" not in n] + [reason]
    if not wanted or shot.get("end_keyframe") or not shot.get("keyframe"):
        return
    try:
        out = _generate_end_keyframe(pid, m, pp, shot, shot_anchors(pp, shot),
                                     store.abspath(pid, shot["keyframe"]), shot["end_image_prompt"], neg)
    except (Cancelled, qa.BudgetExceededError):
        raise
    except Exception as e:  # noqa: BLE001
        with store.edit(pid) as px:
            _status(next(x for x in px["shots"] if x["id"] == sid), "end_keyframe", "failed", str(e))
        return
    with store.edit(pid) as px:
        sx = next(x for x in px["shots"] if x["id"] == sid)
        sx["end_keyframe"] = store.rel(pid, out)
        sx.setdefault("history", []).append(sx["end_keyframe"])
        _status(sx, "end_keyframe", "done")


def render_videos(pid: str, ids: list[str] | None = None, force: bool = False, progress: Progress = _noop,
                  mode: str | None = None, review: bool | None = None) -> dict:
    s0 = settings.load()
    mode = mode or s0.get("video_mode", "i2v")
    p = store.get(pid)
    ensure_prompts(pid, ids)
    p = store.get(pid)
    if mode in ("i2v", "animatic"):
        need_kf = [s["id"] for s in p["shots"] if (not ids or s["id"] in ids)
                   and (not s.get("keyframe") or s.get("status", {}).get("keyframe") in ("stale", "failed"))]
        if need_kf:
            render_keyframes(pid, need_kf, progress=progress)
    drive = s0.get("dialogue_audio", "tts_drive")
    if drive in ("tts_drive", "overlay"):
        need_v = [s["id"] for s in p["shots"] if (not ids or s["id"] in ids) and
                  ((s.get("dialogue") and (not s.get("audio") or _old_voice(s, "audio", "dialogue")))
                   or (s.get("narration") and (not s.get("narr_audio") or _old_voice(s, "narr_audio", "narration"))))]
        if need_v:
            synth_voices(pid, need_v, progress=progress)
    p = store.get(pid)
    m = Media(pid)
    real_run = m.mode == "real" and mode != "animatic"
    # W8: workflow checks always run on real clips; judging the picture with a model is optional
    model_review = real_run and bool(s0.get("video_review", False) if review is None else review)
    max_tries = max(1, int(s0.get("video_max_attempts", 1))) if real_run else 1
    threshold = float(s0.get("qa_threshold", 80))

    todo = [s for s in p["shots"] if (not ids or s["id"] in ids)
            and (force or not s.get("video") or s.get("status", {}).get("video") in ("stale", "failed"))]
    _, base_neg = _style(p)
    aspect = p["settings"]["aspect"]
    pdir = store.project_dir(pid)

    base_mode, base_review, base_tries = mode, model_review, max_tries

    def one(shot):
        mode, model_review, max_tries = base_mode, base_review, base_tries     # per-shot policy below may change them
        _check(pid)
        _set_shot(pid, shot["id"], status={**shot.get("status", {}), "video": "running"}, v2_status="Generating")
        try:
            _require_prompts(next(x for x in store.get(pid)["shots"] if x["id"] == shot["id"]))
        except RuntimeError as e:
            with store.edit(pid) as px:
                sx = next(x for x in px["shots"] if x["id"] == shot["id"])
                sx["v2_status"] = "Failed"
                _status(sx, "video", "failed", str(e))
            raise
        _planned_end_frame(pid, m, shot["id"], base_neg)
        pp = store.get(pid)
        shot_now = next(x for x in pp["shots"] if x["id"] == shot["id"])
        anchors = shot_anchors(pp, shot_now)
        valid_anchors = [a for a in anchors if a.get("image")]
        refs = [store.abspath(pid, a["image"]) for a in valid_anchors]
        ref_names = [a["name"] for a in valid_anchors]
        drives_lips = bool(shot_now.get("dialogue")) and resolve_dialogue_strategy(shot_now, m.s) in ("wan3_drive", "tts_drive", "post_lipsync", "wan3_native")
        mode = v54.shot_video_mode(shot_now, base_mode, m.s, len(refs), drives_lips)
        model_review, max_tries = v54.qa_plan(shot_now, anchors, m.s, base_review, base_tries, real_run)
        if mode != base_mode:
            with store.edit(pid) as px:
                sx = next(x for x in px["shots"] if x["id"] == shot["id"])
                sx["notes"] = [n for n in sx.get("notes") or [] if "参考图" not in n] + [f"多角色/关键道具镜头，用 {len(refs)} 张参考图生成（r2v）"]

        # Fast path for mock / animatic mode (preserves 100% compatibility with offline unit tests)
        if not real_run:
            kf = store.abspath(pid, shot_now["keyframe"]) if shot_now.get("keyframe") else None
            end_kf = store.abspath(pid, shot_now["end_keyframe"]) if shot_now.get("end_keyframe") else None
            prompt = (shot_now.get("video_prompt") or shot_now.get("action", "")) + f" 镜头运动：{shot_now.get('movement', '固定')}。"
            if mode == "r2v" and refs:
                prompt = "；".join(f"图{i}是【{a['name']}】" for i, a in enumerate(valid_anchors, 1)) + "。" + prompt
            audio = None
            has_voice = False
            use_audio, line_prompt, has_voice = dialogue_input(shot_now, m.s, mode, end_kf)
            prompt += line_prompt
            if use_audio:
                audio = store.abspath(pid, shot_now["audio"])
            dur = shot_now["duration"]
            out = pdir / "videos" / f"{shot['id']}_{int(time.time()*1000)}.mp4"
            if audio is not None:
                alen = shot_now.get("audio_len") or media.wav_duration(audio)
                dur = int(min(15, max(dur, math.ceil(alen + 0.6))))
                if m.mode == "real":
                    audio = media.pad_audio(audio, pdir / "audio" / f"{shot['id']}_drive.wav",
                                            min_sec=max(3.0, min(dur, alen + 0.5)))
            try:
                fallback_err = ""
                if m.mode == "real":
                    path, real = m.video(prompt, out, mode=mode, image=kf, last_image=end_kf, refs=refs, audio=audio,
                                         duration=dur, aspect=aspect, negative=base_neg, movement=shot_now.get("movement", ""), shot=shot_now)
                else:
                    path, real = m.video(prompt, out, mode=mode, image=kf, refs=refs, audio=audio, duration=dur,
                                         aspect=aspect, negative=base_neg, movement=shot_now.get("movement", ""), shot=shot_now)
                with store.edit(pid) as px:
                    for s in px["shots"]:
                        if s["id"] == shot["id"]:
                            s["video"] = store.rel(pid, path)
                            s["video_real"] = real
                            s["video_has_voice"] = bool(real and has_voice)
                            s["video_line"] = s.get("dialogue", "") if s["video_has_voice"] else ""
                            s.pop("video_voice_stale", None)
                            s["notes"] = [n for n in s.get("notes") or [] if "尾帧" in n or "多角色/关键道具镜头" in n] + m.take_notes()
                            s.setdefault("history_video", []).append(s["video"])
                            s["v2_status"] = qa.PASSED
                            _status(s, "video", "done", fallback_err)
                    px["output"] = {**px.get("output", {}), "stale": True}
                runs.mark_done(pid, f"video:{shot['id']}")
                return
            except Exception as e:
                with store.edit(pid) as px:
                    for s in px["shots"]:
                        if s["id"] == shot["id"]:
                            s["v2_status"] = "Failed"
                            _status(s, "video", "failed", str(e))
                raise

        # V2/V3 Real Multi-Frame QA + Up-to-3 Diagnostic Retries + Best-Candidate Selection
        attempts = list(shot_now.get("attempts_video") or [])
        first_new = len(attempts)
        cur_img_p = shot_now.get("image_prompt") or shot_now.get("action", "")
        cur_vid_p = shot_now.get("video_prompt") or shot_now.get("action", "")
        cur_neg = physics_negative(shot_now, base_neg)
        cur_kf = store.abspath(pid, shot_now["keyframe"]) if shot_now.get("keyframe") else None
        cur_end_kf = store.abspath(pid, shot_now["end_keyframe"]) if shot_now.get("end_keyframe") else None
        budget_stopped = False
        last_err = ""

        for try_idx in range(1, max_tries + 1):
            _check(pid)
            _set_shot(pid, shot["id"], v2_status="Generating")
            prompt = cur_vid_p + f" 镜头运动：{shot_now.get('movement', '固定')}。"
            if mode == "r2v" and refs:
                prompt = "；".join(f"图{i}是【{a['name']}】" for i, a in enumerate(valid_anchors, 1)) + "。" + prompt

            audio = None
            has_voice = False
            use_audio, line_prompt, has_voice = dialogue_input(shot_now, m.s, mode, cur_end_kf)
            prompt += line_prompt
            if use_audio:
                audio = store.abspath(pid, shot_now["audio"])

            dur = shot_now["duration"]
            if audio is not None:
                alen = shot_now.get("audio_len") or media.wav_duration(audio)
                dur = int(min(15, max(dur, math.ceil(alen + 0.6))))
                audio = media.pad_audio(audio, pdir / "audio" / f"{shot['id']}_drive.wav",
                                        min_sec=max(3.0, min(dur, alen + 0.5)))

            out = pdir / "videos" / f"{shot['id']}_{int(time.time()*1000)}.mp4"
            dropped = []
            try:
                try:
                    path, real = m.video(
                        prompt, out, mode=mode, image=cur_kf, last_image=cur_end_kf, refs=refs,
                        audio=audio, duration=dur, aspect=aspect, negative=cur_neg, movement=shot_now.get("movement", ""),
                        shot=shot_now)
                except DashScopeError as e_aud:
                    if audio is not None and e_aud.category == "Invalid Parameters":
                        has_voice = False
                        path, real = m.video(
                            prompt, out, mode=mode, image=cur_kf, last_image=cur_end_kf, refs=refs,
                            audio=None, duration=dur, aspect=aspect, negative=cur_neg, movement=shot_now.get("movement", ""),
                            shot=shot_now)
                        dropped = [f"视频接口拒绝配音驱动（{str(e_aud)[:80]}），本次未发送配音，改为后期混音"]
                    else:
                        raise
            except qa.BudgetExceededError as be:
                budget_stopped = True
                last_err = str(be)
                break
            except Exception as e:
                last_err = str(e)
                if try_idx >= max_tries:
                    break
                cur_vid_p = f"{cur_vid_p}（重试修正参数与镜头运动稳定性）"
                continue

            rel_vid = store.rel(pid, path)
            notes = dropped + m.take_notes()
            line_said = shot_now.get("dialogue", "") if (real and has_voice) else ""
            rel_kf = store.rel(pid, cur_kf) if cur_kf and cur_kf.exists() else shot_now.get("keyframe", "")
            rel_end_kf = store.rel(pid, cur_end_kf) if cur_end_kf and cur_end_kf.exists() else ""

            _set_shot(pid, shot["id"], v2_status=qa.CHECKING)
            try:
                if model_review:
                    eval_shot_view = {
                        **shot_now,
                        "image_prompt": cur_img_p,
                        "video_prompt": cur_vid_p,
                        "video_has_voice": bool(real and has_voice),
                    }
                    qa_res = qa.evaluate_shot_video(pid, pp, eval_shot_view, path, refs, ref_names, threshold=threshold)
                else:           # W8: only errors of the workflow itself
                    qa_res = qa.check_video_workflow(pid, pp, {**shot_now, "video_has_voice": bool(real and has_voice)}, path)
            except qa.BudgetExceededError as be:
                budget_stopped = True
                last_err = str(be)
                qa_res = {"total_score": 0.0, "passed": False, "hard_fail": False, "issues": [str(be)]}

            att_rec = {
                "attempt": len(attempts) + 1,
                "source": "V2",
                "ts": time.time(),
                "model": (route_model(shot_now, mode=mode, audio=audio if has_voice else None, last_image=cur_end_kf, s=m.s)
                          or m.s.get("video_model", "wan2.7-i2v")),
                "mode": "i2v_flf" if cur_end_kf else mode,
                "keyframe": rel_kf,
                "end_keyframe": rel_end_kf,
                "image_prompt": cur_img_p,
                "video_prompt": cur_vid_p,
                "negative_prompt": cur_neg,
                "path": rel_vid,
                "video_real": real,
                "video_has_voice": bool(real and has_voice),
                "video_line": line_said,
                "notes": notes,
                "qa": qa_res,
            }
            attempts.append(att_rec)
            with store.edit(pid) as px:
                sx = next(x for x in px["shots"] if x["id"] == shot["id"])
                sx.setdefault("history_video", [])
                if rel_vid not in sx["history_video"]:
                    sx["history_video"].append(rel_vid)
                sx["attempts_video"] = attempts
                sx["notes"] = [n for n in sx.get("notes") or [] if "尾帧" in n or "多角色/关键道具镜头" in n] + notes

            if qa_res.get("passed") or budget_stopped or needs_new_voice(qa_res, shot_now, m.s):
                break

            if try_idx < max_tries:
                if not model_review:        # nothing to diagnose from; repeat the same request
                    continue
                try:
                    rw = qa.diagnose_and_rewrite(pid, pp, {**shot_now, "image_prompt": cur_img_p, "video_prompt": cur_vid_p}, qa_res, try_idx)
                    cur_img_p = rw["image_prompt"]
                    cur_vid_p = rw["video_prompt"]
                    if rw.get("negative_prompt"):
                        cur_neg = f"{base_neg}，{rw['negative_prompt']}".strip("，")
                    if rw.get("rerender_keyframe"):
                        new_kf = pdir / "keyframes" / f"{shot['id']}_r{try_idx}_{int(time.time()*1000)}.png"
                        m.image(
                            keyframe_prompt(pp, shot_now, anchors, override_prompt=cur_img_p),
                            new_kf, media.image_size_param(aspect), refs=refs[:9], negative=cur_neg,
                        )
                        cur_kf = new_kf
                        with store.edit(pid) as px:
                            sx = next(x for x in px["shots"] if x["id"] == shot["id"])
                            sx.setdefault("history", []).append(store.rel(pid, new_kf))
                    if rw.get("use_end_frame") and rw.get("end_image_prompt") and not end_frame_blocked(shot_now, m.s):
                        cur_end_kf = _generate_end_keyframe(pid, m, pp, shot_now, anchors, cur_kf, rw["end_image_prompt"], cur_neg)
                except qa.BudgetExceededError as be:
                    budget_stopped = True
                    last_err = str(be)
                    break

        best = qa.pick_best_attempt(attempts[first_new:], pdir)
        if not best:
            with store.edit(pid) as px:
                sx = next(x for x in px["shots"] if x["id"] == shot["id"])
                sx["v2_status"] = qa.NEEDS_REVIEW if budget_stopped else "Failed"
                _status(sx, "video", "failed", last_err or "视频生成失败")
            raise RuntimeError(last_err or f"{shot['id']} 视频生成失败")

        best_qa = best.get("qa") or {}
        with store.edit(pid) as px:
            sx = next(x for x in px["shots"] if x["id"] == shot["id"])
            sx["video"] = best["path"]
            if best.get("keyframe"):
                sx["keyframe"] = best["keyframe"]
            if best.get("end_keyframe"):
                sx["end_keyframe"] = best["end_keyframe"]
            if best.get("image_prompt"):
                sx["image_prompt"] = best["image_prompt"]
            if best.get("video_prompt"):
                sx["video_prompt"] = best["video_prompt"]
            sx["video_real"] = bool(best.get("video_real", True))
            sx["video_has_voice"] = bool(best.get("video_has_voice", False))
            _put_line(sx, best)
            sx["attempts_video"] = attempts
            sx["qa_video"] = best_qa
            sx["qa"] = best_qa
            sx["v2_status"] = qa.v2_status_for(best_qa, budget_stopped=budget_stopped)
            if sx["v2_status"] == qa.PASSED:
                _status(sx, "video", "done")
            elif sx["v2_status"] == qa.NEEDS_REVIEW:
                _status(sx, "video", "done", last_err or "；".join(best_qa.get("review_reasons") or best_qa.get("issues") or [])
                        or f"QA得分 {best_qa.get('total_score')}/100 未过阈值，转人工审核")
            else:
                sx["v2_status"] = "Failed"
                _status(sx, "video", "failed", "；".join((best_qa.get("hard_fail_reasons") or best_qa.get("issues", []))[:2]) or "QA未通过")
            px["output"] = {**px.get("output", {}), "stale": True}
        runs.mark_done(pid, f"video:{shot['id']}")

    errs = _parallel(pid, todo, one, m.s.get("video_workers", 2), progress, "镜头视频")
    return {"rendered": len(todo) - len(errs), "failed": len(errs), "errors": errs[:3], "mode": m.mode if mode != "animatic" else "animatic"}


# ====================================================================== V2 full-project QA & multi-candidate remediation
def review_all_shots(pid: str, ids: list[str] | None = None, *, check_audio: bool = True,
                     record_v1_baseline: bool = False, progress: Progress = _noop) -> dict:
    """Run the 7-dimension QA engine across all (or specified) shots of an existing project."""
    p = store.get(pid)
    s0 = settings.load()
    threshold = float(s0.get("qa_threshold", 80))
    targets = [s for s in p["shots"] if not ids or s["id"] in ids]

    def one(shot):
        _check(pid)
        sid = shot["id"]
        if _human_locked(shot):          # a person already decided on this video: keep it
            runs.mark_done(pid, f"review:{sid}")
            return
        _set_shot(pid, sid, v2_status=qa.CHECKING)
        pp = store.get(pid)
        s_now = next(x for x in pp["shots"] if x["id"] == sid)
        anchors = shot_anchors(pp, s_now)
        valid_anchors = [a for a in anchors if a.get("image")]
        refs = [store.abspath(pid, a["image"]) for a in valid_anchors]
        ref_names = [a["name"] for a in valid_anchors]

        kf_qa = None
        if s_now.get("keyframe"):
            kf_path = store.abspath(pid, s_now["keyframe"])
            if kf_path.exists():
                kf_qa = qa.evaluate_keyframe(pid, pp, s_now, kf_path, refs, ref_names, threshold=threshold)

        vid_qa = None
        if s_now.get("video"):
            vid_path = store.abspath(pid, s_now["video"])
            if vid_path.exists():
                vid_qa = qa.evaluate_shot_video(pid, pp, s_now, vid_path, refs, ref_names,
                                                threshold=threshold, check_audio=check_audio)

        with store.edit(pid) as px:
            sx = next(x for x in px["shots"] if x["id"] == sid)
            if kf_qa:
                sx["qa_keyframe"] = kf_qa
            if vid_qa:
                sx["qa_video"] = vid_qa
                sx["qa"] = vid_qa
                if record_v1_baseline and "v1_qa_video" not in sx:
                    sx["v1_qa_video"] = vid_qa
                # Seed attempts_video with the existing baseline asset so future retries compare against it
                atts = list(sx.get("attempts_video") or [])
                if not any(a.get("path") == sx.get("video") for a in atts):
                    atts.insert(0, {
                        "attempt": 0,
                        "source": "V1" if record_v1_baseline else "existing",
                        "ts": time.time(),
                        "model": "wan2.7-i2v (V1)",
                        "mode": "i2v",
                        "keyframe": sx.get("keyframe", ""),
                        "image_prompt": sx.get("image_prompt", ""),
                        "video_prompt": sx.get("video_prompt", ""),
                        "path": sx.get("video", ""),
                        "video_real": bool(sx.get("video_real", True)),
                        "video_has_voice": bool(sx.get("video_has_voice", False)),
                        "qa": vid_qa,
                    })
                    sx["attempts_video"] = atts
                if not _human_locked(sx):
                    sx["v2_status"] = qa.v2_status_for(vid_qa)
        runs.mark_done(pid, f"review:{sid}")

    errs = _parallel(pid, targets, one, 3, progress, "全量分镜质检")
    p_after = store.get(pid)
    passed = [s["id"] for s in p_after["shots"] if s.get("v2_status") == qa.PASSED]
    failed = [s["id"] for s in p_after["shots"] if s.get("v2_status") in (qa.FAILED, qa.NEEDS_REVIEW)]
    return {"checked": len(targets), "passed": passed, "needs_fix": failed, "errors": errs}


def _apply_plan_extras(pid: str, sid: str, plan: dict, anchors: list[dict], refs: list[Path]) -> tuple[list[dict], list[Path], dict]:
    """Apply the parts of a repair plan that go beyond prompts.

    - revised_action: the script itself was self-contradictory (found by the QA judges); store the
      repaired action, keep the original and the reason, so QA judges the next attempt against it.
    - exclude_refs: anchor reference images that show the opposite of the required state (a lit
      lighthouse for a shot that needs it dark) are left out of image generation.
    Returns (anchors, refs, shot) for the next generation."""
    excl = set(plan.get("exclude_refs") or [])
    if plan.get("revised_action"):
        with store.edit(pid) as px:
            sx = next(x for x in px["shots"] if x["id"] == sid)
            if sx.get("action") != plan["revised_action"]:
                sx.setdefault("action_v1", sx.get("action", ""))
                sx.setdefault("script_revisions", []).append({
                    "ts": time.time(), "from": sx.get("action", ""), "to": plan["revised_action"],
                    "reason": plan.get("revision_reason") or "QA 发现剧本对结束状态的要求自相矛盾"})
                sx["action"] = plan["revised_action"]
    pp = store.get(pid)
    shot_now = next(x for x in pp["shots"] if x["id"] == sid)
    if excl:
        keep = [a for a in anchors if a.get("name") not in excl]
        refs = [store.abspath(pid, a["image"]) for a in keep if a.get("image")]
        anchors = keep
    return anchors, refs, shot_now


def _with_human_request(shot: dict, q: dict) -> dict:
    """Put a reviewer's repair request (spec §9.3.1) in front of the issues the rewriter reads."""
    req = (shot.get("human_fix_request") or "").strip()
    if not req:
        return q
    return {**q, "issues": [f"人工审核要求：{req}", *(q.get("issues") or [])]}


def remediate_shot(pid: str, sid: str, *, num_candidates: int = 1, max_retries: int | None = None,
                   override_plan: dict | None = None) -> dict:
    """Remediate a single shot: supports multi-candidate side-by-side generation (e.g. S10)
    or first+last-frame state-transition generation (e.g. S01) + diagnostic retries."""
    s0 = settings.load()
    threshold = float(s0.get("qa_threshold", 80))
    max_tries = int(max_retries if max_retries is not None else s0.get("max_retries", 3))
    drive = s0.get("dialogue_audio", "tts_drive")
    m = Media(pid)
    pdir = store.project_dir(pid)
    ensure_prompts(pid, [sid])

    pp = store.get(pid)
    shot_now = next(x for x in pp["shots"] if x["id"] == sid)
    _, base_neg = _style(pp)
    aspect = pp["settings"]["aspect"]
    anchors = shot_anchors(pp, shot_now)
    valid_anchors = [a for a in anchors if a.get("image")]
    refs = [store.abspath(pid, a["image"]) for a in valid_anchors]
    ref_names = [a["name"] for a in valid_anchors]

    attempts = list(shot_now.get("attempts_video") or [])
    prev_qa = shot_now.get("qa_video") or shot_now.get("qa") or {"issues": ["画面需要优化提升"], "total_score": 0}

    # Cheapest repair first (spec §4.1.1): a narration that names the change too early is fixed in
    # the timeline, not by generating new video.
    nt = prev_qa.get("narration_timing") or {}
    if (override_plan is None and nt.get("verdict") == "too_early"
            and (nt.get("fix_plan") or {}).get("option") in ("delay_narration", "move_to_next") and attempts):
        fx = fix_narration_timing(pid, sid)
        if (fx.get("applied") or {}).get("applied"):
            cur = next((a for a in attempts if a.get("path") == shot_now.get("video")), None)
            if cur and cur.get("qa"):
                cur["qa"] = {**cur["qa"], "qa_version": f"{qa.QA_VERSION}-pre-timing-fix"}
            res = _finalize_shot_selection(pid, sid, attempts, False)
            res["timing_fix"] = fx
            return res

    total_runs = max(num_candidates, 1)
    budget_stopped = False

    for run_idx in range(1, total_runs + 1):
        _check(pid)
        # Build plan for this candidate / retry
        if override_plan and run_idx == 1:
            plan = dict(override_plan)
        elif override_plan and num_candidates > 1:
            # Slight variation per candidate in multi-candidate mode (e.g. S10)
            plan = dict(override_plan)
            variants = [
                "",
                "光影更加柔和细腻，特写景深突出眼角晶莹泪珠与温暖笑容的层次感。",
                "电影级微距质感，楼梯间微弱暖光映亮脸庞，人物神情真挚动人，手部动作自然清晰。",
            ]
            extra = variants[(run_idx - 1) % len(variants)]
            if extra:
                plan["image_prompt"] = f"{plan['image_prompt']} {extra}"
                plan["video_prompt"] = f"{plan['video_prompt']} {extra}"
        else:
            # use whichever verdict is newer: the last attempt's, or a later re-review of the chosen video
            last_q = (attempts[-1].get("qa") if attempts else None) or {}
            latest_fail_qa = prev_qa if float(prev_qa.get("ts") or 0) > float(last_q.get("ts") or 0) else (last_q or prev_qa)
            latest_fail_qa = _with_human_request(shot_now, latest_fail_qa)
            plan = qa.diagnose_and_rewrite(pid, pp, {**shot_now, "_last_mode": attempts[-1].get("mode", "") if attempts else ""},
                                           latest_fail_qa, run_idx)

        gen_anchors, gen_refs, shot_now = _apply_plan_extras(pid, sid, plan, anchors, refs)
        cur_img_p = plan.get("image_prompt") or shot_now.get("image_prompt") or shot_now.get("action", "")
        cur_vid_p = plan.get("video_prompt") or shot_now.get("video_prompt") or shot_now.get("action", "")
        cur_neg = f"{base_neg}，{plan.get('negative_prompt', '')}".strip("，")

        try:
            _set_shot(pid, sid, v2_status="Generating", status={**shot_now.get("status", {}), "video": "running"})
            cur_kf = store.abspath(pid, shot_now["keyframe"]) if shot_now.get("keyframe") else None
            if plan.get("rerender_keyframe", True) or cur_kf is None or not cur_kf.exists():
                kf_out = pdir / "keyframes" / f"{sid}_v2c{run_idx}_{int(time.time()*1000)}.png"
                m.image(
                    keyframe_prompt(pp, shot_now, gen_anchors, override_prompt=cur_img_p),
                    kf_out, media.image_size_param(aspect), refs=gen_refs[:9], negative=cur_neg,
                )
                cur_kf = kf_out
                with store.edit(pid) as px:
                    sx = next(x for x in px["shots"] if x["id"] == sid)
                    sx.setdefault("history", []).append(store.rel(pid, kf_out))

            cur_end_kf = None
            if (not plan.get("rerender_keyframe") and shot_now.get("end_keyframe")
                    and not end_frame_blocked(shot_now, m.s)):      # keep the planned end frame (W4)
                cur_end_kf = store.abspath(pid, shot_now["end_keyframe"])
            if plan.get("use_end_frame") and plan.get("end_image_prompt") and not end_frame_blocked(shot_now, m.s):
                cur_end_kf = _generate_end_keyframe(pid, m, pp, shot_now, gen_anchors, cur_kf, plan["end_image_prompt"], cur_neg)

            audio = None
            has_voice = False
            use_audio, line_prompt, has_voice = dialogue_input(shot_now, m.s, "i2v", cur_end_kf)
            if use_audio:
                audio = store.abspath(pid, shot_now["audio"])

            dur = shot_now["duration"]
            if audio is not None:
                alen = shot_now.get("audio_len") or media.wav_duration(audio)
                dur = int(min(15, max(dur, math.ceil(alen + 0.6))))
                audio = media.pad_audio(audio, pdir / "audio" / f"{sid}_drive.wav",
                                        min_sec=max(3.0, min(dur, alen + 0.5)))

            vid_out = pdir / "videos" / f"{sid}_v2c{run_idx}_{int(time.time()*1000)}.mp4"
            full_vid_p = cur_vid_p + f" 镜头运动：{shot_now.get('movement', '固定')}。" + line_prompt
            vmode = "kf2v" if (cur_end_kf and plan.get("video_mode") == "kf2v") else "i2v"
            vpath, real = m.video(
                full_vid_p, vid_out, mode=vmode, image=cur_kf, last_image=cur_end_kf, refs=refs,
                audio=audio, duration=dur, aspect=aspect, negative=cur_neg, movement=shot_now.get("movement", ""),
                shot=shot_now)

            _set_shot(pid, sid, v2_status=qa.CHECKING)
            eval_view = {**shot_now, "image_prompt": cur_img_p, "video_prompt": cur_vid_p, "video_has_voice": bool(real and has_voice)}
            qa_res = qa.evaluate_shot_video(pid, pp, eval_view, vpath, refs, ref_names, threshold=threshold)

            rec = {
                "attempt": len(attempts) + 1,
                "source": f"V2-cand-{run_idx}",
                "ts": time.time(),
                "model": "wan2.2-kf2v-flash" if vmode == "kf2v" else (route_model(shot_now, mode=vmode, audio=audio, last_image=cur_end_kf, s=m.s)
                                                                  or m.s.get("video_model", "wan2.7-i2v")),
                "mode": "kf2v" if vmode == "kf2v" else ("i2v_flf" if cur_end_kf else "i2v"),
                "excluded_refs": plan.get("exclude_refs") or [],
                "action": shot_now.get("action", ""),
                "keyframe": store.rel(pid, cur_kf) if cur_kf else "",
                "end_keyframe": store.rel(pid, cur_end_kf) if cur_end_kf else "",
                "image_prompt": cur_img_p,
                "video_prompt": cur_vid_p,
                "negative_prompt": cur_neg,
                "diagnosis": plan.get("diagnosis", ""),
                "path": store.rel(pid, vpath),
                "video_real": real,
                "video_has_voice": bool(real and has_voice),
                "video_line": shot_now.get("dialogue", "") if (real and has_voice) else "",
                "qa": qa_res,
            }
            attempts.append(rec)
            with store.edit(pid) as px:
                sx = next(x for x in px["shots"] if x["id"] == sid)
                sx.setdefault("history_video", []).append(rec["path"])
                sx["attempts_video"] = attempts

            if needs_new_voice(qa_res, shot_now, m.s):
                break
            # In single-target retry mode (num_candidates == 1), stop early once QA passes; else keep going up to max_tries
            if num_candidates == 1:
                if qa_res.get("passed"):
                    break
                if run_idx == total_runs and total_runs < max_tries:
                    # Extend up to max_tries if first remediation didn't pass yet
                    return _continue_retries(pid, sid, attempts, max_tries - 1)
        except qa.BudgetExceededError:
            budget_stopped = True
            break

    return _finalize_shot_selection(pid, sid, attempts, budget_stopped)


def _continue_retries(pid: str, sid: str, attempts: list[dict], remaining: int) -> dict:
    s0 = settings.load()
    threshold = float(s0.get("qa_threshold", 80))
    drive = s0.get("dialogue_audio", "tts_drive")
    m = Media(pid)
    pdir = store.project_dir(pid)
    pp = store.get(pid)
    shot_now = next(x for x in pp["shots"] if x["id"] == sid)
    _, base_neg = _style(pp)
    aspect = pp["settings"]["aspect"]
    anchors = shot_anchors(pp, shot_now)
    valid_anchors = [a for a in anchors if a.get("image")]
    refs = [store.abspath(pid, a["image"]) for a in valid_anchors]
    ref_names = [a["name"] for a in valid_anchors]
    budget_stopped = False

    for step_idx in range(1, remaining + 1):
        _check(pid)
        latest_qa = attempts[-1].get("qa") or {}
        cur_state = {
            **shot_now,
            "image_prompt": attempts[-1].get("image_prompt") or shot_now.get("image_prompt", ""),
            "video_prompt": attempts[-1].get("video_prompt") or shot_now.get("video_prompt", ""),
            "_last_mode": attempts[-1].get("mode", ""),
        }
        try:
            plan = qa.diagnose_and_rewrite(pid, pp, cur_state, _with_human_request(shot_now, latest_qa), step_idx + 1)
            gen_anchors, gen_refs, shot_now = _apply_plan_extras(pid, sid, plan, anchors, refs)
            pp = store.get(pid)
            cur_img_p = plan["image_prompt"]
            cur_vid_p = plan["video_prompt"]
            cur_neg = f"{base_neg}，{plan.get('negative_prompt', '')}".strip("，")

            _set_shot(pid, sid, v2_status="Generating")
            cur_kf = store.abspath(pid, attempts[-1].get("keyframe") or shot_now.get("keyframe", ""))
            if plan.get("rerender_keyframe", True) or not cur_kf.exists():
                kf_out = pdir / "keyframes" / f"{sid}_v2r{step_idx}_{int(time.time()*1000)}.png"
                m.image(
                    keyframe_prompt(pp, shot_now, gen_anchors, override_prompt=cur_img_p),
                    kf_out, media.image_size_param(aspect), refs=gen_refs[:9], negative=cur_neg,
                )
                cur_kf = kf_out
                with store.edit(pid) as px:
                    sx = next(x for x in px["shots"] if x["id"] == sid)
                    sx.setdefault("history", []).append(store.rel(pid, kf_out))

            cur_end_kf = None
            if (not plan.get("rerender_keyframe") and shot_now.get("end_keyframe")
                    and not end_frame_blocked(shot_now, m.s)):      # keep the planned end frame (W4)
                cur_end_kf = store.abspath(pid, shot_now["end_keyframe"])
            if plan.get("use_end_frame") and plan.get("end_image_prompt") and not end_frame_blocked(shot_now, m.s):
                cur_end_kf = _generate_end_keyframe(pid, m, pp, shot_now, gen_anchors, cur_kf, plan["end_image_prompt"], cur_neg)

            audio = None
            has_voice = False
            use_audio, line_prompt, has_voice = dialogue_input(shot_now, m.s, "i2v", cur_end_kf)
            if use_audio:
                audio = store.abspath(pid, shot_now["audio"])

            dur = shot_now["duration"]
            if audio is not None:
                alen = shot_now.get("audio_len") or media.wav_duration(audio)
                dur = int(min(15, max(dur, math.ceil(alen + 0.6))))
                audio = media.pad_audio(audio, pdir / "audio" / f"{sid}_drive.wav",
                                        min_sec=max(3.0, min(dur, alen + 0.5)))

            vid_out = pdir / "videos" / f"{sid}_v2r{step_idx}_{int(time.time()*1000)}.mp4"
            vmode = "kf2v" if (cur_end_kf and plan.get("video_mode") == "kf2v") else "i2v"
            vpath, real = m.video(
                cur_vid_p + f" 镜头运动：{shot_now.get('movement', '固定')}。" + line_prompt,
                vid_out, mode=vmode, image=cur_kf, last_image=cur_end_kf, refs=refs,
                audio=audio, duration=dur, aspect=aspect, negative=cur_neg, movement=shot_now.get("movement", ""),
                shot=shot_now)
            _set_shot(pid, sid, v2_status=qa.CHECKING)
            eval_view = {**shot_now, "image_prompt": cur_img_p, "video_prompt": cur_vid_p, "video_has_voice": bool(real and has_voice)}
            qa_res = qa.evaluate_shot_video(pid, pp, eval_view, vpath, refs, ref_names, threshold=threshold)
            rec = {
                "attempt": len(attempts) + 1,
                "source": f"V2-retry-{step_idx+1}",
                "ts": time.time(),
                "model": "wan2.2-kf2v-flash" if vmode == "kf2v" else (route_model(shot_now, mode=vmode, audio=audio, last_image=cur_end_kf, s=m.s)
                                                                  or m.s.get("video_model", "wan2.7-i2v")),
                "mode": "kf2v" if vmode == "kf2v" else ("i2v_flf" if cur_end_kf else "i2v"),
                "excluded_refs": plan.get("exclude_refs") or [],
                "action": shot_now.get("action", ""),
                "keyframe": store.rel(pid, cur_kf),
                "end_keyframe": store.rel(pid, cur_end_kf) if cur_end_kf else "",
                "image_prompt": cur_img_p,
                "video_prompt": cur_vid_p,
                "negative_prompt": cur_neg,
                "diagnosis": plan.get("diagnosis", ""),
                "path": store.rel(pid, vpath),
                "video_real": real,
                "video_has_voice": bool(real and has_voice),
                "video_line": shot_now.get("dialogue", "") if (real and has_voice) else "",
                "qa": qa_res,
            }
            attempts.append(rec)
            with store.edit(pid) as px:
                sx = next(x for x in px["shots"] if x["id"] == sid)
                sx.setdefault("history_video", []).append(rec["path"])
                sx["attempts_video"] = attempts
            if qa_res.get("passed"):
                break
        except qa.BudgetExceededError:
            budget_stopped = True
            break

    return _finalize_shot_selection(pid, sid, attempts, budget_stopped)


def rescore_stale_attempts(pid: str, sid: str, attempts: list[dict]) -> dict:
    """Re-judge candidates whose QA came from older rules before any comparison (spec §5.4, R5).

    The old verdict is kept in the attempt's ``qa_history``; nothing is overwritten silently.
    Stops at the budget cap; candidates it could not re-judge are then left out of the
    comparison by ``qa.pick_best_attempt`` (it compares current-version results only)."""
    pdir = store.project_dir(pid)
    s0 = settings.load()
    threshold = float(s0.get("qa_threshold", 80))
    pp = store.get(pid)
    shot_now = next(x for x in pp["shots"] if x["id"] == sid)
    anchors = [a for a in shot_anchors(pp, shot_now) if a.get("image")]
    refs = [store.abspath(pid, a["image"]) for a in anchors]
    names = [a["name"] for a in anchors]
    done, skipped, stopped = [], [], False
    for a in attempts:
        q = a.get("qa") or {}
        if q.get("qa_version") == qa.QA_VERSION:
            continue
        vp = pdir / (a.get("path") or "")
        if not a.get("path") or not vp.exists():
            skipped.append(a.get("attempt"))
            continue
        if stopped:
            skipped.append(a.get("attempt"))
            continue
        view = {**shot_now, "image_prompt": a.get("image_prompt") or shot_now.get("image_prompt", ""),
                "video_prompt": a.get("video_prompt") or shot_now.get("video_prompt", ""),
                "video_has_voice": bool(a.get("video_has_voice"))}
        try:
            new_q = qa.evaluate_shot_video(pid, pp, view, vp, refs, names, threshold=threshold)
        except qa.BudgetExceededError:
            stopped = True
            skipped.append(a.get("attempt"))
            continue
        hist = list(a.get("qa_history") or [])
        if q:
            hist.append({**q, "superseded_at": time.time()})
        a["qa_history"] = hist
        a["qa"] = new_q
        done.append(a.get("attempt"))
    if done:
        with store.edit(pid) as px:
            sx = next(x for x in px["shots"] if x["id"] == sid)
            sx["attempts_video"] = attempts
    return {"rescored": done, "skipped": skipped, "budget_stopped": stopped}


def _finalize_shot_selection(pid: str, sid: str, attempts: list[dict], budget_stopped: bool) -> dict:
    pdir = store.project_dir(pid)
    rs = rescore_stale_attempts(pid, sid, attempts)
    budget_stopped = budget_stopped or rs["budget_stopped"]
    best = qa.pick_best_attempt(attempts, pdir)
    if not best:
        raise RuntimeError(f"{sid} 无有效候选版本")
    bqa = best.get("qa") or {}
    with store.edit(pid) as px:
        sx = next(x for x in px["shots"] if x["id"] == sid)
        sx["video"] = best["path"]
        if best.get("keyframe"):
            sx["keyframe"] = best["keyframe"]
        if best.get("end_keyframe"):
            sx["end_keyframe"] = best["end_keyframe"]
        else:
            sx.pop("end_keyframe", None)
        if best.get("image_prompt"):
            sx["image_prompt"] = best["image_prompt"]
        if best.get("video_prompt"):
            sx["video_prompt"] = best["video_prompt"]
        sx["video_real"] = bool(best.get("video_real", True))
        sx["video_has_voice"] = bool(best.get("video_has_voice", False))
        _put_line(sx, best)
        sx["selected_source"] = best.get("source", "V2")
        sx["attempts_video"] = attempts
        sx["qa_video"] = bqa
        sx["qa"] = bqa
        sx["v2_status"] = qa.v2_status_for(bqa, budget_stopped=budget_stopped)
        if sx["v2_status"] == qa.PASSED:
            _status(sx, "video", "done")
        elif sx["v2_status"] == qa.NEEDS_REVIEW:
            _status(sx, "video", "done", "；".join(bqa.get("review_reasons") or [])
                    or f"最高分 {bqa.get('total_score')}/100 未过阈值，需人工复核")
        else:
            sx["v2_status"] = "Failed"
            _status(sx, "video", "failed", "；".join((bqa.get("hard_fail_reasons") or bqa.get("issues", []))[:2]) or "QA未通过")
        px["output"] = {**px.get("output", {}), "stale": True}
    return {
        "shot_id": sid,
        "selected_source": best.get("source"),
        "selected_video": best["path"],
        "total_attempts": len(attempts),
        "score": bqa.get("total_score"),
        "passed": bqa.get("passed"),
        "v2_status": qa.v2_status_for(bqa, budget_stopped=budget_stopped),
        "rescored": rs["rescored"],
    }


def rescore_shot(pid: str, sid: str) -> dict:
    """Re-judge a shot's stale candidates under the current QA rules and re-pick the best (no generation)."""
    shot = next(x for x in store.get(pid)["shots"] if x["id"] == sid)
    attempts = list(shot.get("attempts_video") or [])
    if not attempts:
        raise RuntimeError(f"{sid} 没有候选版本")
    if _human_locked(shot):
        return {"shot_id": sid, "skipped": "已有人工结论，未改动"}
    return _finalize_shot_selection(pid, sid, attempts, False)


# ====================================================================== narration timing (spec §4.1.1)
def fix_narration_timing(pid: str, sid: str) -> dict:
    """Check a state-change shot's narration timing and apply the cheapest repair that needs no
    new video (delay the line, or move it to the next shot). Returns the before/after checks."""
    from .. import timing
    shot = next(x for x in store.get(pid)["shots"] if x["id"] == sid)
    before = timing.check_narration_timing(pid, shot)
    out = {"shot_id": sid, "before": before}
    if before.get("verdict") != "too_early":
        out["action"] = "none"
        return out
    plan = before["fix_plan"]
    out["applied"] = timing.apply_timing_fix(pid, sid, plan, before)
    if plan["option"] in ("delay_narration", "move_to_next"):
        shot2 = next(x for x in store.get(pid)["shots"] if x["id"] == sid)
        out["after"] = timing.check_narration_timing(pid, shot2) if shot2.get("narration") else {
            "applicable": False, "reason": "旁白已移到下一镜"}
    return out


# ====================================================================== manual review (spec §9.3.1)
def _human_locked(shot: dict) -> bool:
    """A human decision stands while the shot still uses the video that was decided on."""
    hr = shot.get("human_review") or {}
    return bool(hr) and hr.get("video") == shot.get("video") and shot.get("v2_status") in qa.HUMAN_STATUSES


def _put_line(shot: dict, attempt: dict) -> None:
    """Which dialogue line the chosen clip actually speaks (older attempts did not record it)."""
    shot.pop("video_voice_stale", None)
    if "video_line" in attempt:
        shot["video_line"] = attempt["video_line"]
    else:
        shot.pop("video_line", None)


def _apply_attempt(pid: str, sx: dict, chosen: dict) -> None:
    """Make a candidate the shot's current video (keyframe, prompts, QA follow it)."""
    if not (store.project_dir(pid) / chosen["path"]).exists():
        raise ValueError(f"候选 {chosen.get('attempt')} 的视频文件不存在")
    sx["video"] = chosen["path"]
    for k in ("keyframe", "image_prompt", "video_prompt"):
        if chosen.get(k):
            sx[k] = chosen[k]
    if chosen.get("end_keyframe"):
        sx["end_keyframe"] = chosen["end_keyframe"]
    else:
        sx.pop("end_keyframe", None)
    sx["video_real"] = bool(chosen.get("video_real", True))
    sx["video_has_voice"] = bool(chosen.get("video_has_voice", False))
    _put_line(sx, chosen)
    sx["selected_source"] = chosen.get("source", "")
    if chosen.get("qa"):
        sx["qa_video"] = chosen["qa"]
        sx["qa"] = chosen["qa"]


def _find_attempt(sx: dict, attempt) -> dict | None:
    return next((a for a in sx.get("attempts_video") or [] if int(a.get("attempt", -1)) == int(attempt)), None)


def human_review(pid: str, sid: str, decision: str, *, attempt: int | None = None, reason: str = "",
                 reviewer: str = "", fix_request: str = "") -> dict:
    """Record a human verdict on a shot (spec §5.3). AI scores are kept as they were.

    decision: "pass" -> Approved (optionally choosing which candidate to use), "fail" -> Rejected
    (optionally with a repair request for the next generation), "script_issue" -> Script Issue.
    Every verdict is also written to the calibration set (spec §5.5)."""
    from .. import calibration
    if decision not in ("pass", "fail", "script_issue"):
        raise ValueError("decision 必须是 pass / fail / script_issue")
    if not (reason or "").strip():
        raise ValueError("请填写审核理由")
    with store.edit(pid) as px:
        sx = next((x for x in px["shots"] if x["id"] == sid), None)
        if sx is None:
            raise KeyError(sid)
        before = sx.get("v2_status", "")
        chosen = None
        if decision == "pass" and attempt is not None:
            chosen = _find_attempt(sx, attempt)
            if chosen is None:
                raise ValueError(f"候选 {attempt} 不存在")
            _apply_attempt(pid, sx, chosen)
            px["output"] = {**px.get("output", {}), "stale": True}
        cur = chosen or next((a for a in sx.get("attempts_video") or [] if a.get("path") == sx.get("video")), None)
        if cur is not None and decision in ("pass", "fail"):
            cur["human"] = "approved" if decision == "pass" else "rejected"
        after = {"pass": qa.APPROVED, "fail": qa.REJECTED, "script_issue": qa.SCRIPT_ISSUE}[decision]
        rec = {"ts": time.time(), "reviewer": (reviewer or "").strip() or "reviewer", "decision": decision,
               "reason": reason.strip(), "status_before": before, "status_after": after, "video": sx.get("video", ""),
               "attempt": (cur or {}).get("attempt", attempt),
               "ai_score": (sx.get("qa_video") or {}).get("total_score")}
        if fix_request.strip():
            rec["fix_request"] = fix_request.strip()
            sx["human_fix_request"] = fix_request.strip()
        sx.setdefault("review_log", []).append(rec)
        sx["human_review"] = rec
        sx["v2_status"] = after
        q = (cur or {}).get("qa") or sx.get("qa_video") or {}
    calibration.add_label(pid=pid, sid=sid, attempt=rec["attempt"], video=rec["video"],
                          human={"pass": "ok", "fail": "bad", "script_issue": "script"}[decision],
                          source="review", qa=q, reason=rec["reason"], reviewer=rec["reviewer"])
    return rec


def use_candidate(pid: str, sid: str, attempt: int, reviewer: str = "") -> dict:
    """Switch the shot to another candidate (spec §8.2). Leaves an audit record; the status follows
    that candidate's own QA result unless a person already decided on it."""
    with store.edit(pid) as px:
        sx = next((x for x in px["shots"] if x["id"] == sid), None)
        if sx is None:
            raise KeyError(sid)
        chosen = _find_attempt(sx, attempt)
        if chosen is None:
            raise ValueError(f"候选 {attempt} 不存在")
        before = sx.get("v2_status", "")
        _apply_attempt(pid, sx, chosen)
        h = chosen.get("human")
        sx["v2_status"] = qa.APPROVED if h == "approved" else qa.REJECTED if h == "rejected" else qa.v2_status_for(chosen.get("qa"))
        rec = {"ts": time.time(), "reviewer": (reviewer or "").strip() or "reviewer", "decision": "select",
               "reason": "切换当前使用的候选", "status_before": before, "status_after": sx["v2_status"],
               "video": sx["video"], "attempt": chosen.get("attempt")}
        sx.setdefault("review_log", []).append(rec)
        sx.pop("human_review", None)
        px["output"] = {**px.get("output", {}), "stale": True}
        return rec


def migrate_statuses(pid: str) -> int:
    """Rename V2.0-V2.2 status names to the spec §5.3 names; QA records are not touched."""
    n = 0
    with store.edit(pid) as px:
        for sx in px.get("shots", []):
            st = sx.get("v2_status")
            new = qa.normalize_status(st)
            if st == "Failed" and (sx.get("human_review") or {}).get("decision") == "fail":
                new = qa.REJECTED
            if new != st:
                sx["v2_status"] = new
                n += 1
    return n


def review_queue(pid: str) -> dict:
    """Everything the review screen needs: shots awaiting a person, plus counts for the report."""
    p = store.get(pid)
    items = []
    for s in p["shots"]:
        q = s.get("qa_video") or {}
        st = qa.normalize_status(s.get("v2_status"))
        if st not in (qa.NEEDS_REVIEW, qa.SCRIPT_ISSUE, qa.FAILED, qa.REJECTED) and not s.get("review_log"):
            continue
        reasons = list(q.get("review_reasons") or [])
        if not reasons and st == qa.NEEDS_REVIEW:
            sc = q.get("total_score")
            reasons.append(f"模型评分 {sc}/100" if sc is not None else "预算停止或无法判断")
        items.append({
            "id": s["id"], "status": st, "reasons": reasons, "video": s.get("video", ""),
            "narration": s.get("narration", ""), "dialogue": s.get("dialogue", ""), "action": s.get("action", ""),
            "qa": {k: q.get(k) for k in ("total_score", "passed", "hard_fail", "hard_fail_reasons", "l1_failures", "flags",
                                         "issues", "qa_version", "state_confirmation", "lip_sync", "narration_timing",
                                         "sampled_frames", "frame_progression", "audio_check")},
            "candidates": [{"attempt": a.get("attempt"), "source": a.get("source"), "path": a.get("path"),
                            "mode": a.get("mode"), "score": (a.get("qa") or {}).get("total_score"),
                            "hard_fail": (a.get("qa") or {}).get("hard_fail"), "human": a.get("human"),
                            "qa_version": (a.get("qa") or {}).get("qa_version"),
                            "in_use": a.get("path") == s.get("video")} for a in s.get("attempts_video") or []],
            "review_log": s.get("review_log") or [],
        })
    sts = [qa.normalize_status(s.get("v2_status")) for s in p["shots"]]
    counts = {"passed": sts.count(qa.PASSED), "approved": sts.count(qa.APPROVED),
              "needs_review": sts.count(qa.NEEDS_REVIEW), "failed": sts.count(qa.FAILED),
              "rejected": sts.count(qa.REJECTED), "script_issue": sts.count(qa.SCRIPT_ISSUE), "total": len(sts)}
    counts["accepted"] = counts["passed"] + counts["approved"]
    return {"items": items, "counts": counts}


# ====================================================================== 6. assemble


def ai_music(pid: str, seconds: float) -> dict:
    """Reuse the project's earlier AI score if it has one. V6: no new music is generated (AUDIO_REMOVED)."""
    p = store.get(pid)
    cached = p.get("ai_bgm") or {}
    if cached.get("path") and store.abspath(pid, cached["path"]).exists() and float(cached.get("requested", 0)) >= seconds - 1:
        return cached
    raise RuntimeError(AUDIO_REMOVED)


def _choose_bgm(pid: str, seconds: float, d: Path, stamp: str) -> tuple[Path | None, str, str]:
    """Spec §7.1 order: uploaded > AI music > procedural score. Returns (path, kind, note)."""
    s0 = settings.load()
    p = store.get(pid)
    up = store.abspath(pid, p["bgm"]) if p.get("bgm") else None
    if up and up.exists():
        return up, "uploaded", ""
    src = s0.get("bgm_source", "none")
    if src in ("none", "ai") and not s0.get("auto_bgm"):   # V6: no generated music unless a classic project asks
        return None, "", ""
    note = ""
    if src == "ai":
        if settings.project_media_mode(p, s0) != "real":
            note = "模拟模式不调用配乐模型，已用程序合成配乐"
        else:
            try:
                rec = ai_music(pid, seconds)
                return store.abspath(pid, rec["path"]), "ai", ""
            except qa.BudgetExceededError:
                raise
            except Exception as e:  # noqa: BLE001
                note = f"AI 配乐不可用，已降级为程序合成：{str(e)[:120]}"
    tone = ((p.get("script") or {}).get("tone") or "") + ((p.get("script") or {}).get("genre") or "")
    mood = "tense" if any(k in tone for k in ("悬疑", "紧张", "惊悚", "黑暗", "动作", "tense")) else "calm"
    return media.ambient_score(d / f"score_{stamp}.wav", seconds, mood), f"ambient-{mood}", note


def upload_shot_video(pid: str, sid: str, filename: str, data: bytes) -> dict:
    """Replace a shot's current video with an uploaded clip (supports QA-5 and manual overrides)."""
    ext = Path(filename or "clip.mp4").suffix.lower() or ".mp4"
    pdir = store.project_dir(pid)
    out = pdir / "videos" / f"{sid}_upload_{int(time.time() * 1000)}{ext}"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    rel = store.rel(pid, out)
    with store.edit(pid) as px:
        sx = next((x for x in px["shots"] if x["id"] == sid), None)
        if sx is None:
            out.unlink(missing_ok=True)
            raise KeyError(sid)
        atts = list(sx.get("attempts_video") or [])
        rec = {
            "attempt": max((int(a.get("attempt") or 0) for a in atts), default=0) + 1,
            "source": "upload",
            "ts": time.time(),
            "model": "upload",
            "mode": "upload",
            "keyframe": sx.get("keyframe", ""),
            "image_prompt": sx.get("image_prompt", ""),
            "video_prompt": sx.get("video_prompt", ""),
            "path": rel,
            "video_real": True,
            "video_has_voice": False,
        }
        atts.append(rec)
        sx["attempts_video"] = atts
        sx["video"] = rel
        sx["video_real"] = True
        sx["video_has_voice"] = False
        sx.pop("video_line", None)
        sx.pop("video_voice_stale", None)
        sx["selected_source"] = "upload"
        sx.setdefault("history_video", []).append(rel)
        sx.pop("human_review", None)
        sx.pop("qa_video", None)
        sx["v2_status"] = qa.PENDING
        _status(sx, "video", "done")
        px["output"] = {**px.get("output", {}), "stale": True}
        return sx


def old_line_shots(p: dict) -> list[str]:
    """Shots whose clip speaks a line or voice that an edit has since changed."""
    out = []
    for s in p["shots"]:
        if not s.get("video") or not s.get("video_has_voice"):
            continue
        said = s.get("video_line")
        if s.get("video_voice_stale") or (said is not None and said != (s.get("dialogue") or "")):
            out.append(s["id"])
    return out


def assemble(pid: str, subtitles: bool | None = None, progress: Progress = _noop, allow_failed: bool = False,
             allow_silent: bool | None = None) -> dict:
    s0 = settings.load()
    subtitles = s0.get("burn_subtitles", True) if subtitles is None else subtitles
    p = store.get(pid)
    if not p["shots"]:
        raise RuntimeError("还没有分镜")
    if not allow_failed:
        bad = [s["id"] for s in p["shots"] if qa.normalize_status(s.get("v2_status")) in (qa.FAILED, qa.REJECTED)]
        if bad:
            raise RuntimeError(f"存在未通过质检的镜头（{'、'.join(bad)}），请先在「QA 审核」中修复或人工确认后再合成成片")
        if (p.get("stale_stages") or {}).get("storyboard"):
            raise RuntimeError(f"分镜需要重做：{p['stale_stages']['storyboard']}。请先重做分镜，或选择强制合成")
    old_line = old_line_shots(p)
    if old_line:
        raise RuntimeError(f"{'、'.join(old_line)} 的视频里是旧台词或旧音色，请先用 render_shot_videos 重新生成这些镜头再合成")
    redo = [s["id"] for s in p["shots"]
            if (s.get("dialogue") and not s.get("video_has_voice")
                and (s.get("status", {}).get("audio") == "stale" or _old_voice(s, "audio", "dialogue")))
            or (s.get("narration") and (s.get("status", {}).get("narr_audio") == "stale"
                                        or _old_voice(s, "narr_audio", "narration")))]
    if redo:
        synth_voices(pid, redo, progress=progress)
        p = store.get(pid)
    # dialogue shots without any voice: retry once, then block (no "subtitles but no speech" film)
    no_voice = missing_dialogue_voice(p)
    if no_voice:
        synth_voices(pid, no_voice, force=True, progress=progress)
        p = store.get(pid)
        no_voice = missing_dialogue_voice(p)
    allow_silent = bool(s0.get("allow_silent_assemble", False)) if allow_silent is None else allow_silent
    if no_voice and not allow_silent:
        raise RuntimeError(f"对白镜头 {'、'.join(no_voice)} 没有配音（{voice_summary(voice_stats(p))}），已拦截合成。"
                           "请在镜头上点「重配」后再合成；如确认要无声成片，请开启 allow_silent_assemble")
    size = media.frame_size(p["settings"]["aspect"], int(s0.get("render_height") or 1080))
    crf = int(s0.get("render_crf") or 18)
    d = store.project_dir(pid) / "render"
    d.mkdir(exist_ok=True)
    clips, durs, trans, srt_rel, t = [], [], [], [], 0.0
    src_px: tuple[int, int] = (0, 0)       # OBS-08: largest measured size among the AI-generated clips
    vwins: list[list[tuple[float, float]]] = []
    n = len(p["shots"])
    for i, shot in enumerate(p["shots"]):
        _check(pid)
        progress(i, n, "合成成片")
        src = store.abspath(pid, shot["video"]) if shot.get("video") else None
        if not src or not src.exists():
            kf = store.abspath(pid, shot["keyframe"]) if shot.get("keyframe") else None
            if not kf or not kf.exists():
                kf = media.placeholder_image(d / f"ph_{shot['id']}.jpg", shot["id"], shot.get("action", ""), size, "缺少画面")
            src = media.animatic(kf, d / f"anim_{shot['id']}.mp4", shot["duration"], size, shot.get("movement", ""))
        voices = []
        dlg_len = narr_len = 0.0
        if shot.get("audio") and not shot.get("video_has_voice"):
            voices.append((store.abspath(pid, shot["audio"]), 0.2))
            dlg_len = shot.get("audio_len", 0)
        narr_delay = 0.2 + (dlg_len + 0.2 if voices else 0)
        if shot.get("narr_delay") is not None:          # set by the narration timing repair (spec §4.1.1)
            narr_delay = max(narr_delay, float(shot["narr_delay"]))
        if shot.get("narr_audio"):
            voices.append((store.abspath(pid, shot["narr_audio"]), narr_delay))
            narr_len = shot.get("narr_audio_len", 0)
        dur = max(float(shot["duration"]), dlg_len + narr_len + 0.6, (narr_delay + narr_len + 0.4) if narr_len else 0)
        if shot.get("video_real") and shot.get("video") and src.exists():
            pr = media.probe(src)
            if pr["width"] * pr["height"] > src_px[0] * src_px[1]:
                src_px = (pr["width"], pr["height"])
            if shot.get("video_has_voice"):
                dur = max(dur, pr["duration"])
        native_vol = 1.0 if shot.get("video_has_voice") else (0.3 if voices else 0.8)
        win = []
        if dlg_len:
            win.append((0.2, 0.2 + dlg_len))
        if narr_len:
            win.append((narr_delay, narr_delay + narr_len))
        if shot.get("video_has_voice"):
            win.append((0.2, 0.2 + float(shot.get("audio_len") or dur)))
        vwins.append(win)
        # timed subtitles: dialogue first, then narration (matches the voice track order)
        subs, srt_items = [], []
        cursor = 0.2
        if shot.get("dialogue") and shot_has_voice(pid, shot):
            dl = shot.get("audio_len") or max(1.5, validate.spoken_units(shot["dialogue"]) / validate.CHARS_PER_S)
            end = cursor + dl if shot.get("narration") else dur - 0.05
            srt_items.append((shot["dialogue"], cursor, end))
            cursor = end + 0.2
        if shot.get("narration"):
            srt_items.append((shot["narration"], max(cursor if (shot.get("dialogue") and shot_has_voice(pid, shot)) else 0.2, narr_delay), dur - 0.05))
        if subtitles:
            for k, (txt, st_, en_) in enumerate(srt_items):
                subs.append((media.subtitle_png(txt, size, d / f"sub_{shot['id']}_{k}.png"), st_, en_))
        tr = shot.get("transition") or ""
        clip = d / f"clip_{shot['id']}.mp4"
        media.build_clip(video=src, out=clip, size=size, duration=round(dur, 2), voices=voices,
                         native_volume=native_vol, subtitles=subs, fade_in=(i == 0), fade_out=(i == n - 1),
                         crf=max(12, crf - 2))
        clips.append(clip)
        durs.append(media.frames_to_sec(media.sec_to_frames(dur)))
        trans.append(tr if i else "")
        srt_rel.append(srt_items)
        t += dur
    progress(n, n, "合成成片")
    stamp = time.strftime("%H%M%S")
    final = d / f"final_{stamp}.mp4"
    bgm, bgm_kind, bgm_note = _choose_bgm(pid, t + 3, d, stamp)
    raw = d / f"premix_{stamp}.mp4"
    raw, starts = media.concat_xfade(clips, durs, trans, raw, bgm=bgm if bgm_kind else None,
                                     bgm_volume=0.22 if bgm_kind == "uploaded" else (0.30 if bgm_kind == "ai" else 0.16),
                                     crf=crf, voice_windows=vwins, duck_db=float(s0.get("duck_db", 10.0)))
    try:               # spec §7.2: -16 LUFS, true peak <= -1 dBTP
        media.loudnorm(raw, final, float(s0.get("target_lufs", -16.0)), float(s0.get("target_true_peak", -1.0)))
        raw.unlink(missing_ok=True)
    except Exception as e:  # noqa: BLE001
        shutil.move(str(raw), str(final))
        bgm_note = (bgm_note + "；" if bgm_note else "") + f"响度标准化失败：{str(e)[:120]}"
    loud = media.loudness(final)
    srt = []
    for st0, items in zip(starts, srt_rel):
        for txt, st_, en_ in items:
            srt.append(f"{len(srt)+1}\n{media.srt_time(st0 + st_)} --> {media.srt_time(st0 + en_)}\n{txt}\n")
    t = media.probe(final)["duration"] or t
    v_len, a_len = media.stream_duration(final, "v"), media.stream_duration(final, "a")
    if abs(v_len - a_len) > 0.3:
        raise RuntimeError(f"成片校验失败：视频轨 {v_len:.2f}s 与音频轨 {a_len:.2f}s 长度不一致")
    srt_path = d / f"final_{stamp}.srt"
    srt_path.write_text("\n".join(srt), encoding="utf-8")
    cover = d / f"cover_{stamp}.jpg"
    try:
        media.extract_frame(final, cover, at=min(1.0, t / 3))
    except Exception:
        cover = None
    for old in list(d.glob("final_*")) + list(d.glob("cover_*")) + list(d.glob("score_*")) + list(d.glob("premix_*")):
        if old.stem.split("_")[-1] != stamp:
            try:
                old.unlink()
            except Exception:
                pass
    with store.edit(pid) as px:
        px["output"] = {"video": store.rel(pid, final), "srt": store.rel(pid, srt_path),
                        "cover": store.rel(pid, cover) if cover else "", "duration": round(t, 1),
                        "stale": False, "made_at": time.time(),
                        "real_shots": sum(1 for s in px["shots"] if s.get("video_real")), "shots": len(px["shots"]),
                        "resolution": f"{size[0]}x{size[1]}",
                        # OBS-08: `resolution` is the final film; this is what the model actually returned
                        "source_resolution": f"{src_px[0]}x{src_px[1]}" if src_px[0] else "",
                        "upscaled": bool(src_px[0] and min(src_px) < min(size)), "bgm": bgm_kind, "bgm_note": bgm_note,
                        "loudness": loud,
                        "video_track": round(v_len, 2), "audio_track": round(a_len, 2),
                        "size_mb": round(final.stat().st_size / 1e6, 1),
                        "voice": {**voice_stats(px), "summary": voice_summary(voice_stats(px)),
                                  "silent_allowed": bool(no_voice)}}
        return px["output"]


