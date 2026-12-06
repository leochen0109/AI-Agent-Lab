"""Runtime configuration (env vars > .env > defaults). See .env.example."""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv() -> None:
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()

DATA_DIR = Path(os.getenv("LDPS_DATA_DIR") or (ROOT / "data")).resolve()
ARTIFACT_DIR = DATA_DIR / "artifacts"
DATA_DIR.mkdir(parents=True, exist_ok=True)
ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_URL = os.getenv("DATABASE_URL") or f"sqlite:///{(DATA_DIR / 'ldps.db').as_posix()}"
WEB_DIR = ROOT / "web"
VIDEO_AGENT_URL = os.getenv("VIDEO_AGENT_URL", "http://127.0.0.1:8765").rstrip("/")
# Fast mode skips the cosmetic stage animation delays (tests, CI, seeding).
FAST = os.getenv("LDPS_FAST", "0") == "1"
# Offline mode forces all model-backed judges off (deterministic demo without any API).
OFFLINE = os.getenv("LDPS_OFFLINE", "0") == "1"


def _video_agent_dir() -> Path:
    """LDPS_VIDEO_AGENT_DIR (relative paths are relative to this project), else the parallel sibling layout
    AI Agent Lab/Video agent (spec v3, PROJECT_STATUS §1), else the legacy nested layout (this folder's parent)."""
    env = os.getenv("LDPS_VIDEO_AGENT_DIR")
    if env:
        p = Path(env)
        return (p if p.is_absolute() else ROOT / p).resolve()
    sibling = ROOT.parent / "Video agent"
    return (sibling if sibling.is_dir() else ROOT.parent).resolve()


def dashscope_key() -> str:
    """DASHSCOPE_API_KEY env, else the video agent's saved settings (same machine, same owner). Never stored."""
    if OFFLINE:
        return ""
    k = os.getenv("DASHSCOPE_API_KEY", "")
    if k:
        return k
    sib = VIDEO_AGENT_DIR / "data" / "settings.json"
    if sib.exists():
        try:
            return json.loads(sib.read_text(encoding="utf-8")).get("dashscope_api_key", "") or ""
        except Exception:
            return ""
    return ""


DASHSCOPE_BASE = os.getenv("DASHSCOPE_BASE", "https://dashscope.aliyuncs.com").rstrip("/")
LLM_MODEL = os.getenv("LDPS_LLM_MODEL", "qwen3.7-plus")
VLM_MODEL = os.getenv("LDPS_VLM_MODEL", "qwen3-vl-plus")

# spec v2 §8 defaults. Each one can be changed in .env without touching code.
HIDDEN_MIN = int(os.getenv("LDPS_HIDDEN_MIN", "10"))                       # freeze: at least this many hidden samples
HIDDEN_MIN_FRACTION = float(os.getenv("LDPS_HIDDEN_MIN_FRACTION", "0.15"))  # ...and at least this share
REPEAT_N = int(os.getenv("LDPS_REPEAT_N", "5"))                             # repeat scoring of one execution
REAL_COST_CAP_USD = float(os.getenv("LDPS_REAL_COST_CAP_USD", "15"))       # per real execution (estimate)
AGREEMENT_TARGET = float(os.getenv("LDPS_AGREEMENT_TARGET", "0.80"))       # AI vs human verdict agreement
AGREEMENT_MIN_SAMPLES = int(os.getenv("LDPS_AGREEMENT_MIN_SAMPLES", "30"))
REAL_POLL_S = float(os.getenv("LDPS_REAL_POLL_S", "5"))                       # how often a real run is polled
REAL_STOP_WAIT_S = float(os.getenv("LDPS_REAL_STOP_WAIT_S", "90"))             # wait this long for a cancel to take effect
# only for the estimate shown before a real benchmark: the one imported film was 54 s for about 9.31 USD
REAL_COST_PER_S_USD = float(os.getenv("LDPS_REAL_COST_PER_S_USD", "0.17"))

# spec v2.1: workflow evaluation
# The video agent's folder: its fixtures (eval/) and evaluation reports (reports/V4/) are read from here.
VIDEO_AGENT_DIR = _video_agent_dir()
# The text judge should not be the model the agent itself uses (qwen3.7-plus in V4). Proposed, not confirmed.
TEXT_JUDGE_MODEL = os.getenv("LDPS_TEXT_JUDGE_MODEL", "qwen-max")
SPOT_REVIEW_SIZE = int(os.getenv("LDPS_SPOT_REVIEW_SIZE", "30"))
SPOT_REVIEW_TARGET = int(os.getenv("LDPS_SPOT_REVIEW_TARGET", "26"))
