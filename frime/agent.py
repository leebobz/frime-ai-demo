"""FRIME AI's chat: tier-1 help desk and triage.

Order of work for every message, all in code:
  1. Guardrails: redact any password, refuse to reset anything.
  2. Fixed intents: ticket status, my tickets, "fixed", "open ticket".
  3. Triage preview. A P1 (many users or a guest-facing service down) gets a
     ticket at once; nobody should troubleshoot a property-wide outage alone.
  4. Knowledge base first. A strong match is answered from the MIS-approved
     article, with no model call.
  5. Only on a miss: ask the model, show its answer as "not yet checked by MIS",
     and log the question as a knowledge gap for MIS to turn into an article.
"""

from __future__ import annotations

import re
import secrets
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from .audit import AuditLog
from .guardrails import is_password_reset, redact_secrets
from .kb import KnowledgeBase
from .lang import concepts, detect, fold, line, raw_tokens
from .model import FallbackRequest, ModelAdapter, ModelError
from .roster import Denied, NotFound, Person
from .tickets import TicketService
from .triage import triage

TICKET_RE = re.compile(r"\bMIS-\d{4}-\d{4}\b", re.IGNORECASE)
MY_TICKETS = ("my ticket", "my tickets", "akong ticket", "akong mga ticket", "tickets ko",
              "ticket ko", "mga ticket ko", "status sa akong", "status ng ticket")
FIXED = ("fixed", "okay na", "ok na", "naayo na", "naayo", "ayos na", "gumana na", "working na",
         "it works", "works now", "solved", "nag work na", "ni work na", "salamat okay")
OPEN_TICKET = ("open ticket", "open a ticket", "create ticket", "file ticket", "ticket na",
               "himo ticket", "himoi ko", "himoi ug ticket", "gawa ticket", "gawan ng ticket",
               "not fixed", "wala gihapon", "dili gihapon", "ayaw gihapon", "hindi pa rin",
               "still not", "still the same", "mao gihapon", "same gihapon")
GREETINGS = {"hi", "hello", "hey", "maayong", "buntag", "hapon", "gabii", "good", "morning",
             "afternoon", "evening", "frime", "ai", "kumusta", "musta", "po", "magandang",
             "umaga", "tanghali"}
# Left over after a password is redacted; on their own they are not an issue.
SECRET_WORDS = {"password", "redacted", "pin", "pwd", "passwd", "passcode", "otp"}


@dataclass
class Session:
    session_id: str
    person_id: str
    lang: str = "en"
    issue: list[str] = field(default_factory=list)
    kb_tried: list[str] = field(default_factory=list)
    last_kb: str | None = None
    history: list[dict] = field(default_factory=list)


def _has(text: str, phrases) -> bool:
    t = " " + fold(text) + " "
    return any(f" {p} " in t or f" {p}." in t or f" {p}!" in t or f" {p}," in t for p in phrases)


class Frime:
    def __init__(self, conn: sqlite3.Connection, kb: KnowledgeBase, tickets: TicketService,
                 model: ModelAdapter, audit: AuditLog, clock: Callable[[], datetime],
                 kb_threshold: float = 0.55):
        self.conn = conn
        self.kb = kb
        self.tickets = tickets
        self.model = model
        self.audit = audit
        self.clock = clock
        self.kb_threshold = kb_threshold
        self.sessions: dict[str, Session] = {}

    # ---------- plumbing ----------
    def _session(self, person: Person, session_id: str | None) -> Session:
        s = self.sessions.get(session_id or "")
        if s is None or s.person_id != person.person_id:
            s = Session(secrets.token_hex(8), person.person_id)
            self.sessions[s.session_id] = s
        return s

    def _log(self, s: Session, speaker: str, text: str, source: str | None = None,
             kb_no: str | None = None, ticket_no: str | None = None) -> None:
        self.conn.execute(
            "INSERT INTO chat_log (session_id,ts,person_id,speaker,text,answer_source,kb_no,"
            "ticket_no,lang) VALUES (?,?,?,?,?,?,?,?,?)",
            (s.session_id, self.clock().isoformat(), s.person_id, speaker, text, source, kb_no,
             ticket_no, s.lang))
        self.conn.commit()
        s.history.append({"speaker": "employee" if speaker == "user" else "FRIME AI", "text": text})

    def _reply(self, s: Session, person: Person, text: str, source: str, **extra) -> dict:
        self._log(s, "frime", text, source, extra.get("kb_no"),
                  (extra.get("ticket") or {}).get("number"))
        self.audit.log("chat.answer", person.person_id, person.role, session=s.session_id,
                       source=source, kb_no=extra.get("kb_no"),
                       ticket=(extra.get("ticket") or {}).get("number"),
                       strength=extra.get("strength"))
        return {"session_id": s.session_id, "reply": text, "source": source, "lang": s.lang,
                **extra}

    def _open_ticket(self, s: Session, person: Person, password_reset: bool = False) -> dict:
        description = "\n".join(s.issue)
        subject = s.issue[0].splitlines()[0][:80] if s.issue else "Chat request"
        t = self.tickets.create(person, subject, description, channel="chat",
                                password_reset=password_reset, self_help=list(s.kb_tried))
        s.issue, s.kb_tried, s.last_kb = [], [], None
        return t

    def _ticket_text(self, s: Session, t: dict, key: str = "ticket_opened") -> str:
        return line(key, s.lang, number=t["number"], priority=t["priority_name"],
                    category=t["category"], assignee=t["assignee_name"])

    @staticmethod
    def _article_text(art: dict, lang: str) -> str:
        parts = [line("kb_intro", lang, kb=art["kb_no"], title=art["title"]), art["steps"]]
        if art["escalate"]:
            parts.append(art["escalate"])
        parts.append(line("kb_followup", lang))
        return "\n\n".join(parts)

    # ---------- main entry ----------
    def handle(self, person: Person, message: str, session_id: str | None = None) -> dict:
        s = self._session(person, session_id)
        text, redacted = redact_secrets(message.strip())
        toks = raw_tokens(text)
        lang = detect(text)
        if not (lang == "en" and len(toks) <= 3 and s.history):
            s.lang = lang
        self._log(s, "user", text)
        self.audit.log("chat.question", person.person_id, person.role, session=s.session_id,
                       lang=s.lang, secret_redacted=redacted)
        warn = line("password_warning", s.lang) + "\n\n" if redacted else ""

        # 1. ticket status by number
        m = TICKET_RE.search(text)
        if m:
            try:
                t = self.tickets.view(m.group(0), person)
            except (Denied, NotFound):
                return self._reply(s, person, warn + line("not_yours", s.lang), "system")
            last = t["events"][-1] if t["events"] else None
            msg = (f"{t['number']}: {t['status'].replace('_', ' ')}, {t['priority_name']}, "
                   f"with {t['assignee_name']}. Opened {t['created_at'][:16].replace('T', ' ')}.")
            if t["first_attended_at"]:
                msg += f" First attended {t['first_attended_at'][11:16]}."
            if last:
                msg += f"\nLatest: {last['actor']}: {last['body'][:160]}"
            return self._reply(s, person, warn + msg, "tickets", ticket=t)

        # 2. my tickets
        if _has(text, MY_TICKETS):
            mine = self.tickets.mine(person)[:5]
            if not mine:
                return self._reply(s, person, "You have no tickets yet.", "tickets")
            rows = [f"{t['number']} | {t['status'].replace('_', ' ')} | {t['priority']} | "
                    f"{t['subject'][:50]}" for t in mine]
            return self._reply(s, person, "Your latest tickets:\n" + "\n".join(rows), "tickets")

        # 3. fixed
        if _has(text, FIXED) and (s.last_kb or s.issue):
            if s.last_kb:
                self.kb.feedback(s.last_kb, True)
            kb_no = s.last_kb
            s.issue, s.kb_tried, s.last_kb = [], [], None
            self.audit.log("kb.helpful", person.person_id, person.role, kb_no=kb_no)
            return self._reply(s, person, line("fixed_thanks", s.lang), "system", kb_no=kb_no)

        # 4. open ticket
        if _has(text, OPEN_TICKET):
            extra = [w for w in concepts(text) if w not in {"open", "ticket", "create", "file"}]
            if len(extra) >= 3:
                s.issue.append(text)
            if not s.issue:
                return self._reply(s, person, warn + line("need_issue", s.lang), "system")
            if s.last_kb:
                self.kb.feedback(s.last_kb, False)
            t = self._open_ticket(s, person, password_reset=is_password_reset(" ".join(s.issue)))
            return self._reply(s, person, warn + self._ticket_text(s, t), "ticket", ticket=t)

        # 5. password or account reset: never done by FRIME AI
        if is_password_reset(text):
            s.issue.append(text)
            t = self._open_ticket(s, person, password_reset=True)
            msg = warn + line("reset_policy", s.lang) + "\n\n" + self._ticket_text(s, t)
            return self._reply(s, person, msg, "ticket", ticket=t)

        # 6. greeting or nothing to work with
        content = [w for w in concepts(text) if w not in GREETINGS]
        if redacted:
            content = [w for w in content if w not in SECRET_WORDS]
        if not content:
            return self._reply(s, person, warn + line("greeting", s.lang), "system")

        # 7. an issue: triage, then knowledge base, then model
        s.issue.append(text)
        issue_text = " ".join(s.issue)
        tri = triage(self.conn, person, issue_text)
        hits = self.kb.search(text) or self.kb.search(issue_text)
        best = hits[0] if hits else None
        strong = best is not None and best["strength"] >= self.kb_threshold

        if tri.priority == "P1":
            t = self._open_ticket(s, person)
            msg = warn + self._ticket_text(s, t, "urgent_opened")
            if strong:
                art = self.kb.get(best["kb_no"])
                msg += "\n\n" + line("kb_intro", s.lang, kb=art["kb_no"], title=art["title"]) \
                       + "\n" + art["steps"]
            return self._reply(s, person, msg, "ticket", ticket=t, hits=hits)

        if strong:
            art = self.kb.get(best["kb_no"])
            self.kb.record_view(art["kb_no"])
            s.last_kb = art["kb_no"]
            if art["kb_no"] not in s.kb_tried:
                s.kb_tried.append(art["kb_no"])
            return self._reply(s, person, warn + self._article_text(art, s.lang), "kb",
                               kb_no=art["kb_no"], strength=best["strength"], hits=hits,
                               category=tri.category, priority=tri.priority)

        # KB miss: model fallback, clearly marked, and logged as a gap for MIS.
        req = FallbackRequest(question=text, lang=s.lang, category=tri.category,
                              near_misses=hits[:3], history=s.history[:-1])
        try:
            answer = self.model.answer(req)
            source = "model"
            note = line("ai_note", s.lang)
            body = f"{answer}\n\n{note}"
        except ModelError as exc:
            answer, source = None, "model_error"
            self.audit.log("model.error", person.person_id, person.role, error=str(exc))
            body = line("offer_ticket", s.lang)
        gap_id = self.kb.log_gap(text, tri.category, answer)
        s.last_kb = None
        if source == "model" and "open ticket" not in body.lower():
            body += "\n" + line("offer_ticket", s.lang)
        return self._reply(s, person, warn + body, source, hits=hits, gap_id=gap_id,
                           category=tri.category, priority=tri.priority,
                           strength=best["strength"] if best else 0.0)
