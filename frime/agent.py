"""SoDesk's chat: tier-1 help desk and triage.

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
from .config import PRODUCT_NAME
from .guardrails import (nospace_pair_hit, is_password_reset, mask_codes, mentions_secret,
                         password_help_question, redact_secrets)
from .kb import KnowledgeBase
from .lang import concepts, detect, fold, line, raw_tokens
from .manuals import ManualStore
from .model import FallbackRequest, ModelAdapter, ModelError
from .outage import about_system, system_down
from .roster import Denied, NotFound, Person
from .tickets import TicketService, valid_contact_number
from .triage import classify_category, triage

TICKET_RE = re.compile(r"\bMIS-\d{4}-\d{4}\b", re.IGNORECASE)
MY_TICKETS = ("my ticket", "my tickets", "akong ticket", "akong mga ticket", "tickets ko",
              "ticket ko", "mga ticket ko", "status sa akong", "status ng ticket")
FIXED = ("fixed", "okay na", "ok na", "naayo na", "naayo", "ayos na", "gumana na", "working na",
         "it works", "works now", "solved", "nag work na", "ni work na", "salamat okay")
OPEN_TICKET = ("open ticket", "open a ticket", "create ticket", "file ticket", "ticket na",
               "himo ticket", "himoi ko", "himoi ug ticket", "gawa ticket", "gawan ng ticket",
               "not fixed", "wala gihapon", "dili gihapon", "ayaw gihapon", "hindi pa rin",
               "still not", "still the same", "mao gihapon", "same gihapon")
# "not fixed", "dili naayo", "wala pa naayo", "hindi pa ayos": a negation up to two
# words before a "fixed" word means NOT fixed.
NEGATIONS = ("not", "dili", "di", "wala", "hindi", "never", "no", "isn't", "isnt", "aint",
             "ain't", "wasn't", "wasnt", "haven't", "hasn't")
FIXED_WORDS = ("fixed", "naayo", "naayos", "solved", "resolved", "okay", "ok", "ayos", "maayo",
               "gumana")
# Weaker words: "not working" can just as well describe a new problem, so these only
# cancel a "fixed" reply ("dili pa working na"), they don't open a ticket by themselves.
WORK_WORDS = ("working", "works", "work", "nag-work", "ni-work")


# "wala na problema okay na", "no problem fixed na", "dili na kinahanglan naayo na":
# the negation belongs to the problem ("no more problem"), so the reply is happy.
NEGATED_PROBLEM = {"na", "problem", "problema", "problems", "issue", "issues", "kinahanglan",
                   "need", "needed", "kailangan", "concern", "worries", "worry", "prob"}


def _negated(words) -> re.Pattern:
    return re.compile(
        r"\b(?:" + "|".join(re.escape(n) for n in NEGATIONS) + r")\b"
        r"(?P<mid>(?:\s+[\w'-]+){0,2}?)\s+(?:" + "|".join(re.escape(w) for w in words) + r")\b")


def _negates_fix(pattern: re.Pattern, folded: str) -> bool:
    for m in pattern.finditer(folded):
        mid = m.group("mid").split()
        if mid and (mid[0] == "na" or any(w in NEGATED_PROBLEM for w in mid)):
            continue
        return True
    return False


_NOT_FIXED_RE = _negated(FIXED_WORDS)
_NOT_WORKING_RE = _negated(FIXED_WORDS + WORK_WORDS)
# "Ask AI" after a KB answer that didn't help: skip the KB and ask the model, with
# the article and the matching manual pages as context (FR-KB-05).
ASK_AI = ("ask ai", "ask the ai", "try ai", "try the ai", "ai na lang", "ai nalang",
          "pangutan-a ang ai", "pangutana ang ai", "itanong sa ai", "tanong sa ai",
          "ask frime ai")
GREETINGS = {"hi", "hello", "hey", "maayong", "buntag", "hapon", "gabii", "good", "morning",
             "afternoon", "evening", "frime", "ai", "kumusta", "musta", "po", "magandang",
             "umaga", "tanghali"}
# Words that only ask about a ticket, not about a new problem.
STATUS_WORDS = {"status", "ticket", "update", "updates", "kumusta", "musta", "balita", "unsa",
                "naunsa", "ano", "what", "news", "latest", "check", "asa", "na", "ba", "issue",
                "issues", "problem", "problema", "concern", "about", "regarding", "re", "my"}
# Left over after a password is redacted; on their own they are not an issue.
SECRET_WORDS = {"password", "redacted", "pin", "pwd", "passwd", "passcode", "otp"}


SKIP_WORDS = {"skip", "none", "wala", "walay", "waay", "no", "number", "numero", "n/a", "na",
              "laktaw", "ayaw", "na lang", "lang", "ra", "na", "please", "pls", "po", "man",
              "koy", "ko", "ako", "akong", "nako", "need", "kinahanglan", "phone", "contact",
              "local", "mobile", "cp", "skip lang", "wala koy", "number nako", "ok", "okay", "sa"}
# A reply counts as "skip" only if it has one of these, and every other word is filler
# from SKIP_WORDS: "skip", "skip lang", "walay number", "wala koy number", "no number".
_SKIP_CORE = {"skip", "none", "wala", "walay", "waay", "laktaw", "n/a", "ayaw"}
_SKIP_PHRASES = {"no number", "no phone", "no contact", "no local"}
# Words around a number: "my number is 0917 123 4567", "tawagi ko sa local 1101".
_NUMBER_FILLER = {"my", "number", "is", "ang", "akong", "kay", "ni", "sa", "call", "tawag",
                  "tawagi", "ko", "me", "at", "on", "numero", "nako", "ug", "phone", "cp",
                  "contact", "here", "ito", "yung", "po", "lang", "please", "pls", "or", "o",
                  "and", "local", "loc", "ext", "extension", "tel", "mobile", "cell", "x",
                  "mao", "kini", "na", "ra", "it's", "its", "use", "gamita", "the", "this",
                  "salamat", "thanks", "thank", "you", "ty", "tnx", "salamat po", "maam", "sir"}
# Words that don't make a reply a new problem (FR-77, FR-78).
_NOT_PROBLEM = {"open", "ticket", "create", "file", "later", "salamat", "thanks", "ok", "okay",
                "yes", "no", "not", "wala", "skip", "number", "lang", "na", "pa", "sige", "fo",
                "front", "desk", "office", "si", "naa", "dinhi", "diri", "here", "lobby"}
_NAME_SLASH_NUMBER_RE = re.compile(
    r"(?:(?P<name>[A-Za-z][A-Za-z.' ]{0,30}?)|(?P<local>(?:local\s*)?\d{3,6}))\s*/\s*"
    r"(?P<num>(?:\+?63[\s.-]?|0)9\d{2}[\s.-]?\d{3}[\s.-]?\d{4})", re.IGNORECASE)
_NUMBER_SPAN_RE = re.compile(
    r"(?:(?:local|loc|ext|extension|tel|mobile|cell)\.?\s*)?\+?\(?\d[\d\s().,/;-]*\d"
    r"(?:\s*(?:ext|extension|loc|local|x)\.?\s*\d{1,6})?"
    r"(?:\s*(?:/|,|;|\bor\b|\bo\b|\bug\b|\band\b)\s*"
    r"(?:(?:local|loc|ext|extension|tel|mobile|cell)\.?\s*)?\+?\(?\d[\d\s().-]*\d"
    r"(?:\s*(?:ext|extension|loc|local|x)\.?\s*\d{1,6})?)?", re.IGNORECASE)


def _find_number(text: str) -> str:
    """The contact number in a reply, if the rest is only filler words."""
    m = _NUMBER_SPAN_RE.search(text)
    if not m:
        return ""
    number = m.group(0).strip(" ,;/")
    rest = (text[:m.start()] + " " + text[m.end():])
    if any(fold(w) not in _NUMBER_FILLER for w in raw_tokens(rest)):
        return ""
    return number if valid_contact_number(number) else ""


# Whole replies that mean "no number" or "go ahead without one" (FR-78).
_SKIP_REPLIES = {"no", "nope", "ok", "okay", "k", "sige", "sige lang", "ok lang", "okay lang",
                 "sige na", "go", "go ahead", "dili na", "di na", "ayaw na", "ayaw lang",
                 "no need", "not needed", "hindi na", "wag na", "huwag na", "none", "n/a",
                 "wala", "skip", "pass", "next", "later", "unya na"}
# Phrases anywhere in a short reply (FR-77): "I don't have a number", "wala koy number".
_NO_NUMBER_RE = re.compile(
    r"\b(?:no|don'?t have (?:a |any )?|do not have (?:a |any )?|wala(?:y| koy| ko| akoy| akong| ako)?"
    r"|walang|wala pa(?:y| koy)?|waay)\s*(?:local |mobile |phone |contact |cp )?"
    r"(?:number|numero|phone|cp|contact|local)\b")


# "Ay naa na diay internet", "nibalik na ang wifi": it's back (FR-78).
_BACK_RE = re.compile(r"\b(?:naa na(?: diay|y| ang)?|ni-?balik na|mi-?balik na|balik na|back na"
                      r"|back (?:up|online)|naa nay)\b")
_BACK_BLOCK = {"problema", "problem", "guba", "error", "wala", "dili", "hinay", "slow", "not"}


def _back_again(text: str) -> bool:
    t = fold(text)
    return bool(_BACK_RE.search(t)) and not any(w in _BACK_BLOCK for w in raw_tokens(t))


def _is_skip(text: str) -> bool:
    plain = re.sub(r"[^\w\s'/]", " ", fold(text)).strip()
    plain = re.sub(r"\s+", " ", plain)
    if plain in _SKIP_REPLIES:
        return True
    if len(plain.split()) <= 8 and _NO_NUMBER_RE.search(plain):
        return True
    t = fold(text)
    toks = [w for w in raw_tokens(text)]
    if not toks or len(toks) > 6:
        return False
    if any(p in t for p in _SKIP_PHRASES):
        return all(fold(w) in SKIP_WORDS for w in toks)
    return any(fold(w) in _SKIP_CORE for w in toks) and all(fold(w) in SKIP_WORDS for w in toks)


@dataclass
class Session:
    session_id: str
    person_id: str
    lang: str = "en"
    issue: list[str] = field(default_factory=list)
    kb_tried: list[str] = field(default_factory=list)
    last_kb: str | None = None
    history: list[dict] = field(default_factory=list)
    # A ticket waiting for the contact number (FR-70): its arguments, kept until the
    # person sends a number or "skip".
    pending_ticket: dict | None = None
    # The urgent ticket SoDesk just opened, so "naayo na" can be noted on it (FR-78).
    urgent_ticket: str | None = None


def _not_fixed(text: str) -> bool:
    """A reply that says the fix did NOT work."""
    t = fold(text)
    return _negates_fix(_NOT_FIXED_RE, t) or (_has(text, FIXED) and _negates_fix(_NOT_WORKING_RE, t))


def _has(text: str, phrases) -> bool:
    t = " " + fold(text) + " "
    return any(f" {p} " in t or f" {p}." in t or f" {p}!" in t or f" {p}," in t for p in phrases)


class Frime:
    def __init__(self, conn: sqlite3.Connection, kb: KnowledgeBase, tickets: TicketService,
                 model: ModelAdapter, audit: AuditLog, clock: Callable[[], datetime],
                 kb_threshold: float = 0.55, manuals: ManualStore | None = None,
                 snippet_budget: int = 1800, snippet_chars: int = 600, snippet_count: int = 4):
        self.manuals = manuals
        self.snippet_budget = snippet_budget
        self.snippet_chars = snippet_chars
        self.snippet_count = snippet_count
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
        s.history.append({"speaker": "employee" if speaker == "user" else PRODUCT_NAME, "text": text})

    @staticmethod
    def _needs_everyone_line(s: Session, source: str, extra: dict) -> bool:
        t = extra.get("ticket")
        if source == "ticket" and t:
            return t["priority"] != "P1" and about_system(t["description"], t["category"])
        answered = source in ("kb", "model", "model_error") or "category" in extra
        return answered and about_system(s.issue[-1] if s.issue else "", extra.get("category"))

    def _reply(self, s: Session, person: Person, text: str, source: str, **extra) -> dict:
        if self._needs_everyone_line(s, source, extra):
            text += "\n\n" + line("if_everyone", s.lang)
        self._log(s, "frime", text, source, extra.get("kb_no"),
                  (extra.get("ticket") or {}).get("number"))
        self.audit.log("chat.answer", person.person_id, person.role, session=s.session_id,
                       source=source, kb_no=extra.get("kb_no"),
                       ticket=(extra.get("ticket") or {}).get("number"),
                       strength=extra.get("strength"))
        return {"session_id": s.session_id, "reply": text, "source": source, "lang": s.lang,
                **extra}

    def _open_ticket(self, s: Session, person: Person, password_reset: bool = False,
                     subject: str | None = None, contact_number: str | None = None) -> dict:
        description = "\n".join(s.issue)
        urgent = None
        if subject is None:
            urgent = self._urgent_line(person, description)
            subject = urgent or (s.issue[0] if s.issue else "Chat request")
        subject = subject.splitlines()[0][:80]
        t = self.tickets.create(person, subject, description, channel="chat",
                                password_reset=password_reset, self_help=list(s.kb_tried),
                                contact_number=contact_number, urgent_line=urgent)
        s.issue, s.kb_tried, s.last_kb = [], [], None
        return t

    def _is_urgent(self, person: Person, text: str) -> bool:
        return triage(self.conn, person, text).priority == "P1"

    def _urgent_line(self, person: Person, description: str) -> str | None:
        """The line that makes this chat urgent, so a P1 is not titled after an earlier
        problem ("Mouse not working", then "POS down"). None when no line is urgent alone."""
        # Filtered as a whole first: a password can be split over two messages, and the
        # title must not show what the description hides.
        for row in reversed(redact_secrets(description)[0].splitlines()):
            if self._is_urgent(person, row):
                if len(row) > 80:       # the title is cut at 80: start at the urgent sentence
                    parts = [p.strip() for p in re.split(r"[.!?;]+\s+", row)]
                    row = next((p for p in reversed(parts) if self._is_urgent(person, p)), row)
                return row.strip()
        return None

    def _ticket_text(self, s: Session, t: dict, key: str = "ticket_opened") -> str:
        return line(key, s.lang, number=t["number"], priority=t["priority_name"],
                    category=t["category"], assignee=t["assignee_name"])

    @staticmethod
    def _article_text(art: dict, lang: str, manuals: list[dict] | None = None) -> str:
        intro = line("kb_intro", lang, kb=art["kb_no"], title=art["title"])
        parts = [intro, art["steps"]]
        if art["escalate"]:
            parts.append(art["escalate"])
        if manuals:
            parts.append(line("kb_manual", lang, manuals="; ".join(
                f"{m['man_no']} {m['title']}" for m in manuals)))
        parts.append(line("kb_followup", lang) + "\n" + line("kb_ask_ai", lang))
        # Article text was filtered when it was saved; filter again on the way out. The
        # article and manual numbers are the app's own, and staff need them.
        text = "\n\n".join(parts)
        at = text.index(art["kb_no"])
        own = [(at, at + len(art["kb_no"]) + 1)]                    # with its ":"
        if manuals:
            at = text.index("\n\n" + line("kb_manual", lang, manuals=""), len(intro))
            for m in manuals:
                at = text.index(m["man_no"], at)
                own.append((at, at + len(m["man_no"])))
        return redact_secrets(text, own=tuple(own))[0]

    def _snippets(self, question: str, property_code: str | None, hits: list[dict],
                  article: dict | None = None) -> list[dict]:
        """A few short excerpts for the model, inside a fixed character budget:
        the article the person already tried (on "ask AI"), the closest partial
        article match, then the best manual chunks. Never a whole manual."""
        budget, out = self.snippet_budget, []

        def add_article(a: dict) -> None:
            nonlocal budget
            text = redact_secrets(a["steps"])[0]
            room = min(self.snippet_chars, budget)
            if room <= 40:
                return
            if len(text) > room:
                text = text[:room - 1].rstrip() + "…"
            budget -= len(text)
            out.append({"source": a["kb_no"], "title": a["title"], "text": text})

        if article is not None:
            add_article(article)
        near = [h for h in hits if h["strength"] >= 0.35
                and (article is None or h["kb_no"] != article["kb_no"])]
        if near and len(out) < self.snippet_count:
            add_article(self.kb.get(near[0]["kb_no"]))
        if self.manuals is not None and len(out) < self.snippet_count and budget > 40:
            models = [h.get("model", "") for h in hits[:3]] + ([article.get("model", "")]
                                                              if article else [])
            out += self.manuals.snippets(question, property_code, models,
                                         count=self.snippet_count - len(out),
                                         chars=self.snippet_chars, budget=budget)
        return out

    def _model_fallback(self, s: Session, person: Person, text: str, tri, hits: list[dict],
                        warn: str, article: dict | None = None) -> dict:
        """KB miss (or "ask AI"): model answer, clearly marked, logged as a gap."""
        best = hits[0] if hits else None
        snippets = self._snippets(text, tri.property, hits, article)
        req = FallbackRequest(question=mask_codes(text), lang=s.lang, category=tri.category,
                              near_misses=hits[:3],
                              history=[h | {"text": mask_codes(h["text"])} for h in s.history[:-1]],
                              snippets=snippets)
        self.audit.log("model.context", person.person_id, person.role, session=s.session_id,
                       snippets=[sn["source"] for sn in snippets],
                       snippet_chars=sum(len(sn["text"]) for sn in snippets))
        try:
            answer = self.model.answer(req)
            source = "model"
            note = line("ai_note", s.lang)
            body = f"{answer}\n\n{note}"
        except ModelError as exc:
            answer, source = None, "model_error"
            self.audit.log("model.error", person.person_id, person.role, error=str(exc))
            body = line("offer_ticket", s.lang)
            manual = [sn for sn in snippets if sn.get("man_no")]
            if manual:
                # The model is down, but the manual may still help.
                sn = manual[0]
                body = (f"From the manual ({sn['source']}, {sn['title']}), not checked by MIS:"
                        f"\n{sn['text']}\n\n" + body)
        gap_id = self.kb.log_gap(text, tri.category, answer)
        s.last_kb = None
        if source == "model" and "open ticket" not in body.lower():
            body += "\n" + line("offer_ticket", s.lang)
        manuals = [{"man_no": sn["man_no"], "title": sn["title"], "model": sn["model"]}
                   for sn in snippets if sn.get("man_no")]
        manuals = list({m["man_no"]: m for m in manuals}.values())
        return self._reply(s, person, warn + body, source, hits=hits,
                           gap_id=gap_id, category=tri.category, priority=tri.priority,
                           strength=best["strength"] if best else 0.0, manuals=manuals,
                           snippets=[sn["source"] for sn in snippets])

    def _number_answer(self, text: str, message: str, redacted: bool,
                       not_fixed: bool) -> tuple[str, str, str]:
        """What a reply to "Which number should the tech call?" is, as (kind, number, note):
        "number", "skip", "fixed", "moved_on" (a new problem or a reset request) or
        "again". Short replies are sorted by what they hold, not by a list of phrases
        (FR-77, FR-78): a number wins; a new problem needs problem words; anything else
        short is an answer without a number, kept as a note for the tech."""
        raw = text.strip().rstrip(".!")
        words = raw.split()
        if redacted:
            # "Lea / 0917 123 4567", "1101 / 0917 123 4567": a name or local and a mobile,
            # which the password filter hides as a pair (FR-80).
            m = _NAME_SLASH_NUMBER_RE.fullmatch(message.strip().rstrip(".!"))
            if m:
                number = (m.group("local") + " / " if m.group("local") else "") + m.group("num")
                if valid_contact_number(number):
                    note = "On-site contact: " + m.group("name") if m.group("name") else ""
                    return "number", number, note
            if is_password_reset(text):
                return "moved_on", "", ""
            return "again", "", ""          # a password typed here: warn and ask again
        n = _find_number(raw)
        if n:
            return "number", n, ""
        if _is_skip(raw):
            return "skip", "", ""
        if (_has(text, FIXED) or _back_again(text)) and not not_fixed:
            return "fixed", "", ""
        if is_password_reset(text):
            return "moved_on", "", ""
        letters = [w for w in raw_tokens(raw) if not any(c.isdigit() for c in w)
                   and fold(w) not in _NUMBER_FILLER]
        if any(c.isdigit() for c in raw) and len(letters) <= 1:
            return "again", "", ""          # a number that doesn't look right
        if raw.endswith("?") and len(words) <= 3:
            return "again", "", ""          # "unsa?": they didn't get the question
        if _has(text, OPEN_TICKET) and classify_category(raw)[0] == "other":
            return "skip", "", ""       # "please open a ticket for me now" (FR-77)
        problem = [w for w in concepts(raw) if w not in _NOT_PROBLEM]
        category = classify_category(raw)[0] if problem else "other"
        if len(words) >= 7 or len(problem) >= 3 or category != "other":
            return "moved_on", "", ""
        # "naa sa FO si Lea", "later na lang", "open ticket na lang pls": no number.
        note = "" if _has(text, OPEN_TICKET) or not problem else "On-site note: " + raw[:120]
        return "skip", "", note

    # ---------- main entry ----------
    def handle(self, person: Person, message: str, session_id: str | None = None,
               ask_ai: bool = False) -> dict:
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
        if redacted and nospace_pair_hit(message):
            # "Port1/port2" can trip the safe-side rule; spaces keep it (Dy, Dec 27).
            warn = warn.rstrip("\n") + " " + line("slash_hint", s.lang) + "\n\n"

        # 1. ticket status by number
        m = TICKET_RE.search(text)
        if m:
            try:
                t = self.tickets.view(m.group(0), person)
            except (Denied, NotFound) as exc:
                self.audit.log("access.denied", person.person_id, person.role,
                               action="chat.ticket_status", number=m.group(0).upper(),
                               reason=str(exc))
                return self._reply(s, person, warn + line("not_yours", s.lang), "system")
            self.audit.log("ticket.viewed", person.person_id, person.role, number=t["number"],
                           via="chat")
            last = t["events"][-1] if t["events"] else None
            msg = (f"{t['number']}: {t['status'].replace('_', ' ')}, {t['priority_name']}, "
                   f"with {t['assignee_name']}. Opened {t['created_at'][:16].replace('T', ' ')}.")
            if t["first_attended_at"]:
                msg += f" First attended {t['first_attended_at'][11:16]}."
            if last:
                msg += f"\nLatest: {last['actor']}: {last['body'][:160]}"
            rest = (text[:m.start()] + " " + text[m.end():]).strip()
            problem = [w for w in concepts(rest) if w not in GREETINGS and w not in STATUS_WORDS
                       and w not in SECRET_WORDS]
            if len(problem) < 2:
                return self._reply(s, person, warn + msg, "tickets", ticket=t)
            # "MIS-2026-0001 nag paper jam na usab ang printer": show the status, then
            # help with the problem they wrote instead of dropping it.
            key = "ticket_reopen_hint" if t["status"] in ("resolved", "closed") else "ticket_open_hint"
            warn = warn + msg + "\n\n" + line(key, s.lang, number=t["number"]) + "\n\n"
            text = rest

        # 2. my tickets
        if _has(text, MY_TICKETS):
            mine = self.tickets.mine(person)[:5]
            if not mine:
                return self._reply(s, person, "You have no tickets yet.", "tickets")
            rows = [f"{t['number']} | {t['status'].replace('_', ' ')} | {t['priority']} | "
                    f"{t['subject'][:50]}" for t in mine]
            return self._reply(s, person, "Your latest tickets:\n" + "\n".join(rows), "tickets")

        not_fixed = _not_fixed(text)

        # 2b. SoDesk asked for the contact number (FR-70, FR-72, FR-73, FR-75)
        if s.pending_ticket is not None:
            pend = s.pending_ticket
            kind, number, note = self._number_answer(text, message, redacted, not_fixed)
            if kind == "number" and redacted:
                warn = ""         # "Lea / 0917 ...": a contact, not a password
            if kind == "again":
                return self._reply(s, person, warn + line("ask_contact_again", s.lang), "system")
            s.pending_ticket = None
            if "ticket" in pend:
                # The ticket was opened at once (urgent); this only adds the number.
                if kind in ("number", "skip"):
                    if kind == "number":
                        self.tickets.set_contact_number(pend["ticket"], person, number)
                    if note:
                        self.tickets.comment(pend["ticket"], person, note)
                    key = "contact_added" if kind == "number" else "contact_skipped"
                    return self._reply(s, person, warn + line(key, s.lang, number=pend["ticket"]),
                                       "system")
                if kind == "fixed":
                    # "naayo na" after an urgent ticket: tell MIS on the ticket (FR-78).
                    self.tickets.comment(pend["ticket"], person,
                                         "Requester says it is working now: " + text[:200])
                    s.issue, s.kb_tried, s.last_kb = [], [], None
                    s.urgent_ticket = None
                    return self._reply(s, person, warn + line("urgent_fixed", s.lang,
                                                              number=pend["ticket"]), "system")
            elif kind in ("number", "skip"):
                if note:
                    s.issue.append(note)
                t = self._open_ticket(s, person, password_reset=pend["password_reset"],
                                      subject=pend["subject"],
                                      contact_number=number if kind == "number" else None)
                msg = (line("reset_policy", s.lang) + "\n\n" if pend["password_reset"] else "") + \
                    self._ticket_text(s, t)
                return self._reply(s, person, warn + msg, "ticket", ticket=t)
            elif kind == "moved_on" and s.issue:
                # They moved on to something else (a new problem, a reset request): keep
                # the ticket they asked for, without a number, then answer the new message.
                t = self._open_ticket(s, person, password_reset=pend["password_reset"],
                                      subject=pend["subject"])
                warn += line("ticket_saved_no_number", s.lang, number=t["number"]) + "\n\n"
                s.issue, s.kb_tried, s.last_kb = [], [], None
            # kind == "fixed": fall through to the "fixed" step, which drops the issue.


        # 3a. "naayo na" right after an urgent ticket: note it on the ticket (FR-78)
        if (_has(text, FIXED) or _back_again(text)) and not not_fixed and s.urgent_ticket \
                and not s.issue and not s.last_kb:
            no, s.urgent_ticket = s.urgent_ticket, None
            self.tickets.comment(no, person, "Requester says it is working now: " + text[:200])
            return self._reply(s, person, warn + line("urgent_fixed", s.lang, number=no), "system")

        # 3. fixed (but "not fixed", "dili naayo", "wala pa naayo" are not)
        if _has(text, FIXED) and not not_fixed and (s.last_kb or s.issue):
            if s.last_kb:
                self.kb.feedback(s.last_kb, True, person.person_id)
            kb_no = s.last_kb
            s.issue, s.kb_tried, s.last_kb = [], [], None
            s.pending_ticket = None
            self.audit.log("kb.helpful", person.person_id, person.role, kb_no=kb_no)
            return self._reply(s, person, line("fixed_thanks", s.lang), "system", kb_no=kb_no)

        # 3c. "ask AI": the KB answer didn't help; ask the model with the article and
        # manual excerpts as context (FR-KB-05).
        if ask_ai or _has(text, ASK_AI):
            if not s.issue:
                return self._reply(s, person, warn + line("ask_ai_need_issue", s.lang), "system")
            article = None
            if s.last_kb:
                self.kb.feedback(s.last_kb, False, person.person_id)
                article = self.kb.get(s.last_kb)
            issue_text = " ".join(s.issue)
            tri = triage(self.conn, person, issue_text)
            # Same backstop as a KB miss: an issue that had a password in it (now
            # "[redacted]") or that names one never goes to the model.
            if redacted or "[redacted]" in issue_text.lower() or (
                    mentions_secret(issue_text) and not password_help_question(issue_text)):
                self.audit.log("model.skipped", person.person_id, person.role,
                               reason="secret_mentioned")
                return self._reply(s, person, warn + line("password_no_ai", s.lang), "system",
                                   category=tri.category, priority=tri.priority)
            hits = self.kb.search(issue_text, property=tri.property)
            return self._model_fallback(s, person, issue_text, tri, hits, warn, article)

        # 4. open ticket (also "not fixed" and the like)
        # An outage in the same message ("dili gihapon, down na ang POS") goes to step 7,
        # which opens the ticket at once and asks them to call MIS.
        wants_ticket = _has(text, OPEN_TICKET) or (not_fixed and (s.last_kb or s.issue))
        if wants_ticket and self._is_urgent(person, "\n".join([*s.issue, text])):
            if s.last_kb:
                self.kb.feedback(s.last_kb, False, person.person_id)
        elif wants_ticket:
            extra = [w for w in concepts(text) if w not in {"open", "ticket", "create", "file"}]
            if len(extra) >= 3:
                s.issue.append(text)
            if not s.issue:
                return self._reply(s, person, warn + line("need_issue", s.lang), "system")
            if s.last_kb:
                self.kb.feedback(s.last_kb, False, person.person_id)
            reset = is_password_reset(" ".join(s.issue))
            if not person.contact:
                # No number on the profile: ask before saving the ticket (FR-70).
                s.pending_ticket = {"password_reset": reset, "subject": None}
                return self._reply(s, person, warn + line("ask_contact_number", s.lang), "system")
            t = self._open_ticket(s, person, password_reset=reset)
            return self._reply(s, person, warn + self._ticket_text(s, t), "ticket", ticket=t)

        # 5. password or account reset: never done by SoDesk
        if is_password_reset(text):
            s.issue.append(text)
            if not person.contact:
                s.pending_ticket = {"password_reset": True, "subject": text}
                return self._reply(s, person, warn + line("ask_contact_number", s.lang), "system")
            # The subject is the reset request itself, not an earlier message (FR-59).
            t = self._open_ticket(s, person, password_reset=True, subject=text)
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
        s.urgent_ticket = None
        issue_text = "\n".join(s.issue)      # one message per line, as on the ticket
        tri = triage(self.conn, person, issue_text)
        hits = (self.kb.search(text, property=tri.property)
                or self.kb.search(issue_text, property=tri.property))
        best = hits[0] if hits else None
        strong = best is not None and best["strength"] >= self.kb_threshold

        if tri.priority == "P1":
            t = self._open_ticket(s, person)
            s.urgent_ticket = t["number"]
            msg = warn + self._ticket_text(s, t, "urgent_opened")
            # OPERA, POS or internet down: no self-help steps. They can't fix an outage, and on a
            # phone they push "call MIS now" off the screen.
            outage = (tri.category in ("opera", "pos", "network")
                      or system_down(issue_text) is not None)
            if strong and not outage:
                art = self.kb.get(best["kb_no"])
                msg += "\n\n" + line("kb_intro", s.lang, kb=art["kb_no"], title=art["title"]) \
                       + "\n" + art["steps"]
            if not person.contact:
                # Urgent: the ticket is already open; now ask for the number (FR-72).
                s.pending_ticket = {"ticket": t["number"]}
                msg += "\n\n" + line("ask_contact_number", s.lang)
            return self._reply(s, person, msg, "ticket", ticket=t, hits=hits)

        if strong:
            art = self.kb.get(best["kb_no"])
            self.kb.record_view(art["kb_no"])
            s.last_kb = art["kb_no"]
            if art["kb_no"] not in s.kb_tried:
                s.kb_tried.append(art["kb_no"])
            manuals = (self.manuals.for_text(issue_text, tri.property, [art.get("model", "")])
                       if self.manuals is not None else [])
            return self._reply(s, person, warn + self._article_text(art, s.lang, manuals), "kb",
                               kb_no=art["kb_no"], strength=best["strength"], hits=hits,
                               category=tri.category, priority=tri.priority, manuals=manuals)

        # Backstop: a message that names a password, PIN, code, key or login, or that
        # the filter had to change, never reaches the model, in case the filter missed part of
        # it (FR-22). Offer a ticket instead.
        # Everything else goes to the model with code-like words that could be secrets
        # (long numbers, letter-and-digit words) replaced by [CODE-1], [CODE-2]...;
        # device names, error codes and model numbers stay so the answer can use them
        # (FR-28, FR-36).
        # A question about passwords with nothing that could be one in it ("Outlook
        # keeps asking for my password") still gets help (FR-47).
        if redacted or (mentions_secret(text) and not password_help_question(text)):
            s.last_kb = None
            self.audit.log("model.skipped", person.person_id, person.role,
                           reason="secret_mentioned")
            # Still a question the KB can't answer, so MIS sees it as a gap.
            gap_id = self.kb.log_gap(text, tri.category, None)
            return self._reply(s, person, warn + line("password_no_ai", s.lang), "system",
                               hits=hits, gap_id=gap_id, category=tri.category,
                               priority=tri.priority)

        # KB miss: model fallback, clearly marked, and logged as a gap for MIS.
        return self._model_fallback(s, person, text, tri, hits, warn)
