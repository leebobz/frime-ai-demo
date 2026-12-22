"""Who is asking, and what they may do. Identity comes from the session (in
production: Solea's sign-in), never from the chat text or the model."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field


class Denied(Exception):
    """The person may not do this. The message is safe to show them."""


class NotFound(Exception):
    pass


@dataclass(frozen=True)
class Person:
    person_id: str
    name: str
    role: str            # staff / tech / admin
    property: str
    dept: str
    tier: str | None = None
    covers: tuple[str, ...] = field(default_factory=tuple)
    categories: tuple[str, ...] = field(default_factory=tuple)

    @property
    def is_mis(self) -> bool:
        return self.role in ("tech", "admin")

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def _row(r: sqlite3.Row) -> Person:
    return Person(r["person_id"], r["name"], r["role"], r["property"], r["dept"], r["tier"],
                  tuple(json.loads(r["covers"])), tuple(json.loads(r["categories"])))


class Roster:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def get(self, person_id: str) -> Person:
        r = self.conn.execute("SELECT * FROM people WHERE person_id=? AND active=1",
                              (person_id,)).fetchone()
        if r is None:
            raise NotFound(f"Unknown person {person_id}.")
        return _row(r)

    def all(self) -> list[Person]:
        return [_row(r) for r in self.conn.execute(
            "SELECT * FROM people WHERE active=1 ORDER BY role DESC, person_id")]

    def mis(self) -> list[Person]:
        return [p for p in self.all() if p.is_mis]

    def admins(self) -> list[Person]:
        return [p for p in self.all() if p.is_admin]

    def require_mis(self, person: Person) -> None:
        if not person.is_mis:
            raise Denied("Only MIS staff can do this.")
