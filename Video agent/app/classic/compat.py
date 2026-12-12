"""Legacy shot routing, voice inputs and compatibility methods for the media adapter."""
from __future__ import annotations

from pathlib import Path

from .. import media, qa, runs, settings, store, trace, v54, validate
from ..providers.dashscope import DashScopeError

# V6 (产品优化方案 S1): dubbing (TTS), lip-sync, music generation and speech recognition are out of the flow. New projects
# use the native pipeline (app/native.py), where happywan-prime speaks; classic projects keep the voice files they have.
AUDIO_REMOVED = ("V6 起不再调用配音、口型、配乐和语音识别模型：声音由视频模型 happywan-prime 原生生成。"
                 "旧项目（经典管线）只能使用已有的配音文件；需要新的声音请新建项目（原生音视频）")


POST_LIP_FAMILY = ("wan3", "happywan")


class LegacyMedia:
    def music(self, prompt: str, out: Path) -> Path:
        raise RuntimeError(AUDIO_REMOVED)

    def tts(self, text: str, out: Path, voice: str, instructions: str = "", language: str = "zh") -> Path:
        if self.ds:
            raise RuntimeError(AUDIO_REMOVED)
        # mock voice: as long as the line takes to say (validate.speech_s). The old len(text) * 0.23 s counted every
        # letter of an English line as a syllable (a 4 s line came out 13 s) and every punctuation mark as speech
        return media.silent_wav(out, max(1.2, validate.speech_s(text)))

    def take_notes(self) -> list[str]:
        notes, self._tl.notes = list(getattr(self._tl, "notes", []) or []), []
        return notes

    def video(self, prompt: str, out: Path, *, mode: str, image: Path | None, last_image: Path | None = None,
              refs: list[Path], audio: Path | None, duration: int, aspect: str, negative: str,
              movement: str, model: str | None = None, shot: dict | None = None) -> tuple[Path, bool]:
        """Returns (path, is_real_model_output). take_notes() lists anything the request could not carry."""
        strict = not settings.fallback_allowed(self.s)
        if model is None and shot is not None and not strict:
            model = route_model(shot, mode=mode, audio=audio, last_image=last_image, s=self.s)
        notes = self._tl.notes = []
        if shot is not None and shot.get("dialogue") and validate.no_face_close_up(shot):
            notes.append(NO_FACE_NOTE)                 # V5-4: the line is overlaid, not lip-synced
        for label, f in (("首帧", image), ("尾帧", last_image), ("配音", audio)):
            if f is not None and not (Path(f).exists() and Path(f).stat().st_size > 0):
                raise DashScopeError(f"{label}文件不存在或为空：{Path(f).name}", category="Invalid Parameters")
        if mode != "animatic":
            if mode == "i2v" and image is None:
                raise DashScopeError("图生视频缺少首帧", category="Invalid Parameters")
            if mode == "r2v" and not refs:
                raise DashScopeError("参考生视频缺少参考图", category="Invalid Parameters")
            if mode == "r2v" and len(refs) > 9:
                notes.append(f"参考图 {len(refs)} 张，只发送前 9 张")
            if audio is not None and mode != "i2v":
                notes.append(f"{mode} 模式不支持配音驱动，配音未发送给视频模型")
            if last_image is not None and mode != "i2v":
                notes.append(f"{mode} 模式不支持尾帧，尾帧未发送")
            if audio is not None and last_image is not None:
                notes.append("首尾帧请求不能同时带配音，配音改为后期混音")
                audio = None
            if not 2 <= duration <= 15:
                notes.append(f"时长 {duration}s 超出 2-15s，按范围截取")
        trace.record(self.pid, "video_call", model=model or self.s.get("video_model"), mode=mode, real=bool(self.ds),
                     shot=(shot or {}).get("id"), image=Path(image).name if image else None,
                     last_image=Path(last_image).name if last_image else None,
                     refs=[Path(r).name for r in refs or []], audio=Path(audio).name if audio else None,
                     duration=duration, aspect=aspect, prompt=prompt, negative=negative, notes=list(notes))
        if self.ds and mode != "animatic":
            strat = resolve_dialogue_strategy(shot, self.s) if (shot and audio is not None) else ""
            if strat == "tts_drive" and model is None and not strict:
                model = "wan2.7-i2v"
            primary = model or self.s.get("video_model", "wan3.0-video")
            unavailable = settings.probed_unavailable() | settings.KNOWN_UNAVAILABLE
            if strict and mode == "i2v" and primary in unavailable:
                raise DashScopeError(f"所选视频模型 {primary} 在当前 Key 上不可用（未开启自动回退）。请在设置里换一个视频模型。",
                                     category="Model Unavailable", model=primary)
            if strict and strat == "tts_drive" and primary.startswith(POST_LIP_FAMILY):
                strat = "wan3_drive"          # keep the chosen Wan 3.0 model; the voice goes through post lip-sync
            if mode == "i2v" and primary in unavailable:
                fb0 = self.s.get("video_fallback_model")
                if not fb0 or fb0 in unavailable:
                    raise DashScopeError(f"视频模型 {primary} 在当前 Key 上不可用，且没有可用的备用模型", category="Model Unavailable", model=primary)
                notes.append(f"{primary} 在能力探测中不可用，改用 {fb0}")
                primary = fb0
            # Wan 3.0 rejects any audio next to a first frame: the voice is laid over the clip afterwards (no lip-sync model).
            use_post_lip = audio is not None and last_image is None and (
                strat == "post_lipsync" or (strat == "wan3_drive" and primary.startswith(POST_LIP_FAMILY)))
            drive_audio = None if use_post_lip else audio
            if use_post_lip:   # without the audio, "开口说话" can make the model burn made-up captions into the picture
                prompt = f"{prompt} 画面中不出现任何字幕、文字或水印。"

            self._tl.key = runs.request_key(kind="video", mode=mode, model=primary, prompt=prompt, image=image,
                                            last_image=last_image, audio=drive_audio, duration=duration, aspect=aspect,
                                            post_lip=use_post_lip)
            reused = runs.take_recovered(self.pid, self._tl.key)
            if reused:
                return reused, True
            res = (self.s.get("video_resolution") or "1080P").upper()
            est = qa.estimate_cost_cny("video", duration_s=duration, resolution=res, mode=mode)
            qa.check_budget(self.pid, est, self.s)
            self._tl.cost = est
            base_out = out.with_name(f"_raw_{out.name}") if use_post_lip else out
            try:
                p = self.ds.video(
                    prompt, base_out, mode=mode, image=image, last_image=last_image, refs=refs, audio=drive_audio,
                    duration=duration, ratio=aspect, negative=negative, model=primary, cancelled=self.cancelled,
                )
            except DashScopeError as err1:
                if strict:
                    raise DashScopeError(f"所选视频模型 {primary} 调用失败（未开启自动回退）：{err1}",
                                         category=err1.category, model=primary) from err1
                fb = self.s.get("video_fallback_model") or "wan2.7-i2v"
                # Model or parameter mismatch on primary (e.g. wan3.0-video-prime on driving_audio / FLF): fallback cleanly
                if mode == "i2v" and fb and fb != primary and err1.category in ("Model Unavailable", "Invalid Parameters", "Invalid Endpoint"):
                    qa.check_budget(self.pid, est, self.s)
                    self._tl.cost = est
                    try:
                        p = self.ds.video(
                            prompt, base_out, mode=mode, image=image, last_image=last_image, refs=refs, audio=drive_audio,
                            duration=duration, ratio=aspect, negative=negative, model=fb, cancelled=self.cancelled,
                        )
                    except DashScopeError:
                        if last_image is not None:
                            notes.append("改用 kf2v 模型：时长固定，忽略请求的时长")
                            est_kf = qa.estimate_cost_cny("video", duration_s=duration, resolution=res, mode="kf2v")
                            qa.check_budget(self.pid, est_kf, self.s)
                            self._tl.cost = est_kf
                            p = self.ds.video(
                                prompt, base_out, mode="kf2v", image=image, last_image=last_image, refs=refs, audio=None,
                                duration=duration, ratio=aspect, negative=negative, cancelled=self.cancelled,
                            )
                        else:
                            raise
                elif last_image is not None and mode == "i2v":
                    notes.append("改用 kf2v 模型：时长固定，忽略请求的时长")
                    est_kf = qa.estimate_cost_cny("video", duration_s=duration, resolution=res, mode="kf2v")
                    qa.check_budget(self.pid, est_kf, self.s)
                    self._tl.cost = est_kf
                    p = self.ds.video(
                        prompt, base_out, mode="kf2v", image=image, last_image=last_image, refs=refs, audio=None,
                        duration=duration, ratio=aspect, negative=negative, cancelled=self.cancelled,
                    )
                else:
                    raise
            if use_post_lip and audio is not None:
                # V6: no lip-sync model any more; an existing voice file of a classic project is laid over the clip
                media.mux_audio(p, audio, out)
                Path(p).unlink(missing_ok=True)
                p = out
            return p, True
        if image is None:
            raise RuntimeError("没有首帧图，无法做动态分镜")
        return media.animatic(image, out, duration, media.frame_size(aspect), movement), False


# ====================================================================== model routing (spec §11)
WIDE_SIZES = ("大远景", "远景", "全景")
CLOSE_SIZES = ("特写", "大特写", "近景")


def shot_type(shot: dict) -> str:
    """portrait | state_change | scenic | other: the shot classes used in the Wan 3.0 comparison."""
    if qa.shot_has_state_transition(shot):
        return "state_change"
    if shot.get("shot_size") in WIDE_SIZES and not shot.get("characters"):
        return "scenic"
    if shot.get("shot_size") in CLOSE_SIZES and shot.get("characters"):
        return "portrait"
    return "other"


def route_model(shot: dict, *, mode: str, audio=None, last_image=None, s: dict | None = None) -> str | None:
    """Model for a shot from settings.video_model_routes; None keeps the default. Lip-sync shots
    (driving audio) and first+last-frame shots always keep the default model."""
    s = s or settings.load()
    routes = s.get("video_model_routes") or {}
    if not routes or mode != "i2v" or audio is not None or last_image is not None:
        return None
    return routes.get(shot_type(shot)) or None


# ====================================================================== V3 lip-sync, physics & continuity (spec §3.2, §3.3)
HIGH_MOTION_WORDS = ("奔跑", "冲进", "撞开", "推门", "海浪", "暴雨", "涉水", "火焰", "点燃", "火柴", "划燃", "握紧",
                     "拿起", "递给", "拥抱", "滑倒", "攀爬", "旋转")
HIGH_MOTION_NEG = "穿模，物体互相穿透，手部畸形，多余手指，人物悬浮，动作瞬移，物理规律异常"


NO_FACE_NOTE = "手部/物件特写画面里没有脸：台词按画外音混入，不做口型驱动"


def speaker_face_visible(shot: dict) -> bool:
    """V3 §3.2.4: avoid forcing close-up lip-sync when the speaker's face is tiny or turned away.
    V5-4: a hands-only or object-only close-up has no face at all."""
    if shot.get("shot_size") in WIDE_SIZES or shot.get("angle") in ("鸟瞰",):
        return False
    if validate.no_face_close_up(shot):
        return False
    txt = " ".join(str(shot.get(k) or "") for k in ("action", "image_prompt", "video_prompt"))
    if any(w in txt for w in ("背对镜头", "背影", "远景剪影", "看不见脸")):
        return False
    return True


def resolve_dialogue_strategy(shot: dict | None, s: dict | None = None) -> str:
    """Return effective dialogue handling: wan3_drive | wan3_native | post_lipsync | tts_drive | overlay."""
    s = s or settings.load()
    if shot and not speaker_face_visible(shot):
        return "overlay"
    legacy = s.get("dialogue_audio", "tts_drive")
    if legacy in ("overlay", "native") and s.get("lipsync_strategy", "auto") == "auto":
        return "wan3_native" if legacy == "native" else "overlay"
    strat = s.get("lipsync_strategy", "auto")
    if strat == "post_lipsync":                   # V6: no lip-sync model; the video model is driven by the line itself
        return "wan3_drive"
    if strat in ("wan3_drive", "wan3_native", "tts_drive", "overlay"):
        return strat
    return "wan3_drive"


def dialogue_input(shot: dict, s: dict, mode: str = "i2v", end_kf=None) -> tuple[bool, str, bool]:
    """How a dialogue shot gets its voice: (send the TTS audio to the video step, text to add to the
    prompt, clip already carries the voice). Wide / turned-away shots stay overlay, mixed in at assembly."""
    if not shot.get("dialogue"):
        return False, "", False
    strat = resolve_dialogue_strategy(shot, s)
    if strat in ("wan3_drive", "tts_drive", "post_lipsync") and shot.get("audio") and mode == "i2v" and not end_kf:
        return True, "", True
    if strat == "wan3_native":
        return False, f" 【{shot.get('speaker','')}】说：“{shot['dialogue']}”", True
    return False, "", False


def end_frame_blocked(shot: dict, s: dict, mode: str = "i2v") -> str:
    """Why this shot cannot use an end frame ('' when it can). The video API takes a driving
    voice or a last frame, not both, so only shots that need lip sync are excluded."""
    if mode != "i2v":
        return f"{mode} 模式不支持首尾帧，未生成尾帧"
    if shot.get("dialogue") and resolve_dialogue_strategy(shot, s) in ("wan3_drive", "tts_drive", "post_lipsync"):
        return "近景对白需要口型同步，视频接口不能同时用尾帧，未生成尾帧"
    return ""


def end_frame_plan(shot: dict, s: dict, mode: str = "i2v") -> tuple[bool, str]:
    """Should this shot get a planned end frame? (wanted, reason when a wanted one cannot be used)."""
    if not shot.get("state_changes") or not shot.get("end_image_prompt"):
        return False, ""
    why = end_frame_blocked(shot, s, mode)
    if why:
        return False, why
    ok, why = v54.end_frame_wanted(shot, s)
    return (True, "") if ok else (False, why)


def needs_new_voice(qa_res: dict, shot: dict, s: dict) -> bool:
    """A mismatch in a TTS line cannot be fixed by rendering the picture again."""
    kinds = ["旁白语音与剧本不符"]
    if resolve_dialogue_strategy(shot, s) != "wan3_native":     # native dialogue is voiced by the video model
        kinds.append("台词语音与剧本不符")
    return any(r.startswith(tuple(kinds)) for r in qa_res.get("l1_failures") or [])


def physics_negative(shot: dict, base_neg: str = "") -> str:
    """Append anti-clipping / physics guardrails for high-motion or hand-interaction shots (V3 §3.3)."""
    txt = " ".join(str(shot.get(k) or "") for k in ("action", "image_prompt", "video_prompt", "movement"))
    if any(w in txt for w in HIGH_MOTION_WORDS):
        return f"{base_neg}，{HIGH_MOTION_NEG}".strip("，")
    return base_neg


def _tts_instructions(p: dict, shot: dict, narration: bool) -> str:
    """Extract concise acting/emotion instructions for qwen3-tts-instruct-flash (V3 §2.1)."""
    sc = p.get("script") or {}
    tone = (sc.get("tone") or "").strip()
    target = (shot.get("narration") if narration else shot.get("dialogue") or "").strip()
    if not narration and target:
        for scene in sc.get("scenes") or []:
            for line in scene.get("lines") or []:
                if line.get("type") == "dialogue" and (line.get("text") or "").strip() == target and line.get("emotion"):
                    return f"情绪：{line['emotion']}，语气自然真实"[:60]
    if narration:
        return f"沉稳叙事旁白，基调{tone or '温暖克制'}，吐字清晰自然"[:60]
    act = (shot.get("action") or "")[:30]
    return f"贴合画面情境（{act}），语气自然有电影表演感"[:60] if act else ""


def _chained_prev_frame(pid: str, p: dict, shot: dict) -> Path | None:
    """V3 §3.3: optional continuity frame from the previous shot when both share the same scene."""
    s0 = settings.load()
    if not (p.get("settings", {}).get("chain_last_frame") or s0.get("chain_last_frame")):
        return None
    shots = p.get("shots") or []
    idx = next((i for i, x in enumerate(shots) if x.get("id") == shot.get("id")), -1)
    if idx <= 0:
        return None
    prev = shots[idx - 1]
    if not shot.get("scene") or prev.get("scene") != shot.get("scene"):
        return None
    pdir = store.project_dir(pid)
    if prev.get("video"):
        vp = store.abspath(pid, prev["video"])
        if vp.exists():
            out = pdir / "keyframes" / f"_chain_{prev['id']}_to_{shot['id']}.jpg"
            try:
                return media.extract_frame(vp, out, last=True)
            except Exception:
                pass
    if prev.get("keyframe"):
        kp = store.abspath(pid, prev["keyframe"])
        if kp.exists():
            return kp
    return None
