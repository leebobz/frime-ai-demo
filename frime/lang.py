"""Language handling for Bisaya (ceb), Tagalog/Taglish (tl) and English (en).

Staff write the way they talk, so {product} does not ask them to change. This
module does three small things:
  * guesses the language of a message, so replies come back in kind;
  * maps common Bisaya and Tagalog words to one English concept, so a search for
    "walay internet" finds the article written in English;
  * holds {product}'s fixed lines in all three languages.
"""

from __future__ import annotations

import re
import unicodedata

CEB_MARKERS = {
    "ang", "sa", "nga", "ug", "dili", "wala", "walay", "ayaw", "akong", "nako", "ko",
    "kaayo", "unsa", "unsaon", "naa", "na", "man", "lang", "palihug", "kay", "nag",
    "mo", "maka", "nganong", "ngano", "sukad", "kagabii", "karon", "gihapon", "okay na",
    "hinay", "nakalimtan", "gisi", "nagisi", "guba", "tanan", "diri", "didto", "salamat",
    "mi", "ra", "og", "pud", "koy", "unsay", "jud", "gyud",
}
TL_MARKERS = {
    "ang", "ng", "mga", "hindi", "wala", "walang", "ayaw", "ko", "ako", "po", "naman",
    "paano", "bakit", "sira", "gumana", "gumagana", "mabagal", "lahat", "kasi", "yung",
    "nakalimutan", "pa", "rin", "din", "ba", "salamat", "maka", "nag", "na",
}
# Words that only one of the two uses, to break ties.
CEB_ONLY = {"dili", "walay", "akong", "nako", "kaayo", "unsa", "unsaon", "naa", "ug",
            "nganong", "ngano", "sukad", "kagabii", "karon", "gihapon", "nakalimtan",
            "tanan", "hinay", "guba", "gisi", "nagisi", "palihug", "mo", "koy", "unsay", "jud",
            "gyud"}
TL_ONLY = {"hindi", "ng", "mga", "walang", "ako", "po", "naman", "paano", "bakit", "sira",
           "gumana", "gumagana", "mabagal", "lahat", "kasi", "yung", "nakalimutan", "rin",
           "din", "ba"}

# Bisaya / Tagalog / slang -> English concept used in search and triage.
SYNONYMS = {
    # not working / broken
    "ayaw": "notworking", "dili": "not", "hindi": "not", "guba": "broken", "sira": "broken",
    "gumana": "working", "gumagana": "working", "gana": "working", "patay": "dead",
    # none / no
    "walay": "no", "wala": "no", "walang": "no",
    # slow
    "hinay": "slow", "mabagal": "slow", "lag": "slow", "lagging": "slow",
    # forgot / locked
    "nakalimtan": "forgot", "nakalimutan": "forgot", "kalimot": "forgot", "forgotten": "forgot",
    "nalock": "locked", "lock": "locked", "na-lock": "locked",
    # network
    "wifi": "wifi", "wi-fi": "wifi", "net": "internet", "online": "internet",
    "lan": "network", "ssid": "wifi",
    # print
    "imprinta": "printer", "printing": "print", "nagpi-print": "print", "mo-print": "print",
    "jammed": "jam", "nag-jam": "jam", "napiit": "jam", "naipit": "jam", "ipit": "jam",
    "kumot": "jam", "papel": "paper", "tinta": "toner", "ink": "toner",
    # screen
    "itom": "black", "blangko": "blank", "screen": "display", "monitor": "display",
    # phone
    "telepono": "phone", "telephone": "phone", "landline": "phone", "linya": "line",
    # email
    "outlook": "email", "mail": "email", "e-mail": "email",
    # pos
    "micros": "pos", "simphony": "pos", "cashier": "pos", "resibo": "receipt",
    # pms
    "pms": "opera",
    # power
    "kuryente": "power", "mo-on": "on", "mag-on": "on", "bumubukas": "on",
    # sound
    "tunog": "sound", "tingog": "sound", "audio": "sound",
    # misc
    "hang": "frozen", "nag-hang": "frozen", "freeze": "frozen", "stuck": "frozen",
    "password": "password", "pw": "password", "pass": "password",
}

STOPWORDS = {
    # en
    "a", "an", "the", "is", "are", "am", "i", "my", "me", "to", "of", "in", "on", "at", "it",
    "and", "or", "for", "with", "can", "cannot", "can't", "please", "pls", "help", "how", "do",
    "does", "what", "why", "this", "that", "be", "been", "has", "have", "we", "our", "you",
    "your", "since", "from", "there", "again", "still", "just", "very", "so", "but",
    # ceb
    "ang", "sa", "nga", "ug", "akong", "nako", "ko", "kaayo", "unsa", "unsaon", "naa", "na",
    "man", "lang", "palihug", "kay", "nag", "mo", "maka", "ngano", "nganong", "sukad",
    "karon", "gihapon", "diri", "didto", "ni", "si", "kini", "kana", "ba", "pud", "pod",
    # tl
    "ng", "mga", "ako", "po", "naman", "paano", "bakit", "lahat", "kasi", "yung", "pa",
    "rin", "din", "si", "ay", "sila", "kami", "namin", "ko",
}

TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9\-']*")


def fold(text: str) -> str:
    """Lowercase and strip accents."""
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def raw_tokens(text: str) -> list[str]:
    return TOKEN_RE.findall(fold(text))


def concepts(text: str) -> list[str]:
    """Tokens mapped to English concepts, stopwords removed (keeps order, may repeat)."""
    out: list[str] = []
    for tok in raw_tokens(text):
        tok = tok.strip("-'")
        if not tok:
            continue
        mapped = SYNONYMS.get(tok, tok)
        if mapped in STOPWORDS or tok in STOPWORDS and mapped == tok:
            continue
        if len(mapped) == 1:
            continue
        out.append(stem(mapped))
    return out


NO_STEM = {"accounting", "housekeeping", "booking", "building", "meeting", "purchasing",
           "marketing", "engineering", "laundry", "access", "address", "business"}


def stem(word: str) -> str:
    """A tiny English stemmer, enough for 'printing'/'printers'/'emails'."""
    if word in NO_STEM:
        return word
    for suffix in ("ing", "ers", "er", "es", "s"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def detect(text: str) -> str:
    toks = set(raw_tokens(text))
    ceb = len(toks & CEB_MARKERS) + 2 * len(toks & CEB_ONLY)
    tl = len(toks & TL_MARKERS) + 2 * len(toks & TL_ONLY)
    if max(ceb, tl) < 2:
        return "en"
    return "ceb" if ceb >= tl else "tl"


LINES = {
    "kb_intro": {
        "en": "Here is what usually fixes this ({kb}: {title}):",
        "ceb": "Mao ni kasagaran ang solusyon ani ({kb}: {title}):",
        "tl": "Ito ang kadalasang solusyon dito ({kb}: {title}):",
    },
    "kb_followup": {
        "en": "Did that fix it? Reply \"fixed\" or \"open ticket\".",
        "ceb": "Naayo ba? I-reply ang \"okay na\" o \"open ticket\".",
        "tl": "Naayos ba? I-reply ang \"okay na\" o \"open ticket\".",
    },
    "kb_ask_ai": {
        "en": "Still not fixed? Reply \"open ticket\", or \"ask AI\" for more ideas.",
        "ceb": "Dili gihapon? I-reply ang \"open ticket\", o \"ask AI\" para sa ubang paagi.",
        "tl": "Hindi pa rin? I-reply ang \"open ticket\", o \"ask AI\" para sa ibang paraan.",
    },
    "kb_manual": {
        "en": "Manual: {manuals}",
        "ceb": "Manual: {manuals}",
        "tl": "Manual: {manuals}",
    },
    "ask_ai_need_issue": {
        "en": "Tell me the problem first, then I can ask the AI about it.",
        "ceb": "Isulti una ang problema, dayon pangutan-on nako ang AI.",
        "tl": "Sabihin muna ang problema, tapos itatanong ko sa AI.",
    },
    "ai_note": {
        "en": "This answer is from {product}'s general knowledge, not yet checked by MIS.",
        "ceb": "Kini nga tubag gikan sa kinatibuk-ang kahibalo sa {product}, wala pa gi-check sa MIS.",
        "tl": "Ang sagot na ito ay mula sa pangkalahatang kaalaman ng {product}, hindi pa na-check ng MIS.",
    },
    "ticket_opened": {
        "en": "I opened ticket {number} ({priority}, {category}). {assignee} will attend to it. You can check it anytime under My tickets.",
        "ceb": "Naghimo ko ug ticket {number} ({priority}, {category}). Si {assignee} ang mo-atiman. Pwede nimo i-check bisan kanus-a sa My tickets.",
        "tl": "Gumawa ako ng ticket {number} ({priority}, {category}). Si {assignee} ang aasikaso. Pwede mong i-check anumang oras sa My tickets.",
    },
    "urgent_opened": {
        "en": "This looks urgent, so I opened ticket {number} right away ({priority}). It is assigned to {assignee}. Please also call MIS now, because {product} does not send alerts yet.",
        "ceb": "Morag urgent ni, so naghimo dayon ko ug ticket {number} ({priority}). Naka-assign ni kang {assignee}. Palihug tawagi pud dayon ang MIS, kay dili pa maka-send ug alert ang {product}.",
        "tl": "Mukhang urgent ito, kaya gumawa agad ako ng ticket {number} ({priority}). Naka-assign ito kay {assignee}. Pakitawagan din agad ang MIS, dahil hindi pa nakakapagpadala ng alert ang {product}.",
    },
    "password_warning": {
        "en": "Please don't send passwords in chat. I removed it from the log. MIS will never ask for your password. If you think someone saw it, change it or tell MIS.",
        "ceb": "Palihug ayaw i-send ang password sa chat. Gitangtang na nako sa log. Ang MIS dili gyud mangayo sa imong password. Kung naa kay kabalaka nga naay nakakita, ilisi o ingna ang MIS.",
        "tl": "Pakiusap, huwag ipadala ang password sa chat. Tinanggal ko na ito sa log. Hindi kailanman hihingin ng MIS ang password mo. Kung may nakakita, palitan ito o sabihan ang MIS.",
    },
    "reset_policy": {
        "en": "I can't reset passwords. An MIS tech will verify who you are (in person or by calling your department line) before resetting it.",
        "ceb": "Dili ko maka-reset ug password. Usa ka MIS tech ang mo-verify kinsa ka (personal o motawag sa linya sa imong department) una i-reset.",
        "tl": "Hindi ako makakapag-reset ng password. Isang MIS tech ang magve-verify kung sino ka (personal o tatawag sa linya ng department mo) bago i-reset.",
    },
    "fixed_thanks": {
        "en": "Great, glad it's fixed. I logged it so MIS knows the steps worked.",
        "ceb": "Nindot, naayo na. Gi-log nako aron mahibaw ang MIS nga mi-work ang steps.",
        "tl": "Ayos, naayos na. Na-log ko ito para alam ng MIS na gumana ang steps.",
    },
    "ask_contact_number": {
        "en": "Which local or mobile number should the tech call? (for example local 1101 or 0917 123 4567)",
        "ceb": "Unsa nga local o mobile number ang tawagan sa tech? (pananglitan local 1101 o 0917 123 4567)",
        "tl": "Anong local o mobile number ang tatawagan ng tech? (halimbawa local 1101 o 0917 123 4567)",
    },
    "ask_contact_again": {
        "en": "That doesn't look like a phone number. Please send a local or mobile number, like local 1101 or 0917 123 4567, or reply \"skip\" to open the ticket without one.",
        "ceb": "Dili na murag phone number. Palihug ihatag ang local o mobile number, pananglitan local 1101 o 0917 123 4567, o tubaga ug \"skip\" para i-open ang ticket nga walay number.",
        "tl": "Mukhang hindi iyan phone number. Pakibigay ang local o mobile number, halimbawa local 1101 o 0917 123 4567, o sumagot ng \"skip\" para buksan ang ticket nang walang number.",
    },
    "slash_hint": {
        "en": "If this isn't a password, put spaces around the slash.",
        "ceb": "Kung dili ni password, butangi ug space ang duha ka kilid sa slash.",
        "tl": "Kung hindi ito password, lagyan ng space ang magkabilang gilid ng slash.",
    },
    "contact_added": {
        "en": "Thanks, I added the number to {number}. The tech will call you there.",
        "ceb": "Salamat, gidugang nako ang number sa {number}. Tawagan ka sa tech didto.",
        "tl": "Salamat, idinagdag ko ang number sa {number}. Tatawagan ka ng tech doon.",
    },
    "urgent_call": {
        "en": "This is urgent. Please also call MIS now, because {product} does not send alerts yet.",
        "ceb": "Urgent ni. Palihug tawagi pud dayon ang MIS, kay dili pa maka-send ug alert ang {product}.",
        "tl": "Urgent ito. Pakitawagan din agad ang MIS, dahil hindi pa nakakapagpadala ng alert ang {product}.",
    },
    "if_everyone": {
        "en": "If everyone is affected, call MIS now.",
        "ceb": "Kung tanan apektado, tawagi dayon ang MIS.",
        "tl": "Kung lahat ay apektado, tawagan agad ang MIS.",
    },
    "urgent_fixed": {
        "en": "Good to hear it's working. I noted that on {number} so MIS can check and close it.",
        "ceb": "Nindot nga okay na. Gi-note nako sa {number} aron ma-check ug ma-close sa MIS.",
        "tl": "Mabuti at gumagana na. Inilagay ko sa {number} para ma-check at maisara ng MIS.",
    },
    "contact_skipped": {
        "en": "Okay, {number} stays open without a number. The tech will follow up through the ticket.",
        "ceb": "Sige, magpabilin nga open ang {number} nga walay number. Mag-follow up ang tech pinaagi sa ticket.",
        "tl": "Sige, bukas pa rin ang {number} nang walang number. Magfo-follow up ang tech sa ticket.",
    },
    "ticket_saved_no_number": {
        "en": "I saved your earlier request as {number}, without a contact number.",
        "ceb": "Gi-save nako ang imong nauna nga request isip {number}, walay contact number.",
        "tl": "Na-save ko ang naunang request mo bilang {number}, walang contact number.",
    },
    "need_issue": {
        "en": "Tell me the problem in a sentence or two first (what, where, since when), then I can open a ticket.",
        "ceb": "Isulti una ang problema sa usa o duha ka sentence (unsa, asa, sukad kanus-a), dayon maka-open ko ug ticket.",
        "tl": "Sabihin muna ang problema sa isa o dalawang pangungusap (ano, saan, kailan pa), tapos makakagawa ako ng ticket.",
    },
    "greeting": {
        "en": "Hi, I'm {product}, Solea MIS's help desk. Tell me what's wrong, or search the knowledge base above. Always Alert. Always Ready. Always Reliable.",
        "ceb": "Hi, ako si {product}, ang help desk sa Solea MIS. Isulti unsay problema, o pangitaa sa knowledge base sa ibabaw.",
        "tl": "Hi, ako si {product}, ang help desk ng Solea MIS. Sabihin kung ano ang problema, o hanapin sa knowledge base sa itaas.",
    },
    "not_yours": {
        "en": "I can only show tickets you filed. Ask MIS if you need another one.",
        "ceb": "Ang mga ticket lang nga imong gi-file ang akong ikapakita.",
        "tl": "Ang mga ticket mo lang ang maipapakita ko.",
    },
    "password_no_ai": {
        "en": "To keep passwords and PINs safe, I don't send messages like this to the AI. Reply \"open ticket\" and an MIS tech will help you directly.",
        "ceb": "Para luwas ang mga password ug PIN, dili nako ipasa sa AI ang ingon ani nga mensahe. I-reply ang \"open ticket\" ug tabangan ka direkta sa MIS tech.",
        "tl": "Para ligtas ang mga password at PIN, hindi ko ipinapasa sa AI ang ganitong mensahe. I-reply ang \"open ticket\" at tutulungan ka mismo ng MIS tech.",
    },
    "ticket_reopen_hint": {
        "en": "If this is the same problem again, you can reopen {number} under My tickets. Here's help for what you wrote:",
        "ceb": "Kung mao gihapon ang problema, pwede nimo i-reopen ang {number} sa My tickets. Ania ang tabang para sa imong gisulat:",
        "tl": "Kung pareho ulit ang problema, pwede mong i-reopen ang {number} sa My tickets. Narito ang tulong para sa isinulat mo:",
    },
    "ticket_open_hint": {
        "en": "MIS is still working on {number}; you can add details there under My tickets. Here's help for what you wrote:",
        "ceb": "Gi-atiman pa sa MIS ang {number}; pwede ka mo-add ug detalye didto sa My tickets. Ania ang tabang para sa imong gisulat:",
        "tl": "Inaasikaso pa ng MIS ang {number}; pwede kang magdagdag ng detalye doon sa My tickets. Narito ang tulong para sa isinulat mo:",
    },
    "offer_ticket": {
        "en": "If this doesn't fix it, reply \"open ticket\" and I'll pass it to MIS.",
        "ceb": "Kung dili gihapon maayo, i-reply ang \"open ticket\" ug ipasa nako sa MIS.",
        "tl": "Kung hindi pa rin maayos, i-reply ang \"open ticket\" at ipapasa ko sa MIS.",
    },
}


def line(key: str, lang: str, **kw) -> str:
    from .config import PRODUCT_NAME
    table = LINES[key]
    return table.get(lang, table["en"]).format(**({"product": PRODUCT_NAME} | kw))
