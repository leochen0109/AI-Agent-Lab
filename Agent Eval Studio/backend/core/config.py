"""Runtime configuration (env vars > .env > defaults). See .env.example."""
from __future__ import annotations

import json
import os
import re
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
# 2026-12-07 defaults (Product Owner's verified SOTA list). A default is only a starting point: every role can be chosen
# explicitly (data/runtime_models.json), and no call ever falls back to another model on its own.
LLM_MODEL = os.getenv("LDPS_LLM_MODEL", "qwen4-max")
VLM_MODEL = os.getenv("LDPS_VLM_MODEL", "qwen3.8-max")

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
# The text judge must not be the model the system under test uses (qwen4-max): judge independence. The prompt is
# unchanged, so only the model part of text_judge.version() moves (text:qwen3.8-max:pdcadd09c).
TEXT_JUDGE_MODEL = os.getenv("LDPS_TEXT_JUDGE_MODEL", "qwen3.8-max")
IMPROVER_MODEL = os.getenv("LDPS_IMPROVER_MODEL", "qwen4-max")
SUT_MODEL = os.getenv("LDPS_SUT_MODEL", "qwen4-max")     # what the video agent itself runs on (for the independence check)

# spec v5.3 E53-2: explicit model selection. A choice made in the UI is kept in data/runtime_models.json (model names
# only, never a key) and wins over the .env default; nothing ever switches a model on its own.
MODEL_ROLES = ("llm_model", "text_judge_model", "vlm_model", "improver_model")
# verified 2026-12-07 catalog, by tier (GET /api/models/catalog merges the live DashScope list when a key is set)
MODEL_CATALOG = (
    {"tier": "flagship", "label": "Flagship Max", "models": [
        {"id": "qwen4-max", "sota": "SUT / Improver SOTA"}, {"id": "qwen3.8-max", "sota": "Judge / VLM SOTA"},
        {"id": "qwen3.7-max"}, {"id": "qwen-max"}]},
    {"tier": "plus_flash", "label": "Plus & Flash", "models": [
        {"id": "qwen3.8-flash"}, {"id": "qwen3.7-plus"}, {"id": "qwen3.6-plus"}]},
    {"tier": "vision", "label": "Vision (verified multimodal)", "models": [
        {"id": "qwen4-max"}, {"id": "qwen3.8-max", "sota": "VLM SOTA"}, {"id": "qwen3.7-plus"}, {"id": "qwen3.6-plus"}]},
    {"tier": "reasoning", "label": "Reasoning (thinking only)", "models": [
        {"id": "qwen3.8-2.4t-a95b", "thinking_only": True}, {"id": "glm-5.4", "thinking_only": True}]},
    {"tier": "third_party", "label": "Third-party (verified)", "models": [
        {"id": "deepseek-v4-pro"}, {"id": "kimi-k3.1-pro"}]},
    {"tier": "omni", "label": "Omni (image / audio understanding)", "models": [
        {"id": "qwen3.8-omni-flash"}, {"id": "qwen3.5-omni-plus"}]},
)
CATALOG_VERIFIED = "2026-12-07"
# 2026-12-08 model evaluation: USD per 1M input / output tokens, ESTIMATES for the cost columns (override in .env as
# LDPS_MODEL_PRICES='{"qwen4-max": [1.6, 6.4]}'). Shown as "estimated" everywhere; the provider's bill is the truth.
MODEL_PRICES = {"qwen4-max": (1.6, 6.4), "qwen3.8-max": (1.6, 6.4), "qwen-max": (1.6, 6.4), "qwen3.8-flash": (0.05, 0.4),
                "qwen3.8-omni-flash": (0.1, 0.4), "qwen3.5-omni-plus": (0.4, 1.6),
                "qwen3.7-plus": (0.4, 1.2), "qwen3.7-max": (1.6, 6.4), "qwen3.6-plus": (0.4, 1.2), "qwen-plus": (0.4, 1.2)}
try:
    MODEL_PRICES.update({k: tuple(v) for k, v in json.loads(os.getenv("LDPS_MODEL_PRICES") or "{}").items()})
except (ValueError, TypeError):
    pass
# 2026-12-08 Studio cleanup: the four purpose-picked models the selector shows first, each with a short role tag. The
# full catalog above stays one click away ("More models") and any other name can still be typed (custom).
PRIMARY_MODELS = (
    {"id": "qwen4-max", "tag": "SOTA · LLM / Improver"},
    {"id": "qwen3.8-max", "tag": "SOTA · Independent Judge"},
    {"id": "qwen-max", "tag": "Baseline Judge · v5.2"},
    {"id": "qwen3.8-flash", "tag": "Fast / Low-cost"},
)
MODEL_PRESETS = tuple(dict.fromkeys(m["id"] for g in MODEL_CATALOG for m in g["models"]))
_MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,63}$")


def runtime_models_file() -> Path:
    return DATA_DIR / "runtime_models.json"


def default_models() -> dict:
    return {"llm_model": LLM_MODEL, "text_judge_model": TEXT_JUDGE_MODEL, "vlm_model": VLM_MODEL,
            "improver_model": IMPROVER_MODEL}


def runtime_models() -> dict:
    """The explicit selections (only the roles someone chose), read fresh each time so every process agrees."""
    f = runtime_models_file()
    try:
        data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if k in MODEL_ROLES and isinstance(v, str) and _MODEL_NAME.match(v)}


def active_model(role: str) -> str:
    return runtime_models().get(role) or default_models()[role]


def valid_model_name(name) -> bool:
    """A model name, not a secret: the shape of a key (sk-…) is refused so one is never written to disk."""
    return isinstance(name, str) and bool(_MODEL_NAME.match(name)) and not name.lower().startswith("sk-")


def set_runtime_models(changes: dict) -> dict:
    """Set (a name) or clear (None / "") the chosen model of some roles. Raises ValueError on an unknown role or a
    bad name; the file holds model names and nothing else."""
    cur = runtime_models()
    for role, name in (changes or {}).items():
        if role not in MODEL_ROLES:
            raise ValueError(f"unknown model role {role!r}; expected one of {', '.join(MODEL_ROLES)}")
        if name in (None, ""):
            cur.pop(role, None)
        elif not valid_model_name(name):
            raise ValueError(f"{role}: {name!r} is not a model name")
        else:
            cur[role] = name
    f = runtime_models_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(f)
    return cur
SPOT_REVIEW_SIZE = int(os.getenv("LDPS_SPOT_REVIEW_SIZE", "30"))
SPOT_REVIEW_TARGET = int(os.getenv("LDPS_SPOT_REVIEW_TARGET", "26"))

# V6 (2026-12-11): Domain Packs listed in the UI. Default: the video agent only (the post-training story);
# "all" lists every registered pack again (coding_agent, skeletons). Data and APIs of hidden packs stay intact.
_vd = os.getenv("LDPS_VISIBLE_DOMAINS", "video_agent").strip()
VISIBLE_DOMAINS: tuple[str, ...] = () if _vd in ("", "all") else tuple(x.strip() for x in _vd.split(",") if x.strip())
