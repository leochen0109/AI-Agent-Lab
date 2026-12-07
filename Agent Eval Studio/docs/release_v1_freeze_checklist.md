# Release v1: human review and freeze checklist

Data: `snapshots/ldps_v53_realdata.db.gz` (restore command in `snapshots/README.md`). Dataset version
`dsv_26120677929b0b` (Video Agent Workflow Release v1, 54 tasks: 31 dev, 11 val, 12 hidden). The hidden gate already
passes (12 of 54, 22%, minimum 10 and 15%). "Prepare hidden review" has been run, so each hidden sample has a real
`WF-LIVE` reference execution and an open review item. Freezing needs only the 12 hidden reviews below and a named approver.

Only ids are listed here: hidden content is opened through hidden review, which needs your name and writes an access log.

## A. The 12 hidden reference executions (all required to freeze)

For each one: Human QA (`/reviews/`), switch the queue source to "Mock + real" if it is not listed, or open
`/reviews/?id=<execution>`; open it through hidden review with your name; pass or fail each stage; submit. A review that
rejects the sample (`reject_sample`) blocks the freeze, as it should.

| # | Hidden task | Reference execution | AI verdict (first failing stage, score) |
|---|---|---|---|
| 1 | task_261206fda3eb27 | exe_261207d5bedca5 | pass, 1.00 |
| 2 | task_26120606d594c6 | exe_26120771fa24c6 | fail: Edit Consistency, 0.20 |
| 3 | task_26120678c33488 | exe_2612079eb9cea9 | pass, 1.00 |
| 4 | task_261206b6da1138 | exe_2612070632ce0f | pass, 1.00 |
| 5 | task_261206d686beb9 | exe_261207dc2c0c2b | fail: unclassified, 1.00 (check this one carefully) |
| 6 | task_261206fb54bf35 | exe_261207c1bac311 | pass, 0.96 |
| 7 | task_261206471621f8 | exe_261206a489c598 | pass, 1.00 |
| 8 | task_261206b0c59439 | exe_2612077e71491f | pass, 1.00 |
| 9 | task_2612067baad371 | exe_261207e6dbcd0c | pass, 0.99 |
| 10 | task_261206f00c0272 | exe_2612077b57c40a | fail: Prompts, 0.82 |
| 11 | task_2612064308a5fa | exe_261206cc0ba544 | pass, 0.96 |
| 12 | task_26120645af2f53 | exe_26120648fbc1a9 | fail: Storyboard, 0.77 |

## B. Two key non-hidden items (recommended, not required)

They are the real dev runs routed for spot check in the same 54-task run; with A they give the judge calibration card
14 human references on real runs.

| Execution | Why |
|---|---|
| exe_2612071e1ed306 | dev, fail: Storyboard 0.68 (the Guided Demo's failed-run and review step) |
| exe_2612076492bd4c | dev, pass 1.00 (spot check of a pass) |

## C. Freeze

1. Datasets (`/datasets/?v=dsv_26120677929b0b`): the pill should read "Hidden set reviewed 12/12 · ready to freeze".
2. Type your name as approver and press Freeze. The version becomes immutable; unfreezing needs a name too and is logged.
3. Export a fresh snapshot afterwards if the reviews and the freeze should be in git.

## D. Paid 8-task verification run (separate, optional)

`scripts/verify_wf_live_subset.py`: 5 failed dev and 3 val tasks, the text judge pinned to `qwen-max`
(`text:qwen-max:pdcadd09c`, the v5.2 baseline's judge), linked to Stage 8 record `imp_2612072e03dea0` when done.
Run it before or after the freeze: it uses dev and val only, never hidden.
