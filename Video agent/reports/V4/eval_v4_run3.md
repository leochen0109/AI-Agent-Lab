# V4 workflow evaluation: v4_run3

Run: 2026-12-06 07:07:41. LLM usage: 179 calls, 493672 input and 134930 output tokens. Image, video and voice generation mocked.

| Metric | Value |
| :--- | :--- |
| requests_run | 10 |
| requests_with_errors | 0 |
| films_completed | 8 |
| tool_failures | 0 |
| shots | 113 |
| shots_passing_rules | 111 |
| rule_issues | 4 |
| rule_issues_by_code | {"total_duration": 2, "shot_enum": 1, "prompt_ref_missing": 1} |
| unknown_references | 0 |
| requests_within_duration | 8 |
| judged_shots | 113 |
| crowded_shots | 53 |
| first_frame_not_start | 7 |
| video_prompt_problems | 0 |
| prompt_mismatch | 6 |
| contradicting_references | 7 |
| judge_clean_shots | 54 |
| scripts_covered | 10 |
| edits_run | 8 |
| edits_passed | 6 |

## Requests

| Request | Shots | Seconds (target) | Rule issues | Film | Tool failures |
| :--- | ---: | :--- | ---: | :--- | ---: |
| short_drama | 16 | 65 (60) | 0 | yes | 0 |
| movie | 16 | 59 (60) | 2 | no | 0 |
| news | 8 | 47 (45) | 0 | yes | 0 |
| product | 9 | 35 (30) | 1 | yes | 0 |
| app_promo | 9 | 30 (25) | 1 | no | 0 |
| warm_story | 13 | 63 (60) | 0 | yes | 0 |
| creative | 8 | 31 (30) | 0 | yes | 0 |
| showcase | 6 | 22 (20) | 0 | yes | 0 |
| mv | 11 | 44 (45) | 0 | yes | 0 |
| last_lamp | 17 | 52 (50) | 0 | yes | 0 |

## Edit conversations

| Conversation | Result | Tools | Failures |
| :--- | :--- | :--- | :--- |
| change_line | pass | get_project_state:done, edit_shot:done, assemble_film:done |  |
| change_outfit | pass | get_project_state:done, edit_anchor:done, render_keyframes:done, render_shot_videos:done, assemble_film:done |  |
| delete_shot | pass | delete_shot:done |  |
| change_aspect | pass | update_settings:done |  |
| change_action | fail | get_project_state:done, edit_shot:done, assemble_film:done | S01 首帧提示词仍是旧动作 |
| change_style | fail | list_styles:done, update_settings:done, write_script:done, design_anchors:done, run_production:done | 锚点 阿明 设定图仍是旧画风且未标记过期; 锚点 小雨 设定图仍是旧画风且未标记过期; 锚点 便利店门口 设定图仍是旧画风且未标记过期; 锚点 旧雨伞 设定图仍是旧画风且未标记过期; 调用了不该用的 write_script; 调用了不该用的 design_anchors |
| change_voice | pass | get_project_state:done, edit_anchor:done, synthesize_voice:done, render_shot_videos:done, assemble_film:done |  |
| change_narration | pass | get_project_state:done, edit_shot:done, synthesize_voice:done, render_shot_videos:done, assemble_film:done |  |
