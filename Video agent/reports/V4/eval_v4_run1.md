# V4 workflow evaluation: v4_run1

Run: 2026-12-06 06:31:55. LLM usage: 167 calls, 464959 input and 122228 output tokens. Image, video and voice generation mocked.

| Metric | Value |
| :--- | :--- |
| requests_run | 10 |
| requests_with_errors | 0 |
| films_completed | 5 |
| tool_failures | 0 |
| shots | 105 |
| shots_passing_rules | 95 |
| rule_issues | 13 |
| rule_issues_by_code | {"line_too_long": 7, "total_duration": 3, "ref_unknown": 1, "shot_enum": 1, "prompt_ref_missing": 1} |
| unknown_references | 1 |
| requests_within_duration | 7 |
| judged_shots | 105 |
| crowded_shots | 46 |
| first_frame_not_start | 5 |
| video_prompt_problems | 0 |
| prompt_mismatch | 1 |
| contradicting_references | 2 |
| judge_clean_shots | 58 |
| scripts_covered | 10 |
| edits_run | 8 |
| edits_passed | 6 |

## Requests

| Request | Shots | Seconds (target) | Rule issues | Film | Tool failures |
| :--- | ---: | :--- | ---: | :--- | ---: |
| short_drama | 14 | 39 (60) | 4 | no | 0 |
| movie | 11 | 58 (60) | 3 | no | 0 |
| news | 7 | 41 (45) | 1 | no | 0 |
| product | 7 | 27 (30) | 0 | yes | 0 |
| app_promo | 9 | 21 (25) | 4 | no | 0 |
| warm_story | 14 | 57 (60) | 0 | yes | 0 |
| creative | 6 | 30 (30) | 0 | yes | 0 |
| showcase | 6 | 20 (20) | 0 | yes | 0 |
| mv | 11 | 46 (45) | 0 | yes | 0 |
| last_lamp | 20 | 72 (50) | 1 | no | 0 |

## Edit conversations

| Conversation | Result | Tools | Failures |
| :--- | :--- | :--- | :--- |
| change_line | pass | get_project_state:done, edit_shot:done, assemble_film:done |  |
| change_outfit | fail | get_project_state:done, edit_anchor:done, render_keyframes:done, render_shot_videos:done, assemble_film:done | S01 的 keyframe 仍是旧内容且未标记过期; S03 的 keyframe 仍是旧内容且未标记过期; S04 的 keyframe 仍是旧内容且未标记过期 |
| delete_shot | pass | get_project_state:done, delete_shot:done, assemble_film:done |  |
| change_aspect | pass | update_settings:done |  |
| change_action | fail | get_project_state:done, edit_shot:done, assemble_film:done | S01 的 keyframe 仍是旧内容且未标记过期 |
| change_style | pass | list_styles:done, update_settings:done |  |
| change_voice | pass | get_project_state:done, edit_anchor:done, synthesize_voice:done, render_shot_videos:done, assemble_film:done |  |
| change_narration | pass | get_project_state:done, edit_shot:done, synthesize_voice:done, assemble_film:done |  |
