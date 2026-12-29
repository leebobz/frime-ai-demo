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
# The product's name in one place: the page, chat lines, the model's instructions,
# ticket history and the demo all read it (Dy, Dec 29 2026: FRIME is now SoDesk, so
# staff don't confuse it with Frime, the Junior IT Associate). Internal names (the
# frime package, FRIME_* settings, /opt/frime, the frime service) stay as they are.
PRODUCT_NAME = os.environ.get("FRIME_PRODUCT_NAME", "SoDesk")
PRODUCT_FULL = os.environ.get("FRIME_PRODUCT_FULL", f"{PRODUCT_NAME}, Solea Help Desk")
DEFAULT_DEPARTMENT = "MIS"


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
    # Knowledge base limits (Dec 29 2026).
    manual_max_mb: int = 20          # largest PDF manual MIS can upload
    snippet_budget: int = 1800       # most characters of KB text sent to the model per question
    snippet_chars: int = 600         # most characters per snippet
    snippet_count: int = 4           # most snippets per question
    # Article packs shipped in frime/data/kb_packs/ (e.g. Paige's troubleshooting set),
    # loaded once at start-up. Off in a bare Settings() so tests choose; on by default
    # from the environment (FRIME_KB_PACKS=0 turns it off).
    kb_packs: bool = False
    kb_pack_status: str = "approved"  # or "pending": an MIS approver signs each one off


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
        manual_max_mb=int(os.environ.get("FRIME_KB_MANUAL_MAX_MB", "20")),
        snippet_budget=int(os.environ.get("FRIME_KB_SNIPPET_BUDGET", "1800")),
        snippet_chars=int(os.environ.get("FRIME_KB_SNIPPET_CHARS", "600")),
        snippet_count=int(os.environ.get("FRIME_KB_SNIPPET_COUNT", "4")),
        kb_packs=os.environ.get("FRIME_KB_PACKS", "1") not in ("0", "false", "no"),
        kb_pack_status=("pending" if os.environ.get("FRIME_KB_PACK_STATUS", "approved").lower()
                        == "pending" else "approved"),
    )


def now() -> datetime:
    return datetime.now(TZ).replace(microsecond=0)
