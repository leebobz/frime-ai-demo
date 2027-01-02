"""Tickets: staff file them, SoDesk triages and routes them, MIS works them.

Every change writes a ticket_event, so each ticket carries its full history:
who opened it, how it was triaged, who it went to, when it was first attended,
every comment, every status change and how it was resolved. Internal notes are
visible to MIS only.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timedelta
from typing import Callable

from .audit import AuditLog
from .config import PRODUCT_NAME
from .guardrails import IDENTITY_METHODS, is_password_reset, redact_secrets
from .kb import KnowledgeBase
from .lang import detect, line
from .outage import about_system
from .roster import Denied, NotFound, Person, Roster
from .triage import PRIORITY_NAMES, SLA, due_times, route, triage

OPEN_STATES = ("open", "in_progress", "waiting")
STAFF_REOPEN_DAYS = 7
# Photos on a ticket. The page shrinks every picture to a JPEG under this size before it
# sends it, one photo per request. As base64 that stays under 1 MB, nginx's default body
# limit, so photos need no nginx change on the server.
PHOTO_MAX_BYTES = 700 * 1024
PHOTO_MAX_COUNT = 10


# "local 1101", "ext. 2301", "0917 123 4567", "+63 917 123 4567", "(032) 236-1234",
# "0917 123 4567 ext 12", and two of them: "local 1101 / 0917 123 4567" (FR-71)
_ONE_NUMBER_RE = re.compile(
    r"(?:(?:local|loc|ext|extension|tel|mobile|cell)\.?\s*)?\+?[\d\s().-]{3,24}"
    r"(?:\s*(?:ext|extension|loc|local|x)\.?\s*\d{1,6})?", re.IGNORECASE)
_NUMBER_SPLIT_RE = re.compile(r"\s*(?:/|,|;|\bor\b|\bo\b|\bug\b|\band\b)\s*", re.IGNORECASE)


def valid_contact_number(number: str) -> bool:
    """One or two local or mobile numbers, each with 3 to 13 digits (an extension may
    add up to 6 more). A password or card number never passes."""
    number = number.strip()
    if not number or len(number) > 60:
        return False
    parts = [p for p in _NUMBER_SPLIT_RE.split(number) if p.strip()]
    if not 1 <= len(parts) <= 2:
        return False
    for p in parts:
        p = p.strip()
        if not _ONE_NUMBER_RE.fullmatch(p) or redact_secrets(p)[1]:
            return False
        main = re.split(r"(?i)\s*(?:ext|extension|x)\.?\s*(?=\d)", p)[0] if \
            re.match(r"(?i)^(?!ext|extension)", p) else p
        if not 3 <= sum(c.isdigit() for c in main) <= 13:
            return False
    return True

class TicketService:
    def __init__(self, conn: sqlite3.Connection, roster: Roster, kb: KnowledgeBase,
                 audit: AuditLog, clock: Callable[[], datetime]):
        self.conn = conn
        self.roster = roster
        self.kb = kb
        self.audit = audit
        self.clock = clock

    # ---------- helpers ----------
    def _now(self) -> str:
        return self.clock().isoformat()

    def _next_number(self) -> str:
        year = self.clock().year
        n = self.conn.execute("SELECT COUNT(*) FROM tickets WHERE number LIKE ?",
                              (f"MIS-{year}-%",)).fetchone()[0]
        return f"MIS-{year}-{n + 1:04d}"

    def _row(self, number: str) -> sqlite3.Row:
        r = self.conn.execute("SELECT * FROM tickets WHERE number=?",
                              (number.strip().upper(),)).fetchone()
        if r is None:
            raise NotFound(f"No ticket {number}.")
        return r

    def _event(self, ticket_id: int, actor: str, kind: str, body: str = "",
               internal: bool = False, **meta) -> None:
        self.conn.execute(
            "INSERT INTO ticket_events (ticket_id,ts,actor_id,kind,internal,body,meta)"
            " VALUES (?,?,?,?,?,?,?)",
            (ticket_id, self._now(), actor, kind, int(internal), body,
             json.dumps(meta, ensure_ascii=False)))

    def _check_codes(self, category: str | None = None, property_code: str | None = None) -> None:
        """Category and property must be real codes (FR-09); bad input is a 400."""
        if category and not self.conn.execute(
                "SELECT 1 FROM categories WHERE code=?", (category,)).fetchone():
            raise ValueError(f"unknown category {category!r}")
        if property_code and not self.conn.execute(
                "SELECT 1 FROM properties WHERE code=?", (property_code,)).fetchone():
            raise ValueError(f"unknown property {property_code!r}")

    def _clock_start(self, t: sqlite3.Row) -> datetime:
        """SLA clocks run from the latest reopen, else from when it was filed."""
        return datetime.fromisoformat(t["reopened_at"] or t["created_at"])

    def _can_view(self, t: sqlite3.Row, viewer: Person) -> bool:
        return viewer.is_mis or t["requester_id"] == viewer.person_id

    def _name(self, person_id: str | None) -> str:
        if not person_id:
            return "MIS (unassigned)"
        if person_id == "FRIME":           # the system's own actor id (kept in old data)
            return PRODUCT_NAME
        try:
            return self.roster.get(person_id).name
        except NotFound:
            return person_id

    # ---------- staff ----------
    def create(self, requester: Person, subject: str, description: str, *,
               location: str = "", asset_tag: str = "", category: str | None = None,
               property_code: str | None = None, channel: str = "portal",
               password_reset: bool | None = None, self_help: list[str] | None = None,
               contact_name: str | None = None, contact_number: str | None = None,
               urgent_line: str | None = None) -> dict:
        self._check_codes(category, property_code)
        contact_name, contact_number = self._contact(requester, channel, contact_name,
                                                     contact_number)
        # Triage reads the words as typed, in memory only, so a hidden password can't
        # hide the site or the kind of problem (FR-24). Only redacted text is stored.
        raw_text = f"{subject.strip()}\n{description.strip()}"
        subject, s1 = redact_secrets(subject.strip())
        description, s2 = redact_secrets(description.strip())
        if not subject and not description:
            raise Denied("Please describe the problem.")
        subject = subject or description[:80]
        text = f"{subject}\n{description}"
        reset = is_password_reset(raw_text) if password_reset is None else password_reset
        tri = triage(self.conn, requester, raw_text, category, property_code, reset)
        if urgent_line and not category and not reset:
            # A chat can cover two problems: the urgent one decides who gets the ticket, so
            # an internet outage after a paper jam doesn't go to the printer tech.
            main = triage(self.conn, requester, urgent_line).category
            if main not in ("other", tri.category):
                tri.category = main
                tri.reasons.append(f"category {main}: the urgent problem in this chat")
        assignee, route_reason = route(self.conn, self.roster, tri.category, tri.property,
                                       tri.priority)
        created = self.clock()
        attend_due, resolve_due = due_times(created, tri.priority)
        number = self._next_number()
        cur = self.conn.execute(
            "INSERT INTO tickets (number,requester_id,property,dept,location,asset_tag,category,"
            "priority,subject,description,status,assigned_to,channel,triage_reason,"
            "identity_required,created_at,attend_due,resolve_due,contact_name,contact_number)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (number, requester.person_id, tri.property, requester.dept, location.strip(),
             asset_tag.strip(), tri.category, tri.priority, subject, description, "open",
             assignee, channel, tri.reason, int(tri.identity_required),
             created.isoformat(), attend_due.isoformat(), resolve_due.isoformat(),
             contact_name, contact_number))
        tid = cur.lastrowid
        self._event(tid, requester.person_id, "created", description, channel=channel)
        if self_help:
            self._event(tid, "FRIME", "note",
                        f"Self-help tried first: {', '.join(self_help)}. Did not fix it.")
        self._event(tid, "FRIME", "triaged",
                    f"{PRIORITY_NAMES[tri.priority]}, {tri.category}, {tri.property}. {tri.reason}.",
                    priority=tri.priority, category=tri.category)
        self._event(tid, "FRIME", "assigned", route_reason, to=assignee)
        if tri.identity_required:
            self._event(tid, "FRIME", "note",
                        f"Identity check required before any reset. {PRODUCT_NAME} does not reset passwords.")
        if tri.priority == "P1" or assignee is None:
            # Escalate to the site's area head (Bohol: Giovanni, Mactan and Cebu:
            # Manuel, the other BW Group sites: Dy). A P1 also goes to the MIS Head.
            # Nothing is sent to them yet, so the note must not say they were told.
            head = self.roster.area_head(tri.property)
            notify = [head.person_id] if head else []
            if tri.priority == "P1":
                notify += [p.person_id for p in self.roster.admins()]
            notify = list(dict.fromkeys(notify))
            names = ", ".join(self._name(n) for n in notify) or "MIS"
            self._event(tid, "FRIME", "escalated",
                        f"For {names}" + (" (P1)" if tri.priority == "P1" else " (no tech matched)")
                        + f". {PRODUCT_NAME} does not send alerts yet, so please tell them.",
                        internal=True, notify=notify)
        self.conn.commit()
        self.audit.log("ticket.created", requester.person_id, requester.role, number=number,
                       priority=tri.priority, category=tri.category, property=tri.property,
                       assigned_to=assignee, channel=channel, secret_redacted=s1 or s2)
        return self.view(number, requester)

    def mine(self, person: Person) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM tickets WHERE requester_id=? ORDER BY id DESC", (person.person_id,))
        return [self._summary(r) for r in rows]

    def confirm_fixed(self, number: str, requester: Person) -> dict:
        t = self._row(number)
        if t["requester_id"] != requester.person_id:
            raise Denied("Only the person who filed the ticket can confirm the fix.")
        if t["status"] != "resolved":
            raise Denied("The ticket is not resolved yet.")
        self.conn.execute("UPDATE tickets SET status='closed', closed_at=? WHERE id=?",
                          (self._now(), t["id"]))
        self._event(t["id"], requester.person_id, "closed", "Requester confirmed the fix.")
        self.conn.commit()
        self.audit.log("ticket.closed", requester.person_id, requester.role, number=t["number"])
        return self.view(t["number"], requester)

    def reopen(self, number: str, person: Person, reason: str) -> dict:
        t = self._row(number)
        if not self._can_view(t, person):
            raise Denied("You can only reopen your own tickets.")
        if t["status"] not in ("resolved", "closed"):
            raise Denied("The ticket is still open.")
        if not person.is_mis:
            resolved = datetime.fromisoformat(t["resolved_at"])
            if self.clock() - resolved > timedelta(days=STAFF_REOPEN_DAYS):
                raise Denied(f"Tickets can be reopened within {STAFF_REOPEN_DAYS} days. Please open a new one.")
        reason, _ = redact_secrets(reason)
        # The reopened work gets fresh SLA clocks (FR-13). The first round's attend
        # and resolve times stay in the ticket's history.
        now = self.clock()
        attend_due, resolve_due = due_times(now, t["priority"])
        self.conn.execute(
            "UPDATE tickets SET status='open', resolved_at=NULL, closed_at=NULL,"
            " first_attended_at=NULL, reopened_at=?, attend_due=?, resolve_due=? WHERE id=?",
            (now.isoformat(), attend_due.isoformat(), resolve_due.isoformat(), t["id"]))
        self._event(t["id"], person.person_id, "reopened", reason,
                    attend_due=attend_due.isoformat(), resolve_due=resolve_due.isoformat())
        self.conn.commit()
        self.audit.log("ticket.reopened", person.person_id, person.role, number=t["number"])
        return self.view(t["number"], person)

    # ---------- shared ----------
    def comment(self, number: str, person: Person, body: str, internal: bool = False) -> dict:
        t = self._row(number)
        if not self._can_view(t, person):
            raise Denied("You can only comment on your own tickets.")
        if internal and not person.is_mis:
            raise Denied("Only MIS can add internal notes.")
        body, redacted = redact_secrets(body.strip())
        if not body:
            raise Denied("Comment is empty.")
        self._event(t["id"], person.person_id, "comment", body, internal=internal)
        self.conn.commit()
        self.audit.log("ticket.comment", person.person_id, person.role, number=t["number"],
                       internal=internal, secret_redacted=redacted)
        return self.view(t["number"], person)

    def set_contact_number(self, number: str, person: Person, contact_number: str) -> dict:
        """The requester adds the number after an urgent chat ticket was opened (FR-72)."""
        t = self._row(number)
        if t["requester_id"] != person.person_id:
            raise Denied("You can only add a number to your own tickets.")
        contact_number = contact_number.strip()
        if not valid_contact_number(contact_number):
            raise Denied("The contact number should be a local or mobile number, like "
                         "local 1101 or 0917 123 4567.")
        self.conn.execute("UPDATE tickets SET contact_number=? WHERE id=?",
                          (contact_number[:60], t["id"]))
        self._event(t["id"], person.person_id, "note", "Contact number added: " + contact_number[:60])
        self.conn.commit()
        self.audit.log("ticket.contact_added", person.person_id, person.role, number=t["number"])
        return self.view(t["number"], person)

    # ---------- photos ----------
    # Seen by whoever can see the ticket: the person who filed it, and MIS. They are
    # never sent to the AI. The password filter can't read a picture, so the page asks
    # people to cover passwords, and a photo can be removed, which erases the picture.
    def _photo_count(self, ticket_id: int) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM ticket_photos WHERE ticket_id=?"
                                 " AND removed_at IS NULL", (ticket_id,)).fetchone()[0]

    def _photo(self, number: str, photo_id: int, person: Person) -> tuple[sqlite3.Row, sqlite3.Row]:
        t = self._row(number)
        if not self._can_view(t, person):
            raise Denied("You can only see photos on your own tickets.")
        p = self.conn.execute("SELECT * FROM ticket_photos WHERE id=? AND ticket_id=?"
                              " AND removed_at IS NULL", (photo_id, t["id"])).fetchone()
        if p is None:
            raise NotFound("That photo is no longer on the ticket.")
        return t, p

    def add_photo(self, number: str, person: Person, data: bytes) -> dict:
        t = self._row(number)
        if not self._can_view(t, person):
            raise Denied("You can only add photos to your own tickets.")
        if not data:
            raise ValueError("The photo is empty.")
        if len(data) > PHOTO_MAX_BYTES:
            raise ValueError(f"The photo is larger than {PHOTO_MAX_BYTES // 1024} KB.")
        if not (data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9")):
            raise ValueError("Only photos can be added (JPEG).")
        if self._photo_count(t["id"]) >= PHOTO_MAX_COUNT:
            raise Denied(f"A ticket can have up to {PHOTO_MAX_COUNT} photos.")
        pid = self.conn.execute(
            "INSERT INTO ticket_photos (ticket_id,uploaded_by,uploaded_at,size,content)"
            " VALUES (?,?,?,?,?)", (t["id"], person.person_id, self._now(), len(data),
                                    sqlite3.Binary(data))).lastrowid
        self._event(t["id"], person.person_id, "photo", "Added a photo.", photo=pid)
        self.conn.commit()
        self.audit.log("ticket.photo_added", person.person_id, person.role, number=t["number"],
                       photo=pid, size=len(data))
        return self.view(t["number"], person)

    def photo(self, number: str, photo_id: int, viewer: Person) -> tuple[bytes, str]:
        t, p = self._photo(number, photo_id, viewer)
        self.audit.log("ticket.photo_viewed", viewer.person_id, viewer.role, number=t["number"],
                       photo=photo_id)
        return bytes(p["content"]), f"{t['number']}-photo-{photo_id}.jpg"

    def remove_photo(self, number: str, photo_id: int, person: Person) -> dict:
        t, p = self._photo(number, photo_id, person)
        if not (person.is_mis or p["uploaded_by"] == person.person_id):
            raise Denied("Only the person who added a photo, or MIS, can remove it.")
        self.conn.execute("UPDATE ticket_photos SET content=NULL, removed_by=?, removed_at=?"
                          " WHERE id=?", (person.person_id, self._now(), photo_id))
        self._event(t["id"], person.person_id, "photo", "Removed a photo.", photo=photo_id)
        self.conn.commit()
        self.audit.log("ticket.photo_removed", person.person_id, person.role, number=t["number"],
                       photo=photo_id)
        return self.view(t["number"], person)

    def _contact(self, requester: Person, channel: str, name: str | None,
                 number: str | None) -> tuple[str, str]:
        """Who the tech meets on site. The name is required on the ticket form and the
        number is optional; a chat ticket uses the requester and their profile number. A password typed here is hidden like
        anywhere else, and the number must look like a local or mobile number."""
        from_form = channel == "portal" and (name is not None or number is not None)
        name = (name or "").strip()
        number = (number or "").strip()
        if not from_form:
            # Chat tickets and internal callers: the requester and their profile number.
            name = name or requester.name
            number = number or requester.contact
        elif not name:
            # The number is optional, like "skip" in chat (Dy, Dec 27): staff can save
            # without one. The name is still needed.
            raise Denied("Please add the contact person on site.")
        name, _ = redact_secrets(name[:80])
        if number:
            if not valid_contact_number(number):
                raise Denied("The contact number should be a local or mobile number, like "
                             "local 1101 or 0917 123 4567.")
        return name, number[:60]

    def view(self, number: str, viewer: Person) -> dict:
        t = self._row(number)
        if not self._can_view(t, viewer):
            raise Denied("You can only view tickets you filed.")
        d = self._summary(t)
        evs = self.conn.execute(
            "SELECT * FROM ticket_events WHERE ticket_id=? ORDER BY id", (t["id"],))
        d["photos"] = [
            {"id": p["id"], "by": self._name(p["uploaded_by"]), "ts": p["uploaded_at"],
             "can_remove": viewer.is_mis or p["uploaded_by"] == viewer.person_id}
            for p in self.conn.execute(
                "SELECT id,uploaded_by,uploaded_at FROM ticket_photos"
                " WHERE ticket_id=? AND removed_at IS NULL ORDER BY id", (t["id"],))]
        d["events"] = [
            {"ts": e["ts"], "actor": self._name(e["actor_id"]), "actor_id": e["actor_id"],
             "kind": e["kind"], "body": e["body"], "internal": bool(e["internal"]),
             "meta": json.loads(e["meta"])}
            for e in evs if viewer.is_mis or not e["internal"]]
        # Nobody is alerted yet, so whoever filed a P1 is asked to call until MIS attends (FR-102).
        if (t["status"] == "open" and t["first_attended_at"] is None
                and viewer.person_id == t["requester_id"]):
            text = f"{t['subject']}\n{t['description']}"
            if t["priority"] == "P1":
                d["call_mis"] = line("urgent_call", detect(text))
            elif about_system(text, t["category"]):
                d["if_everyone"] = line("if_everyone", detect(text))
        return d

    def _summary(self, t: sqlite3.Row) -> dict:
        d = dict(t)
        d["assignee_name"] = self._name(t["assigned_to"])
        d["requester_name"] = self._name(t["requester_id"])
        d["priority_name"] = PRIORITY_NAMES[t["priority"]]
        d["photo_count"] = self._photo_count(t["id"])
        now = self.clock()
        d["attend_overdue"] = (t["first_attended_at"] is None and t["status"] in OPEN_STATES
                               and now > datetime.fromisoformat(t["attend_due"]))
        d["resolve_overdue"] = (t["status"] in OPEN_STATES
                                and now > datetime.fromisoformat(t["resolve_due"]))
        if t["first_attended_at"]:
            d["minutes_to_attend"] = round((datetime.fromisoformat(t["first_attended_at"])
                                            - self._clock_start(t)).total_seconds() / 60)
        else:
            d["minutes_to_attend"] = None
        return d

    # ---------- MIS ----------
    def queue(self, viewer: Person, status: str | None = "active", property_code: str | None = None,
              assigned_to: str | None = None) -> list[dict]:
        self.roster.require_mis(viewer)
        sql, args = "SELECT * FROM tickets WHERE 1=1", []
        if status == "active":
            sql += " AND status IN ('open','in_progress','waiting')"
        elif status:
            sql += " AND status=?"
            args.append(status)
        if property_code:
            sql += " AND property=?"
            args.append(property_code)
        if assigned_to:
            sql += " AND assigned_to=?"
            args.append(assigned_to)
        sql += " ORDER BY priority, created_at"
        return [self._summary(r) for r in self.conn.execute(sql, args)]

    def attend(self, number: str, tech: Person) -> dict:
        self.roster.require_mis(tech)
        t = self._row(number)
        if t["status"] not in OPEN_STATES:
            raise Denied(f"{t['number']} is {t['status']}.")
        updates = {"status": "in_progress"}
        if t["first_attended_at"] is None:
            updates["first_attended_at"] = self._now()
        if t["assigned_to"] is None:
            updates["assigned_to"] = tech.person_id
        sets = ", ".join(f"{k}=?" for k in updates)
        self.conn.execute(f"UPDATE tickets SET {sets} WHERE id=?", (*updates.values(), t["id"]))
        self._event(t["id"], tech.person_id, "attended", f"{tech.name} is working on it.")
        self.conn.commit()
        self.audit.log("ticket.attended", tech.person_id, tech.role, number=t["number"])
        return self.view(t["number"], tech)

    def assign(self, number: str, actor: Person, to_person_id: str) -> dict:
        self.roster.require_mis(actor)
        to = self.roster.get(to_person_id)
        if not to.is_mis:
            raise Denied("Tickets can only go to MIS staff.")
        t = self._row(number)
        self.conn.execute("UPDATE tickets SET assigned_to=? WHERE id=?", (to.person_id, t["id"]))
        self._event(t["id"], actor.person_id, "assigned", f"Assigned to {to.name}.", to=to.person_id)
        self.conn.commit()
        self.audit.log("ticket.assigned", actor.person_id, actor.role, number=t["number"],
                       to=to.person_id)
        return self.view(t["number"], actor)

    def set_status(self, number: str, tech: Person, status: str, note: str = "") -> dict:
        self.roster.require_mis(tech)
        if status not in ("waiting", "in_progress"):
            raise Denied("Use resolve to close a ticket.")
        t = self._row(number)
        if t["status"] not in OPEN_STATES:
            # FR-07: a resolved or closed ticket only comes back through reopen,
            # which clears the resolved time and logs why.
            raise Denied(f"{t['number']} is {t['status']}. Reopen it first.")
        note, _ = redact_secrets(note.strip())
        self.conn.execute("UPDATE tickets SET status=? WHERE id=?", (status, t["id"]))
        self._event(t["id"], tech.person_id, "status", note or f"Status: {status}.", status=status)
        self.conn.commit()
        self.audit.log("ticket.status", tech.person_id, tech.role, number=t["number"], status=status)
        return self.view(t["number"], tech)

    def retriage(self, number: str, tech: Person, category: str | None = None,
                 priority: str | None = None, note: str = "") -> dict:
        self.roster.require_mis(tech)
        t = self._row(number)
        self._check_codes(category)
        cat = category or t["category"]
        pri = priority or t["priority"]
        if pri not in SLA:
            raise Denied("Priority must be P1 to P4.")
        note, _ = redact_secrets(note.strip())
        attend_due, resolve_due = due_times(self._clock_start(t), pri)
        self.conn.execute(
            "UPDATE tickets SET category=?, priority=?, attend_due=?, resolve_due=? WHERE id=?",
            (cat, pri, attend_due.isoformat(), resolve_due.isoformat(), t["id"]))
        self._event(t["id"], tech.person_id, "triaged",
                    f"Re-triaged to {PRIORITY_NAMES[pri]}, {cat}. {note}".strip(),
                    priority=pri, category=cat)
        self.conn.commit()
        self.audit.log("ticket.retriaged", tech.person_id, tech.role, number=t["number"],
                       priority=pri, category=cat, before=[t["priority"], t["category"]])
        return self.view(t["number"], tech)

    def verify_identity(self, number: str, tech: Person, method: str) -> dict:
        self.roster.require_mis(tech)
        if method not in IDENTITY_METHODS:
            raise Denied("Pick how you verified the person: " + ", ".join(IDENTITY_METHODS))
        t = self._row(number)
        if t["requester_id"] == tech.person_id:
            raise Denied("Another MIS person must verify your own reset.")
        self.conn.execute(
            "UPDATE tickets SET identity_verified_by=?, identity_method=? WHERE id=?",
            (tech.person_id, method, t["id"]))
        self._event(t["id"], tech.person_id, "identity_verified", IDENTITY_METHODS[method],
                    method=method)
        self.conn.commit()
        self.audit.log("ticket.identity_verified", tech.person_id, tech.role,
                       number=t["number"], method=method)
        return self.view(t["number"], tech)

    def resolve(self, number: str, tech: Person, resolution: str,
                propose_kb: dict | None = None) -> dict:
        self.roster.require_mis(tech)
        t = self._row(number)
        if t["status"] not in OPEN_STATES:
            raise Denied(f"{t['number']} is already {t['status']}.")
        resolution, _ = redact_secrets(resolution.strip())
        if not resolution:
            raise Denied(f"Write what fixed it, so {PRODUCT_NAME} can learn from it.")
        if t["identity_required"] and not t["identity_verified_by"]:
            raise Denied("Verify the person's identity first (password or account reset).")
        if propose_kb and t["identity_required"]:
            raise Denied("Account resets are not turned into self-help articles.")
        now = self._now()
        first = t["first_attended_at"] or now
        self.conn.execute(
            "UPDATE tickets SET status='resolved', resolved_at=?, resolution=?,"
            " first_attended_at=?, assigned_to=COALESCE(assigned_to, ?) WHERE id=?",
            (now, resolution, first, tech.person_id, t["id"]))
        self._event(t["id"], tech.person_id, "resolved", resolution)
        kb_no = None
        if propose_kb:
            kb_no = self.kb.add(
                title=propose_kb.get("title") or t["subject"],
                category=propose_kb.get("category") or t["category"],
                keywords=propose_kb.get("keywords") or t["subject"],
                symptoms=propose_kb.get("symptoms") or t["description"],
                steps=propose_kb.get("steps") or resolution,
                escalate=propose_kb.get("escalate", "If this does not fix it, open a ticket."),
                status="pending", source="ticket", source_ticket=t["number"],
                created_by=tech.person_id)
            self.conn.execute("UPDATE tickets SET kb_ref=? WHERE id=?", (kb_no, t["id"]))
            self._event(t["id"], tech.person_id, "kb_proposed",
                        f"Fix proposed as {kb_no}; waiting for MIS approval.", internal=True,
                        kb_no=kb_no)
        self.conn.commit()
        self.audit.log("ticket.resolved", tech.person_id, tech.role, number=t["number"],
                       kb_proposed=kb_no)
        return self.view(t["number"], tech)
