# V4 workflow evaluation: v4_release

Run: 2026-12-06 07:57:10. LLM usage: 183 calls, 514486 input and 137875 output tokens. Image, video and voice generation mocked.

| Metric | Value |
| :--- | :--- |
| requests_run | 10 |
| requests_with_errors | 0 |
| films_completed | 7 |
| tool_failures | 0 |
| shots | 123 |
| shots_passing_rules | 121 |
| rule_issues | 4 |
| rule_issues_by_code | {"total_duration": 2, "prompt_ref_outside": 2} |
| unknown_references | 0 |
| requests_within_duration | 8 |
| judged_shots | 123 |
| crowded_shots | 37 |
| first_frame_not_start | 9 |
| video_prompt_problems | 0 |
| prompt_mismatch | 2 |
| contradicting_references | 5 |
| judge_clean_shots | 78 |
| scripts_covered | 10 |
| edits_run | 8 |
| edits_passed | 8 |

## Requests

| Request | Shots | Seconds (target) | Rule issues | Film | Tool failures |
| :--- | ---: | :--- | ---: | :--- | ---: |
| short_drama | 16 | 44 (60) | 3 | no | 0 |
| movie | 18 | 58 (60) | 0 | yes | 0 |
| news | 8 | 40 (45) | 0 | yes | 0 |
| product | 12 | 35 (30) | 1 | no | 0 |
| app_promo | 10 | 28 (25) | 0 | yes | 0 |
| warm_story | 12 | 54 (60) | 0 | yes | 0 |
| creative | 8 | 30 (30) | 0 | yes | 0 |
| showcase | 8 | 21 (20) | 0 | yes | 0 |
| mv | 13 | 50 (45) | 0 | yes | 0 |
| last_lamp | 18 | 50 (50) | 0 | no | 0 |

## Edit conversations

| Conversation | Result | Tools | Failures |
| :--- | :--- | :--- | :--- |
| change_line | pass | edit_shot:done |  |
| change_outfit | pass | get_project_state:done, edit_anchor:done, render_keyframes:done, render_shot_videos:done, assemble_film:done |  |
| delete_shot | pass | delete_shot:done |  |
| change_aspect | pass | update_settings:done |  |
| change_action | pass | edit_shot:done, assemble_film:done |  |
| change_style | pass | list_styles:done, update_settings:done |  |
| change_voice | pass | get_project_state:done, edit_anchor:done, synthesize_voice:done, render_shot_videos:done, assemble_film:done |  |
| change_narration | pass | get_project_state:done, edit_shot:done, synthesize_voice:done, assemble_film:done |  |
