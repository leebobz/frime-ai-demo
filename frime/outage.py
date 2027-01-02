"""Is OPERA or the POS itself down?

"OPERA down", "dili mo gana ang POS" and "hindi gumagana ang OPERA" stop guests or a
whole site, so MIS treats them as P1. These are not the same thing and keep their usual
priority:
  * slow or frozen ("OPERA hinay kaayo", "POS na hang");
  * one part or one device ("POS printer not working", "OPERA report error");
  * one person or one PC ("akong OPERA", "OPERA not working on my PC");
  * a question or an old problem ("down ba ang OPERA?", "why was the POS down this
    morning?", "opera down last week", "OPERA was down, okay na").

So bare keywords are not enough. The words are read one clause at a time, and the "down"
words must be about the system: only filler may stand between the two. A system that only
freezes or is slow is also an outage when people can't serve guests ("POS keeps freezing,
no one can order").

When a message could mean either, it counts as an outage: a missed one costs more than an
extra call. So "down ang OPERA ganina" (a while ago, maybe still) is P1, and a question is
P1 too when the rest of the message shows it is happening now.
"""

from __future__ import annotations

import re

from .lang import fold, raw_tokens

SYSTEMS = {"opera": "opera", "pms": "opera", "pos": "pos", "simphony": "pos", "micros": "pos"}

# One word that means "down".
DOWN = {"down", "offline", "dead", "broken", "unavailable", "nadown", "na-down", "nagdown",
        "nag-down", "nidown", "ni-down", "guba", "naguba", "na-guba", "patay", "namatay",
        "sira", "nasira", "outage"}
CRASH = {"crash", "crashed", "crashes", "crashing", "nacrash", "na-crash", "nagcrash",
         "nag-crash", "nicrash", "ni-crash", "mocrash", "mo-crash"}
# "We lost OPERA", "nawala ang POS", "nawalan kami ng OPERA"
LOST = {"lost", "nawala", "nawad-an", "nawadan", "nawalan"}
# "slow down", "how to shut down the POS": not an outage.
NOT_DOWN_BEFORE = {"slow", "slowed", "slowing", "scroll", "log", "write", "put", "turn", "page",
                   "drop", "shut"}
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
              "just", "already", "again", "usab", "karon", "now", "ngayon", "ba"}
_THE = {"ang", "the", "our", "among", "atong", "aming", "ating", "yung", "iyong", "ung", "both",
        "y", "nay"}
_PLACE = {"front", "office", "desk", "fo", "reception", "lobby", "restaurant", "cafe", "outlet",
          "outlets", "bar", "hotel", "resort", "property", "site", "solea", "here", "there",
          "dinhi", "diri", "dito", "namo", "namin", "office's", "cashier"}
_NETWORK = {"connection", "internet", "network", "wifi", "wi-fi"}
_SYSTEM_WORDS = _NETWORK | {"system", "systems", "server", "servers", "database", "cloud",
                            "machine", "machines", "terminals", "workstations", "app",
                            "application", "program", "software"}
FILLER = _PARTICLES | _THE | _PLACE | _SYSTEM_WORDS | {
    "is", "are", "was", "were", "has", "have", "been", "being", "be", "went", "goes", "going",
    "got", "gone", "it", "it's", "its", "this", "ni", "kini", "kay", "nga", "and", "ug", "og",
    "or", "o", "at", "currently", "completely", "totally", "suddenly", "kalit", "today",
    "seems", "seem", "appears", "looks", "like", "murag", "parang", "to", "nag", "mi", "kami",
    "we", "all", "tanan", "lahat", "whole", "entire", "tibuok", "buong", "everything",
    "hi", "hello", "hey", "good", "morning", "afternoon", "evening", "maayong", "buntag",
    "hapon", "gabii", "magandang", "umaga", "gabi", "sir", "maam", "ma'am", "mam", "mis", "team",
    "urgent", "asap", "emergency", "please", "pls", "palihug", "help", "tabang", "report",
    "reporting", "fyi", "update", "keep", "keeps", "sige", "since", "sukad", "sugod", "from",
    "yesterday", "earlier", "ganina", "ganiha", "kanina", "kagabii", "kagabi", "gahapon",
    "kahapon"}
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
ASKING = WHY | {"what", "when", "how", "who", "unsa", "unsay", "naunsa", "ano", "anong", "kinsa",
                "sino", "kanus-a", "kailan", "pila", "gaano"}
# Clearly over when it is about these ("last week" and "2 days ago" are in _past_time).
PAST = {"yesterday", "gahapon", "kahapon", "kagabii", "kagabi", "kaniadto", "kaniadtong",
        "niadto", "niadtong", "noong", "nakaraan", "nakaraang", "miaging", "milabay",
        "milabayng"}
# "A while ago", maybe still going: over only in a question.
EARLIER = {"ganina", "ganiha", "kanina", "earlier"}
LAST = {"last", "previous"}
LAST_WHAT = {"night", "week", "month", "year", "time", "weekend", "shift", "monday", "tuesday",
             "wednesday", "thursday", "friday", "saturday", "sunday"}
DAYS = {"day", "days", "week", "weeks", "month", "months"}
# It started then and goes on: "since last night", "down gihapon", "kanina pa".
STILL = {"since", "sukad", "sugod", "still", "gihapon", "until", "till", "til", "hangtod",
         "parin"}
ONGOING = STILL | {"pa", "now", "karon", "ngayon", "again", "usab", "mula", "simula", "buhat",
                   "gikan", "from"}
SOMETIMES = {"usahay", "sometimes", "minsan", "paminsan"}
# "down payment", "offline mode", "not working properly": not an outage.
NOT_DOWN_NEXT = {"payment", "payments", "arrow", "button", "key", "time", "list", "mode",
                 "properly", "correctly", "well", "tarong", "course", "plan"}
# After "no OPERA" / "walay POS": "no POS in the new cafe yet" is a request.
REQUESTS = {"yet", "new", "bag-o", "bag-ong", "bagong", "request", "install", "need", "pa"}
# A first clause that only names the system: "OPERA was fine earlier, now it's down".
CALM = {"fine", "okay", "ok", "working", "earlier", "ganina", "kanina", "kagabii", "yesterday",
        "problem", "problema", "issue", "issues", "concern", "naa", "naay", "may", "with", "sa",
        "in", "at", "about", "regarding"}

# People who can't serve guests: "no one can order", "dili mi maka check in".
MANY = WE | {"guest", "guests", "customer", "customers", "staff", "users", "cashiers", "lahat",
             "tanan", "all", "us", "outlets"}
SERVE = {"order", "orders", "pay", "bayad", "bill", "serve", "transact", "sell", "baligya", "work",
         "trabaho", "proceed", "process", "settle", "operate", "open", "access", "use", "gamit",
         "login", "log-in", "checkin", "check-in", "checkout", "check-out"}
_PREFIX_RE = re.compile(r"^(?:makapag|nakapag|nakaka|makaka|maka|naka|mag|ma)-?(?=[a-z]{3})")
TROUBLE = {"stuck", "slow", "hinay", "mabagal", "lag", "lagging", "error", "errors", "problem",
           "problema", "issue", "issues", "responding", "restarting", "rebooting", "loading"}
TROUBLE_STEMS = ("froz", "freez", "hang", "nag-hang", "na-hang", "naghang", "nahang", "crash")
WAITING = {"waiting", "naghulat", "naghihintay", "naghintay", "queue", "nagpila", "complaining",
           "nagreklamo"}

_CLAUSE_RE = re.compile(r"[\n,;:!?()]+|(?<!\d)\.|\.(?!\d)|\s[-\u2013\u2014]+\s"
                        r"|\b(?:but|pero|kaso|however)\b")


def _down_at(toks: list[str], i: int) -> tuple[int, bool, bool] | None:
    """A "down" phrase starting at i: (where it ends, whether it is about people being
    unable to use something, whether those people are "we")."""
    if toks[i] in DOWN | CRASH | LOST:
        before = toks[max(0, i - 2):i]
        if any(w in NOT or w == "never" for w in before):
            return None                       # "not down", "dili man down"
        if before and before[-1] in NOT_DOWN_BEFORE and not (
                before[-1] == "shut" and (set(toks[:i]) & set(SYSTEMS)
                                          or before[0] in {"nag", "ni", "na"})):
            return None                       # "POS shut down" is one; "how to shut down" isn't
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


def _about_one_part(word: str, after: list[str]) -> bool:
    """What follows the match makes it one device, one part or now and then: "OPERA not
    working sa akong PC", "sa POS dili mo gana ang printer", "crashes when I print"."""
    if any(w in ONE_DEVICE or w in SOMETIMES for w in after):
        return True
    if word in CRASH and set(after) & CONDITIONS and set(after) & (PARTS | MINE | {"i"}):
        return True
    if word in LOST and (set(after) & (MINE | {"desktop", "screen", "icon"}) or after
                         and (after[0] in _THE or after[0] not in FILLER | PREPOSITIONS)):
        return True                           # "OPERA lost my booking", "lost the POS key"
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


def _clause_down(toks: list[str]) -> tuple[str, int, int] | None:
    """(system, where the match starts, where it ends) if this clause says it is down."""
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
                if (not able or we or toks[j] in CANNOT) and not _conditional(toks, i) \
                        and not _about_one_part(toks[j], toks[end:]):
                    return system, i, end
                break
            t = toks[j]
            if t in PREPOSITIONS:
                placed = True
            elif t in PARTS | ONE_DEVICE | MINE or (t.isdigit() and system == "pos"):
                break
            elif not (t in FILLER or t in SYSTEMS or t.isdigit() or t in NOT | CANNOT | WE
                      or t == "shut" or placed):
                break
        # "down ang OPERA", "dili mo gana ang POS", "we lost OPERA", "walay OPERA"
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        if nxt in PARTS | ONE_DEVICE | {"is", "are", "okay", "ok", "fine"} \
                or nxt.isdigit() and system == "pos":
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
                if toks[j] in LOST:
                    links = links | WE | {"og", "to", "with", "access", "all"}
                    if {"i", "ko", "ako"} & set(toks[max(0, j - 2):i]):
                        continue              # "I lost OPERA": one person
                if all(t in links for t in between) and (we or not able) \
                        and not _about_one_part(toks[j], after) and not _conditional(toks, j):
                    return system, j, i + 1
            if toks[j] in {"no", "walay", "wala", "walang"} and hit is None:
                if all(t in _THE | {"na", "gyud", "jud", "mi", "kami", "kaming"}
                       for t in toks[j + 1:i]) \
                        and (not nxt or nxt in FILLER | PREPOSITIONS) \
                        and not any(t in REQUESTS for t in toks) \
                        and not _about_one_part(toks[j], after) and not _conditional(toks, j):
                    return system, j, i + 1
    return None


def _conditional(toks: list[str], start: int) -> bool:
    near = toks[max(0, start - 3):start]
    while near and near[0] not in CONDITIONS:
        near = near[1:]
    return bool(near) and all(w in CONDITIONS | FILLER for w in near)


def _past_time(toks: list[str]) -> bool:
    """"yesterday", "last week", "2 days ago", "the other day"."""
    return bool(PAST & set(toks)) or any(
        a in LAST and b in LAST_WHAT or a in DAYS and b == "ago" or a == "other" and b == "day"
        for a, b in zip(toks, toks[1:]))


def _over(toks: list[str], start: int, end: int, question: bool) -> bool:
    """The outage in this clause is over: "why was the POS down this morning?", "opera
    down last week", "down ang opera kagabii okay na karon". Not when it goes on."""
    tail = toks[end:]
    if not set(tail) & (_NETWORK | set(SYSTEMS)) and _says_back(tail):
        return True
    if set(toks) & ONGOING or any(a == "na" and b == "naman" for a, b in zip(toks, toks[1:])):
        return False
    k = start
    while k and toks[k - 1] in _THE | set(SYSTEMS) | {"and", "ug"}:
        k -= 1
    if {"was", "were"} & set(toks[max(0, k - 1):end]) or _past_time(toks):
        return True
    return bool(EARLIER & set(toks)) and (question or bool(ASKING & set(toks)))


def _only_asking(toks: list[str], end: int, question: bool) -> bool:
    """"Is OPERA down?", "down ba ang OPERA?", "OPERA down?": asking if it is, not saying
    so. "Why is OPERA down?" says so."""
    if set(toks) & WHY:
        return False
    return toks[0] in {"is", "are", "was"} or "ba" in toks or \
        question and all(w in FILLER for w in toks[end:])


def _says_back(toks: list[str]) -> bool:
    pairs = list(zip(toks, toks[1:]))
    good = {"okay", "ok", "ayos", "working", "fine", "balik", "nibalik", "back"}
    if any(a in NOT and b in good | {"naayo", "naayos", "fixed"} for a, b in pairs):
        return False                          # "dili pa okay", "not fixed"
    return bool({"naayo", "naayos", "fixed", "solved", "resolved"} & set(toks)) \
        and not NOT & set(toks) or any(
            a in good and b in {"na", "now", "up", "online", "again"}
            or a in {"now", "na", "karon"} and b in good for a, b in pairs) and not NOT & set(toks)


_KNOWN_BACK = FILLER - _NETWORK | CALM | set(SYSTEMS) | {
    "naayo", "naayos", "fixed", "solved", "resolved", "ayos", "balik", "nibalik", "back", "up",
    "online"}


def _back_again(clauses: list[list[str]], system: str) -> bool:
    """"OPERA down kagabii, pero okay na karon": a later clause says it is back."""
    for toks in clauses:
        if {SYSTEMS[w] for w in toks if w in SYSTEMS} - {system}:
            continue
        if _says_back(toks) and all(w in _KNOWN_BACK for w in toks):
            return True
    return False


def _people_stopped(toks: list[str]) -> bool:
    """"No one can order", "we can't check in guests", "dili mi maka check in"."""
    for i, t in enumerate(toks):
        two = toks[i + 1] if i + 1 < len(toks) else ""
        if t in NO_ONE | {"noone", "no-one"} or (t, two) in {("no", "one"), ("none", "of")}:
            can = [k for k in range(i + 1, min(len(toks), i + 6))
                   if toks[k] in {"can", "able"} or re.match(r"(?:maka|naka)", toks[k])]
        elif t in CANNOT and set(toks[max(0, i - 4):i + 3]) & MANY:
            can = [i]
        elif t in NOT and set(toks) & MANY:
            can = [k for k in range(i + 1, min(len(toks), i + 5))
                   if toks[k] == "able" or re.match(r"(?:maka|naka)", toks[k])]
        else:
            continue
        if not can or set(toks[:i]) & CONDITIONS:
            continue
        rest = toks[can[0]:]
        if set(rest) & (ONE_DEVICE | MINE | SOMETIMES | PARTS - {"order", "orders", "login", "log"}):
            continue
        verbs = [_PREFIX_RE.sub("", w) for w in rest[:6]]
        if set(verbs) & SERVE or set(rest[:6]) & SERVE or any(
                a in {"check", "log"} and b in {"in", "out"} for a, b in zip(verbs, verbs[1:])):
            return True
    return False


def _system_named(toks: list[str]) -> str | None:
    """The system this clause is about, if it is the whole system ("POS keeps freezing",
    "problem sa OPERA") and not a part, one device or one person's."""
    for i, w in enumerate(toks):
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        if w not in SYSTEMS or not _system_is_subject(toks, i) or nxt.isdigit() \
                or nxt in PARTS | ONE_DEVICE or set(toks) & (ONE_DEVICE | SOMETIMES):
            continue
        return SYSTEMS[w]
    return None


def _in_trouble(toks: list[str]) -> bool:
    if {"okay", "ok", "fine"} & set(toks) or _past_time(toks) and not set(toks) & ONGOING:
        return False
    if set(toks) & PARTS:
        return False
    return any(w in TROUBLE or w.startswith(TROUBLE_STEMS) for w in toks) or \
        all(w in FILLER or w in SYSTEMS for w in toks)


def _guests_stopped(clauses: list[list[str]]) -> str | None:
    """A system in trouble, and people can't serve guests: "POS keeps freezing, no one can
    order", "dili mi maka check in sa OPERA"."""
    stopped = [toks for toks in clauses if _people_stopped(toks)
               and (not _past_time(toks) or set(toks) & ONGOING)]
    if not stopped:
        return None
    for toks in stopped:
        if _system_named(toks):
            return _system_named(toks)
        if set(toks) & set(SYSTEMS):
            return None
    for toks in clauses:
        if _system_named(toks) and _in_trouble(toks):
            return _system_named(toks)
    return None


def _happening_now(clauses: list[list[str]], system: str) -> bool:
    """Something else in the message shows the outage is on right now: "OPERA down? guests
    are waiting", "POS down last night, until now wala pa naayo"."""
    for toks in clauses:
        words = set(toks)
        if words & (PARTS - {"order", "orders", "login", "log"} | ONE_DEVICE | _NETWORK) or \
                {SYSTEMS[w] for w in toks if w in SYSTEMS} - {system}:
            continue
        if words & STILL or words & {"urgent", "emergency", "asap"} or _people_stopped(toks) \
                or words & WAITING and words & MANY:
            return True
        if words & (NOT | {"wala"}) and words & {"naayo", "naayos", "fixed", "maayo", "okay", "ok",
                                                 "back"}:
            return True
    return False


def _clauses(text: str) -> list[tuple[list[str], bool]]:
    """The text in clauses, each as (words, whether it ends in a question mark)."""
    out, at, folded = [], 0, fold(text)
    for m in list(_CLAUSE_RE.finditer(folded)) + [None]:
        part, mark = folded[at:m.start() if m else None], m.group() if m else ""
        toks = [t for t in (w.strip("-'") for w in raw_tokens(part)) if t]
        if toks:
            out.append((toks, "?" in mark))
        at = m.end() if m else at
    return out


def asks_about_the_past(text: str) -> bool:
    """"Why was the internet down for everyone last night?": nothing is down now, so many
    users alone doesn't make it urgent."""
    clauses = _clauses(text)
    if any(set(toks) & ONGOING or set(toks) & {"urgent", "emergency", "asap"} or
           set(toks) & WAITING and set(toks) & MANY for toks, _ in clauses):
        return False
    return any(_past_time(toks) or (q or set(toks) & ASKING) and set(toks) & (EARLIER | {"was", "were"})
               for toks, q in clauses)


def system_down(text: str, category: str | None = None) -> str | None:
    """"opera" or "pos" when the text says that system is down, else None. category is
    the one picked on the ticket form, so "System is down" under OPERA counts too."""
    picked = named = category if category in ("opera", "pos") else None
    marked = _clauses(text)
    clauses = [toks for toks, _ in marked]
    for n, (toks, question) in enumerate(marked):
        found = _clause_down(toks)
        here = [SYSTEMS[w] for w in toks if w in SYSTEMS]
        if not found and named and not here:
            for j in range(len(toks)):
                hit = _down_at(toks, j)
                if hit and toks[j] not in LOST and all(w in FILLER - _NETWORK for w in toks[:j]):
                    if (not hit[1] or hit[2]) and not _about_one_part(toks[j], toks[hit[0]:]):
                        found = (named, j, hit[0])
                    break
        if found:
            system, start, end = found
            doubt = _over(toks, start, end, question) or _only_asking(toks, end, question)
            if not _back_again(clauses[n + 1:], system) and (
                    not doubt or _happening_now(clauses[:n] + clauses[n + 1:], system)):
                return system
            named = system                    # "OPERA was down earlier, now it's down again"
            continue
        if here:
            # "OPERA", then "not working since 8 AM" on the next line.
            only_named = all(w in SYSTEMS or w in FILLER or w in CALM for w in toks)
            named = here[0] if only_named else None
        elif named and not all(w in FILLER or w in CALM for w in toks):
            named = picked
    return _guests_stopped(clauses)
