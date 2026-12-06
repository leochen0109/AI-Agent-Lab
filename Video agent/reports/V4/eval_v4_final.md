# V4 workflow evaluation: v4_final

Run: 2026-12-06 07:25:29. LLM usage: 169 calls, 483441 input and 141883 output tokens. Image, video and voice generation mocked.

| Metric | Value |
| :--- | :--- |
| requests_run | 10 |
| requests_with_errors | 0 |
| films_completed | 6 |
| tool_failures | 0 |
| shots | 131 |
| shots_passing_rules | 128 |
| rule_issues | 6 |
| rule_issues_by_code | {"total_duration": 3, "shot_enum": 3} |
| unknown_references | 0 |
| requests_within_duration | 7 |
| judged_shots | 131 |
| crowded_shots | 49 |
| first_frame_not_start | 4 |
| video_prompt_problems | 0 |
| prompt_mismatch | 18 |
| contradicting_references | 18 |
| judge_clean_shots | 67 |
| scripts_covered | 10 |
| edits_run | 8 |
| edits_passed | 7 |

## Requests

| Request | Shots | Seconds (target) | Rule issues | Film | Tool failures |
| :--- | ---: | :--- | ---: | :--- | ---: |
| short_drama | 12 | 41 (60) | 1 | no | 0 |
| movie | 20 | 58 (60) | 0 | yes | 0 |
| news | 20 | 63 (45) | 1 | no | 0 |
| product | 10 | 34 (30) | 0 | yes | 0 |
| app_promo | 12 | 33 (25) | 1 | no | 0 |
| warm_story | 9 | 54 (60) | 0 | yes | 0 |
| creative | 11 | 33 (30) | 0 | yes | 0 |
| showcase | 7 | 21 (20) | 0 | yes | 0 |
| mv | 11 | 48 (45) | 0 | yes | 0 |
| last_lamp | 19 | 44 (50) | 3 | no | 0 |

## Edit conversations

| Conversation | Result | Tools | Failures |
| :--- | :--- | :--- | :--- |
| change_line | pass | get_project_state:done, edit_shot:done, assemble_film:done |  |
| change_outfit | fail | get_project_state:done, edit_anchor:done, render_keyframes:done, render_shot_videos:done, assemble_film:done | 阿明锚点外观没有改成红色; S01 提示词仍写着黄色雨衣; S03 提示词仍写着黄色雨衣 |
| delete_shot | pass | delete_shot:done |  |
| change_aspect | pass | update_settings:done |  |
| change_action | pass | edit_shot:done |  |
| change_style | pass | list_styles:done, update_settings:done |  |
| change_voice | pass | get_project_state:done, edit_anchor:done, synthesize_voice:done, render_shot_videos:done, assemble_film:done |  |
| change_narration | pass | edit_shot:done |  |
