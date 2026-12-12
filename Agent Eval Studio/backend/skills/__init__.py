"""Eval Studio Skills (产品优化方案 B1-B3): versioned standards that the deterministic code follows.

Each folder holds SKILL.md (the standard, readable by people and models, also the future human SOP) and skill.py (the
logic that applies it). The version in the SKILL.md front matter is written into every record the Skill produces.
"""
from __future__ import annotations

import re
from pathlib import Path

from .annotation import skill as annotation
from .review_arbiter import skill as review_arbiter
from .rubric import skill as rubric
from .taxonomy import skill as taxonomy
from .video_taxonomy import skill as video_taxonomy

HERE = Path(__file__).resolve().parent
NAMES = ("video_taxonomy", "taxonomy", "rubric", "annotation", "review_arbiter")


def info() -> list[dict]:
    out = []
    for n in NAMES:
        text = (HERE / n / "SKILL.md").read_text(encoding="utf-8")
        ver = re.search(r"^version:\s*(\S+)", text, re.M)
        title = re.search(r"^# (.+)$", text, re.M)
        out.append({"name": n, "version": ver.group(1) if ver else "", "title": title.group(1) if title else n,
                    "path": f"backend/skills/{n}/SKILL.md", "chars": len(text)})
    return out


def versions() -> dict[str, str]:
    return {x["name"]: x["version"] for x in info()}


__all__ = ["video_taxonomy", "taxonomy", "rubric", "annotation", "review_arbiter", "info", "versions"]
