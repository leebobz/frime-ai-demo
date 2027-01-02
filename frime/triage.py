"""Triage: category, priority, property, SLA and who gets the ticket.

Rules in code, not in the model, so MIS can read and change them and every
decision has a plain reason ("triage_reason") on the ticket.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

from .lang import concepts, fold, raw_tokens
from .outage import asks_about_the_past, internet_down, system_down
from .roster import Person, Roster

# Concept words (after lang.concepts) that point to a category. First hit wins
# by score; ties go to the order below.
CATEGORY_WORDS: dict[str, set[str]] = {
    "access": {"password", "forgot", "locked", "login", "log", "account", "unlock"},
    "opera": {"opera", "folio", "reservation", "check-in", "checkin", "checkout"},
    "pos": {"pos", "receipt", "outlet", "order", "kot", "terminal"},
    "printer": {"print", "jam", "toner", "paper", "scanner", "scan", "photocopy", "xerox"},
    "network": {"wifi", "internet", "network", "connect", "connection", "router", "slow", "website", "site"},
    "email": {"email", "inbox", "outbox", "attachment", "mailbox"},
    "phone": {"phone", "line", "dial", "tone", "extension", "pabx", "trunk"},
    "pc": {"pc", "computer", "laptop", "display", "black", "blank", "mouse", "keyboard", "ups",
           "power", "cpu", "dead", "boot", "windows"},
    "cctv": {"cctv", "camera", "dvr", "nvr", "footage"},
    "software": {"install", "software", "app", "zoom", "license", "excel", "word", "update"},
}
# Specialist first for these; field techs first for everything else. OPERA, POS, email and
# account tickets all go to the Systems Administrator, Manuel (Dy, Dec 25).
SPECIALIST_FIRST = {"opera", "pos", "email", "access"}

SCOPE_WORDS = {"tanan", "all", "lahat", "everyone", "whole", "entire", "buong", "everybody",
               "tibuok"}
DOWN_WORDS = {"no", "notworking", "dead", "down", "frozen", "not", "offline", "broken", "black",
              "blank", "guba", "sira", "patay", "error"}
URGENT_WORDS = {"urgent", "asap", "emergency", "dali", "dayon", "karon", "now", "agad",
                "guest", "checkin", "check-in", "waiting", "naghulat", "vip", "queue"}
REQUEST_WORDS = {"request", "install", "new", "how", "unsaon", "paano", "setup", "add",
                 "create", "palihug", "change"}
GUEST_FACING = {"Front Office", "F&B", "Reservations", "Concierge"}

# minutes to first attend, minutes to resolve
SLA = {"P1": (15, 240), "P2": (30, 480), "P3": (240, 1440), "P4": (480, 4320)}
PRIORITY_NAMES = {"P1": "P1 Critical", "P2": "P2 High", "P3": "P3 Normal", "P4": "P4 Low"}


# "all my emails", "tanan nakong files", "lahat ng files ko": one person's things,
# not many people. A scope word only counts when it is not about the writer's own stuff.
_MINE = {"my", "akong", "nakong", "nako", "aking", "ko", "kong", "akin", "mine", "i", "i'm",
         "im", "ako"}


_PEOPLE = {"users", "user", "staff", "people", "tawo", "employees", "empleyado", "guests",
           "department", "dept", "office", "rooms", "floor", "computers", "pcs", "terminals",
           "outlets", "property", "hotel", "resort", "team"}


def _many_users(text: str) -> bool:
    toks = raw_tokens(text)
    for i, w in enumerate(toks):
        if w not in SCOPE_WORDS:
            continue
        # "all users", "tanan sa accounting": many. "all my emails", "lahat ng files
        # ko", "tanan nakong files": one person's own things.
        mine = False
        for x in toks[i + 1:i + 5]:
            if x in _PEOPLE:
                break
            if x in _MINE:
                mine = True
                break
        if not mine:
            return True
    return False


@dataclass
class Triage:
    category: str
    priority: str
    property: str
    reasons: list[str]
    identity_required: bool = False

    @property
    def reason(self) -> str:
        return "; ".join(self.reasons)


# POS menu and item updates go to Trisha; POS faults stay with Manuel.
MENU_WORDS = {"menu", "item", "items", "price", "prices", "presyo", "sku", "product",
              "products", "modifier", "modifiers", "combo", "promo"}
CCTV_DEVICES = {"cctv", "dvr", "nvr"}
POS_WORDS = {"pos", "simphony", "micros", "cashier", "register", "terminal", "outlet"}


BUILDING_LOCKS = {"door", "pultahan", "pinto", "safe", "locker", "gate", "padlock", "keycard",
                  "vault", "drawer", "cabinet"}
ACCOUNT_WORDS = {"password", "login", "log", "account", "username", "user", "pc", "email",
                 "outlook", "opera", "windows", "laptop", "computer", "system", "app"}


def classify_category(text: str) -> tuple[str, int]:
    words = set(concepts(text)) | set(raw_tokens(text))
    best, best_score = "other", 0
    for cat, keys in CATEGORY_WORDS.items():
        score = len(words & keys)
        if score > best_score:
            best, best_score = cat, score
    # "Door lock sa room 1507 dili mo abli": a building lock, not an account (FR-61).
    if best == "access" and words & BUILDING_LOCKS and not words & ACCOUNT_WORDS:
        best = "other"
    if "menu" in words or ((best == "pos" or words & POS_WORDS) and words & (MENU_WORDS - {"menu"})):
        return "pos_menu", best_score + 1
    # "CCTV sa lobby walay display": the screen belongs to the CCTV, not a PC (FR-25).
    if words & CCTV_DEVICES and best in ("pc", "other", "cctv"):
        return "cctv", max(best_score, 1)
    return best, best_score


def detect_property(conn: sqlite3.Connection, text: str) -> str | None:
    """The site named in the text. The longest matching name wins, so "Nanda Cafe
    Mactan" is the cafe, not Solea Mactan, and "Kuma Cafe Anda" is not Reef Anda."""
    t = " " + re.sub(r"[^\w\s-]", " ", fold(text)) + " "
    t = re.sub(r"\s+", " ", t)
    best, best_len = None, 0
    for r in conn.execute("SELECT code, aliases FROM properties"):
        for alias in json.loads(r["aliases"]):
            if f" {alias} " in t and len(alias) > best_len:
                best, best_len = r["code"], len(alias)
    return best


def triage(conn: sqlite3.Connection, requester: Person, text: str,
           category: str | None = None, property_code: str | None = None,
           password_reset: bool = False) -> Triage:
    reasons: list[str] = []
    words = set(concepts(text)) | set(raw_tokens(text))
    # No internet takes OPERA and the POS with it, so the internet is the one to fix.
    no_internet = internet_down(text, category)
    down = "network" if no_internet and category in (None, "network", "other") \
        else system_down(text, None if category == "network" else category) or ("network" if no_internet else None)
    if category == "other" and down == "network":
        category = None                       # "Other" on the form: they weren't sure

    if category:
        reasons.append(f"category {category} set by requester")
    else:
        category, hits = classify_category(text)
        reasons.append(f"category {category} from keywords" if hits else "category other (no keywords)")
        if down and category not in (down, "network"):
            # "OPERA down, dili mi maka login": the system, not an account. An internet
            # outage that takes OPERA with it stays a network ticket.
            category = down
            reasons.append(f"category {down}: the "
                           f"{'internet' if down == 'network' else 'system'} itself is down")
    if password_reset:
        category = "access"
        reasons.append("password or account reset: identity check required")

    prop = property_code or detect_property(conn, text)
    if prop and not property_code:
        reasons.append(f"property {prop} named in text")
    elif not prop:
        prop = requester.property
        reasons.append(f"property {prop} from requester profile")

    # Priority: start at P3, move with scope, urgency and request words.
    priority = 3
    is_down = bool(words & DOWN_WORDS)
    if _many_users(text) and is_down and (down or not asks_about_the_past(text)):
        priority = 1
        reasons.append("many users affected and service down")
    elif down:
        priority = 1
        reasons.append(f"{'internet' if down == 'network' else down.upper()} down: "
                       "guests or a whole site stopped")
    elif category in ("opera", "pos") and (is_down or "slow" in words):
        priority = 2
        reasons.append("guest-facing system not working or slow")
    if words & URGENT_WORDS and priority > 2:
        priority = 2
        reasons.append("urgent or guest waiting")
    if requester.dept in GUEST_FACING and priority == 3 and is_down:
        priority = 2
        reasons.append("guest-facing department blocked")
    if password_reset and priority > 2:
        priority = 2
        reasons.append("user locked out")
    # A request word doesn't make broken equipment low priority: "change ang UPS
    # battery kay dead na" is a fault (FR-26).
    if priority == 3 and not is_down and (words & REQUEST_WORDS or category == "software"):
        priority = 4
        reasons.append("request, not a fault")
    return Triage(category, f"P{priority}", prop, reasons, identity_required=password_reset)


def due_times(created: datetime, priority: str) -> tuple[datetime, datetime]:
    attend, resolve = SLA[priority]
    return created + timedelta(minutes=attend), created + timedelta(minutes=resolve)


def route(conn: sqlite3.Connection, roster: Roster, category: str, property_code: str,
          priority: str) -> tuple[str | None, str]:
    """Pick the MIS tech for a ticket. Returns (person_id or None, reason)."""
    techs = [p for p in roster.all() if p.role == "tech" and p.takes(category, property_code)]
    if not techs:
        head = roster.area_head(property_code)
        who = head.name if head else "the MIS Head"
        return None, f"no tech covers this property and category; {who} (area head) assigns"
    specialist_first = category in SPECIALIST_FIRST or (category == "network" and priority == "P1")

    def load(p: Person) -> int:
        return conn.execute(
            "SELECT COUNT(*) FROM tickets WHERE assigned_to=? AND status IN ('open','in_progress')",
            (p.person_id,)).fetchone()[0]

    def key(p: Person):
        tier_rank = 0 if (p.tier == "specialist") == specialist_first else 1
        return (tier_rank, load(p), p.person_id)

    pick = sorted(techs, key=key)[0]
    why = "specialist" if pick.tier == "specialist" else "covers the property"
    return pick.person_id, f"routed to {pick.name} ({why}, lowest open load)"
