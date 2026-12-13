import json, re

class DemoLLM:
    """Offline demo brain: a fixed story so the whole UI can be tried without any API key."""
    fixed_story = True      # request-dependent rules (length, line coverage) do not apply

    def chat(self, messages, tools=None, json_mode=False, model=None):
        sys = messages[0]["content"] if messages and messages[0]["role"] == "system" else ""
        user = messages[-1]["content"] if isinstance(messages[-1]["content"], str) else ""
        if tools:
            # count tool results after last user msg
            last_user = max(i for i, m in enumerate(messages) if m["role"] == "user")
            done = [m for m in messages[last_user:] if m["role"] == "tool"]
            plan = [("write_script", {"brief": "雨夜狐仙借伞"}), ("design_anchors", {}), ("run_production", {"from_step": "anchors"})]
            if any(m.get("role") == "tool" for m in messages[:last_user]):
                plan = [("edit_shot", {"shot_id": "S02", "shot_size": "特写", "action": "白璃回眸一笑", "rerender": "both"}), ("assemble_film", {})]
            if len(done) < len(plan):
                name, args = plan[len(done)]
                return {"content": "（演示模式：使用内置的固定剧本，不调用任何模型）好的，我来安排：编剧写剧本 → 主体设计 → 分镜 → 生成 → 剪辑。" if not done else "", "tool_calls": [{"id": f"c{len(done)}", "name": name, "arguments": json.dumps(args, ensure_ascii=False)}]}
            return {"content": "演示成片已完成！在设置里填入 DashScope API Key 后重启（不带 --demo），就会由真正的 Qwen + Wan 来创作。", "tool_calls": []}
        if "编剧" in sys:
            return {"content": json.dumps({"title": "雨夜借伞", "logline": "书生雨夜遇狐仙", "style_suggestion": "guofeng_anime", "scenes": [
                {"id": "sc1", "heading": "1 江南小巷 夜 外", "location": "江南小巷", "time": "夜", "summary": "相遇", "lines": [
                    {"type": "action", "text": "大雨，书生沈砚抱书奔跑"},
                    {"type": "dialogue", "speaker": "白璃", "emotion": "俏皮", "text": "公子，借你一把伞可好？"},
                    {"type": "dialogue", "speaker": "沈砚", "emotion": "惊讶", "text": "姑娘，你的伞呢？"},
                    {"type": "narration", "speaker": "旁白", "text": "那一夜的雨，下了整整三年。"}]}]}, ensure_ascii=False), "tool_calls": []}
        if "主体设计师" in sys:
            return {"content": json.dumps({"anchors": [
                {"type": "character", "name": "沈砚", "description": "清瘦书生", "visual_prompt": "二十岁书生，青色长衫，束发", "gender": "male", "voice": "Ethan"},
                {"type": "character", "name": "白璃", "description": "白衣狐仙", "visual_prompt": "白发狐耳少女，白色纱裙，红色油纸伞", "gender": "female", "voice": "Cherry"},
                {"type": "scene", "name": "江南小巷", "description": "雨夜青石板巷", "visual_prompt": "江南雨夜小巷，青石板，灯笼"},
                {"type": "prop", "name": "红油纸伞", "description": "红色油纸伞", "visual_prompt": "红色油纸伞，竹骨"}], "remove": []}, ensure_ascii=False), "tool_calls": []}
        if "导演" in sys and "片段" in sys:     # V6 native director: segments with several short shots
            segs = [
                {"scene": "江南小巷", "music": "古筝与雨声交织，轻柔", "ambience": "大雨打在青石板上", "transition": "淡入", "shots": [
                    {"shot_size": "大远景", "angle": "俯视", "movement": "缓慢推进", "duration": 3, "characters": ["沈砚"], "props": [],
                     "action": "雨夜小巷灯笼摇晃，沈砚抱着书卷在青石板上奔跑，溅起水花", "sfx": "急促的脚步声"},
                    {"shot_size": "近景", "angle": "平视", "movement": "跟拍", "duration": 2, "characters": ["沈砚"], "props": [],
                     "action": "沈砚把书护在怀里，雨水顺着发梢滴落，眉头紧皱", "sfx": ""},
                    {"shot_size": "中景", "angle": "平视", "movement": "右摇", "duration": 4, "characters": ["白璃"], "props": ["红油纸伞"],
                     "action": "红油纸伞从巷口转出，白璃抬起伞沿，狐耳微动，嘴角带笑", "dialogue": "公子，借你一把伞可好？", "speaker": "白璃"}]},
                {"scene": "江南小巷", "music": "古筝转为低回的箫声", "ambience": "雨声渐小", "transition": "切", "shots": [
                    {"shot_size": "特写", "angle": "平视", "movement": "固定", "duration": 3, "characters": ["沈砚"], "props": [],
                     "action": "沈砚愣住，眼神从伞面移到白璃空着的另一只手上", "dialogue": "姑娘，你的伞呢？", "speaker": "沈砚"},
                    {"shot_size": "全景", "angle": "仰视", "movement": "升降", "duration": 4, "characters": ["沈砚", "白璃"], "props": ["红油纸伞"],
                     "action": "镜头升起，两人共撑一把红伞走进雨幕，灯笼光在积水里拉长", "narration": "那一夜的雨，下了整整三年。"}]}]
            states = [("巷口空无一人，灯笼摇晃", "沈砚跑到巷子中段，衣摆湿透"), ("书卷露在怀外", "书卷被护进怀里"),
                      ("巷口空着", "白璃撑伞站在巷口，与沈砚对视"), ("沈砚盯着伞面", "沈砚的目光落在白璃空着的手上"),
                      ("两人站在伞下", "两人并肩走进雨幕深处")]
            segs[0]["layout"] = "沈砚从左入画，红伞在右，灯笼从右上照下"
            segs[1]["layout"] = "沈砚在左，白璃持伞在右，右上方灯光"
            segs[0]["shots"][0].update(risk=["fast_motion", "liquid"],
                                      physics=["脚掌落地后膝盖缓冲", "水花从鞋底溅起后落回地面", "双脚不滑移"])
            segs[0]["shots"][1].update(risk="liquid", physics=["水滴从发梢竖直落下", "水滴不逆流"])
            flat = [sh for g in segs for sh in g["shots"]]
            for sh, (a0, a1) in zip(flat, states):
                sh.update(start_state=a0, end_state=a1, action_count=1, intent="", tone="")
            segs[0]["beat"], segs[1]["beat"] = "沈砚雨夜奔跑，白璃撑伞拦下他", "沈砚发现她只有一把伞，两人共撑离去"
            return {"content": json.dumps({"segments": segs}, ensure_ascii=False), "tool_calls": []}
        if "导演" in sys:
            shots = [
                {"scene": "江南小巷", "characters": ["沈砚"], "props": [], "shot_size": "全景", "angle": "俯视", "movement": "缓慢推进", "duration": 4, "action": "沈砚抱书在雨中奔跑", "dialogue": "", "speaker": "", "narration": "", "transition": "淡入"},
                {"scene": "江南小巷", "characters": ["白璃"], "props": ["红油纸伞"], "shot_size": "中景", "angle": "平视", "movement": "右摇", "duration": 4, "action": "白璃撑伞出现", "dialogue": "公子，借你一把伞可好？", "speaker": "白璃", "narration": "", "transition": "切"},
                {"scene": "江南小巷", "characters": ["沈砚"], "props": [], "shot_size": "近景", "angle": "平视", "movement": "固定", "duration": 5, "action": "沈砚愣住", "dialogue": "姑娘，你的伞呢？", "speaker": "沈砚", "narration": "那一夜的雨，下了整整三年。", "transition": "淡出"}]
            for sh in shots:
                sh.update(beats=[sh["action"]], state_changes=[], start_state=sh["action"] + "之前",
                          end_state=sh["action"])
            return {"content": json.dumps({"shots": shots}, ensure_ascii=False), "tool_calls": []}
        if "提示词工程师" in sys:
            shots, _ = json.JSONDecoder().raw_decode(user[user.index("分镜：") + 3:])
            return {"content": json.dumps({"prompts": [{
                "id": s["id"],
                "image_prompt": f"{s['id']} 画面：" + "".join(f"【{n}】" for n in s.get("characters") or []) + "雨夜小巷",
                "video_prompt": f"{s['id']} 雨丝飘落，人物轻微动作", "end_image_prompt": ""} for s in shots]},
                ensure_ascii=False), "tool_calls": []}
        return {"content": "{}", "tool_calls": []}
