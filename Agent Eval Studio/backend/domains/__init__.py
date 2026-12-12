"""Domain Pack registry (spec v3 §11.2). Packs are plain Python objects registered at import time; sync() mirrors
them into the domain_packs table so records can reference them and the UI can list them."""
from __future__ import annotations

from .base import (COST_STATUSES, EVIDENCE_ROLES, EXECUTION_SOURCES, MEDIA_MODES, SCOPE_ADVISORY, SCOPE_FILM, SCOPE_WORKFLOW, SCOPES,
                   TIERS, TOOL_VALIDATION, DomainPack, StageDefinition)

DEFAULT_DOMAIN = "video_agent"
_PACKS: dict[str, DomainPack] = {}


def register(pack: DomainPack) -> DomainPack:
    _PACKS[pack.id] = pack
    return pack


def _load() -> None:
    if _PACKS:
        return
    from .coding import CodingAgentPack
    from .skeletons import cs_pack, data_pack
    from .video import VideoAgentPack
    for p in (VideoAgentPack(), CodingAgentPack(), cs_pack(), data_pack()):
        register(p)


def get(domain_id: str | None) -> DomainPack:
    _load()
    pack = _PACKS.get(domain_id or DEFAULT_DOMAIN)
    if pack is None:
        raise KeyError(f"unknown domain {domain_id!r}; known: {sorted(_PACKS)}")
    return pack


def all_packs() -> list[DomainPack]:
    _load()
    return list(_PACKS.values())


def exists(domain_id: str | None) -> bool:
    _load()
    return (domain_id or DEFAULT_DOMAIN) in _PACKS


def sync(s) -> None:
    """Mirror the registry into the domain_packs table (idempotent)."""
    from ..models import DomainPackRecord
    for p in all_packs():
        row = s.get(DomainPackRecord, p.id) or DomainPackRecord(id=p.id)
        row.name, row.version, row.status = p.name, p.version, p.status
        row.stages = [st.to_dict() for st in p.stages]
        row.rules_version, row.rubric_template_version, row.active = p.rules_version, p.rubric_template_version, True
        s.add(row)
    s.flush()


def provenance_badge(execution_source: str) -> str:
    return EXECUTION_SOURCES.get(execution_source or "", "UNKNOWN")


__all__ = ["DEFAULT_DOMAIN", "DomainPack", "StageDefinition", "register", "get", "all_packs", "exists", "sync",
           "provenance_badge", "SCOPE_WORKFLOW", "SCOPE_ADVISORY", "SCOPE_FILM", "SCOPES", "EXECUTION_SOURCES", "MEDIA_MODES",
           "COST_STATUSES", "TIERS", "EVIDENCE_ROLES", "TOOL_VALIDATION"]
