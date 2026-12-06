# V4 workflow evaluation: v4_final_polish

Run: 2026-12-06 17:25:04. LLM usage: 163 calls, 440467 input and 126402 output tokens. Image, video and voice generation mocked.

| Metric | Value |
| :--- | :--- |
| requests_run | 10 |
| requests_with_errors | 0 |
| films_completed | 5 |
| tool_failures | 0 |
| shots | 126 |
| shots_passing_rules | 123 |
| rule_issues | 5 |
| rule_issues_by_code | {"total_duration": 2, "prompt_lipsync_no_face": 1, "prompt_ref_missing": 1, "prompt_ref_outside": 1} |
| unknown_references | 0 |
| requests_within_duration | 8 |
| judged_shots | 0 |
| crowded_shots | 0 |
| first_frame_not_start | 0 |
| video_prompt_problems | 0 |
| prompt_mismatch | 0 |
| contradicting_references | 0 |
| judge_clean_shots | 0 |
| scripts_covered | 0 |
| edits_run | 8 |
| edits_passed | 7 |

## Requests

| Request | Shots | Seconds (target) | Rule issues | Film | Tool failures |
| :--- | ---: | :--- | ---: | :--- | ---: |
| short_drama | 26 | 67 (60) | 1 | no | 0 |
| movie | 14 | 54 (60) | 1 | no | 0 |
| news | 15 | 49 (45) | 1 | no | 0 |
| product | 10 | 36 (30) | 1 | yes | 0 |
| app_promo | 7 | 26 (25) | 0 | yes | 0 |
| warm_story | 14 | 63 (60) | 0 | no | 0 |
| creative | 7 | 27 (30) | 0 | yes | 0 |
| showcase | 6 | 22 (20) | 0 | yes | 0 |
| mv | 8 | 32 (45) | 1 | no | 0 |
| last_lamp | 19 | 52 (50) | 0 | yes | 0 |

## Edit conversations

| Conversation | Result | Tools | Failures |
| :--- | :--- | :--- | :--- |
| change_line | pass | get_project_state:done, edit_shot:done, assemble_film:done |  |
| change_outfit | fail | get_project_state:done, edit_anchor:done, render_keyframes:done, render_shot_videos:done, assemble_film:done | 阿明锚点外观没有改成红色 |
| delete_shot | pass | delete_shot:done |  |
| change_aspect | pass | update_settings:done |  |
| change_action | pass | edit_shot:done |  |
| change_style | pass | list_styles:done, update_settings:done |  |
| change_voice | pass | get_project_state:done, edit_anchor:done, synthesize_voice:done, render_shot_videos:done, assemble_film:done |  |
| change_narration | pass | get_project_state:done, edit_shot:done, synthesize_voice:done, assemble_film:done |  |
