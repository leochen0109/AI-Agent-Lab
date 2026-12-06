# V4 workflow evaluation: baseline

Run: 2026-12-06 03:18:37. LLM usage: 120 calls, 312707 input and 54809 output tokens. Image, video and voice generation mocked.

| Metric | Value |
| :--- | :--- |
| requests_run | 10 |
| requests_with_errors | 0 |
| films_completed | 10 |
| tool_failures | 0 |
| shots | 73 |
| shots_passing_rules | 45 |
| rule_issues | 59 |
| rule_issues_by_code | {"prompt_ref_unknown": 17, "anchor_missing": 12, "shot_enum": 11, "ref_unknown": 9, "total_duration": 7, "prompt_ref_outside": 3} |
| unknown_references | 26 |
| requests_within_duration | 3 |
| judged_shots | 73 |
| crowded_shots | 45 |
| first_frame_not_start | 6 |
| video_prompt_problems | 2 |
| prompt_mismatch | 1 |
| contradicting_references | 4 |
| judge_clean_shots | 24 |
| scripts_covered | 10 |
| edits_run | 8 |
| edits_passed | 2 |

## Requests

| Request | Shots | Seconds (target) | Rule issues | Film | Tool failures |
| :--- | ---: | :--- | ---: | :--- | ---: |
| short_drama | 10 | 39 (60) | 23 | yes | 0 |
| movie | 11 | 44 (60) | 4 | yes | 0 |
| news | 8 | 49 (45) | 3 | yes | 0 |
| product | 7 | 30 (30) | 3 | yes | 0 |
| app_promo | 6 | 36 (25) | 5 | yes | 0 |
| warm_story | 8 | 43 (60) | 2 | yes | 0 |
| creative | 4 | 23 (30) | 3 | yes | 0 |
| showcase | 4 | 17 (20) | 2 | yes | 0 |
| mv | 6 | 33 (45) | 3 | yes | 0 |
| last_lamp | 9 | 42 (50) | 11 | yes | 0 |

## Edit conversations

| Conversation | Result | Tools | Failures |
| :--- | :--- | :--- | :--- |
| change_line | pass | get_project_state:done, edit_shot:done, assemble_film:done |  |
| change_outfit | fail | get_project_state:done, edit_anchor:done, render_keyframes:done, render_shot_videos:done, assemble_film:done | S01 的 keyframe 仍是旧内容且未标记过期; S03 的 keyframe 仍是旧内容且未标记过期; S04 的 keyframe 仍是旧内容且未标记过期; S01 提示词仍写着黄色雨衣; S03 提示词仍写着黄色雨衣 |
| delete_shot | fail | delete_shot:done | 第3镜没有删掉; 镜头数应为 3，实际 4 |
| change_aspect | fail | update_settings:done | S01 的 keyframe 仍是旧内容且未标记过期; S01 的 video 仍是旧内容且未标记过期; S02 的 keyframe 仍是旧内容且未标记过期; S02 的 video 仍是旧内容且未标记过期; S03 的 keyframe 仍是旧内容且未标记过期; S03 的 video 仍是旧内容且未标记过期; S04 的 keyframe 仍是旧内容且未标记过期; S04 的 video 仍是旧内容且未标记过期; 成片仍显示为最新 |
| change_action | fail | edit_shot:failed, get_project_state:done, edit_shot:done | S01 视频提示词仍是旧动作; S01 的 keyframe 仍是旧内容且未标记过期; 工具失败 edit_shot: 找不到该分镜 |
| change_style | fail | list_styles:done, update_settings:done | 锚点 阿明 设定图仍是旧画风且未标记过期; 锚点 小雨 设定图仍是旧画风且未标记过期; 锚点 便利店门口 设定图仍是旧画风且未标记过期; 锚点 旧雨伞 设定图仍是旧画风且未标记过期; S01 的 keyframe 仍是旧内容且未标记过期; S01 的 video 仍是旧内容且未标记过期; S02 的 keyframe 仍是旧内容且未标记过期; S02 的 video 仍是旧内容且未标记过期; S03 的 keyframe 仍是旧内容且未标记过期; S03 的 video 仍是旧内容且未标记过期; S04 的 keyframe 仍是旧内容且未标记过期; S04 的 video 仍是旧内容且未标记 |
| change_voice | fail | get_project_state:done, edit_anchor:done, synthesize_voice:done, assemble_film:done | S04 不该被改动 |
| change_narration | pass | get_project_state:done, edit_shot:done, assemble_film:done |  |
