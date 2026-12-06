"""Reference skeleton packs for the other target domains (spec v3 §1.1, §11.2). They declare the ordered stages and
tool-to-stage maps and use the generic deterministic stage rules from base.DomainPack. A full mock adapter and
fixtures for a second domain are Phase 3 work; until then these packs prove that the core is domain agnostic."""
from __future__ import annotations

from ..core.versions import DOMAIN_PACK_SKELETON
from .base import DomainPack, StageDefinition


def coding_pack() -> DomainPack:
    return DomainPack(
        id="coding_agent", name="Coding Agent", version=DOMAIN_PACK_SKELETON, rules_version="generic-stage-rules-v1",
        rubric_template_version="generic-rubric-v1",
        description="Requirement parsing, repo planning, file edits, tool and shell calls, tests, patch handoff.",
        stages=[StageDefinition("requirement_parsing", "Requirement Parsing", "Task understood, constraints kept", 10),
                StageDefinition("repo_planning", "Repo Planning", "Right files and approach chosen before editing", 15),
                StageDefinition("file_edits", "File Edits", "Diffs apply cleanly and stay in scope", 25),
                StageDefinition("tool_calls", "Tool / Shell Calls", "Valid commands, no failed or forbidden calls", 15),
                StageDefinition("test_execution", "Test Execution", "Relevant tests run and pass", 25),
                StageDefinition("patch_handoff", "Patch Handoff", "Final patch and summary are complete", 10)],
        tool_stages={"read_file": "repo_planning", "search": "repo_planning", "edit_file": "file_edits",
                     "write_file": "file_edits", "bash": "tool_calls", "run_tests": "test_execution",
                     "submit_patch": "patch_handoff"})


def cs_pack() -> DomainPack:
    return DomainPack(
        id="cs_agent", name="Customer Service Agent", version=DOMAIN_PACK_SKELETON, rules_version="generic-stage-rules-v1",
        rubric_template_version="generic-rubric-v1",
        description="Intent classification, policy lookup, CRM / ticket tool calls, multi-turn resolution, escalation.",
        stages=[StageDefinition("intent_classification", "Intent Classification", "Customer intent identified", 15),
                StageDefinition("policy_lookup", "Policy Lookup", "Right policy retrieved and cited", 20),
                StageDefinition("tool_calls", "CRM / Ticket Tool Calls", "Valid arguments, no failed calls", 20),
                StageDefinition("resolution", "Multi-Turn Resolution", "Issue resolved consistently across turns", 30),
                StageDefinition("escalation_handoff", "Escalation Handoff", "Escalates when policy requires it", 15)],
        tool_stages={"classify_intent": "intent_classification", "search_policy": "policy_lookup",
                     "crm_lookup": "tool_calls", "create_ticket": "tool_calls", "update_ticket": "tool_calls",
                     "escalate": "escalation_handoff"})


def data_pack() -> DomainPack:
    return DomainPack(
        id="data_agent", name="Data Analysis Agent", version=DOMAIN_PACK_SKELETON, rules_version="generic-stage-rules-v1",
        rubric_template_version="generic-rubric-v1",
        description="Question clarification, schema discovery, SQL / Python generation, execution, chart / insight handoff.",
        stages=[StageDefinition("clarification", "Question Clarification", "Asks when the question is ambiguous", 10),
                StageDefinition("schema_discovery", "Schema Discovery", "Right tables and columns found", 15),
                StageDefinition("query_generation", "SQL / Python Generation", "Valid query answering the question", 30),
                StageDefinition("tool_execution", "Tool Execution", "Queries run without failed calls", 20),
                StageDefinition("insight_handoff", "Chart / Insight Handoff", "Answer and chart match the query result", 25)],
        tool_stages={"list_tables": "schema_discovery", "describe_table": "schema_discovery", "run_sql": "tool_execution",
                     "run_python": "tool_execution", "make_chart": "insight_handoff"})
