# V4 workflow evaluation: v4_targeted3

Run: 2026-12-06 11:43:09. LLM usage: 98 calls, 257355 input and 98544 output tokens. Image, video and voice generation mocked.

| Metric | Value |
| :--- | :--- |
| requests_run | 7 |
| requests_with_errors | 0 |
| films_completed | 7 |
| tool_failures | 0 |
| shots | 92 |
| shots_passing_rules | 92 |
| rule_issues | 1 |
| rule_issues_by_code | {"total_duration": 1} |
| unknown_references | 0 |
| requests_within_duration | 6 |
| judged_shots | 92 |
| crowded_shots | 32 |
| first_frame_not_start | 5 |
| video_prompt_problems | 1 |
| prompt_mismatch | 1 |
| contradicting_references | 4 |
| judge_clean_shots | 59 |
| scripts_covered | 7 |
| edits_run | 0 |
| edits_passed | 0 |

## Requests

| Request | Shots | Seconds (target) | Rule issues | Film | Tool failures |
| :--- | ---: | :--- | ---: | :--- | ---: |
| short_drama | 13 | 57 (60) | 0 | yes | 0 |
| movie | 25 | 60 (60) | 0 | yes | 0 |
| product | 10 | 36 (30) | 1 | yes | 0 |
| warm_story | 10 | 55 (60) | 0 | yes | 0 |
| creative | 9 | 31 (30) | 0 | yes | 0 |
| mv | 9 | 44 (45) | 0 | yes | 0 |
| last_lamp | 16 | 52 (50) | 0 | yes | 0 |

## Edit conversations

| Conversation | Result | Tools | Failures |
| :--- | :--- | :--- | :--- |
