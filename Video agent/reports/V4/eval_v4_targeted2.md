# V4 workflow evaluation: v4_targeted2

Run: 2026-12-06 08:15:33. LLM usage: 41 calls, 108260 input and 44580 output tokens. Image, video and voice generation mocked.

| Metric | Value |
| :--- | :--- |
| requests_run | 3 |
| requests_with_errors | 0 |
| films_completed | 2 |
| tool_failures | 0 |
| shots | 43 |
| shots_passing_rules | 43 |
| rule_issues | 1 |
| rule_issues_by_code | {"total_duration": 1} |
| unknown_references | 0 |
| requests_within_duration | 2 |
| judged_shots | 43 |
| crowded_shots | 27 |
| first_frame_not_start | 6 |
| video_prompt_problems | 0 |
| prompt_mismatch | 1 |
| contradicting_references | 0 |
| judge_clean_shots | 13 |
| scripts_covered | 3 |
| edits_run | 0 |
| edits_passed | 0 |

## Requests

| Request | Shots | Seconds (target) | Rule issues | Film | Tool failures |
| :--- | ---: | :--- | ---: | :--- | ---: |
| short_drama | 12 | 36 (60) | 1 | no | 0 |
| product | 10 | 31 (30) | 0 | yes | 0 |
| last_lamp | 21 | 52 (50) | 0 | yes | 0 |

## Edit conversations

| Conversation | Result | Tools | Failures |
| :--- | :--- | :--- | :--- |
