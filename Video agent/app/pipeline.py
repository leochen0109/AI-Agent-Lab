"""Production steps. Every step reads/writes the project through store.edit() so the UI
(which polls project.json) always sees live status. Steps are idempotent: already-done
items are skipped unless force=True."""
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

from . import consistency, llm, media, qa, runs, settings, store, trace, v54, validate
from .agents import craft, crew
from .agents import skills as sk
from .providers.dashscope import DashScope, DashScopeError, VOICES

Progress = Callable[[int, int, str], None]


from .classic.compat import (
    AUDIO_REMOVED,
    CLOSE_SIZES,
    HIGH_MOTION_NEG,
    HIGH_MOTION_WORDS,
    LegacyMedia,
    NO_FACE_NOTE,
    POST_LIP_FAMILY,
    WIDE_SIZES,
    _chained_prev_frame,
    _tts_instructions,
    dialogue_input,
    end_frame_blocked,
    end_frame_plan,
    needs_new_voice,
    physics_negative,
    resolve_dialogue_strategy,
    route_model,
    shot_type,
    speaker_face_visible
)


def _noop(done, total, label):  # noqa: D401
    pass


class Cancelled(Exception):
    pass


def _check(pid):
    if store.runtime(pid).get("cancel"):
        raise Cancelled()


# ====================================================================== media backend
# Video models whose spoken lines go through post lip-sync instead of driving_audio next to a first frame: Wan 3.0 rejects
# that combination, and HappyWan (same input.media protocol) is treated the same until driving_audio is verified on it.

class Media(LegacyMedia):
    """Real DashScope generation (with V2 cost tracking & error audit), or a free local mock."""

    def __init__(self, pid: str):
        self.pid = pid
        self.s = settings.load()
        try:
            project = store.get(pid)
        except KeyError:
            project = None
        self.mode = settings.project_media_mode(project, self.s)
        self._tl = threading.local()     # per-thread: workers share one Media, each call has its own cost/key
        self.ds = DashScope(self.s, audit_hook=self._on_audit, task_hook=self._on_task) if self.mode == "real" else None

    def _on_task(self, event: str, *, task_id: str, kind: str, model: str, out) -> None:
        # spec §10.1: remember remote tasks until their result is on disk
        if event == "submitted":
            runs.task_submitted(self.pid, task_id=task_id, kind=kind, model=model, out=Path(out),
                                key=getattr(self._tl, "key", ""), est_cost=getattr(self._tl, "cost", 0.0))
        elif event == "done":
            runs.task_finished(self.pid, task_id)

    def _on_audit(self, rec: dict) -> None:
        cost = getattr(self._tl, "cost", 0.0) if rec.get("final_status") == "succeeded" else 0.0
        qa.record_cost_and_call(self.pid, cost, rec)

    def cancelled(self) -> bool:
        return bool(store.runtime(self.pid).get("cancel"))

    def image(self, prompt: str, out: Path, size: str, refs: list[Path] | None = None, negative: str = "",
              title: str = "", mock_text: str = "") -> Path:
        if self.ds:
            self._tl.key = runs.request_key(kind="image", model=self.s.get("image_model"), prompt=prompt,
                                                 size=size, refs=list(refs or []), negative=negative)
            reused = runs.take_recovered(self.pid, self._tl.key)
            if reused:
                return reused
            est = qa.estimate_cost_cny("image")
            with qa.reserve(self.pid, est, self.s):
                self._tl.cost = est
                return self.ds.image(prompt, out, size=size, refs=refs, negative=negative, cancelled=self.cancelled)
        w, h = (int(x) for x in size.split("*"))
        scale = 1280 / max(w, h)
        return media.placeholder_image(out, title or "画面", mock_text or prompt[:160],
                                       (int(w * scale) // 2 * 2, int(h * scale) // 2 * 2), refs=refs)

    def video_native(self, prompt: str, out: Path, *, refs: list[Path], duration: int, aspect: str, seg_id: str,
                     mock) -> tuple[Path, dict]:
        """V6: one HappyWan call for a whole segment (native audio). mock(out) builds the free stand-in."""
        if not self.ds:
            return mock(out), {"usage": {}, "mock": True}
        from . import native
        self._tl.key = runs.request_key(kind="video_native", model=self.s.get("video_model"), prompt=prompt,
                                        refs=list(refs), duration=duration, aspect=aspect,
                                        resolution=self.s.get("video_resolution"))
        reused = runs.take_recovered(self.pid, self._tl.key)
        if reused:
            return reused, {"usage": {}, "recovered": True}
        est = round(duration * native.happywan_rate(self.s.get("video_resolution")), 2)
        with qa.reserve(self.pid, est, self.s):
            self._tl.cost = est
            return self.ds.video_native(prompt, out, refs=refs, duration=duration, ratio=aspect, cancelled=self.cancelled)


# ====================================================================== helpers
def _style(p: dict) -> tuple[str, str]:
    st = p["settings"]
    pos, neg = st.get("style_prompt", ""), st.get("negative_prompt", "")
    if not pos and st.get("style_id"):
        s = sk.style(st["style_id"])
        if s:
            pos, neg = s["positive_prompt"], s["negative_prompt"]
    return pos, neg


def anchor_by_name(p: dict, name: str) -> dict | None:
    if not name:
        return None
    for a in p["anchors"]:
        if a["name"] == name:
            return a
    for a in p["anchors"]:   # tolerant match: "林夏" vs "林夏(婚纱)"
        if name in a["name"] or a["name"] in name:
            return a
    return None


def shot_anchors(p: dict, shot: dict) -> list[dict]:
    out, seen = [], set()
    for n in (shot.get("characters") or []) + [shot.get("scene")] + (shot.get("props") or []):
        a = anchor_by_name(p, n)
        if a and a["id"] not in seen:
            out.append(a)
            seen.add(a["id"])
    return out


def _set_anchor(pid, aid, **kw):
    with store.edit(pid) as p:
        for a in p["anchors"]:
            if a["id"] == aid:
                a.update(kw)


def _set_shot(pid, sid, **kw):
    with store.edit(pid) as p:
        for s in p["shots"]:
            if s["id"] == sid:
                s.update(kw)


def _status(obj: dict, key: str, value: str, err: str = "") -> None:
    obj.setdefault("status", {})[key] = value
    if err:
        obj.setdefault("errors", {})[key] = err[:400]
    elif key in obj.get("errors", {}):
        obj["errors"].pop(key, None)


def _parallel(pid: str, items: list, fn, workers: int, progress: Progress, label: str) -> list[str]:
    errors: list[str] = []
    total = len(items)
    if not total:
        return errors
    done = 0
    progress(0, total, label)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        def scoped(it):
            with llm.usage_scope(pid):
                return fn(it)
        futs = {ex.submit(scoped, it): it for it in items}
        for f in as_completed(futs):
            done += 1
            try:
                f.result()
            except Cancelled:
                errors.append("已取消")
            except DashScopeError as e:          # an API refusal is reported to the user, not dumped as a traceback
                errors.append(str(e)[:300])
                print(f"[{label}] {str(e)[:200]}")
            except Exception as e:  # noqa: BLE001
                errors.append(str(e)[:300])
                traceback.print_exc()
            progress(done, total, label)
    return errors


# ====================================================================== 1. script
def _set_checks(p: dict, stage: str, issues) -> None:
    if issues is not None:
        p.setdefault("checks", {})[stage] = list(issues)


def apply_script(pid: str, data: dict) -> dict:
    issues = data.pop("_issues", None)
    data.pop("_fitted", None)
    with store.edit(pid) as p:
        if p.get("script") and p["script"].get("scenes") != data.get("scenes"):
            consistency.mark_script_changed(p)
        _set_checks(p, "script", issues)
        p["script"] = data
        if data.get("title"):
            p["title"] = data["title"]
        st = p["settings"]
        if not st.get("style_id") and not st.get("style_prompt") and data.get("style_suggestion"):
            s = sk.style(str(data["style_suggestion"]).split("(")[0].strip())
            if s:
                st["style_id"], st["style_name"] = s["id"], s["name_zh"]
                st["style_prompt"], st["negative_prompt"] = s["positive_prompt"], s["negative_prompt"]
        return p["script"]


# ====================================================================== 2. anchors
_PREFIX = {"character": "char", "scene": "scene", "prop": "prop"}


def _default_voice(p: dict, gender: str) -> str:
    used = {a.get("voice") for a in p["anchors"] if a.get("voice")}
    for v in VOICES:
        if (not gender or v["gender"] == gender) and v["id"] not in used:
            return v["id"]
    return "Cherry" if gender == "female" else "Ethan"


def apply_anchors(pid: str, data: dict) -> list[dict]:
    issues = data.pop("_issues", None)
    data.pop("_fitted", None)
    with store.edit(pid) as p:
        items = [i for i in data.get("anchors") or [] if isinstance(i, dict)]
        fixed = {(i.get("name") or "").strip() for i in items}
        others = [{**a, "locked": True} for a in p["anchors"] if a.get("name") not in fixed]
        validate.fit_anchor_names(items + others, p.get("script"))
        _set_checks(p, "anchors", issues)
        (p.get("stale_stages") or {}).pop("anchors", None)
        remove = set(data.get("remove") or [])
        for a in [a for a in p["anchors"] if a["name"] in remove and not a.get("locked")]:
            consistency.remove_anchor(p, a["id"])
        for item in data.get("anchors") or []:
            typ = item.get("type") if item.get("type") in _PREFIX else "prop"
            name = (item.get("name") or "").strip()
            if not name:
                continue
            ex = next((a for a in p["anchors"] if a["name"] == name), None)
            if ex:
                if ex.get("locked"):
                    continue
                before = dict(ex)
                if "screen_text" in item:
                    ex["screen_text"] = craft.screen_text(item["screen_text"])
                ex.update({k: item[k] for k in ("description", "visual_prompt", "gender", "age", "voice", "variant_of") if item.get(k)})
                consistency.apply_anchor_change(p, ex, before)
                continue
            n = sum(1 for a in p["anchors"] if a["type"] == typ) + 1
            aid = f"{_PREFIX[typ]}_{n}"
            while any(a["id"] == aid for a in p["anchors"]):
                n += 1
                aid = f"{_PREFIX[typ]}_{n}"
            a = {"id": aid, "type": typ, "name": name, "description": item.get("description", ""),
                 "visual_prompt": item.get("visual_prompt") or item.get("description", ""),
                 "gender": item.get("gender", ""), "age": item.get("age", ""), "image": "", "locked": False,
                 "variant_of": (item.get("variant_of") or "").strip(), "status": {"image": "pending"}}
            if item.get("screen_text"):
                a["screen_text"] = craft.screen_text(item["screen_text"])
            if typ == "character":
                valid = {v["id"] for v in VOICES}
                a["voice"] = item.get("voice") if item.get("voice") in valid else _default_voice(p, item.get("gender", ""))
            p["anchors"].append(a)
        voices = {a["name"]: a.get("voice") for a in p["anchors"] if a["type"] == "character"}
        for a in p["anchors"]:          # an outfit variant speaks with the same voice
            if a["type"] == "character" and voices.get(a.get("variant_of")):
                a["voice"] = voices[a["variant_of"]]
        return p["anchors"]


def anchor_prompt(p: dict, a: dict) -> str:
    pos, _ = _style(p)
    look = a.get("visual_prompt") or a.get("description")
    if a["type"] == "character":
        body = (f"角色设定图（character sheet），同一个角色【{a['name']}】的全身正面、侧面、背面三视图，左侧加一张面部特写。"
                f"{look}。纯白色背景，均匀柔光，服装与发型在各视图中完全一致。")
    elif a["type"] == "scene":
        body = f"场景设定图（空镜，无人物）：【{a['name']}】。{look}。电影感构图，展示完整空间结构与关键陈设。"
    else:
        body = f"道具设定图：【{a['name']}】。{look}。居中特写，干净的浅灰色背景，展示完整造型与材质细节。"
        cons = v54.constraints_for(a)
        if cons and settings.load().get("prop_constraints", True):
            body += "硬性要求：" + "；".join(cons) + "。"
    body = craft.anchor_text_rule(a) + "\n" + body
    return f"{body}\n画风：{pos}" if pos else body


def render_anchors(pid: str, ids: list[str] | None = None, force: bool = False, progress: Progress = _noop) -> dict:
    p = store.get(pid)
    m = Media(pid)
    todo = [a for a in p["anchors"] if (not ids or a["id"] in ids or a["name"] in ids)
            and (force or not a.get("image") or a.get("status", {}).get("image") in ("stale", "failed"))
            and not (a.get("uploaded") and not force)]
    _, neg = _style(p)

    def one(a):
        _check(pid)
        _set_anchor(pid, a["id"], status={**a.get("status", {}), "image": "running"})
        try:
            base = next((x for x in store.get(pid)["anchors"] if a.get("variant_of") and x["name"] == a["variant_of"]), None)
            base_ref = store.abspath(pid, base["image"]) if base and base.get("image") else None
            kind = a["type"] if a["type"] in ("character", "prop") else "frame"
            out = store.project_dir(pid) / "anchors" / f"{a['id']}_{int(time.time())}.png"
            refs = [store.abspath(pid, a["upload"])] if a.get("upload") else None
            prompt = anchor_prompt(p, a)
            if refs:
                prompt = "参考图1中的主体，保持其外观特征不变。\n" + prompt
            elif base_ref and base_ref.exists():
                refs = [base_ref]
                prompt = f"参考图1是同一主体「{base['name']}」，保持身份特征（脸、结构、材质）一致，按下面的描述呈现该状态。\n{prompt}"
            m.image(prompt, out, media.image_size_param(p["settings"]["aspect"], kind), refs=refs,
                    negative=craft.anchor_negative(a, neg),
                    title=f"{a['name']} · {'角色' if a['type']=='character' else '场景' if a['type']=='scene' else '道具'}",
                    mock_text=a.get("visual_prompt") or a.get("description", ""))
            with store.edit(pid) as pp:
                for x in pp["anchors"]:
                    if x["id"] == a["id"]:
                        x["image"] = store.rel(pid, out)
                        x.setdefault("history", []).append(x["image"])
                        _status(x, "image", "done")
            runs.mark_done(pid, f"anchor:{a['id']}")
        except Exception as e:  # noqa: BLE001
            from . import native
            why = native.policy_reason(str(e))          # moderation refusal: say what it is, in Chinese
            with store.edit(pid) as pp:
                for x in pp["anchors"]:
                    if x["id"] == a["id"]:
                        _status(x, "image", "failed", why or str(e))
            if why:
                raise DashScopeError(f"「{a['name']}」设定图被拒：{why}", category="Invalid Parameters") from None
            raise

    errs = []                            # bases first: a variant is drawn from its base picture
    for group in ([a for a in todo if not a.get("variant_of")], [a for a in todo if a.get("variant_of")]):
        errs += _parallel(pid, group, one, m.s.get("image_workers", 3), progress, "主体设定图")
    # 2026-12-12 (Leo): a picture that failed only because the image API was rate limited is drawn again, one at a time
    # with growing waits, until every anchor has its picture; only then does the film go on. Other failures still go to
    # the user as before.
    retried = 0
    ids_todo = {a["id"] for a in todo}
    for wait in RATE_LIMIT_WAITS:
        limited = [a for a in store.get(pid)["anchors"] if a["id"] in ids_todo and (a.get("status") or {}).get("image") == "failed"
                   and is_rate_limited(str((a.get("errors") or {}).get("image") or a.get("error") or ""))]
        if not limited:
            break
        progress(0, len(limited), f"主体设定图被限流，{wait} 秒后重画 {len(limited)} 张")
        for _ in range(int(wait)):
            _check(pid)
            time.sleep(1)
        retried += len(limited)
        for group in ([a for a in limited if not a.get("variant_of")], [a for a in limited if a.get("variant_of")]):
            _parallel(pid, group, one, 1, progress, "主体设定图（限流后重画）")
    final = [a for a in store.get(pid)["anchors"] if a["id"] in ids_todo and (a.get("status") or {}).get("image") == "failed"]
    errs = [f"「{a['name']}」：{str((a.get('errors') or {}).get('image') or '')[:200]}" for a in final]
    return {"rendered": len(todo) - len(final), "failed": len(final), "errors": errs[:3], "mode": m.mode,
            "rate_limit_retries": retried}


RATE_LIMIT_WAITS = (15, 30, 60, 90, 120, 180)     # seconds before each extra round for rate-limited anchors (about 8 min)


def is_rate_limited(text: str) -> bool:
    t = (text or "").lower()
    return "throttling" in t or "rate limit" in t or "ratequota" in t or "http 429" in t or " 429" in t


# ====================================================================== quick modes (图片 / 视频 tabs)
def quick_image(pid: str, prompt: str, refs: list[str] | None = None, aspect: str | None = None) -> str:
    p = store.get(pid)
    m = Media(pid)
    aspect = aspect or p["settings"]["aspect"]
    out = store.project_dir(pid) / "quick" / f"img_{int(time.time()*1000)}.png"
    ref_paths = [store.abspath(pid, r) for r in (refs or [])]
    m.image(prompt, out, media.image_size_param(aspect), refs=ref_paths, title="图片生成")
    rel = store.rel(pid, out)
    with store.edit(pid) as px:
        px["quick"].append({"kind": "image", "path": rel, "prompt": prompt, "ts": time.time()})
    return rel


def quick_video(pid: str, prompt: str, image: str | None = None, duration: int = 5, aspect: str | None = None) -> str:
    p = store.get(pid)
    m = Media(pid)
    aspect = aspect or p["settings"]["aspect"]
    img = store.abspath(pid, image) if image else None
    if img is None:
        img_rel = quick_image(pid, prompt, aspect=aspect)
        img = store.abspath(pid, img_rel)
    out = store.project_dir(pid) / "quick" / f"vid_{int(time.time()*1000)}.mp4"
    try:
        path, _ = m.video(prompt, out, mode="i2v", image=img, refs=[], audio=None, duration=duration, aspect=aspect,
                          negative="", movement="缓慢推进")
    except Cancelled:
        raise
    except Exception:
        path = media.animatic(img, out, duration, media.frame_size(aspect), "缓慢推进")
    rel = store.rel(pid, path)
    with store.edit(pid) as px:
        px["quick"].append({"kind": "video", "path": rel, "prompt": prompt, "ts": time.time()})
    return rel


def add_upload(pid: str, filename: str, data: bytes, note: str = "") -> dict:
    ext = Path(filename).suffix.lower()
    kind = "image" if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp") else "audio" if ext in (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg") else "text"
    out = store.project_dir(pid) / "uploads" / f"{int(time.time()*1000)}{ext or '.bin'}"
    out.write_bytes(data)
    item = {"name": filename, "path": store.rel(pid, out), "kind": kind, "note": note}
    if kind == "text":
        try:
            item["text"] = data.decode("utf-8")[:20000]
        except UnicodeDecodeError:
            item["text"] = data.decode("gbk", "ignore")[:20000]
    with store.edit(pid) as p:
        p["uploads"].append(item)
    return item


def import_library_anchor(pid: str, lib_id: str) -> dict:
    lib = {x["lib_id"]: x for x in store.library()}
    item = lib[lib_id]
    with store.edit(pid) as p:
        same = next((a for a in p["anchors"] if a["name"] == item["name"]), None)
        if same:   # same name already in project -> adopt the library look for it
            aid = same["id"]
        else:
            n = sum(1 for a in p["anchors"] if a["type"] == item["type"]) + 1
            aid = f"{_PREFIX.get(item['type'], 'prop')}_{n}"
            while any(a["id"] == aid for a in p["anchors"]):
                n += 1
                aid = f"{_PREFIX.get(item['type'], 'prop')}_{n}"
        dst = store.project_dir(pid) / "anchors" / f"{aid}_lib{int(time.time())}{Path(item['image']).suffix}"
        shutil.copy(store.LIBRARY_DIR / item["image"], dst)
        a = same if same else {"id": aid}
        a.pop("screen_text", None)
        a.update({k: item.get(k, "") for k in ("type", "name", "description", "visual_prompt", "gender", "age", "voice", "screen_text") if item.get(k)})
        a.update({"image": store.rel(pid, dst), "locked": True, "status": {"image": "done"}, "from_library": lib_id})
        a.setdefault("history", []).append(a["image"])
        if not same:
            p["anchors"].append(a)
        for s in p["shots"]:
            if a["name"] in s.get("characters", []) + s.get("props", []) + [s.get("scene")] and s.get("keyframe"):
                s.setdefault("status", {})["keyframe"] = "stale"
        return a


def save_to_library(pid: str, aid: str) -> dict:
    p = store.get(pid)
    a = next(x for x in p["anchors"] if x["id"] == aid)
    if not a.get("image"):
        raise RuntimeError("这个主体还没有设定图")
    items = store.library()
    lib_id = f"lib_{int(time.time()*1000)}"
    src = store.abspath(pid, a["image"])
    dst_name = f"{lib_id}{src.suffix}"
    shutil.copy(src, store.LIBRARY_DIR / dst_name)
    item = {k: a.get(k, "") for k in ("type", "name", "description", "visual_prompt", "gender", "age", "voice", "screen_text")}
    item.update({"lib_id": lib_id, "image": dst_name, "saved_at": time.time(), "from_project": pid})
    items.append(item)
    store.library_save(items)
    return item


# ====================================================================== V3 project clone & ZIP bundle (spec §5.3, §5.4)
def clone_project_v3(src_pid: str, title: str = "", keep_keyframes: bool = True, keep_voices: bool = True) -> dict:
    """Clone an existing project's script, settings, anchors, and storyboard into a fresh V3 copy
    with `source_project` linked for instant blind A/B against the source version."""
    src = store.snapshot(src_pid)
    src_dir = store.project_dir(src_pid)
    new_title = title.strip() or f"{src.get('title') or src_pid} · V3"
    dst = store.new_project(brief=src.get("brief", ""), skill=src.get("skill", ""), title=new_title)
    dst_pid = dst["id"]
    dst_dir = store.project_dir(dst_pid)

    def _copy_asset(rel_p: str) -> str:
        if not rel_p or rel_p.startswith("lib:"):
            return rel_p
        sp = src_dir / rel_p
        if not sp.exists():
            return ""
        dp = dst_dir / rel_p
        dp.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sp, dp)
        return rel_p

    new_anchors = []
    for a in copy.deepcopy(src.get("anchors") or []):
        a["image"] = _copy_asset(a.get("image", ""))
        a["upload"] = _copy_asset(a.get("upload", ""))
        a["history"] = [x for x in (_copy_asset(h) for h in (a.get("history") or [])) if x]
        new_anchors.append(a)

    new_shots = []
    for s in copy.deepcopy(src.get("shots") or []):
        clean_s = {k: s.get(k) for k in ("id", "scene", "characters", "props", "shot_size", "angle", "movement",
                                          "duration", "action", "dialogue", "speaker", "narration", "transition",
                                          "image_prompt", "video_prompt", "narr_delay", "beats", "state_changes",
                                          "state_change", "start_state", "end_state", "end_image_prompt",
                                          "conflicts", "stale_prompts") if k in s}
        clean_s["status"] = {}
        if s.get("status", {}).get("prompts") in ("stale", "failed"):
            clean_s["status"]["prompts"] = s["status"]["prompts"]
        if keep_keyframes and s.get("keyframe"):
            kf = _copy_asset(s["keyframe"])
            if kf:
                clean_s["keyframe"] = kf
                clean_s["history"] = [kf]
                clean_s["status"]["keyframe"] = "done"
        if keep_keyframes and s.get("end_keyframe"):     # same first+last inputs as the source, for a fair A/B
            ekf = _copy_asset(s["end_keyframe"])
            if ekf:
                clean_s["end_keyframe"] = ekf
        if keep_voices:
            for af in ("audio", "narr_audio"):
                if s.get(af):
                    copied = _copy_asset(s[af])
                    if copied:
                        clean_s[af] = copied
                        for extra in ("_len", "_text"):
                            if s.get(af + extra):
                                clean_s[af + extra] = s[af + extra]
            if clean_s.get("audio") or clean_s.get("narr_audio"):
                clean_s["status"]["audio"] = "done"
        clean_s["v2_status"] = qa.PENDING
        new_shots.append(clean_s)

    with store.edit(dst_pid) as px:
        px["settings"] = copy.deepcopy(src.get("settings") or px["settings"])
        px["script"] = copy.deepcopy(src.get("script"))
        px["anchors"] = new_anchors
        px["shots"] = new_shots
        px["source_project"] = src_pid
    return store.get(dst_pid)


def export_bundle_zip(pid: str) -> bytes:
    """Pack final MP4, SRT, script.json, qa_summary.json, and cost_summary.json into an in-memory ZIP (V3 §5.4)."""
    p = store.snapshot(pid)
    pdir = store.project_dir(pid)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        out = p.get("output") or {}
        if out.get("video") and (pdir / out["video"]).exists():
            zf.write(pdir / out["video"], arcname=f"{p.get('title') or pid}.mp4")
        if out.get("srt") and (pdir / out["srt"]).exists():
            zf.write(pdir / out["srt"], arcname=f"{p.get('title') or pid}.srt")
        zf.writestr("script.json", json.dumps(p.get("script") or {}, ensure_ascii=False, indent=2))
        qa_sum = [{
            "id": s["id"],
            "status": s.get("v2_status"),
            "video": s.get("video", ""),
            "score": (s.get("qa_video") or {}).get("total_score"),
            "l1_failures": (s.get("qa_video") or {}).get("l1_failures") or [],
            "flags": (s.get("qa_video") or {}).get("flags") or [],
            "human_review": s.get("human_review"),
        } for s in p.get("shots") or []]
        zf.writestr("qa_summary.json", json.dumps(qa_sum, ensure_ascii=False, indent=2))
        zf.writestr("cost_summary.json", json.dumps(p.get("cost") or {}, ensure_ascii=False, indent=2))
    return buf.getvalue()


# Re-export the historical API for existing callers and projects.
_CLASSIC_EXPORTS = frozenset({
    'VOICE_MAX_TRIES',
    '_apply_attempt',
    '_apply_plan_extras',
    '_choose_bgm',
    '_continue_retries',
    '_finalize_shot_selection',
    '_find_attempt',
    '_generate_end_keyframe',
    '_has_audio',
    '_human_locked',
    '_old_voice',
    '_planned_end_frame',
    '_put_line',
    '_put_prompts',
    '_require_prompts',
    '_shot_fields',
    '_voice_floor',
    '_voice_for',
    '_with_human_request',
    'ai_music',
    'apply_storyboard',
    'assemble',
    'ensure_prompts',
    'fix_narration_timing',
    'human_review',
    'keyframe_prompt',
    'migrate_statuses',
    'missing_dialogue_voice',
    'old_line_shots',
    'refit_after_voice',
    'remediate_shot',
    'render_keyframes',
    'render_videos',
    'rescore_shot',
    'rescore_stale_attempts',
    'review_all_shots',
    'review_queue',
    'shot_has_voice',
    'synth_voices',
    'upload_shot_video',
    'use_candidate',
    'voice_stats',
    'voice_summary'
})


def __getattr__(name):
    if name in _CLASSIC_EXPORTS:
        from .classic import pipeline
        return getattr(pipeline, name)
    raise AttributeError(name)
