# V4 workflow evaluation: v5_0

Run: 2026-12-06 20:52:38. LLM usage: 162 calls, 456019 input and 114637 output tokens. Image, video and voice generation mocked.

| Metric | Value |
| :--- | :--- |
| requests_run | 10 |
| requests_with_errors | 0 |
| films_completed | 9 |
| tool_failures | 0 |
| shots | 112 |
| shots_passing_rules | 111 |
| rule_issues | 2 |
| rule_issues_by_code | {"total_duration": 1, "shot_speaker": 1} |
| unknown_references | 0 |
| requests_within_duration | 9 |
| judged_shots | 0 |
| crowded_shots | 0 |
| first_frame_not_start | 0 |
| video_prompt_problems | 0 |
| prompt_mismatch | 0 |
| contradicting_references | 0 |
| judge_clean_shots | 0 |
| scripts_covered | 0 |
| edits_run | 8 |
| edits_passed | 8 |

## Requests

| Request | Shots | Seconds (target) | Rule issues | Film | Tool failures |
| :--- | ---: | :--- | ---: | :--- | ---: |
| short_drama | 17 | 57 (60) | 0 | yes | 0 |
| movie | 14 | 55 (60) | 0 | yes | 0 |
| news | 9 | 49 (45) | 0 | yes | 0 |
| product | 9 | 32 (30) | 0 | yes | 0 |
| app_promo | 9 | 35 (25) | 1 | yes | 0 |
| warm_story | 13 | 61 (60) | 0 | yes | 0 |
| creative | 7 | 27 (30) | 1 | no | 0 |
| showcase | 6 | 20 (20) | 0 | yes | 0 |
| mv | 11 | 48 (45) | 0 | yes | 0 |
| last_lamp | 17 | 50 (50) | 0 | yes | 0 |

## Edit conversations

| Conversation | Result | Tools | Failures |
| :--- | :--- | :--- | :--- |
| change_line | pass | get_project_state:done, edit_shot:done, assemble_film:done |  |
| change_outfit | pass | get_project_state:done, edit_anchor:done, render_keyframes:done, render_shot_videos:done, assemble_film:done |  |
| delete_shot | pass | get_project_state:done, delete_shot:done, assemble_film:done |  |
| change_aspect | pass | update_settings:done |  |
| change_action | pass | edit_shot:done, assemble_film:done |  |
| change_style | pass | list_styles:done, update_settings:done |  |
| change_voice | pass | get_project_state:done, edit_anchor:done, synthesize_voice:done, render_shot_videos:done, assemble_film:done |  |
| change_narration | pass | get_project_state:done, edit_shot:done, synthesize_voice:done, render_shot_videos:done, assemble_film:done |  |
