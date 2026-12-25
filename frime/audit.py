"""Audit log: every chat turn, answer source, ticket change, KB review and
refusal is written here, with who did it and when."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any, Callable


class AuditLog:
    def __init__(self, conn: sqlite3.Connection, clock: Callable[[], datetime]):
        self.conn = conn
        self.clock = clock

    def log(self, event: str, actor_id: str | None = None, role: str | None = None,
            **detail: Any) -> None:
        self.conn.execute(
            "INSERT INTO audit (ts, actor_id, role, event, detail) VALUES (?,?,?,?,?)",
            (self.clock().isoformat(), actor_id, role, event,
             json.dumps(detail, ensure_ascii=False, default=str)))
        self.conn.commit()

    def recent(self, limit: int = 50) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM audit ORDER BY ts DESC, id DESC LIMIT ?", (limit,))
        out = []
        for r in rows:
            d = dict(r)
            d["detail"] = json.loads(d["detail"])
            out.append(d)
        return out
