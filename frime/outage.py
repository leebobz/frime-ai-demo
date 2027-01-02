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

When the exact phrases above don't match, a broader rule looks at the whole clause
(FR-104): the system is named, and it stopped ("nag shutdown ang POS server"), people can't
use it ("wala kaming magamit na POS"), or it is in trouble for everyone ("OPERA froze for
everyone"). A clause that is also about a part, one device, one person, another thing, or
only slowness doesn't count.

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
       "doesn't", "doesnt", "aren't", "arent", "stopped", "quit", "ceased", "never", "no"}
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
              "just", "already", "again", "usab", "karon", "now", "ngayon", "ba", "bigla", "biglang",
              "talagang"}
_THE = {"ang", "the", "our", "among", "atong", "aming", "ating", "yung", "iyong", "ung", "both",
        "y", "nay"}
_PLACE = {"front", "office", "desk", "fo", "reception", "lobby", "restaurant", "cafe", "outlet",
          "outlets", "bar", "hotel", "resort", "property", "site", "solea", "here", "there",
          "dinhi", "diri", "dito", "namo", "namin", "office's", "cashier"}
_NETWORK = {"connection", "koneksyon", "koneksiyon", "internet", "network", "wifi", "wi-fi"}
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
PAST = {"adto", "adtong", "kagahapon", "yesterday", "gahapon", "kahapon", "kagabii", "kagabi",
        "kaniadto", "kaniadtong",
        "niadto", "niadtong", "noong", "nakaraan", "nakaraang", "miaging", "milabay",
        "milabayng"}
# "A while ago", maybe still going: over only in a question.
EARLIER = {"ganina", "ganiha", "kanina", "earlier"}
LAST = {"last", "previous"}
LAST_WHAT = {"night", "week", "month", "year", "time", "weekend", "shift", "monday", "tuesday",
             "wednesday", "thursday", "friday", "saturday", "sunday"}
WEEKDAYS = {"lunes", "martes", "miyerkules", "huwebes", "biyernes", "sabado", "domingo", "linggo"}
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
MANY = WE | {"kaming", "front", "reception", "receptionists", "waiters", "guest", "guests",
             "customer", "customers", "staff", "users", "cashiers", "lahat",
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

# ---- the broader rule (FR-104): the system is named, and it stopped, people can't get at
# it, or it is in trouble for everyone, whatever the exact words or their order ----
_AFFIX_RE = re.compile(r"^(?:nagka|naka|naga|nag|ning|na|ni|mi|mo|mu|mag|ma|ga|gi|um)-?(?=[a-z]{3})")
# It stopped. Said of the whole system, this alone is an outage.
STOPPED = {
    "shutdown", "stop", "stopped", "stops", "off", "hunong", "undang", "hinto", "tigil", "collapse",
    "collapsed", "bagsak", "tumba", "disconnect", "disconnected", "disconnects", "disconnecting",
    "down", "blackout", "outage", "guba", "sira", "patay", "matay", "crash", "crashed", "crashes",
    "crashing", "kaput",
    "dead", "died", "dies", "gone", "black", "blank", "failed", "failing", "fails", "unreachable",
    "inaccessible", "unusable", "unresponsive", "kicked", "kicking", "kicks", "putol", "busted",
    "huminto", "tumigil",
    "bumagsak", "natumba", "namatay", "nasira", "nahinto", "nahunong", "inoperative"}
# Words for "it works", "it opens", "we get in", to follow a "not".
_USE_RE = re.compile(
    r"[a-z]{0,8}-?(?:gamit|gana|andar|bukas|buksan|bukasan|abli|sulod|sudlan|pasok|lihok|balik|konek)"
    r"(?:an|in|on|han|ta|ted)?"
    r"|(?:[a-z]{2,6}-|ma|maka|mag|nag|na)?(?:open|load|connect|start|respond|work|access|run"
    r"|launch|boot|function|on|use)"
    r"|(?:open|load|connect|start|respond|work|function|runn|launch|boot|us)ing"
    r"|opens|loads|connects|starts|responds|works|used|usable|accessible|reachable|reach|up|enter"
    r"|available|get|back|coming|let|letting|log|login|log-in|nagla-load")
_WHO_RE = re.compile(r"(?:maka|naka|kaka|makapag|nakapag|ka)-?(?:[a-z]{3,})?")
NEGATED = NOT | CANNOT | NO_ONE | {
    "indi", "waay", "way", "wa", "don't", "dont", "refuses", "refusing", "couldn't", "couldnt",
    "noone", "none", "zero", "locked"}
PERSON_NOT = CANNOT | NO_ONE | {"couldn't", "couldnt", "noone", "none", "zero", "locked", "don't",
                                "dont"}
US = WE | {"us", "kaming", "tayo", "tayong", "kita", "staff", "users", "cashiers", "cashier",
           "waiters", "receptionists", "receptionist", "team", "department", "nobody", "noone", "lahat",
           "tanan", "all", "outlets", "front", "fo", "office", "reception"}
EVERYONE = {"everyone", "everybody", "nobody", "noone", "whole", "entire", "tibuok", "buong"}
EVERY = {"all", "tanan", "lahat", "every", "each", "both", "any", "kahit", "bisan"}
_LINK = {"ng", "nga", "mga", "the", "of", "our", "among", "aming", "namo", "namong", "sa", "saang",
         "saan", "anong", "asa", "asang", "unsang"}
_TIME = {"day", "night", "morning", "week", "shift", "month", "time", "adlaw", "araw", "gabii", "gabi",
         "buntag", "umaga", "semana", "buwan", "bulan", "oras"}
PLACES = {"users", "user", "staff", "outlets", "outlet", "pcs", "computers", "computer", "pc",
          "terminals", "terminal", "workstations", "workstation", "stations", "station", "units",
          "unit", "laptops", "laptop", "cashiers", "cashier", "departments", "department", "dept",
          "properties", "property", "sites", "site", "hotels", "hotel", "resorts", "branches",
          "people", "tawo", "guests", "guest", "floor", "floors", "offices", "office", "fo",
          "front", "us", "team", "employees", "empleyado", "counters", "counter", "machines",
          "receptionists", "waiters"}
SLOW = {"slow", "hinay", "mabagal", "lag", "lagging", "laggy", "bagal", "dugay", "matagal"}
ACTING_UP = {"error", "errors", "loko", "loloko", "buang", "bug", "bugged", "glitch", "glitching",
             "stuck", "gubot", "weird"}
GOOD = {"okay", "ok", "fine", "salamat", "thanks", "thank"}
KNOW = {"know", "kabalo", "kahibalo", "kahibaw", "alam", "marunong", "sure", "remember", "how",
        "unsaon", "paano", "pano", "teach", "allowed", "permission", "need", "want", "gusto"}
# Another thing in the same clause: that may be what is broken, or what they can't do.
OTHER_THINGS = {
    "excel", "word", "windows", "zoom", "teams", "chrome", "website", "aircon", "door", "elevator",
    "light", "lights", "projector", "gmail", "facebook", "viber", "transaction", "transactions",
    "payment", "payments", "reservation", "reservations", "booking", "bookings", "room", "rooms",
    "rate", "rates", "posting", "invoice", "check", "bill", "discount", "field", "setup", "plug",
    "extension", "lan", "router", "find", "see", "view", "void", "post", "add", "edit", "change",
    "delete", "update", "makita", "hanap", "mahanap", "pangita", "internet", "wifi", "wi-fi", "price",
    "prices", "presyo", "name", "profile", "date", "promo", "schedule", "guest's"}
NEWCOMERS = {"new", "bag-o", "bag-ong", "bagong", "trainee", "trainees", "newly", "ojt", "intern"}
# "POS shutdown schedule", "POS crashed reports per month": a plan or a record, not an outage.
RECORDS = {"reports", "history", "logs", "records", "stats", "statistics", "summary", "incidents",
           "count", "schedule", "procedure", "steps", "plan", "drill", "checklist"}

_SPELLING = {"tanang": "tanan", "pong": "po", "wala'y": "walay", "nang": "na", "naming": "namin",
             "kaayong": "kaayo"}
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
    if [w for w in before if w not in _PARTICLES | {"ka", "ng"}][-1:] in [[w] for w in ONE]:
        return False                          # "usa ra ka POS"
    if any(w in MINE or w in ONE for w in before[-2:]) or toks[i + 1:i + 2] and toks[i + 1] in MINE:
        return False
    while before and before[-1] in _THE:
        before = before[:-1]
    return not before or before[-1] not in PARTS | ONE_DEVICE \
        or before[-2:] == ["mo", "function"]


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


def _forms(word: str) -> set[str]:
    """The word and its bare forms: "nag-error" is "error", "bumubukas" is "bukas",
    "kumokonekta" is "konekta", "namatay-matay" is "matay"."""
    out = {word, word[:-2] if word.endswith("ang") else word}       # "gumaganang OPERA"
    out |= {_AFFIX_RE.sub("", w) for w in out} | {word.split("-")[-1]}
    for w in list(out):
        out.add(re.sub(r"^([bdghklmnprst])um(?=[aeiou])", r"\1", w))
    return out | {re.sub(r"^([a-z][aeiou])(?=\1)", "", w) for w in out}


def _troubled(word: str, known: set[str]) -> bool:
    forms = _forms(word)
    return bool(forms & known) or any(f.startswith(TROUBLE_STEMS) for f in forms)


def _everyone(toks: list[str]) -> bool:
    """"everyone", "tanan PC", "sa lahat ng terminal"; not "all day", "all my reports"."""
    for i, w in enumerate(toks):
        nxt = [t for t in toks[i + 1:i + 5] if t not in _PARTICLES | _LINK | set(SYSTEMS)]
        if w in EVERYONE and not (nxt and nxt[0] in _TIME):
            return True
        if w in EVERY and toks[i - 1:i] != ["at"] and (
                not nxt or nxt[0] in PLACES | WE | {"kaming", "tayo", "dinhi", "diri", "dito", "here"}
                or nxt[0] in FILLER - _SYSTEM_WORDS and nxt[0] not in _TIME):
            return True
    return False


def _every_device(toks: list[str]) -> list[str]:
    """Without the device in "tanan PC", "every POS terminal": that is everyone, not one PC."""
    out: list[str] = []
    for t in toks:
        linked = [w for w in out[-4:] if w not in _LINK | set(SYSTEMS)]
        if not (t in ONE_DEVICE and linked and linked[-1] in EVERY):
            out.append(t)
    return out


def _stopped_at(toks: list[str], j: int, system_at: int) -> bool:
    """A word at j says the system itself stopped: "nag shutdown ang POS server"."""
    w, before = toks[j], toks[max(0, j - 3):j]
    nxt = toks[j + 1] if j + 1 < len(toks) else ""
    if w == "out" and nxt != "of":            # "has been out for 20 minutes"
        return j > system_at and bool(before) and before[-1] in {"is", "are", "been", "went", "still"}
    if not (_forms(w) & STOPPED or w == "shut" and nxt == "down"):
        return False
    if nxt in NOT_DOWN_NEXT | {"to"}:
        return False
    someone = {"we", "you", "i", "to", "can", "please", "should", "will", "mi", "kami", "pwede",
               "puwede", "palihug", "must", "not", "never", "dili", "hindi"}
    if set(before) & someone or before and before[-1] in NOT_DOWN_BEFORE - {"shut"}:
        return False
    # "shutdown the POS" asks for it; "nag shutdown ang POS" says it happened
    return not (w in {"shutdown", "stop", "off", "shut"} and j < system_at
                and not set(before) & {"nag", "ni", "na", "nga", "mi", "ga"})


def _no_use_at(toks: list[str], j: int, everyone: bool) -> int | None:
    """A "not" at j says people can't use the system: where that ends."""
    w, many = toks[j], everyone or bool(set(toks) & US)
    if w not in NEGATED:
        return None
    for k in range(j + 1, min(len(toks), j + 7)):
        t = toks[k]
        if _WHO_RE.fullmatch(t) and many and t not in {"kay", "kang", "kaayo", "kami", "kaming"}:
            return k + 1                      # "di na mi ka process", whatever they can't do
        if not any(_USE_RE.fullmatch(f) for f in _forms(t)):
            continue
        if toks[k + 1:k + 2] and toks[k + 1] in NOT_DOWN_NEXT \
                or t == "on" and toks[k - 1] not in {"mo", "ma", "turn"} \
                or w in {"don't", "dont"} and t in {"use", "access", "using"}:
            return None                       # "not working properly", "we don't use OPERA"
        person = w in PERSON_NOT or t in {"use", "access", "reach", "enter", "using", "get", "let",
                                          "letting", "log", "login", "log-in"}
        return k + 1 if not person or many or w in NO_ONE | {"noone", "none"} else None
    if w in {"no", "zero", "wala", "walay", "walang", "waay", "way", "wa", "without"} \
            and not set(toks) & REQUESTS:
        rest = [t for t in toks[j + 1:] if t not in _PARTICLES]
        if rest and rest[0] in SYSTEMS:
            return toks.index(rest[0], j) + 1     # "front desk has no OPERA right now"
    if w in CANNOT | {"locked"} and many:
        return j + 1                          # "we are locked out of OPERA"
    return None


def _clause_unusable(toks: list[str]) -> tuple[str, int, int] | None:
    """The broader rule: this clause is about the whole system, and it stopped, people can't
    use it, or it is in trouble for everyone. Slow alone never counts."""
    at = next((k for k, w in enumerate(toks) if w in SYSTEMS and _system_is_subject(toks, k)), None)
    if at is None:
        return None
    words, everyone = set(toks), _everyone(toks)
    shown = {"screen", "screens", "display", "login", "log"} if everyone else set()
    if any(a in {"mo", "mu", "mag", "not", "to"} and b == "function" for a, b in zip(toks, toks[1:])):
        shown = shown | {"function"}          # "wala na mo function ang OPERA"
    about_else = PARTS - shown | ONE_DEVICE | OTHER_THINGS | ONE | NEWCOMERS | KNOW | SOMETIMES | SLOW \
        | GOOD | RECORDS | {"if", "when", "kung", "kapag", "what"}
    if words & about_else or toks[at + 1:at + 2] and toks[at + 1].isdigit() \
            or words & (MINE | {"i", "ako", "me", "i'm"}) and not everyone:
        return None
    system = SYSTEMS[toks[at]]
    # "PIN pad sa POS dili mo respond": what comes before "sa POS" is the thing that failed
    part = _only_a_place(toks, at) and not everyone and not words & US
    for j in range(at if part else len(toks)):
        if _stopped_at(toks, j, at):
            return system, min(at, j), max(at, j) + 1
        end = _no_use_at(toks, j, everyone)
        if end:
            return system, min(at, j), max(at + 1, end)
    if everyone and any(_troubled(w, TROUBLE - SLOW | ACTING_UP) for w in toks):
        return system, at, len(toks)          # "OPERA froze for everyone at front desk"
    return None


def _conditional(toks: list[str], start: int) -> bool:
    near = toks[max(0, start - 3):start]
    return any(w in CONDITIONS and all(x in CONDITIONS | FILLER for x in near[k:])
               for k, w in enumerate(near))


def _past_time(toks: list[str]) -> bool:
    """"yesterday", "last week", "2 days ago", "the other day"."""
    return bool(PAST & set(toks)) or any(
        a in LAST and b in LAST_WHAT or a in {"katong", "adtong"} and b in LAST_WHAT | WEEKDAYS
        or a in DAYS and b == "ago" or a == "other" and b == "day"
        for a, b in zip(toks, toks[1:]))


def _over(toks: list[str], start: int, end: int, question: bool) -> bool:
    """The outage in this clause is over: "why was the POS down this morning?", "opera
    down last week", "down ang opera kagabii okay na karon". Not when it goes on."""
    tail = toks[end:]
    if tail and (tail[0] in RECORDS or tail[0] == "report" and tail[1:2]
                 and tail[1] in {"for", "per", "of", "sa", "ng"}):
        return True                           # "POS crashed reports per month"
    if not set(tail) & (_NETWORK | set(SYSTEMS)) and _says_back(tail):
        return True
    if set(toks) & ONGOING or any(a == "na" and b == "naman" for a, b in zip(toks, toks[1:])):
        return False
    if any(a in {"many", "much", "ilang", "pila", "how"} and b in {
            "times", "hours", "often", "long", "beses", "oras", "ka", "kadaghan"}
            for a, b in zip(toks, toks[1:])):
        return True                           # "how many times did the POS crash this month"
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
    # "did the OPERA outage affect the night audit?", but not "did you know OPERA is down?"
    asked = toks[0] in {"did", "does", "has", "have"} and len(toks) > 1 and \
        toks[1] in _THE | set(SYSTEMS) and not set(toks) & ONGOING
    return toks[0] in {"is", "are", "was"} or "ba" in toks or question and (
        asked or all(w in FILLER | {"daw", "raw", "kuno", "kono", "right", "diba"}
                     for w in toks[end:]))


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
        if not can or set(toks[:i]) & (CONDITIONS | NEWCOMERS):
            continue
        rest = toks[can[0]:]
        if set(rest[:3]) & {"void", "edit", "change", "split", "transfer", "move", "delete",
        "find", "see",
                            "print", "reprint", "cancel", "merge"}:
            continue                          # "we can't void an order": one function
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


def _in_trouble(toks: list[str], slow: bool = True) -> bool:
    if {"okay", "ok", "fine"} & set(toks) or _past_time(toks) and not set(toks) & ONGOING:
        return False
    if set(toks) & PARTS or not slow and set(toks) & SLOW:
        return False
    return any(_troubled(w, TROUBLE | ACTING_UP | STOPPED) or w in NEGATED for w in toks) or \
        all(w in FILLER or w in SYSTEMS for w in toks)


def _all_affected(toks: list[str]) -> bool:
    """"Tanan outlet apektado", "everyone is stuck", "all terminals": said beside a system
    in trouble, and not about something else."""
    return _everyone(toks) and not set(toks) & (
        set(SYSTEMS) | PARTS | OTHER_THINGS | _NETWORK | SOMETIMES | KNOW
        | {"okay", "ok", "fine", "except", "thanks", "salamat", "slow", "hinay", "mabagal"})


def _guests_stopped(clauses: list[list[str]]) -> str | None:
    """A system in trouble, and people can't serve guests: "POS keeps freezing, no one can
    order", "dili mi maka check in sa OPERA"."""
    stopped = [toks for toks in clauses if _people_stopped(toks)
               and (not _past_time(toks) or set(toks) & ONGOING)]
    affected = len(clauses) > 1 and any(_all_affected(toks) for toks in clauses)
    if not stopped and not affected:
        return None
    for toks in stopped:
        if _system_named(toks):
            return _system_named(toks)
        if set(toks) & set(SYSTEMS):
            return None
    for toks in clauses:
        # slow and nobody can order is an outage; slow in all outlets is still only slow
        if _system_named(toks) and _in_trouble(toks, slow=bool(stopped)):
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


# ---- the internet or Wi-Fi itself (Dy's rule: a whole site without internet is a P1) ----
# The words for it are swapped for one name that SYSTEMS knows, so every rule above reads
# "walay internet sa resort" the way it reads "walay OPERA sa resort".
_NET = "theinternet"
SYSTEMS[_NET] = "network"
_NET_WORD = r"(?:internet|inet|intrnet|internt|interent|enternet|wi-?\s?fi|wiffi|wify|network|lan|isp|pldt|converge|starlink)"
_CONNECTION = r"(?:connections?|connectivity|koneksyon|koneksiyon)"
_NET_MORE = rf"(?:{_CONNECTION}|signal|service|access|line|linya|system|provider)"
_NET_RE = re.compile(rf"\b(?:{_NET_WORD}(?:\s+(?:{_NET_WORD}|{_NET_MORE}))*"
                     r"|net(?!\s+(?:pay|rate|amount|income|total|revenue|sales|salary|price))"
                     r")(?![\w-])")
_CONNECTION_RE = re.compile(rf"\b{_CONNECTION}\b")
# Other ways to say the same, put into words the rules above know.
_NET_SAY = [(re.compile(a), b) for a, b in (
    (r"\b(maka|naka|ka)-(?=[a-z]{3})", r"\1 "),
    (rf"\b(?:signal|{_CONNECTION})\s+(?:ang|yung|sa|ng|on|in|for|of|to|with)\s+"
     rf"(?:the\s+|among\s+|aming\s+)?(?={_NET})", ""),
    (r"\b(?:do|does|did)(?:n't|nt| not)\s+have\b(?:\s+any)?", "no"),
    (r"\bpa\s+(?:gihapon|rin|din)\b", "gihapon"),
    (rf"\b(wala|walay|walang|no|without)\s+(?:(?:gihapon|more|any|stable|working|available)\s+)+"
     rf"(?={_NET})", "walay still "),
    (rf"\b(?:nawal?an|na?putlan|nawad-an)\s+(?:(?:po|na|mi|kami|ta|pud)\s+)*(?:ng|ug|og|sa)\s+"
     rf"(?={_NET})", "walay "),
    (rf"\b(?:lost|lose)\s+(?=(?:all\s+)?{_NET})", "down ang "),
    (rf"\bnot\s+getting\s+(?:any\s+)?(?={_NET})", "no "),
    (rf"(?<={_NET}\s)(?:loss|failed)\b", "down"),
    (r"\b(?:nobody|no\s?one)\s+can\s+(?:get|go)\s+online\b", f"{_NET} down"),
    (rf"\b(?:nawala|nawad-an|lost|ayaw(?:\s+na)?)\s+(?:ang|yung|ng|the|our)\s+(?={_NET})", "down ang "),
    (rf"(?<={_NET}\s)(?:(was|is|got)\s+)?cut\b", "down"),
    (rf"\b(?:maka|naka|mo|mag)(?:pag)?-(?={_NET})", "maka connect sa "),
    (r"\b(?:dropped|dropping|drops|failure|disappeared|vanished)\b", "down"),
    (r"\b(?:not|can't|cant|cannot|won't|dili|di|hindi)\s+(?:be\s+|mo\s+|ma\s+)?"
     r"(?:detected|visible|showing|appearing|found|makita)\b", "not working"),
    (r"\b(?:walang|walay|nobody|no\s?one)\s+(?:can\s+)?(?:makak?a?\s?)?(?:connect|konek)\b", f"{_NET} down"),
    (r"(?:^|(?<=[,.;:!?\n]))\s*wala\s+gihapon\s*(?=$|[,.;:!?\n])", f" {_NET} down"),
    (r"\bmi\s+(?=hunong|undang|shutdown|off|down|crash|patay|guba)", "ni "),
    (rf"\b(?<=been )without\s+(?={_NET})", "no "),
    (rf"\bwa(?:ay)?\b(?=(?:\s+\w+){{0,2}}\s+{_NET})", "walay"),
    (rf"({_NET}\b[^,.;:!?\n]*?)(?<!\bo )(?<!\bor )(?<!\bkung )"
     r"\bwala(?:\s+(?:na|nay|gihapon|gyud|jud|po))*\s*(?=$|[,.;:!?\n])", r"\1 down "),
    (r"\b(?:tay|tayo|tayong|ta|miy)\b", "mi"),
    (r"\b(?:mga\s+)?(?:guests?(?<=s)|customers|visitors|clients|tenants|occupants|students)\b", "users"),
    (r"\bmga\s+(?:guest|bisita|customer|tawo|tao|staff|user|empleyado)\b", "users"))]
# "network printer", "wifi password", "internet explorer": that thing, not the internet.
_NET_THING = {"name", "drive", "folder", "switch", "port", "adapter", "adaptor", "settings",
              "explorer", "banking", "cafe", "card", "voucher", "vouchers", "code", "key", "pass",
              "ssid", "pin", "bill", "plan", "speed", "icon", "driver", "drivers", "error",
              "credentials", "needed", "required", "necessary", "access-point", "extender",
              "repeater", "camera", "cameras"}
_NET_DEVICE = ONE_DEVICE | {"phone", "cellphone", "cp", "iphone", "android", "ipad", "tv", "printer",
                            "desktop", "macbook", "mac", "notebook", "tab", "device", "gadget",
                            "camera", "scanner", "selpon", "cctv", "iptv", "dvr", "nvr", "biometrics", "lock"}
_NET_ONE = {"i", "i'm", "im", "i've", "me", "ako", "ko", "koy", "kog", "nako", "akong", "akoa", "aking",
            "akin", "my", "mine", "myself", "kong", "sakin", "nakong", "his", "her", "iyang", "niya",
            "niyang", "siya", "she", "he", "boss", "one", "usa", "isang", "isa", "single"}

_NET_OTHERS = {"even", "bisan", "pati", "others", "uban", "iba", "also", "too", "apil", "colleagues",
               "officemates", "kauban", "multiple", "several", "many", "daghan", "marami"}


def _name_the_internet(text: str) -> str:
    folded = fold(text)
    out = _NET_RE.sub(_NET, folded)
    if _NET not in out and not set(raw_tokens(out)) & (set(SYSTEMS) | PARTS | ONE_DEVICE):
        out = _CONNECTION_RE.sub(_NET, out)   # "no connection since 8 AM"
    for said, known in _NET_SAY if _NET in out else ():
        out = said.sub(known, out)
    return out


def _one_person_or_device(toks: list[str]) -> bool:
    """"akong laptop", "a guest", "room 305": not the whole site."""
    for i, w in enumerate(toks):
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        if w in _NET_ONE or w in _NET_DEVICE or w in {"room", "rm", "villa"} and nxt[:1].isdigit():
            return True
        if w in {"maka", "naka", "unable"} | CANNOT | PERSON_NOT - NO_ONE - {"none", "zero"} \
                and _NET in toks[i:] and not set(toks) & (US | {"users"}):
            return True                       # "dili maka connect sa wifi": only the writer
        if w in {"guest", "users"} and re.search(r"\b\d{3,4}\b", " ".join(toks[i + 1:i + 4])):
            return True                       # "guest sa 1102 walay wifi"
        if w in {"a", "another", "the"} and nxt in {"guest", "user", "colleague", "staff", "employee"}:
            return True
    return False


def internet_down(text: str, category: str | None = None) -> bool:
    """The internet or Wi-Fi is down, and nothing says it is only one person or one device."""
    if category in {"pc", "printer", "phone", "cctv"}:
        return False
    named = _name_the_internet(text)
    clauses = [toks for toks, _ in _clauses(named)]
    # "all staff", "bisan akong phone", "the others too": more than one person.
    shared = any(_everyone(toks) or set(toks) & _NET_OTHERS for toks in clauses)
    for toks in clauses:
        nexts = {b for a, b in zip(toks, toks[1:]) if a == _NET}
        if _NET in toks and toks[0] in CONDITIONS - SOMETIMES:
            return False                      # "pag walang internet, paano mag check in?"
        if nexts & (_NET_THING | PARTS | _NET_DEVICE) or not shared and _one_person_or_device(toks):
            return False
    return system_down(named, "network" if category == "network" else None) == "network"


def internet_trouble(text: str, category: str | None = None) -> bool:
    """Any internet or Wi-Fi fault, slow included; not a password, a how-to or a request."""
    clauses = [toks for toks, _ in _clauses(_name_the_internet(text))]
    words = {w for toks in clauses for w in toks}
    if category != "network" and _NET not in words or words & {"password", "pass", "pw", "voucher"}:
        return False
    weak = {"hina", "mahina", "weak", "luya", "intermittent", "choppy", "spotty"}
    return any(_troubled(w, TROUBLE | SLOW | ACTING_UP | STOPPED | LOST | weak) or w in NEGATED - {"way"}
               for w in words)


def _clauses(text: str) -> list[tuple[list[str], bool]]:
    """The text in clauses, each as (words, whether it ends in a question mark)."""
    out, at, folded = [], 0, fold(text)
    for m in list(_CLAUSE_RE.finditer(folded)) + [None]:
        part, mark = folded[at:m.start() if m else None], m.group() if m else ""
        toks = [_SPELLING.get(t, t) for t in (w.strip("-'") for w in raw_tokens(part)) if t]
        if toks:
            out.append((_every_device(toks), "?" in mark))
        at = m.end() if m else at
    return out


def about_system(text: str, category: str | None = None) -> bool:
    """OPERA or the POS comes up at all, or the internet or Wi-Fi has a fault.
    Answers that are not a P1 then end with "If everyone is affected, call MIS now", because
    staff will always find a wording the rules miss.
    Menu and price updates are requests, so they don't need it."""
    return category in ("opera", "pos") or category != "pos_menu" and any(
        w in SYSTEMS for w in raw_tokens(text)) or internet_trouble(text, category)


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
    picked = named = category if category in ("opera", "pos", "network") else None
    marked = _clauses(text)
    clauses = [toks for toks, _ in marked]
    for n, (toks, question) in enumerate(marked):
        found = _clause_down(toks) or _clause_unusable(toks)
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
