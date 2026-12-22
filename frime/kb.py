"""FRIME AI's knowledge base: how it "learns" without retraining.

* Search runs over APPROVED articles only, in English, Bisaya and Taglish
  (lang.concepts maps local words to one English concept first).
* Each hit gets a match strength from 0 to 1: how much of the question the
  article covers, weighting rare words more. Above the threshold FRIME AI answers
  from the article and does not call Claude at all.
* New fixes come from resolved tickets or from knowledge gaps (questions the KB
  could not answer). They start as PENDING and are invisible to search until an
  MIS person other than the author approves them (four-eyes rule).

Prototype search is keyword-based (BM25-style). Production adds a vector column
(pgvector) and blends both scores; the approval flow stays the same.
"""

from __future__ import annotations

import math
import sqlite3
from collections import Counter
from datetime import datetime
from typing import Callable

from .lang import concepts, stem
from .roster import Denied, NotFound, Person

FIELD_WEIGHTS = {"title": 3.0, "keywords": 3.0, "symptoms": 2.0, "steps": 1.0}
# Words that describe where or when, not what. They do not count against a match.
NOISE = {stem(w) for w in {
    "front", "desk", "office", "room", "area", "today", "morning", "afternoon", "night",
    "kagabii", "ganina", "kanina", "ugma", "asap", "urgent", "dali", "dayon", "please",
    "since", "yesterday", "now", "help", "issue", "problem", "problema", "concern",
    "guest", "staff", "pag", "ug", "naman", "lang", "nalang", "gyud", "jud", "sir", "maam",
    "department", "dept", "kami", "amo", "among",
}}


def _kb_no(rowid: int) -> str:
    return f"KB-{rowid:04d}"


class KnowledgeBase:
    def __init__(self, conn: sqlite3.Connection, clock: Callable[[], datetime],
                 four_eyes: bool = True):
        self.conn = conn
        self.clock = clock
        self.four_eyes = four_eyes

    # ---------- writing ----------
    def add(self, *, title: str, category: str, steps: str, keywords: str = "",
            symptoms: str = "", escalate: str = "", status: str = "pending",
            source: str = "seed", source_ticket: str | None = None,
            created_by: str | None = None) -> str:
        cur = self.conn.execute(
            "INSERT INTO kb_articles (title,category,keywords,symptoms,steps,escalate,status,"
            "source,source_ticket,created_by,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (title, category, keywords, symptoms, steps, escalate, status, source,
             source_ticket, created_by, self.clock().isoformat()))
        no = _kb_no(cur.lastrowid)
        self.conn.execute("UPDATE kb_articles SET kb_no=? WHERE id=?", (no, cur.lastrowid))
        if status == "approved":
            self.conn.execute("UPDATE kb_articles SET reviewed_at=created_at WHERE id=?",
                              (cur.lastrowid,))
        self.conn.commit()
        return no

    def review(self, kb_no: str, reviewer: Person, approve: bool, note: str = "",
               edits: dict | None = None) -> dict:
        if not reviewer.is_mis:
            raise Denied("Only MIS staff can approve knowledge base articles.")
        art = self.get(kb_no)
        if art["status"] != "pending":
            raise Denied(f"{kb_no} is already {art['status']}.")
        if self.four_eyes and art["created_by"] == reviewer.person_id:
            raise Denied("Another MIS person must approve this fix (nobody approves their own).")
        if approve and edits:
            allowed = {k: v for k, v in edits.items()
                       if k in ("title", "keywords", "symptoms", "steps", "escalate", "category")
                       and isinstance(v, str) and v.strip()}
            for k, v in allowed.items():
                self.conn.execute(f"UPDATE kb_articles SET {k}=? WHERE kb_no=?", (v, kb_no))
        self.conn.execute(
            "UPDATE kb_articles SET status=?, reviewed_by=?, reviewed_at=?, review_note=?"
            " WHERE kb_no=?",
            ("approved" if approve else "rejected", reviewer.person_id,
             self.clock().isoformat(), note, kb_no))
        self.conn.commit()
        return self.get(kb_no)

    def retire(self, kb_no: str, admin: Person, note: str = "") -> dict:
        if not admin.is_admin:
            raise Denied("Only the MIS Head can retire an article.")
        self.conn.execute("UPDATE kb_articles SET status='retired', review_note=? WHERE kb_no=?",
                          (note, kb_no))
        self.conn.commit()
        return self.get(kb_no)

    def feedback(self, kb_no: str, helpful: bool) -> None:
        col = "helpful" if helpful else "not_helpful"
        self.conn.execute(f"UPDATE kb_articles SET {col}={col}+1 WHERE kb_no=?", (kb_no,))
        self.conn.commit()

    def record_view(self, kb_no: str) -> None:
        self.conn.execute("UPDATE kb_articles SET views=views+1 WHERE kb_no=?", (kb_no,))
        self.conn.commit()

    # ---------- reading ----------
    def get(self, kb_no: str) -> dict:
        r = self.conn.execute("SELECT * FROM kb_articles WHERE kb_no=?", (kb_no,)).fetchone()
        if r is None:
            raise NotFound(f"No article {kb_no}.")
        return dict(r)

    def list(self, status: str | None = "approved") -> list[dict]:
        if status:
            rows = self.conn.execute("SELECT * FROM kb_articles WHERE status=? ORDER BY id",
                                     (status,))
        else:
            rows = self.conn.execute("SELECT * FROM kb_articles ORDER BY id")
        return [dict(r) for r in rows]

    def search(self, query: str, limit: int = 5) -> list[dict]:
        docs = self.list("approved")
        q_terms = [t for t in dict.fromkeys(concepts(query)) if t not in NOISE]
        if not docs or not q_terms:
            return []
        fields = []
        df: Counter = Counter()
        for d in docs:
            f = {name: Counter(concepts(d[name])) for name in FIELD_WEIGHTS}
            fields.append(f)
            df.update(set().union(*[set(c) for c in f.values()]))
        n = len(docs)

        def idf(t: str) -> float:
            return math.log(1 + n / (1 + df.get(t, 0)))

        total_weight = sum(idf(t) for t in q_terms)
        hits = []
        for d, f in zip(docs, fields):
            score = 0.0
            covered = 0.0
            for t in q_terms:
                best = 0.0
                for name, w in FIELD_WEIGHTS.items():
                    tf = f[name].get(t, 0)
                    if tf:
                        score += idf(t) * w * (tf / (tf + 1.2)) * 2.2
                        best = max(best, w)
                covered += idf(t) * min(1.0, best / 3.0)
            if score > 0:
                hits.append({
                    "kb_no": d["kb_no"], "title": d["title"], "category": d["category"],
                    "score": round(score, 3), "strength": round(covered / total_weight, 3),
                    "symptoms": d["symptoms"],
                })
        hits.sort(key=lambda h: (-h["strength"], -h["score"]))
        return hits[:limit]

    # ---------- knowledge gaps ----------
    def log_gap(self, question: str, category: str | None, answer: str | None) -> int:
        now = self.clock().isoformat()
        q = set(concepts(question)) - NOISE
        for g in self.conn.execute("SELECT * FROM kb_gaps WHERE status='open'"):
            other = set(concepts(g["question"])) - NOISE
            if q and other and len(q & other) / len(q | other) >= 0.6:
                self.conn.execute(
                    "UPDATE kb_gaps SET times_asked=times_asked+1, last_asked=?, last_answer=?"
                    " WHERE id=?", (now, answer, g["id"]))
                self.conn.commit()
                return g["id"]
        cur = self.conn.execute(
            "INSERT INTO kb_gaps (question,category,first_asked,last_asked,last_answer)"
            " VALUES (?,?,?,?,?)", (question, category, now, now, answer))
        self.conn.commit()
        return cur.lastrowid

    def gaps(self, status: str = "open") -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM kb_gaps WHERE status=? ORDER BY times_asked DESC, last_asked DESC",
            (status,))]

    def draft_from_gap(self, gap_id: int, author: Person, title: str, steps: str,
                       category: str, keywords: str = "") -> str:
        if not author.is_mis:
            raise Denied("Only MIS staff can write knowledge base articles.")
        g = self.conn.execute("SELECT * FROM kb_gaps WHERE id=?", (gap_id,)).fetchone()
        if g is None:
            raise NotFound(f"No knowledge gap {gap_id}.")
        no = self.add(title=title, category=category, steps=steps,
                      keywords=keywords or g["question"], symptoms=g["question"],
                      status="pending", source="gap", created_by=author.person_id)
        self.conn.execute("UPDATE kb_gaps SET status='drafted', article_no=? WHERE id=?",
                          (no, gap_id))
        self.conn.commit()
        return no
