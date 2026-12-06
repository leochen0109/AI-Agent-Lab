# V4 workflow evaluation: v4_targeted

Run: 2026-12-06 07:43:18. LLM usage: 48 calls, 151162 input and 50623 output tokens. Image, video and voice generation mocked.

| Metric | Value |
| :--- | :--- |
| requests_run | 2 |
| requests_with_errors | 0 |
| films_completed | 1 |
| tool_failures | 0 |
| shots | 34 |
| shots_passing_rules | 34 |
| rule_issues | 0 |
| rule_issues_by_code | {} |
| unknown_references | 0 |
| requests_within_duration | 2 |
| judged_shots | 34 |
| crowded_shots | 6 |
| first_frame_not_start | 0 |
| video_prompt_problems | 0 |
| prompt_mismatch | 0 |
| contradicting_references | 1 |
| judge_clean_shots | 27 |
| scripts_covered | 2 |
| edits_run | 2 |
| edits_passed | 2 |

## Requests

| Request | Shots | Seconds (target) | Rule issues | Film | Tool failures |
| :--- | ---: | :--- | ---: | :--- | ---: |
| movie | 23 | 65 (60) | 0 | no | 0 |
| last_lamp | 11 | 48 (50) | 0 | yes | 0 |

## Edit conversations

| Conversation | Result | Tools | Failures |
| :--- | :--- | :--- | :--- |
| change_outfit | pass | get_project_state:done, edit_anchor:done, render_keyframes:done, render_shot_videos:done, assemble_film:done |  |
| change_style | pass | list_styles:done, update_settings:done |  |
