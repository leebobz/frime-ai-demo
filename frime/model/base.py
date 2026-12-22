"""The one seam between FRIME AI and the model.

FRIME AI only calls the model when its own knowledge base has no good answer.
Everything else (search, triage, routing, tickets, approvals, guardrails, the
audit log) is plain code, so swapping Claude for another model means one new
adapter and nothing else.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


class ModelError(Exception):
    """The model backend failed (no credentials, network, API error, refusal)."""


@dataclass
class FallbackRequest:
    question: str            # already redacted
    lang: str                # en / ceb / tl
    category: str            # FRIME AI's triage guess
    near_misses: list[dict] = field(default_factory=list)  # partial KB hits, for context
    history: list[dict] = field(default_factory=list)      # recent turns: {"speaker","text"}


class ModelAdapter(Protocol):
    name: str

    def answer(self, req: FallbackRequest) -> str:
        """Return a short tier-1 answer: safe user-level checks only."""
        ...
