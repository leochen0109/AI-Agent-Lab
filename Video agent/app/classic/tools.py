def classic_tools(_fn, _IDS, _ACCEPT):
    return [
        _fn("plan_storyboard", "导演 + 提示词工程师：根据剧本和锚点规划分镜（景别/角度/运镜/时长/台词）并写好生图生视频提示词；带 instruction 时修改现有分镜。", {
            "instruction": {"type": "string"}}),
        _fn("edit_shot", "修改单个分镜字段，可选择重新生成首帧或视频。", {
            "shot_id": {"type": "string"}, "shot_size": {"type": "string"}, "angle": {"type": "string"}, "movement": {"type": "string"},
            "duration": {"type": "integer"}, "action": {"type": "string"}, "dialogue": {"type": "string"}, "speaker": {"type": "string"},
            "narration": {"type": "string"}, "image_prompt": {"type": "string"}, "video_prompt": {"type": "string"},
            "characters": _IDS, "scene": {"type": "string"}, "props": _IDS,
            "rerender": {"type": "string", "enum": ["none", "keyframe", "video", "both"]}}, ["shot_id"]),
        _fn("render_keyframes", "摄影 Agent：用锚点参考图为分镜生成首帧画面。",
            {"shot_ids": _IDS, "force": {"type": "boolean"}, "accept_issues": _ACCEPT}),
        _fn("synthesize_voice", "配音 Agent：为台词和旁白合成配音（按角色音色）。", {"shot_ids": _IDS, "force": {"type": "boolean"}}),
        _fn("render_shot_videos", "摄影 Agent：把分镜生成视频（默认首帧图生视频，台词配音驱动口型）。", {
            "shot_ids": _IDS, "force": {"type": "boolean"},
            "mode": {"type": "string", "enum": ["i2v", "r2v", "animatic"], "description": "i2v 图生视频；r2v 参考图生视频；animatic 免费的动态分镜"},
            "accept_issues": _ACCEPT}),
        _fn("run_production", "一键执行从某一步开始的剩余全部流水线直到出成片。", {
            "from_step": {"type": "string", "enum": ["anchors", "storyboard", "keyframes", "videos", "assemble"]},
            "accept_issues": _ACCEPT}, ["from_step"]),
        _fn("set_bgm", "把用户上传的音频设为背景音乐。", {"upload_path": {"type": "string"}}, ["upload_path"]),
    ]
