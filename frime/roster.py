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
    title: str = ""
    approver: bool = False   # may approve knowledge base fixes
    all_sites: tuple[str, ...] = field(default_factory=tuple)  # categories taken at every site
    contact: str = ""        # local or mobile number for the on-site contact field

    @property
    def is_mis(self) -> bool:
        return self.role in ("tech", "admin")

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def is_approver(self) -> bool:
        return self.is_mis and self.approver

    def takes(self, category: str, property_code: str) -> bool:
        """Whether this tech takes this kind of ticket at this site."""
        if category in self.all_sites:
            return True
        return property_code in self.covers and category in self.categories


def _row(r: sqlite3.Row) -> Person:
    return Person(r["person_id"], r["name"], r["role"], r["property"], r["dept"], r["tier"],
                  tuple(json.loads(r["covers"])), tuple(json.loads(r["categories"])),
                  r["title"] or "", bool(r["approver"]), tuple(json.loads(r["all_sites"] or "[]")),
                  (r["contact"] if "contact" in r.keys() else "") or "")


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

    def area_head(self, property_code: str) -> Person | None:
        """Who a site's unassigned tickets escalate to (Bohol: Giovanni, Mactan and
        Cebu: Manuel, the other BW Group sites: Dy). Falls back to the MIS Head."""
        r = self.conn.execute("SELECT area_head FROM properties WHERE code=?",
                              (property_code,)).fetchone()
        if r is not None and r["area_head"]:
            try:
                return self.get(r["area_head"])
            except NotFound:
                pass
        admins = self.admins()
        return admins[0] if admins else None

    def require_mis(self, person: Person) -> None:
        if not person.is_mis:
            raise Denied("Only MIS staff can do this.")
