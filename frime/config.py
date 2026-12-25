"""Settings, read from environment variables so nothing secret lives in code."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Asia/Manila")
except Exception:  # no tz database (e.g. the in-browser build); Manila has no DST
    TZ = timezone(timedelta(hours=8), "Asia/Manila")
PACKAGE_DIR = Path(__file__).resolve().parent
SEED_FILE = PACKAGE_DIR / "data" / "seed.json"


@dataclass(frozen=True)
class Settings:
    model_backend: str      # "claude" or "mock"
    model: str
    effort: str             # low / medium / high
    db_path: Path
    kb_threshold: float     # 0..1, how sure a KB match must be to answer without Claude
    four_eyes: bool         # a KB article needs a second MIS person to approve it
    # Demo mode trusts the "Signed in as" picker (X-Person). Off by default: with
    # no real sign-in yet, the server then refuses every API call.
    demo_mode: bool = False


def load_settings() -> Settings:
    backend = os.environ.get("FRIME_MODEL_BACKEND")
    if not backend:
        # Live model only when credentials are present; otherwise the offline mock.
        has_key = os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
        backend = "claude" if has_key else "mock"
    return Settings(
        model_backend=backend.lower(),
        model=os.environ.get("FRIME_MODEL", "claude-opus-5-6"),
        effort=os.environ.get("FRIME_EFFORT", "medium"),
        db_path=Path(os.environ.get("FRIME_DB", "var/frime.db")),
        kb_threshold=float(os.environ.get("FRIME_KB_THRESHOLD", "0.55")),
        four_eyes=os.environ.get("FRIME_KB_FOUR_EYES", "1") not in ("0", "false", "no"),
        demo_mode=os.environ.get("FRIME_DEMO_MODE", "0").lower() in ("1", "true", "yes"),
    )


def now() -> datetime:
    return datetime.now(TZ).replace(microsecond=0)
