# V4 workflow evaluation: v4_run2

Run: 2026-12-06 06:50:20. LLM usage: 164 calls, 456476 input and 125515 output tokens. Image, video and voice generation mocked.

| Metric | Value |
| :--- | :--- |
| requests_run | 10 |
| requests_with_errors | 0 |
| films_completed | 5 |
| tool_failures | 0 |
| shots | 115 |
| shots_passing_rules | 112 |
| rule_issues | 8 |
| rule_issues_by_code | {"total_duration": 3, "shot_enum": 2, "prompt_ref_outside": 1, "anchor_variant": 1, "shots_schema": 1} |
| unknown_references | 0 |
| requests_within_duration | 6 |
| judged_shots | 115 |
| crowded_shots | 24 |
| first_frame_not_start | 3 |
| video_prompt_problems | 0 |
| prompt_mismatch | 1 |
| contradicting_references | 5 |
| judge_clean_shots | 85 |
| scripts_covered | 9 |
| edits_run | 8 |
| edits_passed | 7 |

## Requests

| Request | Shots | Seconds (target) | Rule issues | Film | Tool failures |
| :--- | ---: | :--- | ---: | :--- | ---: |
| short_drama | 10 | 39 (60) | 1 | no | 0 |
| movie | 25 | 91 (60) | 1 | no | 0 |
| news | 11 | 48 (45) | 1 | no | 0 |
| product | 13 | 37 (30) | 1 | yes | 0 |
| app_promo | 6 | 24 (25) | 0 | yes | 0 |
| warm_story | 10 | 64 (60) | 0 | yes | 0 |
| creative | 8 | 31 (30) | 0 | yes | 0 |
| showcase | 9 | 21 (20) | 0 | yes | 0 |
| mv | 0 | 0 (45) | 2 | no | 0 |
| last_lamp | 23 | 52 (50) | 2 | no | 0 |

## Edit conversations

| Conversation | Result | Tools | Failures |
| :--- | :--- | :--- | :--- |
| change_line | pass | get_project_state:done, edit_shot:done, assemble_film:done |  |
| change_outfit | pass | get_project_state:done, edit_anchor:done, render_keyframes:done, render_shot_videos:done, assemble_film:done |  |
| delete_shot | pass | get_project_state:done, delete_shot:done, synthesize_voice:done, assemble_film:done |  |
| change_aspect | pass | update_settings:done |  |
| change_action | fail | get_project_state:done | S01 动作没有改; S01 首帧提示词仍是旧动作; S01 视频提示词仍是旧动作; S01 的 keyframe 仍是旧内容且未标记过期; S01 的 video 仍是旧内容且未标记过期; 成片仍显示为最新; 没有调用 edit_shot |
| change_style | pass | list_styles:done, update_settings:done |  |
| change_voice | pass | get_project_state:done, edit_anchor:done, synthesize_voice:done, render_shot_videos:done, assemble_film:done |  |
| change_narration | pass | get_project_state:done, edit_shot:done, synthesize_voice:done, assemble_film:done |  |
