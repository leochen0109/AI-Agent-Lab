# Native storyboard physics prevention

Rule version `PHYSICS_VERSION = "physics-p0-v1"` follows the [implementation plan](../Agent优化方案.md).

## Data flow

The native director returns a segment layout (40 characters), up to two risk tags per shot and up to three visible constraints (24 characters each). The same director call records `physics_v` in its trace. No new stage, video review, automatic split or retry is introduced. The classic pipeline is unchanged.

The director covers fine hand movements, liquids, eating and drinking, contact, fast motion, breakage and restoration, reflections, crowds and soft materials. Keyword matches only produce local suggestions. They never supply tags to the renderer.

New segments carry `physics_v`. Legacy segments retained by `keep_id` stay unmarked. An unmarked segment bypasses every added prompt fragment, even if a shot contains new fields. The composer puts layout after global settings, visible constraints after shot states and before speech, and the deduplicated checklist before the negative line. The added text is capped at 400 characters. For oversized responses it reserves the fixed lines and all applicable checklist entries, then distributes whole constraints across shots, prioritizing local negatives.

## Advisory checks

- `review_morph_in_shot` suggests a matched hard cut.
- `review_risk_untagged` flags likely untagged action.
- `review_risk_unguarded` flags missing local negatives.
- `review_risk_crowded` flags multiple actions or duration below 1.5 seconds.
- `review_risk_dense` flags more than two risky shots per segment.

Existing hard checks, including the single-event rule, still apply independently.

## Offline verification on 2026-12-13

Run `python -m pytest tests/test_physics_prevention.py` with the project virtual environment. The mock rain scene uses one director response. Its first segment adds 262 characters. The tests also check all nine tags together and an exact pre-change prompt digest.

The local keyword audit included 1,280 actions. Biting a slipper or a lip made 咬住 an unreliable eating cue, so it was removed. In-memory refreshes of 166 rendered segments from 26 projects produced identical before/after prompt hashes, fingerprints and statuses. The saved projects had 12 stale segments. Both refresh simulations produced 139 stale segments under current settings. Neither simulation saved changes. Check existing fingerprints before any paid regeneration.

The 15% director output token target and real video quality require separate model validation. No live API was used.
