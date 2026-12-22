"""Guardrails that hold in code, whatever the model says.

* Secrets: a password typed into chat is redacted before anything is stored,
  logged or sent to the model, and the user is told not to share it.
* Password resets: FRIME AI never resets anything. It opens a ticket flagged
  for identity verification, and the ticket cannot be resolved until an MIS tech
  records how they verified the person (see tickets.resolve).
* No system actions: FRIME AI has no tools that touch Solea systems. It can only
  read its own knowledge base and write to its own ticket database.
"""

from __future__ import annotations

import re

REDACTED = "[redacted]"

# "password: X", "pw is X", "my password kay X", "pin 1234", "passcode=..."
_SECRET_RE = re.compile(
    r"(?P<label>\b(?:password|passwd|pw|pwd|pin|passcode|otp)\b"
    r"(?:\s+(?:nako|ko|nimo|mo|is|was|kay|ay|=|:)){0,3}\s*[:=]?\s*)"
    r"(?P<secret>[^\s,;]{4,})",
    re.IGNORECASE,
)
# Words that follow "password" in ordinary sentences and are not secrets.
_NOT_SECRETS = {
    "reset", "expired", "locked", "forgot", "nakalimtan", "nakalimutan", "change", "changed",
    "please", "pls", "palihug", "wrong", "incorrect", "invalid", "ayaw", "dili", "hindi",
    "for", "sa", "ng", "nga", "kay", "nako", "ko", "nimo", "mo", "is", "was", "na", "ug",
    "and", "or", "the", "of", "my", "sa", "opera", "windows", "email", "outlook", "wifi",
    "pos", "account", "again", "gihapon", "nalang", "lang", "not", "na-lock", "locked.",
}

_RESET_RE = re.compile(
    r"(reset|forgot|forgotten|nakalimtan|nakalimutan|kalimot|locked|na-?lock|unlock|"
    r"change)\b.{0,40}\b(password|passwd|pw|account|login|user)"
    r"|\b(password|account|user|login)\b.{0,40}\b(reset|forgot|nakalimtan|nakalimutan|"
    r"locked|na-?lock|expired)",
    re.IGNORECASE,
)


def redact_secrets(text: str) -> tuple[str, bool]:
    """Return (text with secrets replaced, whether anything was redacted)."""
    found = False

    def repl(m: re.Match) -> str:
        nonlocal found
        secret = m.group("secret")
        if secret.lower().strip(".!?") in _NOT_SECRETS:
            return m.group(0)
        found = True
        return m.group("label") + REDACTED

    return _SECRET_RE.sub(repl, text), found


def is_password_reset(text: str) -> bool:
    return bool(_RESET_RE.search(text))


IDENTITY_METHODS = {
    "in_person_id": "Seen in person with company ID",
    "callback_department_line": "Called back on the department's registered line",
    "supervisor_confirmed": "Confirmed by the person's department head",
}
