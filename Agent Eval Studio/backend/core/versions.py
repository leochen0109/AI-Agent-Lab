"""Versions of every rule set. Stored on records so results stay reproducible and comparable."""
TAXONOMY_VERSION = "tax-v1"
PARSER_RULE = "rule-parser-v1"
PARSER_LLM = "llm-parser-qwen-v1"
TASKGEN_LLM_VERSION = "taskgen-llm-v1"
TASKGEN_VERSION = "taskgen-template-v1"
DECOMP_VERSION = "decomp-v1"
RUBRIC_TEMPLATE = "rubric-template-v1"
SCORING_VERSION = "scoring-v1"
REVIEW_POLICY = "review-policy-v2"
SPLIT_POLICY = "split-v2"
JUDGE_RULE = "rule-judge-v1"
JUDGE_HEURISTIC = "heuristic-judge-v1"
# The VLM judge version and the combined judge version are derived at run time (evaluation/judges.py).
LEGACY_JUDGES = "judges-v1"         # records written before v2: model, prompt and frame sampling not recorded
WORKFLOW_RUBRIC = "wf-rubric-v1"      # stage rubric from the video agent's V4 §2 contract (spec v2.1 §4.4)
WORKFLOW_SCORING = "wf-scoring-v1"    # all hard stage rules pass and the text judge score >= 0.70
