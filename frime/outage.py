"""Is OPERA or the POS itself down?

"OPERA down", "dili mo gana ang POS" and "hindi gumagana ang OPERA" stop guests or a
whole site, so MIS treats them as P1. These are not the same thing and keep their usual
priority:
  * slow or frozen ("OPERA hinay kaayo", "POS na hang");
  * one part or one device ("POS printer not working", "OPERA report error");
  * one person or one PC ("akong OPERA", "OPERA not working on my PC");
  * a question or an old problem ("down ba ang OPERA?", "OPERA was down, okay na").

So bare keywords are not enough. The words are read one clause at a time, and the "down"
words must be about the system: only filler may stand between the two.
"""

from __future__ import annotations

import re

from .lang import fold, raw_tokens

SYSTEMS = {"opera": "opera", "pms": "opera", "pos": "pos", "simphony": "pos", "micros": "pos"}

# One word that means "down".
DOWN = {"down", "offline", "dead", "broken", "unavailable", "nadown", "na-down", "nagdown",
        "nag-down", "nidown", "ni-down", "guba", "naguba", "na-guba", "patay", "namatay",
        "sira", "nasira"}
# Or a "not" and a "working" word: "dili na mo gana", "won't open", "hindi gumagana".
NOT = {"not", "dili", "di", "ayaw", "wala", "hindi", "isn't", "isnt", "won't", "wont",
       "doesn't", "doesnt", "aren't", "arent", "stopped", "never", "no"}
CANNOT = {"cannot", "can't", "cant", "unable"}
WORKING = {"working", "work", "works", "gana", "mogana", "mo-gana", "mugana", "gumana",
           "gumagana", "gagana", "nagana", "andar", "moandar", "mo-andar", "mowork",
           "mo-work", "nagwork", "nag-work", "functioning", "function", "open", "opening",
           "opened", "moopen", "mo-open", "ma-open", "maopen", "abli", "moabli", "mo-abli",
           "maabli", "ma-abli", "mabuksan", "bumubukas", "load", "loading", "mo-load", "moload",
           "available", "access", "accessed", "accessible", "ma-access", "gamit", "magamit",
           "ma-gamit", "use", "used", "usable", "makagamit", "maka-gamit", "maka-open",
           "makaopen", "maka-access"}
# "Dili ko maka open" is one person; "dili mi maka open" and "we can't open" are the office.
ABLE = {"maka", "makagamit", "maka-gamit", "maka-open", "makaopen", "maka-access"}
WE = {"we", "mi", "kami", "namo", "namin", "everyone", "everybody"}
# "nobody can open OPERA", "walay maka open sa OPERA"
NO_ONE = {"nobody", "walay", "walang"}
AUX = {"can", "mo", "mu", "ma", "ni", "ga", "ka", "nag", "ning", "be", "to", "longer"}

_PARTICLES = {"na", "man", "lang", "ra", "gyud", "jud", "gihapon", "pa", "lagi", "pud", "pod",
              "po", "naman", "talaga", "rin", "din", "also", "too", "still", "really", "kaayo",
              "just", "already", "again", "usab", "karon", "now", "ngayon"}
_THE = {"ang", "the", "our", "among", "atong", "aming", "ating", "yung", "iyong", "ung", "both",
        "y", "nay"}
_PLACE = {"front", "office", "desk", "fo", "reception", "lobby", "restaurant", "cafe", "outlet",
          "outlets", "bar", "hotel", "resort", "property", "site", "solea", "here", "there",
          "dinhi", "diri", "dito", "namo", "namin", "office's", "cashier"}
_NETWORK = {"connection", "internet", "network", "wifi", "wi-fi"}
_SYSTEM_WORDS = _NETWORK | {"system", "systems", "server", "servers", "database", "cloud",
                            "machine", "machines", "terminals", "workstations"}
FILLER = _PARTICLES | _THE | _PLACE | _SYSTEM_WORDS | {
    "is", "are", "was", "were", "has", "have", "been", "being", "be", "went", "goes", "going",
    "got", "gone", "it", "it's", "its", "this", "ni", "kini", "kay", "nga", "and", "ug", "og",
    "or", "o", "at", "currently", "completely", "totally", "suddenly", "kalit", "today",
    "seems", "seem", "appears", "looks", "like", "murag", "parang", "to", "nag", "mi", "kami",
    "we", "all", "tanan", "lahat", "whole", "entire", "tibuok", "buong", "everything",
    "hi", "hello", "hey", "good", "morning", "afternoon", "evening", "maayong", "buntag",
    "hapon", "gabii", "magandang", "umaga", "gabi", "sir", "maam", "ma'am", "mam", "mis", "team",
    "urgent", "asap", "emergency", "please", "pls", "palihug", "help", "tabang", "report",
    "reporting", "fyi", "update"}
PREPOSITIONS = {"sa", "in", "at", "on", "of", "for", "from", "ng", "near", "to"}
# A part, a device or an account: the problem is that, not the whole system.
PARTS = {"printer", "printers", "print", "printing", "receipt", "receipts", "resibo", "scanner",
         "drawer", "cash", "mouse", "keyboard", "monitor", "screen", "display", "touchscreen",
         "touch", "login", "log", "password", "account", "user", "username", "report", "reports",
         "folio", "button", "icon", "shortcut", "menu", "item", "items", "interface", "module",
         "function", "feature", "reader", "card", "cable", "ups", "browser", "email", "outlook",
         "training", "manual", "license", "tablet", "paper", "toner", "order", "orders", "kot",
         "file", "export", "attachment", "phone", "tv", "camera", "cctv"}
ONE_DEVICE = {"pc", "computer", "laptop", "cpu", "workstation", "terminal", "tablet", "unit"}
MINE = {"my", "akong", "aking", "akoa", "akin", "nako", "nakong", "ko", "kong", "mine"}
ONE = {"one", "usa", "isa", "isang", "1", "another", "other", "single"}
# "if OPERA is down", "usahay dili mo gana ang POS"
CONDITIONS = {"if", "when", "whenever", "kung", "kapag", "pag", "case", "incase", "once",
              "usahay", "sometimes", "minsan", "almost", "hapit"}
WHY = {"why", "ngano", "nganong", "bakit"}
# "down payment", "offline mode", "not working properly": not an outage.
NOT_DOWN_NEXT = {"payment", "payments", "arrow", "button", "key", "time", "list", "mode",
                 "properly", "correctly", "well", "tarong"}
# After "no OPERA" / "walay POS": "no POS in the new cafe yet" is a request.
REQUESTS = {"yet", "new", "bag-o", "bag-ong", "bagong", "request", "install", "need", "pa"}
# A first clause that only names the system: "OPERA was fine earlier, now it's down".
CALM = {"fine", "okay", "ok", "working", "earlier", "ganina", "kanina", "kagabii", "yesterday",
        "problem", "problema", "issue", "issues", "concern", "naa", "naay", "may", "with", "sa",
        "in", "at", "about", "regarding"}

_CLAUSE_RE = re.compile(r"[\n,;:!?()]+|(?<!\d)\.|\.(?!\d)|\s[-\u2013\u2014]+\s"
                        r"|\b(?:but|pero|kaso|however)\b")


def _down_at(toks: list[str], i: int) -> tuple[int, bool, bool] | None:
    """A "down" phrase starting at i: (where it ends, whether it is about people being
    unable to use something, whether those people are "we")."""
    if toks[i] in DOWN:
        before = toks[max(0, i - 2):i]
        if any(w in NOT or w == "never" for w in before):
            return None                       # "not down", "dili man down"
        end, able, we = i + 1, False, False
    elif toks[i] in NOT | CANNOT | NO_ONE:
        able = toks[i] in CANNOT | NO_ONE
        we = toks[i] in NO_ONE or any(w in WE for w in toks[max(0, i - 2):i])
        j = i + 1
        while j < len(toks) and toks[j] in _PARTICLES | AUX | ABLE | WE and toks[j] not in WORKING:
            able = able or toks[j] in ABLE
            we = we or toks[j] in WE
            j += 1
        if j >= len(toks) or toks[j] not in WORKING:
            return None
        able = able or toks[j] in ABLE
        end = j + 1
    else:
        return None
    if end < len(toks) and toks[end] in NOT_DOWN_NEXT:
        return None
    return end, able, we


def _about_one_part(after: list[str]) -> bool:
    """What follows the match makes it one device or one part: "OPERA not working sa
    akong PC", "sa POS dili mo gana ang printer"."""
    if any(w in ONE_DEVICE for w in after):
        return True
    rest = [w for w in after[:4] if w not in _PARTICLES]
    return len(rest) >= 2 and rest[0] in _THE | MINE and rest[1] in PARTS


def _system_is_subject(toks: list[str], i: int) -> bool:
    """False for "akong OPERA", "one POS", "printer POS"."""
    before = toks[:i]
    if any(w in MINE or w in ONE for w in before[-2:]) or toks[i + 1:i + 2] and toks[i + 1] in MINE:
        return False
    while before and before[-1] in _THE:
        before = before[:-1]
    return not before or before[-1] not in PARTS | ONE_DEVICE


def _only_a_place(toks: list[str], i: int) -> bool:
    """"printer sa POS not working": the POS only says where the printer is."""
    before = toks[:i]
    while before and before[-1] in _THE:
        before = before[:-1]
    return bool(before) and before[-1] in PREPOSITIONS and \
        not all(w in FILLER for w in before[:-1])


def _clause_down(toks: list[str]) -> str | None:
    for i, w in enumerate(toks):
        system = SYSTEMS.get(w)
        if not system or not _system_is_subject(toks, i):
            continue
        # "OPERA sa front office kay down", "POS is not working"
        placed = False
        ahead = range(0) if _only_a_place(toks, i) else range(i + 1, min(len(toks), i + 12))
        for j in ahead:
            hit = _down_at(toks, j)
            if hit:
                end, able, we = hit
                if (not able or we or toks[j] in CANNOT) and not _about_one_part(toks[end:]) \
                        and not _conditional(toks, i) and not _past(toks, i, j):
                    return system
                break
            t = toks[j]
            if t in PREPOSITIONS:
                placed = True
            elif t in PARTS | ONE_DEVICE | MINE or (t.isdigit() and system == "pos"):
                break
            elif not (t in FILLER or t in SYSTEMS or t.isdigit() or t in NOT | CANNOT | WE
                      or placed):
                break
        # "down ang OPERA", "dili mo gana ang POS", "walay OPERA"
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        if nxt in PARTS | ONE_DEVICE | {"is", "are", "okay", "ok", "fine"} or nxt.isdigit() and system == "pos":
            continue
        after = toks[i + 1:]
        for j in range(i - 1, max(-1, i - 9), -1):
            hit = _down_at(toks, j)
            if hit and hit[0] <= i:
                end, able, we = hit
                between = toks[end:i]
                while len(between) >= 2 and between[-1] == "sa" and between[-2] in _SYSTEM_WORDS:
                    between = between[:-1]    # "down ang system sa OPERA"
                links = _THE | _PARTICLES | _SYSTEM_WORDS | set(SYSTEMS) | {"and", "ug", "ng"}
                if able:
                    links = links | {"sa", "ug", "og", "to"}
                if all(t in links for t in between) and (we or not able) \
                        and not _about_one_part(after) and not _conditional(toks, j):
                    return system
            if toks[j] in {"no", "walay", "wala", "walang"} and hit is None:
                if all(t in _THE | {"na", "gyud", "jud", "mi", "kami", "kaming"}
                       for t in toks[j + 1:i]) \
                        and (not nxt or nxt in FILLER | PREPOSITIONS) \
                        and not any(t in REQUESTS for t in toks) \
                        and not _about_one_part(after) and not _conditional(toks, j):
                    return system
    return None


def _conditional(toks: list[str], start: int) -> bool:
    near = toks[max(0, start - 3):start]
    while near and near[0] not in CONDITIONS:
        near = near[1:]
    return bool(near) and all(w in CONDITIONS | FILLER for w in near)


def _past(toks: list[str], i: int, j: int) -> bool:
    """"OPERA was down": over, unless they say since when or that it still is."""
    return bool({"was", "were"} & set(toks[i:j])) and \
        not {"since", "sukad", "still", "until", "hangtod"} & set(toks)


def _yes_no_question(toks: list[str]) -> bool:
    if set(toks) & WHY:
        return False
    return bool(toks) and (toks[0] in {"is", "are", "was"} or "ba" in toks)


def _back_again(clauses: list[list[str]], system: str) -> bool:
    """"OPERA down kagabii, pero okay na karon": a later clause says it is back."""
    for toks in clauses:
        if {SYSTEMS[w] for w in toks if w in SYSTEMS} - {system}:
            continue
        back = bool({"naayo", "naayos", "fixed", "solved", "resolved"} & set(toks)) or any(
            a in {"okay", "ok", "ayos", "working", "balik", "nibalik", "back"}
            and b in {"na", "now", "up", "online", "again"} for a, b in zip(toks, toks[1:]))
        known = FILLER - _NETWORK | CALM | set(SYSTEMS) | {
            "naayo", "naayos", "fixed", "solved", "resolved", "ayos", "balik", "nibalik", "back",
            "up", "online"}
        if back and all(w in known for w in toks):
            return True
    return False


def system_down(text: str, category: str | None = None) -> str | None:
    """"opera" or "pos" when the text says that system is down, else None. category is
    the one picked on the ticket form, so "System is down" under OPERA counts too."""
    picked = named = category if category in ("opera", "pos") else None
    clauses = [[t for t in (w.strip("-'") for w in raw_tokens(c)) if t]
               for c in _CLAUSE_RE.split(fold(text))]
    clauses = [toks for toks in clauses if toks]
    for n, toks in enumerate(clauses):
        found = _clause_down(toks)
        if found and not _yes_no_question(toks) and not _back_again(clauses[n + 1:], found):
            return found
        here = [SYSTEMS[w] for w in toks if w in SYSTEMS]
        if here:
            # "OPERA", then "not working since 8 AM" on the next line.
            only_named = all(w in SYSTEMS or w in FILLER or w in CALM for w in toks)
            named = here[0] if only_named else None
            continue
        if named:
            for j in range(len(toks)):
                hit = _down_at(toks, j)
                if hit and all(w in FILLER - _NETWORK for w in toks[:j]):
                    if (not hit[1] or hit[2]) and not _about_one_part(toks[hit[0]:]) \
                            and not _past(toks, 0, j) and not _yes_no_question(toks) \
                            and not _back_again(clauses[n + 1:], named):
                        return named
                    break
            if not all(w in FILLER or w in CALM for w in toks):
                named = picked
    return None
