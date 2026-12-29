"""Wires SoDesk together and seeds the sample data."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from . import db
from .agent import Frime
from .audit import AuditLog
from .guardrails import protect_words
from .config import SEED_FILE, Settings, load_settings, now
from .kb import KnowledgeBase
from .manuals import ManualStore
from .model import ModelAdapter, get_adapter
from .roster import Roster
from .tickets import OPEN_STATES, TicketService
from .triage import PRIORITY_NAMES


class Clock:
    """Real time, or a fixed time that tests and the seeder can move."""

    def __init__(self, fixed: datetime | None = None):
        self.fixed = fixed

    def __call__(self) -> datetime:
        return self.fixed if self.fixed is not None else now()


class FrimeApp:
    def __init__(self, settings: Settings | None = None, db_path: str | Path | None = None,
                 model: ModelAdapter | None = None, clock: Callable[[], datetime] | None = None,
                 seed: bool = True):
        self.settings = settings or load_settings()
        self.clock = clock or Clock()
        self.conn = db.connect(db_path if db_path is not None else self.settings.db_path)
        self.audit = AuditLog(self.conn, self.clock)
        self.roster = Roster(self.conn)
        self.kb = KnowledgeBase(self.conn, self.clock, self.settings.four_eyes)
        self.tickets = TicketService(self.conn, self.roster, self.kb, self.audit, self.clock)
        self.model = model or get_adapter(self.settings)
        self.manuals = ManualStore(self.conn, self.clock,
                                   getattr(self.settings, "manual_max_mb", 20))
        st = self.settings
        self.frime = Frime(self.conn, self.kb, self.tickets, self.model, self.audit, self.clock,
                           st.kb_threshold, manuals=self.manuals,
                           snippet_budget=getattr(st, "snippet_budget", 1800),
                           snippet_chars=getattr(st, "snippet_chars", 600),
                           snippet_count=getattr(st, "snippet_count", 4))
        if seed and not db.is_seeded(self.conn):
            self.load_seed()
        if seed and getattr(self.settings, "kb_packs", False):
            self.load_packs()
        # Site names and MIS names are never hidden by the password filter (FR-24).
        names = [a for r in self.conn.execute("SELECT aliases FROM properties")
                 for a in json.loads(r["aliases"])]
        names += [p.name for p in self.roster.mis()]
        protect_words(names)

    # ---------- article packs ----------
    def load_packs(self, folder: Path = SEED_FILE.parent / "kb_packs") -> list[dict]:
        """Shipped article packs, each loaded once (see KnowledgeBase.apply_pack)."""
        done = []
        status = getattr(self.settings, "kb_pack_status", "approved")
        for f in sorted(Path(folder).glob("*.json")):
            res = self.kb.apply_pack(f.stem, json.loads(f.read_text(encoding="utf-8")), status)
            if res is not None:
                self.audit.log("kb.pack_applied", None, None, pack=f.stem, status=status,
                               added=res["added"], retired=res["retired"], skipped=res["skipped"])
                done.append(res)
        return done

    # ---------- seed ----------
    def load_seed(self, path: Path = SEED_FILE) -> None:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        db.load_reference(self.conn, data)
        for a in data["kb_articles"]:
            self.kb.add(title=a["title"], category=a["category"], keywords=a["keywords"],
                        symptoms=a["symptoms"], steps=a["steps"], escalate=a["escalate"],
                        status="approved", source="seed", created_by="MA01")
        # Replay sample tickets through the real service so history is consistent.
        real_clock = self.clock
        base = real_clock()
        moving = Clock(base)
        for svc in (self.tickets, self.kb, self.audit):
            svc.clock = moving
        try:
            for spec in data["tickets"]:
                moving.fixed = base - timedelta(minutes=spec["minutes_ago"])
                req = self.roster.get(spec["requester"])
                t = self.tickets.create(req, spec["subject"], spec["description"],
                                        location=spec.get("location", ""),
                                        asset_tag=spec.get("asset_tag", ""))
                for act in spec["actions"]:
                    moving.fixed = base - timedelta(minutes=act["minutes_ago"])
                    who = self.roster.get(act["by"])
                    n = t["number"]
                    if act["do"] == "attend":
                        self.tickets.attend(n, who)
                    elif act["do"] == "comment":
                        self.tickets.comment(n, who, act["body"], act.get("internal", False))
                    elif act["do"] == "status":
                        self.tickets.set_status(n, who, act["status"], act.get("body", ""))
                    elif act["do"] == "resolve":
                        self.tickets.resolve(n, who, act["resolution"], act.get("kb"))
        finally:
            for svc in (self.tickets, self.kb, self.audit):
                svc.clock = real_clock
        self.audit.log("seed.loaded", None, None, tickets=len(data["tickets"]),
                       articles=len(data["kb_articles"]))

    # ---------- dashboard ----------
    def dashboard(self) -> dict:
        c = self.conn
        props = {r["code"]: r["name"] for r in c.execute("SELECT code,name FROM properties")}
        active = c.execute("SELECT * FROM tickets WHERE status IN ('open','in_progress','waiting')").fetchall()
        grid: dict[str, dict[str, int]] = {}
        for t in active:
            row = grid.setdefault(t["property"], {p: 0 for p in PRIORITY_NAMES})
            row[t["priority"]] += 1
        summaries = [self.tickets._summary(t) for t in active]
        attended = c.execute("SELECT created_at, reopened_at, first_attended_at, attend_due"
                             " FROM tickets WHERE first_attended_at IS NOT NULL").fetchall()
        mins = [(datetime.fromisoformat(r["first_attended_at"])
                 - datetime.fromisoformat(r["reopened_at"] or r["created_at"])).total_seconds() / 60
                for r in attended]
        within = sum(1 for r in attended
                     if datetime.fromisoformat(r["first_attended_at"])
                     <= datetime.fromisoformat(r["attend_due"]))
        # FR-08: a ticket nobody attended before its attend-by time is a miss too.
        now = self.clock()
        missed_unattended = sum(
            1 for r in c.execute("SELECT attend_due FROM tickets WHERE first_attended_at IS NULL"
                                 " AND status IN ('open','in_progress','waiting')")
            if datetime.fromisoformat(r["attend_due"]) < now)
        sla_total = len(attended) + missed_unattended
        answers = {r["answer_source"]: r["n"] for r in c.execute(
            "SELECT answer_source, COUNT(*) n FROM chat_log WHERE speaker='frime'"
            " GROUP BY answer_source")}
        kb_answers = answers.get("kb", 0)
        model_answers = answers.get("model", 0) + answers.get("model_error", 0)
        return {
            "properties": props,
            "open_by_property": grid,
            "open_total": len(active),
            "attend_overdue": [{"number": s["number"], "priority": s["priority"],
                                "property": s["property"], "subject": s["subject"]}
                               for s in summaries if s["attend_overdue"]],
            "avg_minutes_to_attend": round(sum(mins) / len(mins)) if mins else None,
            "attended_within_sla_pct": round(100 * within / sla_total) if sla_total else None,
            "sla_counted": sla_total,
            "answers": {"kb": kb_answers, "model": model_answers,
                        "kb_share_pct": round(100 * kb_answers / (kb_answers + model_answers))
                        if kb_answers + model_answers else None},
            "pending_kb": len(self.kb.list("pending")),
            "manuals": len(self.manuals.list("active")),
            "approved_kb": len(self.kb.list("approved")),
            "open_gaps": len(self.kb.gaps("open")),
            "status_counts": {r["status"]: r["n"] for r in c.execute(
                "SELECT status, COUNT(*) n FROM tickets GROUP BY status")},
            "open_states": list(OPEN_STATES),
        }
