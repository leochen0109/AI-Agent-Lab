# V4 workflow evaluation: v4_final2

Run: 2026-12-06 12:15:55. LLM usage: 173 calls, 495983 input and 133186 output tokens. Image, video and voice generation mocked.

| Metric | Value |
| :--- | :--- |
| requests_run | 10 |
| requests_with_errors | 0 |
| films_completed | 9 |
| tool_failures | 0 |
| shots | 114 |
| shots_passing_rules | 114 |
| rule_issues | 1 |
| rule_issues_by_code | {"total_duration": 1} |
| unknown_references | 0 |
| requests_within_duration | 9 |
| judged_shots | 114 |
| crowded_shots | 43 |
| first_frame_not_start | 4 |
| video_prompt_problems | 1 |
| prompt_mismatch | 2 |
| contradicting_references | 2 |
| judge_clean_shots | 71 |
| scripts_covered | 10 |
| edits_run | 8 |
| edits_passed | 7 |

## Requests

| Request | Shots | Seconds (target) | Rule issues | Film | Tool failures |
| :--- | ---: | :--- | ---: | :--- | ---: |
| short_drama | 16 | 63 (60) | 0 | yes | 0 |
| movie | 22 | 66 (60) | 0 | yes | 0 |
| news | 8 | 30 (45) | 1 | no | 0 |
| product | 11 | 33 (30) | 0 | yes | 0 |
| app_promo | 6 | 24 (25) | 0 | yes | 0 |
| warm_story | 13 | 57 (60) | 0 | yes | 0 |
| creative | 6 | 30 (30) | 0 | yes | 0 |
| showcase | 6 | 20 (20) | 0 | yes | 0 |
| mv | 15 | 46 (45) | 0 | yes | 0 |
| last_lamp | 11 | 52 (50) | 0 | yes | 0 |

## Edit conversations

| Conversation | Result | Tools | Failures |
| :--- | :--- | :--- | :--- |
| change_line | pass | get_project_state:done, edit_shot:done, synthesize_voice:done, assemble_film:done |  |
| change_outfit | fail | get_project_state:done, edit_anchor:done, render_keyframes:done, render_shot_videos:done, assemble_film:done | 阿明锚点外观没有改成红色 |
| delete_shot | pass | delete_shot:done |  |
| change_aspect | pass | update_settings:done |  |
| change_action | pass | edit_shot:done, assemble_film:done |  |
| change_style | pass | list_styles:done, update_settings:done |  |
| change_voice | pass | get_project_state:done, edit_anchor:done, synthesize_voice:done, render_shot_videos:done, assemble_film:done |  |
| change_narration | pass | get_project_state:done, edit_shot:done, synthesize_voice:done, assemble_film:done |  |
