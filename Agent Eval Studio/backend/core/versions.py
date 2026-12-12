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
# spec v3.0
SCORING_VERSION_NOTE = "scoring-v1 is unchanged for mock film runs; real-film VLM scores are advisory from v3 (judge bundle '+advisory')"
DOMAIN_PACK_VIDEO = "video-pack-v1"   # video_agent Domain Pack: wf-rules-v1 + text judge + wf-rubric-v1 + wf-scoring-v1
DOMAIN_PACK_SKELETON = "skeleton-pack-v0"   # coding / customer service / data analysis reference packs (generic rules)
SCHEMA_VERSION = "ldps-schema-v3"
DOMAIN_PACK_CODING = "coding-pack-v1"   # coding_agent reference pack: code-rules-v1 + code-rubric-v1 + stage-scoring-v1
STAGE_SCORING = "stage-scoring-v1"      # generic Domain Pack scoring: the run finished and every applicable hard stage passed

# spec v4 R3: the platform release. Rule, rubric, scoring and split identifiers above are unchanged on purpose: historical
# annotations, caches and databases stay comparable. Only the product version moves.
PLATFORM_VERSION = "6.3.0"   # V6.3: video rubric aggregation and provenance. V6.2: /tasks/ fixes (Spec 11); 6.1.0: V6 Rev 4 data line (six-page nav, Skills, funnel, Harbor); 6.0.0: V6 post-training loop (../V6_Spec.md); spec v5.3: 5.3.0 (v5.2: 5.2.0, v5.1: 5.1.0, v5.0: 5.0.0)
SPEC_DOC = "../V6_Spec.md"   # V6 (monorepo root); the current release's specification, reported by GET /api/meta
# V6 Rev 4 (产品优化方案 B1-B4, 2026-12-12): new identifiers only, every older one above keeps its meaning
TAXONOMY_V6 = "tax-v6"                     # five dimensions x 20 sub-classes (backend/skills/taxonomy)
RUBRIC_CAT_V6 = "rubric-cat-v6"            # rubric decided by main / secondary category, film rows weighted (backend/skills/rubric)
TAXONOMY_VIDEO = "tax-video-v1"             # V6.1: our video taxonomy, 3DCodeFactory structure: 10 domains x 56 leaves (backend/skills/video_taxonomy)
RUBRIC_VIDEO_V1 = "rubric-video-v1"           # V6.1: rubric from the video taxonomy: content form + main/other leaf domains
RUBRIC_VIDEO = "rubric-video-v2"
FUNNEL_V6 = "funnel-v6.3"                  # three-layer annotation funnel (backend/skills/annotation, review_arbiter)
SCORING_V6 = "v6-weighted-70"              # hard rows must pass; weighted score >= 70 passes
