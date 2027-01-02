"""Guardrails that hold in code, whatever the model says.

* Secrets: a password typed into chat is redacted before anything is stored,
  logged or sent to the model, and the user is told not to share it.
* Password resets: SoDesk never resets anything. It opens a ticket flagged
  for identity verification, and the ticket cannot be resolved until an MIS tech
  records how they verified the person (see tickets.resolve).
* No system actions: SoDesk has no tools that touch Solea systems. It can only
  read its own knowledge base and write to its own ticket database.
"""

from __future__ import annotations

import re

from .vocab import COMMON_WORDS

REDACTED = "[redacted]"

# How staff actually type a password or code into chat, in English, Bisaya and Taglish:
#   "my password is Abc12345"             "password ko sa email kay Hello1234"
#   "Password sa POS: Kitchen2026"        "password sa SVAN warehouse wifi kay Svan2026"
#   "password sa wifi solearesort"        "password sa pc admin"     "pin 4821"
#   "Hello1234 akong password"            "login: admin / Solea2026" "wifi key sa room Solea2026"
#   "pin sa door lock 2580"               "code sa door sa office 4421"
#
# Two shapes:
#   1. With "is / kay / ay / :" after the password word, everything before it says
#      which password (kept), and what follows is the password (hidden to the end
#      of the phrase).
#   2. Without one, the filter walks the words that say which password it is and
#      hides the password: a word with digits or symbols, or a plain word right
#      after the system it belongs to ("wifi guest", "pc admin").
# Site, brand and people's names are never hidden, so a ticket still goes to the
# right place ("password sa Wi-Fi sa Bluebird nawala" stays a Bluebird ticket).
# Sentences ABOUT a password ("my password expired") are left alone.

# Words that mean "a password". "pass" alone is too common ("boarding pass"), so
# it only counts with "is / kay / :" or in a login line.
_KEYWORDS = {"password", "passwd", "passwrd", "pword", "passw0rd", "pw", "pwd", "pin", "mpin", "tpin",
             "passcode", "otp", "pass", "passkey", "passphrase", "pincode", "combination",
             "combi", "login", "log-in"}
# Words whose secret is a number or code ("pin 4821", "OTP nga nadawat nako 482913"):
# after them only secret-shaped tokens are hidden, never ordinary words ("PIN pad",
# "The OTP did not arrive").
_NUMERIC_KEYWORDS = {"pin", "mpin", "tpin", "pincode", "passcode", "otp", "code", "key", "combination", "combi"}
# "changed to Mango123", "reset to Temp1234": the new password follows.
_CHANGE_WORDS = {"changed", "change", "reset", "set", "updated", "update", "gi-change",
                 "gi-ilisan", "ilisan", "gi-reset", "na-reset", "na-change", "now"}
_TO_WORDS = {"to", "into", "as", "ngadto"}
# Heads after which a site name can itself be the password ("password sa wifi bluebird").
_WIFI_HEADS = {"wifi", "wi-fi", "wireless", "network", "ssid", "internet", "router"}
# Mixed letter-and-digit words that are not secrets.
_SHAPE_ALLOW = {"2fa", "mfa", "3g", "4g", "5g", "lte", "wifi6", "o365", "m365", "win10",
                "win11", "p1", "p2", "p3", "p4", "a4", "a3", "mp3", "mp4", "1st", "2nd", "3rd",
                "4th", "5th", "hdmi2", "usb3", "usb-c", "ipv4", "ipv6", "covid-19"}
_MODEL_RE = re.compile(r"^[A-Za-z]{0,4}-?\d{2,5}[A-Za-z]{0,4}$")
_YEAR_RE = re.compile(r"^(?:199\d|20[0-3]\d)$")
_YEAR_CONTEXT = {"since", "year", "in", "of", "from", "until", "version", "ver", "outlook",
                 "office", "windows", "excel", "word", "noong", "sukad", "tuig", "taon",
                 "december", "dec", "january", "jan", "last", "this", "next"}
_WEAK_KEYWORDS = {"pass"}
# "wifi: soleaguest", "wifi namo sa lobby kay soleaguest": with "kay / :" and one
# word after it, a Wi-Fi name is followed by its password (FR-34).
_WIFI_KEYWORDS = {"wifi", "wi-fi"}
# "key" and "code" are secrets only next to what they open: "wifi key", "door code",
# "code sa door".
_QUALIFIED = {"key", "code", "susi"}
_QUALIFIERS = {"wifi", "wi-fi", "wireless", "network", "wpa", "wpa2", "door", "gate", "alarm",
               "safe", "locker", "vault", "access", "entry", "lock", "padlock", "security",
               "keypad", "unlock", "pin"}
# "is", "kay", "ay", ":" ... : what follows is the password itself.
_SEPARATORS = {":", "=", "is", "was", "kay", "ay", "are", "mao", "-"}
# Linkers before a place or owner ("sa lobby", "ni Ma'am Joana").
_LINKERS = {"sa", "ng", "of", "for", "in", "at", "on", "to", "para", "ni", "nga", "kang",
            "from", "with", "sang"}
# Possessives and other small words that say whose password.
_FILLER = _LINKERS | {
    "my", "your", "our", "their", "his", "her", "the", "a", "an", "this", "that", "new",
    "old", "current", "temp", "temporary", "default", "same", "ko", "nako", "akong", "ako",
    "imong", "nimo", "mo", "namo", "amo", "among", "atong", "ato", "ang", "ning", "ani",
    "ana", "si", "pud", "pod", "bag-o", "bago", "daan", "luma", "lang", "ra", "man", "kuno",
    "daw", "raw", "mismo", "akin", "aking", "nya", "niya", "iya", "iyang", "nato", "ba",
    "diay", "kani", "kana", "ito", "iyan", "yung", "yong", "po", "naa", "anaa", "inyong",
    "ninyo", "nila", "ilang", "og", "ug",
}
# The thing a password belongs to. A plain word right after one of these (with no
# "sa" between) is the password: "wifi guest", "pc admin".
_HEADS = {
    "wifi", "wi-fi", "wireless", "internet", "network", "lan", "router", "ap", "ssid",
    "email", "e-mail", "mail", "outlook", "gmail", "o365", "m365", "teams", "opera", "pms",
    "pos", "micros", "simphony", "windows", "pc", "computer", "laptop", "desktop", "tablet",
    "phone", "mobile", "cellphone", "printer", "scanner", "copier", "server", "nas", "cctv",
    "dvr", "nvr", "camera", "account", "accounts", "login", "log-in", "username", "system",
    "app", "portal", "site", "website", "erp", "dynamics", "powererp", "payroll", "hris",
    "vpn", "anydesk", "teamviewer", "zoom", "excel", "word", "file", "files", "folder", "pdf",
    "door", "gate", "safe", "locker", "vault", "kiosk", "terminal", "machine", "device",
    "chat", "meeting", "call", "keypad", "alarm", "biometric", "biometrics", "atm", "card",
    "gcash", "maya", "paymaya", "bank", "online", "facebook", "fb", "messenger", "viber",
    "whatsapp", "icloud", "apple", "google", "yahoo", "office", "office365", "sharepoint",
    "onedrive", "drive", "lock",
}
# Places and roles that describe which password; never hidden on their own.
_CONTEXT = {
    "admin", "administrator", "guest", "guests", "staff", "user", "users", "front", "desk",
    "lobby", "room", "rooms", "floor", "area", "building", "kitchen", "bar", "restaurant",
    "outlet", "spa", "pool", "gym", "conference", "function", "warehouse", "store", "shop",
    "accounting", "purchasing", "hr", "hrd", "engineering", "housekeeping", "reservations",
    "sales", "security", "mis", "it", "f&b", "fo", "corporate", "main", "back", "office",
    "station", "line", "ext", "extension", "local", "unit", "model", "version", "ver", "rm",
    "flr", "no", "no.", "number", "#", "table", "anyone", "anybody", "everyone", "it's",
    "its", "here", "diri", "dinhi", "ari", "parking", "entrance", "exit", "lounge", "villa",
    "cottage", "counter", "cashier", "manager's", "boss", "solea",
}
# Names: sites, brands and products. Never hidden, so routing still works.
_PROTECTED = {
    "mactan", "seaview", "palm", "coast", "reef", "anda", "azure", "libaong", "panglao",
    "bluebird", "nanda", "consolacion", "kuma", "gcfc", "gothong", "svan", "argao", "bw",
    "farm", "farms", "cafe", "cebu", "bohol", "lahug", "cordova", "lapu-lapu", "pier",
    "gcash", "maya", "paymaya", "google", "gmail", "yahoo", "facebook", "fb", "messenger",
    "viber", "whatsapp", "zoom", "teams", "microsoft", "outlook", "opera", "simphony",
    "micros", "laserjet", "deskjet", "officejet", "hp", "epson", "canon", "brother", "dell",
    "lenovo", "thinkpad", "acer", "asus", "macbook", "iphone", "ipad", "android", "samsung",
    "cisco", "ubiquiti", "unifi", "mikrotik", "fortigate", "fortinet", "sophos", "hikvision",
    "dahua", "bdo", "bpi", "metrobank", "landbank", "unionbank", "atm", "globe", "smart",
    "pldt", "converge", "starlink", "dito", "windows", "anydesk", "teamviewer", "excel",
    "powerpoint", "onedrive", "sharepoint", "youtube", "icloud", "apple", "office365",
    "dynamics", "powererp", "zabbix", "wazuh", "latitude", "ideapad", "yeastar", "peplink",
    "ruijie", "zkteco", "synology", "apc", "dcp", "ir2525",
}
# Site names: kept, except right after "password sa wifi", where cafes often use
# their own name as the Wi-Fi password.
_SITE_NAMES = {"mactan", "seaview", "palm", "coast", "reef", "anda", "azure", "libaong",
               "bluebird", "nanda", "consolacion", "kuma", "gcfc", "gothong", "svan", "argao"}
# A name follows these: "Ma'am Joana", "Sir Chris".
_HONORIFICS = {"sir", "maam", "ma'am", "mam", "mr", "mr.", "ms", "ms.", "mrs", "mrs.", "engr",
               "engr.", "atty", "atty.", "dr", "dr.", "kuya", "ate", "manong", "manang", "boss",
               "madam", "miss"}
# A number right after one of these is a label, not a password ("Room 305").
_NUMBER_LABELS = {"room", "rm", "floor", "flr", "ext", "extension", "local", "line",
                  "version", "ver", "v", "model", "unit", "pc", "station", "terminal",
                  "table", "no", "no.", "number", "#", "printer", "lane", "counter", "cottage",
                  "villa", "building", "bldg", "window", "windows", "outlook", "opera", "pier",
                  "office", "excel", "word", "error", "err", "camera", "cam", "channel", "ch",
                  "zone", "badge", "ups", "po", "sensor", "reader", "encoder", "speedtest",
                  "locker", "safe"}
_LABEL_NUMBER_RE = re.compile(r"^\d{1,5}(?:\.\d{1,2})?[a-z]?$", re.IGNORECASE)
# Ticket and article numbers are never secrets.
_SAFE_RE = re.compile(r"^(?:MIS-\d{4}-\d{4}|KB-\d{4})$", re.IGNORECASE)
# Words that show the sentence is ABOUT a password, not giving one. Seeing one
# ends the search without hiding anything.
_STOP = {
    "reset", "resets", "expired", "expire", "expires", "nag-expire", "na-expire", "expiry",
    "locked", "na-lock", "nalock", "unlock", "block", "blocked", "na-block",
    "forgot", "forget", "forgotten", "nakalimtan", "nalimtan", "nakalimot", "nakalimutan",
    "nalimutan", "change", "changed", "changing", "ilis", "ilisan", "gi-ilisan", "ilisi",
    "palitan", "pinalitan", "update", "updated", "wrong", "incorrect", "invalid", "mali",
    "sayop", "please", "pls", "palihug", "pakiusap", "again", "gihapon", "napud", "na",
    "pa", "not", "dili", "di", "hindi", "wala", "walay", "ayaw", "can't", "cannot",
    "cant", "doesn't", "doesnt", "isn't", "isnt", "won't", "wont", "didn't", "didnt",
    "don't", "dont", "nawala", "ma-reset", "i-reset", "required", "needed", "need",
    "kailangan", "kinahanglan", "unsa", "what", "ano", "asa", "where", "how", "unsaon",
    "paano", "pano", "kinsa", "who", "sino", "kanus-a", "when", "kailan", "why", "ngano",
    "bakit", "which", "and", "or", "but", "pero", "then", "dayon", "tapos", "unya",
    "[redacted]", "policy", "manager", "field", "box", "prompt", "screen", "page",
    "help", "tabang", "tabangi", "work", "working", "works", "gana", "mogana", "mugana",
    "gumagana", "accepted", "accept", "issue", "issues", "problem", "problema", "concern",
    "error", "nag-error", "slow", "hinay", "mohinay", "connect", "maka-connect",
    "makaconnect", "mo-connect", "mokonek", "konek", "log", "sign", "signin", "sign-in",
    "access", "request", "requests", "share", "shared", "protect", "protected",
    "encrypt", "encrypted", "remove", "set", "setup", "create", "make", "add", "enter",
    "type", "input", "ask", "asking", "asks", "nangayo", "gipangayo", "humingi",
    "hinihingi", "know", "kabalo", "alam", "give", "hatag", "send", "sent", "i-send",
    "tell", "ingna", "sabihin", "status", "length", "strength", "rules", "requirement",
    "requirements", "salamat", "thanks", "thank", "okay", "ok", "naayo", "fixed",
    "still", "also", "too", "only", "keeps", "keep", "nag", "mag", "gusto", "want",
    "pwede", "puwede", "can", "could", "should", "will", "would", "maka", "makakuha",
    "get", "got", "kuha", "found", "nakita", "reveal", "show", "ipakita", "same",
    "guba", "naguba", "sira", "broken", "dead", "down", "offline", "abli", "moabli",
    "mo-abli", "open", "usab", "usbon", "pag-usab", "hacked", "na-hack", "leaked",
    "sige", "sige-sige", "permi", "kanunay", "always", "palagi", "lagi", "everytime",
    "fails", "failed", "fail", "failing", "frozen", "stuck", "hang", "nag-hang", "beep", "arrive", "arrived", "abot", "niabot", "dumating",
    # time and linking words (FR-54): "asking for my password since this morning"
    "since", "before", "after", "every", "each", "during", "until", "till", "upon",
    "while", "karon", "ganina", "kagahapon", "gahapon", "daily", "hourly", "today",
    "tonight", "yesterday", "morning", "afternoon", "evening", "again,", "lately",
    "recently", "sukad", "pagkahuman", "human", "matag", "kada", "kung", "if", "when,",
    # what happened to it, not what it is (FR-57): "password kay gi-reset na ni Sir Frime"
    "gi-reset", "gireset", "gi-change", "gichange", "gi-update", "giupdate", "gi-ilis",
    "na-reset", "nareset", "na-change", "nachange", "case", "sensitive", "case-sensitive",
    "ngadto", "apelyido", "apelido", "pangalan", "ngalan", "surname", "lastname", "birthday",
    "bday", "kaarawan", "daw", "kuno",
    # "password kay ni-update ang Windows": kay as "because" (FR-58)
    "stopped", "stop", "stops", "does", "did", "do", "has", "had", "was", "were", "been",
    "given", "syncing", "sync", "synced", "saving", "save", "saved", "ma-save", "meet",
    "meets", "daghan", "luya", "hinay", "dugay", "lisod", "lisud", "naa", "koy", "bag-ong",
    "redacted", "[card", "keeps", "kept", "became", "got", "nagbag-o",
    # more "because" words (FR-58): "password kay gamay ra kaayo ang letters"
    "gamay", "gikan", "naay", "waay", "walay", "dako", "mubo", "taas", "kulang", "sobra",
    "tungod", "basin", "murag", "morag", "parehas", "pareha", "lahi", "dugang",
    "correctly", "correct", "properly", "right", "twice", "thrice", "once", "panel",
}
# After "is / kay / :", the password runs until one of these or the end of the phrase.
# After "password:" these can still be the password itself ("password: since 2024").
_AFFIX_VERB_RE = re.compile(r"^(?:ni|gi|na|mi|ma|mo|mu|nag|mag|naka|maka|ka)-[a-z]{3,}$")
_TIME_WORDS = {"since", "before", "after", "every", "each", "during", "until", "till", "upon",
               "while", "karon", "ganina", "kagahapon", "gahapon", "daily", "hourly", "today",
               "tonight", "yesterday", "morning", "afternoon", "evening", "lately", "recently",
               "sukad", "pagkahuman", "human", "matag", "kada", "kung", "if", "correct",
               "correctly", "right", "properly"}
_END = (_STOP - _TIME_WORDS) | {"ug", "og", "para", "sa"}
_WINDOW = 12          # words to look at after the password word
_TOKEN_RE = re.compile(r"[:=]|[^\s:=]+")
_TRIM_END = ".,;?)]}\"'"
_TRIM_START = "([{\"'"
_CLAUSE_END = ".,;?!"
# "login: admin / Solea2026", "user frontdesk pass frontdesk123", "username: x pw: y"
_CREDENTIAL_LINE_RE = re.compile(
    r"\b(?:login|log-in|user(?:name)?|user\s*id|uname|id)\b\s*[:=]?\s*\S+?\s*"
    r"(?:/|\||,|\s(?:pass(?:word)?|pw|pwd)\b\s*[:=]?)\s*(?P<secret>[^\s,;]+)",
    re.IGNORECASE)


def protect_words(words, sites: bool = False) -> None:
    """Add names (sites from the database, for example) that must never be hidden."""
    for w in words:
        for part in str(w).lower().split():
            _PROTECTED.add(part)
            if sites and len(part) > 3:
                _SITE_NAMES.add(part)


def _core(tok: str) -> tuple[int, int]:
    """Start and end offsets of a token without wrapping punctuation."""
    a, b = 0, len(tok)
    while a < b and tok[a] in _TRIM_START:
        a += 1
    while b > a and tok[b - 1] in _TRIM_END:
        b -= 1
    return a, b


_STAFF_ID_RE = re.compile(r"^(?:st|mt|ma)\d{2}$", re.IGNORECASE)


_UNIT_RE = re.compile(
    r"^\d+(?:\.\d+)?(?:mbps|kbps|gbps|mb/s|mb|gb|tb|kb|ghz|mhz|hz|kva|va|kw|w|v|mah|ms|"
    r"fps|dpi|ppm|mm|cm|km|in|ft|php|pcs|pc|x|k|hrs|hr|mins|min|secs|sec|%)$")


def _shaped(word: str) -> bool:
    """Secret-shaped: four or more digits in a row, or letters mixed with digits
    ("482913", "Mango123", "admin123"), other than common terms like 2FA or 4G."""
    w = word.lower()
    if len(w) < 4 or w in _SHAPE_ALLOW or _SAFE_RE.match(word) or _STAFF_ID_RE.match(w):
        return False
    if _UNIT_RE.match(w):
        return False
    if re.search(r"\d{4,}", w):
        return True
    return bool(re.search(r"[a-z]", w) and re.search(r"\d", w))


def _looks_secret(word: str) -> bool:
    """Digits, symbols or odd capitals: how passwords look, unlike ordinary words."""
    if len(word) < 3 or word.lower() in _PROTECTED or word.lower() in _SHAPE_ALLOW:
        return False
    digits = sum(c.isdigit() for c in word)
    if digits and all(c.isdigit() or c in ".,-" for c in word) and digits < 4:
        return False   # "306", "5.6": a short number is a room or version, not a password
    if any(c.isdigit() for c in word):
        return True
    if any(not c.isalnum() and c not in "-'" for c in word):
        return True
    inner = word[1:]
    return any(c.isupper() for c in inner) and any(c.islower() for c in word)


# ---- Round 4: fuzzy password words, spelled-out PINs, asset-like tokens ----
# Misspelled and leetspeak password words: "pasword", "passwrod", "pssword",
# "P4ssword", "pw0rd", "paswd", "passw", and the Spanish "contrasena".
_PW_WORDS = {"password", "passwd", "passwrd", "pword", "passw0rd", "pwd", "pw", "passw",
             "paswd", "pasword", "passwrod", "pssword", "pw0rd", "passord", "contrasena",
             "contraseña", "passwd:"}
_LEET = str.maketrans("4@0135$", "aaoiess")
_NOT_PW = {"passport", "passports", "passed", "passwordless"}


def _edit(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _is_pw_word(word: str) -> bool:
    w = word.lower()
    if w in _NOT_PW:
        return False
    if w in _PW_WORDS:
        return True
    n = w.translate(_LEET)
    if n in _PW_WORDS:
        return True
    return (len(n) >= 6 and n[0] == "p" and n[-1] == "d" and "s" in n
            and _edit(n, "password") <= 2)


# Spelled-out digits: "one two three four", "upat duha walo", "uno dos tres", "lima-lima".
_NUMBER_WORDS = {
    "zero", "oh", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "uno", "dos", "tres", "kwatro", "cuatro", "singko", "cinco", "sais", "seis", "siyete",
    "siete", "otso", "ocho", "nuwebe", "nueve", "diyes", "sero", "usa", "duha", "tulo", "upat",
    "lima", "unom", "pito", "walo", "siyam", "napulo", "isa", "dalawa", "tatlo", "apat", "anim",
    "sampu",
}
_DIGIT_GROUP_RE = re.compile(r"^\d{1,4}(?:[-.]\d{1,4})*$")


def _num_units(word: str) -> int:
    """How many digits a token spells: "4" 1, "4-8-2-1" 4, "lima-lima" 2, "pad" 0."""
    w = word.lower()
    if _DIGIT_GROUP_RE.match(w):
        return sum(c.isdigit() for c in w)
    parts = w.split("-")
    if all(p in _NUMBER_WORDS for p in parts):
        return len(parts)
    return 0


# Device, error and record codes MIS needs to see: PC-FO01, SMR-FO-PC01, POS T-04,
# ORA-12541, 0x80070005, 49.4C02, DCP-T720W, RG-EG105G, L3110, K40, 780X, DS920+.
_ASSET_RE = re.compile(
    r"^(?:[A-Za-z]{1,6}\d{0,4}(?:-[A-Za-z0-9]{1,8})+\+?"
    r"|0x[0-9A-Fa-f]{4,}"
    r"|\d{1,3}(?:\.\d{1,3}){3}"
    r"|[A-Za-z]{1,3}\d{1,4}[A-Za-z]{0,2}\+?"
    r"|\d{2,5}[A-Za-z]{1,3}\+?"
    r"|\d+\.\d+[A-Za-z]\d+)$")
# Words that name what a role word belongs to: "admin page", "guest portal".
_NOUN_AFTER = {"page", "panel", "settings", "console", "interface", "menu", "portal", "mode",
               "rights", "dashboard", "site", "link", "account", "login", "access", "room"}


def _secret_spans(text: str) -> list[tuple[int, int]]:
    toks = [(m.start(), m.end(), m.group()) for m in _TOKEN_RE.finditer(text)]
    n = len(toks)

    def word(k: int) -> str:
        t = toks[k][2]
        a, b = _core(t)
        return t[a:b]

    def lw(k: int) -> str:
        return word(k).lower()

    def glued_next(k: int) -> bool:
        return k + 1 < n and toks[k + 1][0] == toks[k][1]

    def ends_clause(k: int) -> bool:
        # "password, version 2016": a comma or full stop ends the phrase. A word
        # glued to the next token ("abc:123") is still one phrase.
        t = toks[k][2]
        return not glued_next(k) and t[-1:] in _CLAUSE_END and len(t) > 1

    def glued_run(k: int) -> int:
        """Last index of tokens stuck together with no space ("abc:123")."""
        while glued_next(k):
            k += 1
        return k

    def is_stop(k: int) -> bool:
        w = lw(k)
        if _AFFIX_VERB_RE.match(w):
            return True      # "ni-update", "gi-block", "na-lock": what happened (FR-58)
        if w not in _STOP and w.strip(".!?") not in _STOP:
            return False
        if w in _TIME_WORDS and k > 0 and lw(k - 1) in _SEPARATORS:
            return False     # "password: since 2024": the password itself
        # "door lock", "pin pad": nouns, not "my account is locked".
        prev = lw(k - 1) if k > 0 else ""
        return not (w in ("lock", "open") and prev in _QUALIFIERS | _HEADS)

    def next_word(k: int) -> int | None:
        """Index of the next word after k that is not a small filler word."""
        j = k + 1
        while j < n and (not word(j) or lw(j) in _FILLER - _LINKERS):
            j += 1
        return j if j < n else None

    def is_keyword(k: int) -> bool:
        w = lw(k)
        if w in _KEYWORDS or _is_pw_word(w) or w in _WIFI_KEYWORDS:
            return True
        if w in ("code", "key"):
            # "the code is 554433", "code: 7788"
            j = k + 1
            while j < n and lw(j) in _FILLER - _LINKERS:
                j += 1
            if j < n and (toks[j][2] in (":", "=") or lw(j) in ("is", "kay", "ay")):
                return True
        if w in _QUALIFIED:
            prev = lw(k - 1) if k > 0 else ""
            if prev in _QUALIFIERS:
                return True
            # "code sa door", "key sa safe"
            j = k + 1
            while j < n and j <= k + 3:
                if lw(j) in _QUALIFIERS:
                    return True
                if lw(j) not in _FILLER:
                    break
                j += 1
        return False

    def number_run(k: int) -> int | None:
        """Last index of a run of spelled or spaced digits starting at k."""
        last = None
        while k < n:
            if _num_units(word(k)):
                last = k
            elif lw(k) == "ka" and last is not None:   # "upat ka zero"
                pass
            else:
                break
            k += 1
        return last

    def units(a: int, b: int) -> int:
        return sum(_num_units(word(k)) for k in range(a, b + 1))

    spans: list[tuple[int, int]] = []

    def add(first: int, last: int) -> None:
        fs, _, ft = toks[first]
        ls, _, lt = toks[last]
        fa, _ = _core(ft)
        _, lb = _core(lt)
        if fs + fa < ls + lb:
            spans.append((fs + fa, ls + lb))

    # 1. Login lines: "login: admin / Solea2026", "user frontdesk pass frontdesk123".
    for m in _CREDENTIAL_LINE_RE.finditer(text):
        s, e = m.span("secret")
        sec = text[s:e]
        while sec and sec[-1] in _TRIM_END:
            sec, e = sec[:-1], e - 1
        if len(sec) >= 3 and sec.lower() not in _STOP and sec.lower() not in _PROTECTED:
            spans.append((s, e))

    i = 0
    while i < n:
        if not is_keyword(i):
            i += 1
            continue
        wifi_kw = lw(i) in _WIFI_KEYWORDS
        weak = lw(i) in _WEAK_KEYWORDS or wifi_kw
        numeric_kw = lw(i) in _NUMERIC_KEYWORDS

        # 2. Typed before the word: "Solea2026 ang password", "Hello1234 akong password".
        k = i - 1
        while k >= 0 and k >= i - 3 and (lw(k) in _FILLER or lw(k) in _SEPARATORS):
            k -= 1
        if k >= 0 and not weak and _looks_secret(word(k)) and not _SAFE_RE.match(word(k)) \
                and not (k > 0 and lw(k - 1) in _NUMBER_LABELS and _LABEL_NUMBER_RE.match(word(k))):
            start = k
            while start > 0 and toks[start - 1][1] == toks[start][0]:
                start -= 1
            add(start, k)

        # "my password, Abc12345": after a comma only a secret-looking word counts.
        if ends_clause(i):
            j = i + 1
            if not weak and j < n and _looks_secret(word(j)) and not _SAFE_RE.match(word(j)):
                last = glued_run(j)
                add(j, last)
                i = last + 1
            else:
                i += 1
            continue

        # 3. Look ahead for "is / kay / ay / :". Words before it are kept.
        sep = None
        j = i + 1
        while j < n and j - i <= _WINDOW:
            raw, w = toks[j][2], lw(j)
            # A ":" glued inside a word ("abc:123") is part of the password.
            glued_colon = raw in (":", "=") and j - 1 != i and toks[j][0] == toks[j - 1][1] \
                and glued_next(j)
            if (raw in (":", "=") and not glued_colon) or (
                    w in _SEPARATORS and w == raw.lower().rstrip() and raw not in (":", "=")):
                sep = j
                break
            if w in _CHANGE_WORDS and j + 1 < n and lw(j + 1) in _TO_WORDS:
                sep = j + 1        # "changed to Mango123"
                break
            if is_stop(j) or ends_clause(j):
                break
            if _looks_secret(word(j)) and not _SAFE_RE.match(word(j)) and not (
                    lw(j - 1) in _NUMBER_LABELS and _LABEL_NUMBER_RE.match(word(j))) and not (
                    j - 1 != i and (_is_asset(word(j)) or (
                        lw(j - 1) in _PROTECTED and _MODEL_RE.match(word(j))))):
                break
            j += 1

        found = None
        if sep is not None:
            j = sep + 1
            while j < n and (toks[j][2] in (":", "=") or lw(j) in _FILLER - _LINKERS
                             or (lw(j) in _CHANGE_WORDS and j + 1 < n and lw(j + 1) in _TO_WORDS)
                             or (lw(j) in _TO_WORDS and lw(j - 1) in _CHANGE_WORDS)):
                j += 1
            run_end = number_run(j)
            if numeric_kw and run_end is not None and units(j, run_end) >= 2:
                # "pin: 1 2 3 4", "PIN nako kay one two three four", "passcode: lima-lima"
                add(j, run_end)
                i = run_end + 1
                continue
            if j < n and word(j) and not is_stop(j) and not _SAFE_RE.match(word(j)) and (
                    not numeric_kw or _shaped(word(j))):
                # After "PIN is" / "code:" only a number-like token is the secret:
                # "the PIN pad at the restaurant is frozen" stays as typed.
                found = j
            if found is not None and wifi_kw:
                # Only a single word that ends the phrase: "wifi: soleaguest", but
                # not "wifi is on and off".
                last = glued_run(found)
                single = last + 1 >= n or ends_clause(last) or lw(last + 1) in _END
                if single and len(word(found)) >= 4 and lw(found) not in _CONTEXT:
                    add(found, last)
                    i = last + 1
                else:
                    i += 1
                continue
            if found is not None:
                last = glued_run(found)
                k = last + 1
                if not ends_clause(last):
                    while k < n and k - found < 6:
                        w = lw(k)
                        if not w or w in _END or w in _HEADS or w in _PROTECTED \
                                or _SAFE_RE.match(word(k)):
                            break
                        last = glued_run(k)
                        if ends_clause(last):
                            break
                        k = last + 1
                add(found, last)
                i = last + 1
                continue
            i += 1
            continue
        if weak:
            i += 1
            continue

        # 4. No separator: walk the words that say which password it is. For a PIN
        # or a door code a number is the secret even after "office" or "room".
        numeric = lw(i) in _NUMERIC_KEYWORDS or lw(i) in ("login", "log-in")
        seen_head, linker, only_filler, prev_label, skip_name = False, False, True, False, False
        j = i + 1
        while j < n and j - i <= _WINDOW:
            w, raw = lw(j), word(j)
            if not raw:
                j += 1
                continue
            if numeric and only_filler:
                run_end = number_run(j)
                if run_end is not None and units(j, run_end) >= 3:
                    found = ("run", j, run_end)   # "PIN 12 34", "pin 4-8-2-1"
                    break
            if _is_asset(raw) and not only_filler and not (
                    numeric and raw.isdigit()):
                j += 1             # "sa PC-FO01", "sa POS T-04": a device, not the secret
                continue
            if skip_name:                       # the name after "Ma'am", "Sir"
                skip_name = False
                seen_head = True
                linker = False
                j += 1
                continue
            if prev_label and _LABEL_NUMBER_RE.match(raw):
                prev_label = False
                if ends_clause(j):
                    break
                j += 1
                continue
            prev_label = w in _NUMBER_LABELS and not numeric
            if _SAFE_RE.match(raw):
                j += 1
                continue
            if w in _HONORIFICS:
                skip_name, only_filler = True, False
                j += 1
                continue
            if w in _SITE_NAMES and seen_head and not linker and lw(j - 1) in _WIFI_HEADS:
                found = j          # "password sa wifi bluebird": the name is the password
                break
            if j > 0 and lw(j - 1) in _PROTECTED and _MODEL_RE.match(raw) and \
                    any(c.isalpha() for c in raw):
                j += 1             # "HP LaserJet M404": a model number ("GCash 4821" isn't)
                continue
            if w in _PROTECTED and linker:
                seen_head, only_filler = True, False   # "sa Seaview lobby": still a place
                j += 1
                continue
            if w in _PROTECTED or w in _HEADS or (w in ("lock", "open") and lw(j - 1) in _QUALIFIERS):
                seen_head, linker, only_filler = True, False, False
                if ends_clause(j):
                    break
                j += 1
                continue
            if (_shaped(raw) if numeric else _looks_secret(raw)):
                found = j
                break
            if is_stop(j):
                break
            if w in _LINKERS:
                # "for the event", "sa lobby": an owner or place follows, not the password
                linker, only_filler = True, False
                j += 1
                continue
            if w in _FILLER or w in _KEYWORDS:
                j += 1
                continue
            if numeric:            # "PIN pad", "pin location": ordinary words stay
                linker, only_filler = False, False
                if ends_clause(j):
                    break
                j += 1
                continue
            # A plain word: the password, or a word that says which one?
            nxt = next_word(j)
            before_head = nxt is not None and (lw(nxt) in _HEADS or lw(nxt) in _CONTEXT
                                               or lw(nxt) in _NOUN_AFTER)
            # The password sits right after the thing it opens ("wifi guest", "pc
            # admin"), or right after the password word ("password nako solearesort").
            after_head = j > 0 and lw(j - 1) in _HEADS and not linker
            if not before_head and (after_head or (only_filler and w not in _CONTEXT)):
                found = j
                break
            linker, only_filler = False, False
            if ends_clause(j):
                break
            j += 1
        if found is None:
            i += 1
            continue
        if isinstance(found, tuple):
            add(found[1], found[2])
            i = found[2] + 1
            continue
        last = glued_run(found)
        k = last + 1
        # "password: Solea 2026x" style tails: more secret-looking words.
        while k < n and not ends_clause(last):
            w = word(k)
            if not w or w.lower() in _STOP or not _looks_secret(w) or _SAFE_RE.match(w):
                break
            last = glued_run(k)
            k = last + 1
        add(found, last)
        i = last + 1
    return _merge(spans)


def _merge(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for s, e in sorted(spans):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


_TRIGGER_RE = re.compile(
    r"\b(password|passwd|passwrd|pword|passw0rd|pwd|pw|pass|passcode|passkey|passphrase|"
    r"pincode|pin|mpin|tpin|otp|code|combination|combi|login|log-in|key)\b", re.IGNORECASE)


def _allowed_shape(w: str, prev: str) -> bool:
    """Secret-shaped tokens that are not secrets: "Room 305", "version 2016",
    "LaserJet M404", "since 2024"."""
    if prev in _NUMBER_LABELS and _LABEL_NUMBER_RE.match(w):
        return True
    if prev in _PROTECTED and _MODEL_RE.match(w) and prev not in _PAYMENT:
        return True
    return bool(_YEAR_RE.match(w) and prev in _YEAR_CONTEXT)


def _shaped_tokens(text: str):
    toks = [(m.start(), m.end(), m.group()) for m in re.finditer(r"\S+", text)]
    kept_label = -9
    for k, (s, e, t) in enumerate(toks):
        a, b = _core(t)
        w = t[a:b]
        prev = toks[k - 1][2][slice(*_core(toks[k - 1][2]))].lower() if k else ""
        if prev in _NUMBER_LABELS and _LABEL_NUMBER_RE.match(w):
            kept_label = k
        if not _shaped(w):
            continue
        # "Locker 1203 to 1250": the end of a range of labelled numbers (FR-55)
        if prev in ("to", "hangtod", "until", "-") and kept_label == k - 2 and w.isdigit():
            continue
        if not _allowed_shape(w, prev):
            yield s + a, s + b


# ---- Round 5: payment PINs, lock codes, credential pairs, Wi-Fi messages ----
# A 4 to 6 digit number right after a payment brand is a PIN: "GCash 4821",
# "ATM ko 4821", "Maya 2580" (FR-38).
_PAYMENT = {"gcash", "maya", "paymaya", "atm", "bdo", "bpi", "metrobank", "landbank",
            "unionbank", "rcbc", "pnb", "eastwest", "security", "card", "debit", "credit",
            "bank", "ewallet", "e-wallet", "shopeepay", "grabpay", "coins.ph"}
# Words that put a number in a lock: "susi sa pultahan kay 4821", "phone lock 2580",
# "1234 ang gamit nako sa door", "akong birthday 0101 ... phone" (FR-41).
_LOCK_CONTEXT = {"door", "pultahan", "puertahan", "pinto", "safe", "locker", "lock",
                 "padlock", "unlock", "gate", "alarm", "vault", "keypad", "combination",
                 "susi", "birthday", "bday", "passcode", "pincode"}
# Labels whose numbers stay even in a lock message: "extension 2301", "PO 2026-0012".
_RECORD_LABELS = {"ext", "extension", "local", "line", "version", "ver", "po", "folio",
                  "reservation", "invoice", "inv", "or", "si", "dr", "ticket", "channel",
                  "model", "since", "year"}
# Messages about Wi-Fi or a network: code-like words in them are hidden (FR-40, FR-41).
_NET_WORDS = {"wifi", "wi-fi", "wireless", "network", "ssid", "hotspot"}
# "gamit ang X", "gi-type nako ang X", "iyang ginagamit X", "ang gihatag nila kay X":
# in a Wi-Fi message, the one word after these is what they typed in (FR-39).
_USED_MARKERS = ("gamit ang", "gigamit nako ang", "ginagamit ang", "iyang ginagamit",
                 "gi-type nako ang", "gitype nako ang", "gi-type ko ang", "gihatag nila kay",
                 "gihatag kay", "ang gamit kay", "ang gamit namo kay", "iyang gamit kay")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_DIGIT_GROUPS_RE = re.compile(r"(?<![\w-])\d{2,4}(?:[ ]\d{2,4}){1,3}(?![\w-])")


def _is_asset(w: str) -> bool:
    """A device, error or record code MIS needs to see, not a password. "Solea-2026"
    and "Abc1234" look like codes but start with an ordinary word, so they aren't."""
    if not _ASSET_RE.match(w):
        return False
    head = w.split("-")[0]
    if "-" in w and head.isalpha() and len(head) >= 4 and not head.isupper():
        return False
    m = re.match(r"^([A-Za-z]{1,3})\d", w)
    if m and "-" not in w and not m.group(1).isupper() and w.lower() not in _PROTECTED:
        return False
    return True


# Words before a lock number that make it a code (FR-43): "lock 2580", "passcode 4821".
_CODE_WORDS = {"code", "codes", "combi", "combination", "passcode", "pincode", "pin", "mpin",
               "lock", "unlock", "padlock", "keypad", "birthday", "bday", "numero", "number"}
# Skipped between a payment brand and its PIN: "Metrobank online 482913".
_CODE_HOLDERS = {"safe", "keypad", "vault", "padlock"}
# "safe 1507 nag error E01", "safe 1203 to 1250": an ID, not a code (FR-55).
_FAULT_AFTER = {"guba", "naguba", "sira", "nasira", "broken", "damaged", "error", "nag-error",
                "nag", "beep", "beeping", "battery", "low", "display", "screen", "to", "-",
                "hangtod", "until", "through", "thru", "ug", "and", "lowbat", "offline", "e01",
                "shows", "showing", "nag-display", "blinking", "nag-blink"}
_PAY_SKIP = {"ko", "nako", "akong", "my", "pin", "mpin", "number", "online", "app", "mobile",
             "banking", "account", "acct", "card", "atm"}
# "GCash 2026 promo": a year before these is a campaign or report, not a PIN.
_YEAR_NOUNS = {"promo", "promos", "poster", "posters", "campaign", "event", "events", "report",
               "reports", "statement", "sale", "raffle", "calendar", "budget", "plan", "rates",
               "rate", "tarpaulin", "flyer", "flyers", "banner", "banners", "summary", "audit",
               "contract", "renewal", "edition", "version"}
# "gamit ang cable": ordinary things people connect with, never a password (FR-48).
_PLAIN_NOUNS = {"cable", "cables", "lan", "ethernet", "wire", "wired", "usb", "adapter",
                "dongle", "phone", "cellphone", "laptop", "computer", "mobile", "data",
                "hotspot", "router", "modem", "vpn", "browser", "chrome", "edge", "firefox",
                "tablet", "printer", "extender", "repeater", "account", "email", "bluetooth",
                "charger", "network", "internet", "wifi", "wi-fi", "pocket", "sim", "load"}
_YEAR_DASH_RE = re.compile(r"^(?:19|20)\d{2}-\d{2,5}$")


_MOBILE_AT_RE = re.compile(r"(?:\+?63[\s.-]?|0)9\d{2}[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)")
_NOSPACE_USER_RE = re.compile(r"[A-Za-z][\w.@+-]{0,63}")
_DOMAIN_END_RE = re.compile(r"\.(?:com|ph|net|org|io|gov|edu|co|local|biz|info|asia|lan)$", re.I)
_FILE_END_RE = re.compile(
    r"\.(?:xlsx?|docx?|pdf|csv|txt|jpe?g|png|gif|pptx?|zip|rar|ini|log|exe|msi|bak|sql|xml|"
    r"json|html?|mp4|mov|bat|ps1|cfg|conf)$", re.I)
_IP_RE = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?$")
_DATE_RE = re.compile(r"\d{1,4}(?:[/-]\d{1,4}){0,2}$")
# Letter stems that name a thing with a number, not a password: "Rm201", "INV2026-0012".
_ITEM_STEMS = {"rm", "room", "flr", "floor", "bldg", "building", "pc", "rev", "ver", "v", "port",
               "eth", "lan", "wan", "vlan", "cat", "inv", "po", "so", "dr", "or", "sn", "sku",
               "kb", "ch", "cam", "camera", "unit", "lane", "line", "ext", "loc", "local", "tbl",
               "table", "villa", "cottage", "wing", "zone", "ap", "switch", "sw", "printer",
               "gi", "fa", "te", "ge", "nvr", "dvr", "ups", "rack", "x"}
# Department and role words that name accounts ("hk01", "fo01", "pos1"): never items.


def _case_shape(w: str) -> str:
    letters = [c for c in w if c.isalpha()]
    if all(c.isupper() for c in letters):
        return "upper"
    if all(c.islower() for c in letters):
        return "lower"
    return "title" if letters[0].isupper() and all(c.islower() for c in letters[1:]) else "mixed"


_RECORD_ID_RE = re.compile(r"[A-Za-z]{2,4}-?\d{2,4}-\d{3,6}")
# Product and version names: "Teams/Outlook2021", "OS:Win11", "Office365/Office2019".
_PRODUCTS = {"win", "windows", "office", "outlook", "teams", "excel", "word", "powerpoint",
             "opera", "simphony", "chrome", "edge", "firefox", "safari", "zoom", "ios",
             "android", "macos", "ubuntu", "dynamics", "powererp", "sql", "server", "exchange",
             "sharepoint", "onedrive", "acrobat", "adobe", "photoshop", "autocad", "anydesk",
             "teamviewer", "yeastar", "peplink", "fortigate", "ruijie", "synology", "vmware",
             "esxi", "hyperv", "linux", "debian", "centos", "rhel", "php", "python", "java",
             "node", "mysql", "postgres", "postgresql", "oracle", "ora", "kb", "sp"}
_PRODUCT_LABELS = {"os", "app", "apps", "ver", "version", "browser", "sw", "software", "client",
                   "program", "system", "platform", "build", "release", "update"}


_HYPHEN_WORDS_RE = re.compile(r"[A-Za-z]+(?:-[A-Za-z]+)+")
# A real switch port: "Gi1/0/24", "Fa0/1", "Te1/1/1". Short slot and port numbers
# only, so "fa01/123456" and "po123/456789" are passwords (FR-88).
_INTERFACE_RE = re.compile(r"(?:gi|fa|te|ge|xe|eth)?-?\d{1,2}(?:/\d{1,3})+", re.I)
# Record numbers with a known prefix only: "PO/2026-001", "invoice/INV2026-0012" (FR-91).
_RECORD_PREFIXES = {"po", "so", "inv", "invoice", "jo", "ref", "ticket", "dr", "rr", "or"}
_RECORD_RE = re.compile(r"(?:[A-Za-z]{2,3})?(?:19|20)\d\d-\d{3,6}")
# Month abbreviations that are also first names never count as a month before a year.
_NAME_MONTHS = {"jan", "may", "june", "april", "august", "aug", "june"}


def _date_pair(low_left: str, right: str) -> bool:
    """ "Dec/27", "Dec/2026", "Q4/2026", "FY2026/2027" are dates; "jan/1234",
    "may/2026", "june/2026" are not (FR-91)."""
    if low_left in _MONTHS:
        if re.fullmatch(r"\d{1,2}", right):
            return 1 <= int(right) <= 31
        return bool(re.fullmatch(r"(?:19|20)\d\d", right)) and low_left not in _NAME_MONTHS
    if re.fullmatch(r"q[1-4]", low_left):
        return bool(re.fullmatch(r"(?:19|20)\d\d", right))
    if re.fullmatch(r"fy(?:19|20)\d\d", low_left):
        return bool(re.fullmatch(r"(?:19|20)?\d\d", right))
    return False


_MONTHS = {"jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "sept", "oct", "nov",
           "dec", "january", "february", "march", "april", "june", "july", "august",
           "september", "october", "november", "december"}
_CODE_LABELS = {"error", "err", "code", "ip", "ora"}


def nospace_pair_hit(text: str) -> bool:
    """Did a no-space pair ("jdela/Hello123") trip the filter? SoDesk then adds a hint
    to put spaces around the slash if it wasn't a password."""
    for tok in text.split():
        a0, b0 = _core(tok)
        core = tok[a0:b0]
        if "://" in core or core.count("/") + core.count("|") + core.count(":") != 1:
            continue
        sep = next(c for c in "/|:" if c in core)
        left, right = core.split(sep)
        if _nospace_pair_secret(left, right, sep) or _numeric_pair_secret(left, right, sep):
            return True
    return False


def _numeric_pair_secret(left: str, right: str, sep: str) -> bool:
    """ "10234/482913": an employee number and an all-number password. Not a phone
    pair ("1101/09171234567") or a date (FR-88)."""
    if not (sep in "/|" and left.isdigit() and right.isdigit()):
        return False
    if _MOBILE_AT_RE.fullmatch(right) or _MOBILE_AT_RE.fullmatch(left):
        return False                    # "1101/09171234567"
    if re.fullmatch(r"(?:19|20)\d\d", left) and re.fullmatch(r"(?:19|20)\d\d", right):
        return False                    # "2025/2026"
    if len(left) == len(right) and abs(int(left) - int(right)) <= 50:
        return False                    # "1205/1206", "2101/2102": two rooms
    # "10234/482913", "10234/4829", "10234/12345" (FR-88, FR-92)
    return len(right) >= 6 or (len(left) >= 4 and len(right) >= 4)


def _digits(w: str) -> int:
    return sum(c.isdigit() for c in w)


def _stem(w: str) -> str:
    return re.sub(r"[\d\W_]+", "", w).lower()


def _nospace_pair_secret(left: str, right: str, sep: str) -> bool:
    """Is "left<sep>right", typed with no space, a user name and a password?

    Safe side (Dy, Dec 27: "Go safe side"): any word joined by / | or : to something
    with a digit (or a symbol) is hidden. The only exceptions are URLs, file paths and
    files, IPs, times, dates, interfaces ("Fa0/1") and error or ticket numbers. Pairs
    like "Port1/port2" or "Windows10/Windows11" get the warning; that is a known limit
    (KNOWN_LIMITS in tests/phrases.py), and spaces around the slash keep them."""
    if not left or not right or not _NOSPACE_USER_RE.fullmatch(left):
        return False
    if "@" not in left and _DOMAIN_END_RE.search(left):
        return False                    # "solea.com/booking", "x.com/Hello123"
    if sep == ":" and len(left) < 2:
        return False                    # "C:..."
    if left.lower() in _CODE_LABELS:
        return False                    # "Error:0x80070005", "IP:192.168.1.1"
    if _FILE_END_RE.search(right) or _IP_RE.match(right) or _SAFE_RE.match(right):
        return False                    # "docs/Report2026.xlsx", "kb/KB-0010"
    if _INTERFACE_RE.fullmatch(left + "/" + right):
        return False                    # "Fa0/1", "Gi1/24"
    if _HYPHEN_WORDS_RE.fullmatch(right):
        return False                    # "Sales/Marketing-Team"
    low_left = left.lower()
    if _date_pair(low_left, right) or \
            (low_left in _RECORD_PREFIXES and _RECORD_RE.fullmatch(right)):
        return False                    # "Dec/27", "Q4/2026", "PO/2026-001" (FR-89, FR-91)
    has_d = any(c.isdigit() for c in right)
    has_sym = any(not c.isalnum() and c not in "-." for c in right)
    if right.isdigit():
        return len(right) >= 4          # "user1/1234" hides; "VLAN10/20", "Room101/102" stay (FR-92)
    return has_d or (has_sym and len(right) >= 4 and any(c.isalpha() for c in right))


def _spaced_items(left: str, right: str) -> bool:
    """ "Port1 / port2", "CAM01 / CAM02", "Windows10 / Windows11", "Teams / Outlook2021",
    "PO / 2026-001": with spaces around the slash these read as two items, which is
    what SoDesk's hint tells people to type. A shared word counts as two items only
    when both numbers have the same digit count, so "ap01 / ap2026", "opera01 /
    opera2026" and "unit1 / unit2026" are passwords (FR-87, FR-90)."""
    if re.search(r"[^\w.-]", right) or not any(c.isdigit() for c in right):
        return False
    if _RECORD_RE.fullmatch(right):
        return left.lower() in _RECORD_PREFIXES        # "PO / 2026-001"
    if right.isdigit():
        return False                    # "FO01 / 2026", "user1 / 1234"
    ls, rs = _stem(left), _stem(right)
    if not ls or not rs:
        return False
    if ls in _PRODUCTS and rs in _PRODUCTS and ls != rs:
        return True                     # "Teams / Outlook2021", "Win11 / Office365"
    if not any(c.isdigit() for c in left):
        return False
    # Same word, same digit count, and a real item or product word: "Port1 / port2",
    # "CAM01 / CAM02", "Windows10 / Windows11"; not "fo01 / fo02", "staff1 / staff2".
    return ls == rs and _digits(left) == _digits(right) and (ls in _ITEM_STEMS or ls in _PRODUCTS)


def _item_token(w: str) -> bool:
    """ "VLAN10", "port2", "eth0" in a message about connecting: numbered network items,
    not a Wi-Fi password (FR-82)."""
    if not any(c.isdigit() for c in w) or not re.fullmatch(r"[A-Za-z]+\d+[A-Za-z]?", w):
        return False
    return _stem(w) in _ITEM_STEMS


def _password_like(w: str) -> bool:
    """Letters with digits or symbols, or mixed case with a digit: "Hello123",
    "Staff@2026", "Pass@123", "Welcome1". Not a plain word or a product name."""
    has_d = any(c.isdigit() for c in w)
    has_a = any(c.isalpha() for c in w)
    has_sym = any(not c.isalnum() for c in w)
    return has_a and (has_d or has_sym)
_PHONE_BEFORE_RE = re.compile(
    r"(?:^|[\s:,(])(?:(?:\+?63[\s.-]?|0)9\d{2}[\s.-]?\d{3}[\s.-]?\d{4}"
    r"|\(?0\d{1,3}\)?[\s.-]?\d{3}[\s.-]?\d{4})$")
_PHONE_LABELS = {"local", "loc", "ext", "extension", "tel", "mobile", "cell", "cp", "phone"}


def _phone_after_slash(text: str, toks: list, low: list[str], k: int) -> bool:
    """ "local 1101 / 0917 123 4567", "0917 123 4567 / local 1101", "local 1101 / 1205":
    a second phone number after the slash is not a password (FR-74). Only when what's
    before the slash is itself a phone number: "jdelacruz / 09171234567" and
    "admin / 0999 123 4567" are a user name and a password (FR-76)."""
    nxt = toks[k + 1][2]
    if not (nxt.lstrip("+(").rstrip(")").replace("-", "").isdigit() or low[k + 1] in _PHONE_LABELS):
        return False
    before = text[:toks[k][0]].rstrip()
    if _PHONE_BEFORE_RE.search(before):
        return True
    prev = low[max(0, k - 2):k]
    return len(prev) == 2 and prev[0] in _PHONE_LABELS and prev[1].isdigit()


def _layer_spans(text: str) -> list[tuple[int, int]]:
    """Storage layers that need no password word."""
    toks = [(m.start(), m.end(), m.group()) for m in re.finditer(r"\S+", text)]
    words = [t[slice(*_core(t))] for _, _, t in toks]
    low = [w.lower() for w in words]
    spans: list[tuple[int, int]] = []

    def add(k: int, last: int | None = None) -> None:
        last = k if last is None else last
        a, _ = _core(toks[k][2])
        _, b = _core(toks[last][2])
        spans.append((toks[k][0] + a, toks[last][0] + b))

    def is_pin_number(w: str) -> bool:
        return w.isdigit() and 4 <= len(w) <= 6

    def is_pay_number(w: str) -> bool:
        return w.isdigit() and 4 <= len(w) <= 12

    # FR-38 / FR-46: payment brand and PIN: "GCash 4821", "GCash nako kay 4821",
    # "Metrobank online 482913", "ang 4821 sa GCash". A year before a word like
    # "promo" is a campaign, not a PIN (FR-48).
    for k, w in enumerate(low):
        if w not in _PAYMENT:
            continue
        for j in range(k + 1, min(k + 5, len(low))):
            if is_pay_number(words[j]):
                if not (_YEAR_RE.match(words[j]) and j + 1 < len(low) and low[j + 1] in _YEAR_NOUNS):
                    add(j)
                break
            if low[j] not in _FILLER and low[j] not in _PAY_SKIP and low[j] not in _SEPARATORS:
                break
        for j in (k - 1, k - 2):
            if j < 0 or not is_pin_number(words[j]):
                continue
            before = low[j - 1] if j else ""
            if before in _NUMBER_LABELS or before in _RECORD_LABELS:
                break
            if j == k - 1 or low[k - 1] in ("sa", "ng", "nga", "for", "on", "in", "of"):
                add(j)        # "ang 4821 sa GCash"
            break
    # FR-41 / FR-43: in a message about a lock, a number is a code only right after a
    # code word ("phone lock 2580", "passcode 4821"), after "kay / is / :" ("susi sa
    # pultahan kay 4821"), before "ang gamit" ("1234 ang gamit nako sa door"), or with a
    # "#" ("4821#"). Room, error, model, camera, zone, badge and PO numbers stay.
    if any(w in _LOCK_CONTEXT for w in low):
        for k, w in enumerate(words):
            core = w.rstrip("#*")
            if not is_pin_number(core):
                continue
            prev = low[k - 1] if k else ""
            if prev in _NUMBER_LABELS or prev in _RECORD_LABELS or prev in _PROTECTED:
                continue
            if prev == "lock" and k > 1 and low[k - 2] in ("door", "pultahan", "pinto", "room"):
                continue     # "door lock 1507": the room's lock, not a code
            after = " ".join(low[k + 1:k + 4])
            if (core != w or prev in _CODE_WORDS or prev in _SEPARATORS or
                    re.match(r"(?:ang |akong |iyang |nga )?(?:gamit|gigamit|ginagamit)\b", after)):
                add(k)
    # FR-51: "safe 1234", "ang safe nga 1234", "keypad sa storeroom 4821": a bare number
    # right after a safe or keypad is its code. "safe sa room 214" keeps the room.
    for k, w in enumerate(low):
        if w not in _CODE_HOLDERS:
            continue
        for j in range(k + 1, min(k + 4, len(low))):
            core = words[j].rstrip("#*")
            if is_pin_number(core) or (core.isdigit() and len(core) == 4):
                nxt = low[j + 1] if j + 1 < len(low) else ""
                if (j - 1 == k or (low[j - 1] not in _NUMBER_LABELS and
                                   low[j - 1] not in _RECORD_LABELS)) \
                        and nxt not in _FAULT_AFTER and core == words[j].rstrip("#*"):
                    add(j)
                break
            if low[j] in _NUMBER_LABELS or low[j] in _RECORD_LABELS:
                break
            if low[j] not in _FILLER and not (j == k + 2 and low[k + 1] in ("sa", "sa", "ng")):
                break
    # "user@x.com / Hello123", "SoleaStaff / Staff@2026": the word after the slash
    for k in range(1, len(toks) - 1):
        if toks[k][2] in ("/", "|") and not _phone_after_slash(text, toks, low, k):
            # "jdela / 0917 123 4567": a phone-shaped password is hidden whole (FR-76)
            mob = _MOBILE_AT_RE.match(text, toks[k + 1][0])
            if mob:
                spans.append((mob.start(), mob.end()))
                continue
        if toks[k][2] in ("/", "|") and (_shaped(words[k + 1]) or _looks_secret(words[k + 1])) \
                and not _is_asset(words[k + 1]) and not _SAFE_RE.match(words[k + 1]) \
                and not _phone_after_slash(text, toks, low, k) \
                and not _spaced_items(words[k - 1], words[k + 1]):
            add(k + 1)
    # "jdelacruz/Hello123", "j.delacruz|Welcome1", "FO01:Pass1234": a user name and a
    # password joined with no space (FR-79, FR-81). One scored rule for / | and :, so
    # ordinary IT text ("Windows10/Windows11", "docs/Report2026.xlsx") stays (FR-82).
    for start, _, tok in toks:
        a0, b0 = _core(tok)
        core = tok[a0:b0]
        if "://" in core or core.count("/") + core.count("|") + core.count(":") != 1:
            continue
        sep = next(c for c in "/|:" if c in core)
        left, right = core.split(sep)
        r0 = start + a0 + len(left) + 1
        if left.isdigit() and _MOBILE_AT_RE.match(text, r0):
            continue                                # "1101/0917 123 4567": local + mobile
        if _numeric_pair_secret(left, right, sep):
            spans.append((r0, r0 + len(right)))     # "10234/482913" (FR-88)
            continue
        mob = _MOBILE_AT_RE.match(text, r0)
        if mob and right and right[0] in "+0123456789" and not left.isdigit() and \
                _NOSPACE_USER_RE.fullmatch(left) and left.lower() not in _PHONE_LABELS:
            spans.append((r0, mob.end()))   # "jdela|0917 123 4567": the whole number (FR-84)
        elif _nospace_pair_secret(left, right, sep):
            spans.append((r0, r0 + len(right)))
    # "staff@solea.com Hello123": the word right after an email address (FR-46)
    for k in range(len(words) - 1):
        if _EMAIL_RE.fullmatch(words[k]) and (_shaped(words[k + 1]) or _looks_secret(words[k + 1])) \
                and not _is_asset(words[k + 1]) and not _SAFE_RE.match(words[k + 1]):
            add(k + 1)
    # FR-39 / FR-40 / FR-46: messages about Wi-Fi or connecting
    if any(w in _NET_WORDS or w.startswith("wi-fi") or "connect" in w for w in low):
        for k, w in enumerate(words):
            if _EMAIL_RE.fullmatch(w) or _item_token(w):
                continue        # "VLAN10/VLAN20 dili mo connect", "port2", "eth0" (FR-82)
            if _shaped(w) and not _is_asset(w) and not _allowed_shape(w, low[k - 1] if k else ""):
                add(k)
            elif "-" in w and re.search(r"\d", w) and not _is_asset(w) and len(w) >= 6 \
                    and not _YEAR_DASH_RE.match(w):
                add(k)       # "Solea-2026"
        joined = " ".join(low)
        for marker in _USED_MARKERS:
            for m in re.finditer(r"(?:^| )" + re.escape(marker) + r" ", joined):
                idx = joined[:m.end()].count(" ")
                if idx < len(words):
                    w = low[idx]
                    if len(w) >= 5 and w not in _STOP and w not in _HEADS and \
                            w not in _CONTEXT and w not in _FILLER and w not in _PROTECTED \
                            and w not in _PLAIN_NOUNS:
                        add(idx)
    return spans


_OWNER_LINKS = {"nako", "ko", "namo", "nimo", "niya", "nila", "nga", "kay", "is", "ay", ":",
                "=", "mao", "naton", "nato", "ta"}
_NOT_PASSWORD_AFTER = {"bag-o", "new", "old", "karaan", "same", "pareho", "okay", "ok",
                       "strong", "weak", "lisud", "sayon", "taas", "mubo", "long", "short",
                       "sa", "ng", "kay", "nga", "ug", "og", "ba", "diay", "lagi", "man",
                       "gyud", "pud", "sab", "usab", "ra", "lang", "na", "pa", "ani", "ana",
                       "kini", "kana", "this", "that", "it", "my", "your", "the", "a", "an",
                       "for", "of", "in", "on", "at", "to", "with", "and", "or", "but",
                       "naa", "wala", "dili", "unsa", "unsay", "pila", "kinsa", "asa",
                       "akong", "imong", "iyang", "ilang", "among", "atong", "ang", "mga",
                       "nako", "ko", "nimo", "niya", "nila", "namo", "nga", "is", "was",
                       "kay", "mao", "ni"}


def _owner_word_spans(text: str) -> list[tuple[int, int]]:
    """"password nako bluebird", "password nga bluebird", "password is sunshine":
    the one word after these is the password, even when it's an ordinary word or a
    place name (FR-53)."""
    toks = [(m.start(), m.end(), m.group()) for m in re.finditer(r"[:=]|[^\s:=]+", text)]
    words = [t[slice(*_core(t))] for _, _, t in toks]
    low = [w.lower() for w in words]
    spans = []
    for k, w in enumerate(low):
        if not (_is_pw_word(w) or w in ("pin", "mpin", "passcode", "pincode")):
            continue
        j = k + 1
        while j < len(low) and low[j] in _OWNER_LINKS and j <= k + 2:
            j += 1
        if j == k + 1 or j >= len(low):
            continue
        cand = low[j].strip("?!.,;[]")
        if not cand or cand in _NOT_PASSWORD_AFTER or cand in _STOP or cand in _HELP_WORDS \
                or cand in _FILLER or cand in _HEADS or cand in _CONTEXT or _is_pw_word(cand) \
                or cand.isdigit() and len(cand) < 3 or cand in _HONORIFICS \
                or _AFFIX_VERB_RE.match(cand) or cand in ("i", "redacted") \
                or (cand in COMMON_WORDS and re.match(r"^(?:gi|na|nag|mag|mo|mu|ma|ni)", cand)
                    and len(cand) > 5):
            continue     # "password nga gihatag nimo": a verb, not the password
        a, b = _core(toks[j][2])
        spans.append((toks[j][0] + a, toks[j][0] + b))
    return spans


_PRONOUNS = {"anyone", "anybody", "someone", "somebody", "everyone", "nobody", "me", "you",
             "him", "her", "them", "us", "it", "ako", "nimo", "kanila", "kaniya", "nako"}
_AFTER_TO_RE = re.compile(
    r"\b(?:password|passwd|pw|pin|passcode)\b[^.?!]{0,40}?\b(?:to|into|ngadto(?:\s+sa)?)\s+"
    r"([^\s,.;?!]+)", re.IGNORECASE)
_NAME_AS_PW_RE = re.compile(
    r"\b(?:password|passwd|pw|pin|passcode)\b[^.?!]{0,30}?\b(?:akong|my|iyang|imong|ilang)\s+"
    r"(?:apelyido|apelido|pangalan|ngalan|surname|last\s+name|first\s+name|name|birthday|bday)"
    r"\s*[,:]?\s+([^\s,.;?!]+)", re.IGNORECASE)


def _named_after_spans(text: str) -> list[tuple[int, int]]:
    """"changed the password ngadto sa bluebird", "ang password kay akong apelyido,
    Berdin": the word after "to" or after the name word is the password (FR-57)."""
    spans = []
    for rx in (_AFTER_TO_RE, _NAME_AS_PW_RE):
        for m in rx.finditer(text):
            w = m.group(1).lower()
            if w in _FILLER or w in _NOT_PASSWORD_AFTER or w in _PRONOUNS:
                continue
            if rx is _NAME_AS_PW_RE and (w in _STOP or w in _HEADS or w in _CONTEXT):
                continue
            # "changed to X" only: "send your password ... to anyone" is not a change
            if rx is _AFTER_TO_RE and not re.search(
                    r"\b(?:chang|set|reset|updat|gi-|gi|ilis|palit|na-)\w*",
                    text[max(0, m.start() - 30):m.end()], re.I):
                continue
            spans.append(m.span(1))
    return spans


# "why won't my password work? I'm using bluebird", "gamit nako ang soleaguest": in a
# password message the word after these is what they typed, even a site name (FR-62).
def _using_word_ok(word: str, rest: str) -> bool:
    """True when the word after "I'm using / I typed" can't be the password: a device,
    app, key or network name, a word like "my" or "the", or a device code like PC-FO01."""
    w = word.lower().strip("'\"")
    if not w or w in _USING_NOT or w in _FILLER or w in _STOP or w in _HEADS or \
            w in _PLAIN_NOUNS or w in _NOT_PASSWORD_AFTER or _is_pw_word(w):
        return True
    if _is_asset(word) or "+" in w:
        return True              # "PC-FO01", "Ctrl+Alt+Del"
    nxt = rest.strip().split(" ", 1)[0].lower().strip(",.;?!") if rest.strip() else ""
    if nxt in ("lock", "key", "wifi", "wi-fi", "network", "keyboard", "app", "account",
               "laptop", "phone", "pc", "password"):
        return True              # "caps lock", "SoleaStaff wifi"
    return False


_USING_RE = re.compile(
    r"\b(?:i'?m\s+using|i\s+use|i\s+used|i\s+typed|i\s+type|i\s+keep\s+typing|"
    r"i\s+entered|i\s+tried|gamit\s+nako(?:\s+ang)?|gigamit\s+nako(?:\s+ang)?|"
    r"gi-?type\s+nako(?:\s+ang)?|akong\s+gi-?type)\s+([^\s,.;?!]+)", re.IGNORECASE)


# Not a password after "I'm using / I typed" (FR-63, FR-64): devices, apps, keys, networks.
_USING_NOT = {
    "my", "the", "a", "an", "ang", "akong", "imong", "iyang", "this", "that", "same", "new",
    "old", "another", "other", "different", "correctly", "correct", "right", "properly",
    "phone", "cellphone", "mobile", "laptop", "pc", "desktop", "computer", "ipad", "iphone",
    "tablet", "android", "samsung", "mac", "macbook", "macos", "windows", "linux", "chrome",
    "edge", "firefox", "safari", "browser", "vpn", "keyboard", "mouse", "caps", "capslock",
    "caps-lock", "numlock", "shift", "ctrl", "ctrl+alt+del", "ctrl+alt+delete", "alt", "del",
    "delete", "enter", "wifi", "wi-fi", "network", "lan", "cable", "data", "hotspot", "email",
    "e-mail", "gmail", "outlook", "teams", "app", "password", "passwords", "pin", "username",
    "account", "both", "it", "them", "all", "everything", "nothing", "only", "just",
    "twice", "thrice", "once", "again", "panel", "screen",
}


_AS_PASSWORD_RE = re.compile(
    r"([^\s,.;?!]+)\s+(?:as|isip)\s+(?:my\s+|akong\s+|the\s+|ang\s+|our\s+|a\s+|an\s+)?"
    r"(?:[A-Za-z0-9-]+\s+){0,2}(?:password|passwd|pw|pin|passcode)\b", re.IGNORECASE)


def _as_password_spans(text: str) -> list[tuple[int, int]]:
    """"I'm using firefox as my Outlook password": the word before "as my password"
    is the password, even a device or app name (FR-66)."""
    out = []
    for m in _AS_PASSWORD_RE.finditer(text):
        w = m.group(1).lower()
        if w.strip("\"'“”") != w:
            continue         # quoted: handled by _quoted_spans
        if w in ("ok", "okay", "good", "fine", "safe", "strong", "weak", "allowed",
                 "acceptable", "valid", "enough", "better", "best", "pwede", "maayo", "nindot"):
            continue         # 'is "bluebird" ok as a password?': the quoted word is it
        if w in ("same", "it", "this", "that", "one", "used", "set", "change", "changed",
                 "use", "using", "typed", "type", "gamiton", "gamit", "wifi", "email",
                 "password") or w in _FILLER or _is_pw_word(w):
            continue
        out.append(m.span(1))
    return out


_QUOTED_RE = re.compile(r"[\"“']([^\"“”'\s]{2,40})[\"”']")


def _quoted_spans(text: str) -> list[tuple[int, int]]:
    """'is "bluebird" ok as a password?': a quoted word in a password message (FR-69)."""
    if not _strong_secret_word(text):
        return []
    out = []
    for m in _QUOTED_RE.finditer(text):
        if m.start() and text[m.start() - 1].isalnum():
            continue         # an apostrophe inside a word: "Ma'am", "don't"
        w = m.group(1).lower()
        if _is_pw_word(w) or w in _HEADS or w in _STOP:
            continue
        out.append(m.span(1))
    return out


def _using_spans(text: str) -> list[tuple[int, int]]:
    if not _strong_secret_word(text):
        return []
    out = []
    for m in _USING_RE.finditer(text):
        if _using_word_ok(m.group(1), text[m.end(1):]):
            continue
        out.append(m.span(1))
    return out


def _sweep_spans(text: str) -> list[tuple[int, int]]:
    """Second layer: in a message that names a password, PIN or code anywhere, hide
    every secret-shaped token ("482913", "Conf2026", "admin123"), whatever words come
    between."""
    if not _strong_secret_word(text):
        return []
    return [(s, e) for s, e in _shaped_tokens(text) if not _is_asset(text[s:e])]


# ---- Round 6: card numbers, CVV and expiry, spaced single digits ----
# Card numbers are found by length (13 to 19 digits, spaces or dashes allowed) and the
# Luhn check digit, not by words (FR-44). All but the last 4 digits are hidden.
_CARD_RE = re.compile(r"(?<![\w-])\d(?:[ -]?\d){12,18}(?![\w-])")
_CARD_WORDS_RE = re.compile(
    r"\b(card|cards|cc|credit|debit|visa|mastercard|master|amex|jcb|cvv2?|cvc2?|kard)\b",
    re.IGNORECASE)
_CVV_RE = re.compile(
    r"\b(?:cvv2?|cvc2?|cid|csc|security\s+code)\b(?:\s*(?:no\.?|number|nga|kay|is|ay|:|=))*"
    r"\s*(\d{3,4})\b", re.IGNORECASE)
_EXPIRY_RE = re.compile(
    r"\b(?:exp(?:iry|iration|ires|ire|\.)?|valid\s+(?:thru|through|until)|good\s+thru)"
    r"(?:\s*date)?(?:\s*(?:kay|is|ay|:|=))*\s*(\d{1,2}\s*/\s*(?:\d{4}|\d{2}))\b", re.IGNORECASE)
# "4 8 2 9 1 3": four or more single digits with spaces between (FR-45)
_SPACED_DIGITS_RE = re.compile(r"(?<![\w.-])\d(?:[ ]\d){3,}(?![\w.-])")


_DEVICE_NAME_RE = re.compile(r"^[A-Z]{2,5}(?:-[A-Z0-9]{1,8})+$")


def _luhn(digits: str) -> bool:
    total = 0
    for i, c in enumerate(reversed(digits)):
        d = int(c)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def _card_spans(text: str) -> list[tuple[int, int, str]]:
    out = []
    for m in _CARD_RE.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        if 13 <= len(digits) <= 19 and _luhn(digits) and len(set(digits)) > 1:
            out.append((m.start(), m.end(), digits[-4:]))
    return out


def mask_cards(text: str) -> str:
    """"4111 1111 1111 1111" becomes "[card ending 1111]"."""
    for s, e, last4 in reversed(_card_spans(text)):
        text = text[:s] + f"[card ending {last4}]" + text[e:]
    return text


_SPACED_KEEP_AFTER_RE = re.compile(r"^\s*(?:keys?|keyboard|buttons?|numbers? sa keyboard)\b",
                                   re.IGNORECASE)
_SPACED_KEEP_BEFORE_RE = re.compile(r"\b(?:extension|ext\.?|local|line|room|rm|floor|channel)\s*$",
                                    re.IGNORECASE)
# "my PIN is the same as my room number 1203", "CVV sa card 123": in a message about a
# PIN or CVV every plain number is treated as the code (FR-51).
_PIN_CVV_RE = re.compile(r"\b(?:pin|mpin|tpin|pincode|cvv2?|cvc2?)\b", re.IGNORECASE)
_PLAIN_NUMBER_RE = re.compile(r"(?<![\w.:/-])\d{3,6}(?![\w.:/-])")


def _number_word_runs(text: str) -> list[tuple[int, int]]:
    """Three or more spelled digits in a row: "upat walo duha usa"."""
    toks = [(m.start(), m.end(), m.group()) for m in re.finditer(r"\S+", text)]
    spans, run = [], []
    for s, e, t in toks + [(0, 0, "")]:
        a, b = _core(t)
        if t and _num_units(t[a:b]) and not t[a:b].isdigit():
            run.append((s + a, s + b))
            if t[b:].startswith(","):
                pass
            continue
        if len(run) >= 3:
            spans.append((run[0][0], run[-1][1]))
        run = []
    return spans


def _round6_spans(text: str, cards: bool) -> list[tuple[int, int]]:
    spans = [m.span(1) for m in _CVV_RE.finditer(text)]
    if cards or _CARD_WORDS_RE.search(text):
        spans += [m.span(1) for m in _EXPIRY_RE.finditer(text)]
    for m in _SPACED_DIGITS_RE.finditer(text):
        # "1 2 3 4 5 keys sa keyboard", "extension 4 8 2 1": not codes (FR-52)
        if _SPACED_KEEP_AFTER_RE.match(text[m.end():]) or \
                _SPACED_KEEP_BEFORE_RE.search(text[:m.start()]):
            continue
        spans.append(m.span())
    if _PIN_CVV_RE.search(text):
        spans += [m.span() for m in _PLAIN_NUMBER_RE.finditer(text)
                  if not _YEAR_RE.match(m.group()) or "pin" in m.group()]
    if _strong_secret_word(text):
        spans += _number_word_runs(text)
    return spans


def redact_secrets(text: str, own: tuple[tuple[int, int], ...] = ()) -> tuple[str, bool]:
    """Return (text with secrets replaced, whether anything was redacted). Card
    numbers keep their last 4 digits; on their own they don't count as a secret
    the model must not see, because the rest of the number is gone.

    own: (start, end) of text the app itself put in, like "KB-0006:" in an answer's first
    line. It is never a secret, so it stays; everything around it is filtered as usual."""
    cards = _card_spans(text)
    spans = _merge(_secret_spans(text) + _sweep_spans(text) + _layer_spans(text) +
                   _round6_spans(text, bool(cards)) + _owner_word_spans(text) +
                   _named_after_spans(text) + _using_spans(text) + _as_password_spans(text) +
                   _quoted_spans(text))
    spans = [(s, e) for s, e in spans
             if not any(s < ce and cs < e for cs, ce, _ in cards)]
    # A device name before the password word stays: "sa PC-FO01 ang password kay ..." (FR-65)
    pw_at = next((m.start() for m in re.finditer(r"[^\s:=]+", text)
                  if _is_pw_word(m.group().lower().strip(".,;:?!"))), None)
    if pw_at is not None:
        spans = [(s, e) for s, e in spans
                 if not (e <= pw_at and _DEVICE_NAME_RE.match(text[s:e]) and _is_asset(text[s:e]))]
    # Already hidden text stays as it is, so it never shows as "[[redacted]]" (FR-60).
    done = [m.span() for m in re.finditer(r"\[redacted\]|\[card ending \d{4}\]", text)]
    done = sorted(done + list(own))
    spans = [(s, e) for s, e in spans
             if not any(ds <= s and e <= de for ds, de in done)]
    trimmed = []
    for s, e in spans:
        for ds, de in done:
            if s < de and ds < e:
                if s < ds:
                    trimmed.append((s, ds))
                s = max(s, de)
        if s < e and text[s:e].strip(" ,.;"):
            trimmed.append((s, e))
    spans = [(s, e) for s, e in trimmed if text[s:e].strip()]
    edits = [(s, e, REDACTED) for s, e in spans] + \
            [(s, e, f"[card ending {l4}]") for s, e, l4 in cards]
    for s, e, rep in sorted(edits, reverse=True):
        text = text[:s] + rep + text[e:]
    return text, bool(spans)



_SECRET_WORD_RE = re.compile(
    r"\b(password|passwd|passwrd|pword|passw0rd|pwd|passcode|passkey|passphrase|pincode|"
    r"pin|mpin|tpin|otp|cvv2?|cvc2?|login\s*[:=])"
    r"|\b(?:wifi|wi-fi|wireless|network|wpa2?|door|gate|alarm|safe|locker|vault|access|"
    r"entry|lock|keypad|security)\s+(?:key|code)\b"
    r"|\b(?:key|code)\s+(?:sa|ng|of|for|to)\s+(?:the\s+)?(?:wifi|wi-fi|door|gate|alarm|"
    r"safe|locker|vault|room|office)\b",
    re.IGNORECASE)


def mentions_secret(text: str) -> bool:
    """Backstop: a message that names a password, PIN, code, key, combination or
    login in any form never goes to the model, whatever follows the word."""
    return _strong_secret_word(text)


def has_secret_shape(text: str) -> bool:
    """Backstop: a message with a secret-shaped token (four or more digits in a row,
    or a word mixing letters and digits) never goes to the model, even with no
    password word, because the filter can't know every way of typing one. Ticket
    numbers, room numbers, versions, model numbers and years don't count."""
    return next(_shaped_tokens(text), None) is not None


# Older name, kept for callers and tests.
mentions_password = mentions_secret


# "user" alone is not enough: "change ang user wallpaper" is not a reset (FR-12).
_ACCOUNT = r"(password|passwd|pw|pwd|pin|account|login|log-in|username|user\s*name|user\s*id|user\s+account)"
_RESET_RE = re.compile(
    r"(reset|forgot|forgotten|nakalimtan|nakalimutan|kalimot|locked|na[- ]?lock|unlock|"
    r"change|expired|nag-?expire|na-?expire)\b.{0,40}\b" + _ACCOUNT +
    r"|\b(password|account|user|login|username)\b.{0,40}\b(reset|forgot|nakalimtan|nakalimutan|"
    r"locked|na[- ]?lock|expired)",
    re.IGNORECASE,
)


_POLICY_Q_RE = re.compile(
    r"\b(how often|how frequently|how long|every how|policy|requirements?|minimum|maximum|"
    r"pila ka|kada pila|kanus-a|characters?)\b", re.IGNORECASE)


def is_password_reset(text: str) -> bool:
    """A request to reset or unlock an account. "How often do we change Windows
    passwords?" asks about the policy, so it isn't one (FR-47)."""
    return bool(_RESET_RE.search(text)) and not _POLICY_Q_RE.search(text)


IDENTITY_METHODS = {
    "in_person_id": "Seen in person with company ID",
    "callback_department_line": "Called back on the department's registered line",
    "supervisor_confirmed": "Confirmed by the person's department head",
}


_PAPER_PASS = {"gate", "exit", "entry", "visitor", "boarding", "hall", "day", "parking",
               "vehicle", "guest", "pool", "gym"}


def _strong_secret_word(text: str) -> bool:
    """A word that only appears when someone gives a password, PIN or code: any
    spelling of "password", pw, pin, OTP, passcode, combination; "key", "code" or
    "susi" next to what it opens; "pass" before "is / kay / :" or after wifi/email."""
    toks = [t[slice(*_core(t))].lower() for t in re.findall(r"[:=]|[^\s:=]+", text)]
    for k, w in enumerate(toks):
        if not w:
            continue
        nxt = toks[k + 1] if k + 1 < len(toks) else ""
        prev = toks[k - 1] if k else ""
        if _is_pw_word(w) or w in {"pin", "pincode", "otp", "passcode", "passkey", "passphrase",
                                   "combination", "combi", "mpin", "tpin", "cvv", "cvv2",
                                   "cvc", "cvc2"}:
            return True
        if w in ("key", "code", "susi") and (prev in _QUALIFIERS or
                                             any(x in _QUALIFIERS for x in toks[k + 1:k + 4])):
            return True
        if w in ("code", "key") and (nxt in (":", "=", "is", "kay", "ay")):
            return True
        if w == "pass" and (nxt in (":", "=", "is", "kay", "ay") or
                            (prev in _HEADS and prev not in _PAPER_PASS)):
            return True
    return bool(_CREDENTIAL_LINE_RE.search(text))


def _maskable(w: str, prev: str) -> bool:
    if prev == "ending":
        return False         # "[card ending 1111]": already masked
    if _YEAR_RE.match(w) or _YEAR_DASH_RE.match(w):
        return False         # "GCash 2026 promo": a year is not a code
    if "-" in w and re.search(r"\d", w) and not _is_asset(w) and len(w) >= 6 \
            and not _YEAR_DASH_RE.match(w):
        return True          # "Solea-2026", but not a form number like "2026-0045"
    return _shaped(w) and not _is_asset(w) and not _allowed_shape(w, prev)


def mask_codes(text: str) -> str:
    """What the model sees: code-like words that could be secrets (long numbers,
    letter-and-digit words) become [CODE-1], [CODE-2]..., and the rest of the
    message goes through. Device names, error codes and model numbers stay."""
    text = mask_cards(text)
    toks = list(re.finditer(r"\S+", text))
    out, last, n = [], 0, 0
    for k, m in enumerate(toks):
        a, b = _core(m.group())
        w = m.group()[a:b]
        prev = toks[k - 1].group()[slice(*_core(toks[k - 1].group()))].lower() if k else ""
        if _maskable(w, prev):
            n += 1
            out.append(text[last:m.start() + a] + f"[CODE-{n}]")
            last = m.start() + b
    out.append(text[last:])
    masked = "".join(out)
    # Email addresses (FR-42) and split numbers like "123 456" or "0917 123 4567" (FR-40)
    emails = {}
    masked = _EMAIL_RE.sub(lambda m: emails.setdefault(m.group(), f"[EMAIL-{len(emails) + 1}]"),
                           masked)

    def group(m):
        nonlocal n
        if sum(c.isdigit() for c in m.group()) < 6:
            return m.group()
        n += 1
        return f"[CODE-{n}]"
    return _DIGIT_GROUPS_RE.sub(group, masked)


# ---- Round 6: password-help questions (FR-47) ----
# "Outlook keeps asking for my password", "expired na akong password sa PC",
# "Pila ka characters ang password policy sa Solea?": questions about passwords
# that hold no password. They can go to the model.
_HELP_WORDS = {
    "how", "unsaon", "unsay", "unsa", "pila", "ngano", "why", "what", "when", "kanus-a",
    "where", "asa", "can", "could", "pwede", "puede", "need", "needed", "kailangan",
    "asking", "asks", "ask", "nangayo", "mangayo", "prompt", "prompts", "popping", "pop",
    "pops", "mogawas", "gawas", "keeps", "sige", "sige-sige", "expired", "expire",
    "expires", "nag-expire", "na-expire", "policy", "change", "reset", "forgot",
    "nakalimtan", "wrong", "incorrect", "sayop", "locked", "requirement", "requirements",
    "rules", "often", "strength", "length", "characters", "manager", "required", "help",
    "tabang", "should", "dapat", "safe", "secure",
    # complaints (FR-56): "my Outlook password is not working"
    "not", "working", "work", "works", "incorrect", "invalid", "rejected", "rejecting",
    "dili", "gana", "mogana", "mugana", "daw", "error", "failed", "fails", "failing",
    "accepted", "accept", "denied", "mali", "sayop", "ayaw", "wala", "since", "after",
    "hinay", "luya", "slow", "syncing", "sync", "save", "ma-save", "stopped", "meet",
    "daghan", "naa", "gi-block", "ni-update", "blocked", "updated",
    "gamay", "gikan", "naay", "sulay", "try", "tried", "signal", "human", "kulang",
    "rejects", "reject", "loops", "loop", "looping", "fill", "fills", "correctly",
    "twice", "thrice", "panel",
}
_ASSERT_AFTER = {":", "=", "is", "was", "kay", "ay", "mao", "are"}
# "unsa ang password sa conference room?", "send the wifi password": asking MIS for a
# password is a ticket, not a question for the model (FR-01).
_ASKS_FOR_IT_RE = re.compile(
    r"\b(unsa|unsay|what'?s|what\s+is|what\s+are|asa|send|share|give|ihatag|hatagi|"
    r"i-?share|pa-?share|pahibalo|tell|sultihi|i-?send|pasend|need|kinahanglan)\b"
    r"(?:\s+\S+){0,4}?\s+(?:the\s+|ang\s+|sa\s+)?(?:\S+\s+)?"
    r"(password|passwords|pw|pin|code|otp|passcode)\b", re.IGNORECASE)


def password_help_question(text: str) -> bool:
    """True when a message that names a password, PIN or code is a question or a
    complaint about one and holds nothing that could be the password itself: no
    code-like word, no long number, no "password kay ..." or "password: ...", no
    quotes."""
    if not _strong_secret_word(text):
        return False
    if re.search(r"(?:^|\s)[\"“”'`]\S", text):     # a quoted word may be the password
        return False
    toks = [t for t in re.findall(r"[:=]|[^\s:=]+", text)]
    words = [t[slice(*_core(t))] for t in toks]
    low = [w.lower() for w in words]
    if not (text.rstrip().endswith("?") or any(w in _HELP_WORDS or _AFFIX_VERB_RE.match(w)
                                                for w in low)):
        return False
    if any(not _using_word_ok(m.group(1), text[m.end(1):]) for m in _USING_RE.finditer(text)):
        return False         # "I'm using bluebird": the word after may be the password (FR-62)
    if _ASKS_FOR_IT_RE.search(text) and not _POLICY_Q_RE.search(text):
        return False
    for k, w in enumerate(words):
        if not w:
            continue
        lw = low[k]
        prev = low[k - 1] if k else ""
        if _is_pw_word(lw) or lw in {"pin", "mpin", "tpin", "pincode", "otp", "passcode",
                                     "code", "key", "combination", "combi", "susi", "pass"}:
            for x in range(k + 1, min(k + 3, len(low))):
                if low[x] in _ASSERT_AFTER:
                    nxt = low[x + 1].strip("?!.,") if x + 1 < len(low) else ""
                    if nxt and (nxt in _STOP or nxt in _HELP_WORDS or nxt in _NOT_PASSWORD_AFTER
                                or _AFFIX_VERB_RE.match(nxt)):
                        break        # "password is not working", "password kay gi-reset"
                    return False
            continue
        if _SAFE_RE.match(w) or lw in _PROTECTED or lw in _SHAPE_ALLOW or lw in COMMON_WORDS:
            continue
        nxt_w = low[k + 1].strip(",.?!") if k + 1 < len(low) else ""
        if "+" in w or (nxt_w in ("wifi", "wi-fi", "network", "ssid") and not _shaped(w)):
            continue     # "Ctrl+Alt+Del", "SoleaStaff wifi" (FR-63)
        if (_shaped(w) or _looks_secret(w)) and not _is_asset(w) and \
                not _allowed_shape(w, prev):
            return False
    # Any word that isn't an ordinary word could be the password ("I typed
    # bluebirdcafe", "is mangganghinog a good password?"), so the question stays
    # away from the model (FR-50).
    known = COMMON_WORDS | _STOP | _HELP_WORDS | _HEADS | _CONTEXT | _PROTECTED | _FILLER | \
        _SITE_NAMES | _NUMBER_LABELS | _SHAPE_ALLOW | _WIFI_HEADS
    for k, w in enumerate(low):
        core = w.strip("?!.,;:'\"")
        if not core or not re.search(r"[a-z]", core):
            if core and core.isdigit() and len(core) >= 3:
                return False
            continue
        if _is_pw_word(core) or core in known or core.rstrip("s") in known:
            continue
        if "-" in core and all(p in known for p in core.split("-") if p):
            continue
        if _is_asset(words[k]) or "+" in core:
            continue     # "PC-FO01", "Ctrl+Alt+Del"
        if k + 1 < len(low) and low[k + 1].strip(",.?!") in ("wifi", "wi-fi", "network", "ssid"):
            continue     # "SoleaStaff wifi": the network's name
        orig = words[k].strip("?!.,;:'\"")
        if orig[:1].isupper() and orig[1:].islower() and orig.isalpha() and \
                (k == 0 or low[k - 1] in _HONORIFICS or low[k - 1] == "ni") and \
                (k + 1 >= len(low) or low[k + 1] not in _ASSERT_AFTER | {"ang", "nga", "ba"}):
            continue     # "Joana keeps getting asked for her password": a name
        if core.endswith("'s") and core[:-2] in known:
            continue
        return False
    return not _SPACED_DIGITS_RE.search(text) and not _number_word_runs(text)
