"""In-browser entry point for the GitHub Pages demo (runs under Pyodide).

The same SoDesk code runs inside the visitor's browser: an in-memory database
seeded with the sample data, and the offline mock instead of Claude (an API key
can never sit in a public web page). Each visitor gets their own copy, and a
reload starts fresh. Nothing is sent to any server.
"""

from __future__ import annotations

import json
from pathlib import Path

from .app import FrimeApp
from .config import Settings
from .model.mock import MockAdapter
from .manuals import FileResult
from .web import handle

_app: FrimeApp | None = None


def _get() -> FrimeApp:
    global _app
    if _app is None:
        settings = Settings(model_backend="mock", model="", effort="medium",
                            db_path=Path(":memory:"), kb_threshold=0.55, four_eyes=True,
                            demo_mode=True, kb_packs=True)
        model = MockAdapter()
        model.name = "demo in your browser (no AI; sample answers)"
        _app = FrimeApp(settings, db_path=":memory:", model=model)
    return _app


def call(method: str, path: str, person_id: str, body_text: str = "") -> str:
    code, obj = handle(_get(), method, path, person_id, body_text)
    if isinstance(obj, FileResult):
        obj = obj.as_json()
    return json.dumps({"status": code, "body": obj}, ensure_ascii=False, default=str)
