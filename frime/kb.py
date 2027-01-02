"""SoDesk's knowledge base: how it "learns" without retraining.

* Search runs over APPROVED articles only, in English, Bisaya and Taglish
  (lang.concepts maps local words to one English concept first).
* Each hit gets a match strength from 0 to 1: how much of the question the
  article covers, weighting rare words more. Above the threshold SoDesk answers
  from the article and does not call Claude at all.
* New fixes come from resolved tickets or from knowledge gaps (questions the KB
  could not answer). They start as PENDING and are invisible to search until an
  MIS person other than the author approves them (four-eyes rule).
* A reviewer who changes the text does not approve it in the same step: the
  edited article stays PENDING and needs someone who neither wrote nor edited it.
* Every article's text passes the password filter before it is saved.

Prototype search is keyword-based (BM25-style). Production adds a vector column
(pgvector) and blends both scores; the approval flow stays the same.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter
from datetime import datetime
from typing import Callable

from .config import DEFAULT_DEPARTMENT
from .guardrails import redact_secrets
from .lang import concepts, stem
from .roster import Denied, NotFound, Person

TEXT_FIELDS = ("title", "keywords", "symptoms", "steps", "escalate", "tags", "model")
EDITABLE = TEXT_FIELDS + ("category", "property", "department")
# tags and the device model count like the title: "Epson L3210" or "paper jam" in
# a question points straight at the article written for it.
FIELD_WEIGHTS = {"title": 3.0, "keywords": 3.0, "tags": 3.0, "model": 3.0, "symptoms": 2.0,
                 "steps": 1.0}
LIMITS = {"title": 200, "keywords": 1000, "tags": 300, "model": 200, "symptoms": 2000,
          "steps": 8000, "escalate": 2000}
# Words that describe where or when, not what. They do not count against a match.
NOISE = {stem(w) for w in {
    "front", "desk", "office", "room", "area", "today", "morning", "afternoon", "night",
    "kagabii", "ganina", "kanina", "ugma", "asap", "urgent", "dali", "dayon", "please",
    "since", "yesterday", "now", "help", "issue", "problem", "problema", "concern",
    "guest", "staff", "pag", "ug", "naman", "lang", "nalang", "gyud", "jud", "sir", "maam",
    "department", "dept", "kami", "amo", "among",
}}
# Which machine, not what is wrong with it. "Walay sound akong computer" is about sound, so
# these words count for little in a match (FR-103). With nothing more specific than "not
# working" beside them ("computer not working"), they count in full.
DEVICE = {stem(w) for w in {"computer", "pc", "laptop", "desktop", "kompyuter"}}
DEVICE_WEIGHT = 0.25
JUST_BROKEN = {stem(w) for w in {
    "no", "not", "di", "doesn't", "won't", "may", "on", "notworking", "working", "functioning",
    "dead", "broken",
}}


def _limit(field: str, value: str) -> str:
    value = value if isinstance(value, str) else str(value or "")
    n = LIMITS.get(field)
    if n and len(value) > n:
        raise ValueError(f"{field} is too long ({len(value)} characters, at most {n}).")
    return value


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
            created_by: str | None = None, tags: str = "", model: str = "",
            property: str = "", department: str = DEFAULT_DEPARTMENT,
            replaces: str = "") -> str:
        self._check_category(category)
        property = self.check_property(property)
        department = self.check_department(department)
        title, keywords, symptoms, steps, escalate, tags, model = (
            redact_secrets(_limit(k, v))[0] for k, v in (
                ("title", title), ("keywords", keywords), ("symptoms", symptoms),
                ("steps", steps), ("escalate", escalate), ("tags", tags), ("model", model)))
        if not title.strip() or not steps.strip():
            raise ValueError("An article needs a title and steps.")
        cur = self.conn.execute(
            "INSERT INTO kb_articles (title,category,keywords,symptoms,steps,escalate,status,"
            "source,source_ticket,created_by,created_at,tags,model,property,department,replaces)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (title, category, keywords, symptoms, steps, escalate, status, source,
             source_ticket, created_by, self.clock().isoformat(), tags, model, property,
             department, replaces))
        no = _kb_no(cur.lastrowid)
        self.conn.execute("UPDATE kb_articles SET kb_no=? WHERE id=?", (no, cur.lastrowid))
        if status == "approved":
            self.conn.execute("UPDATE kb_articles SET reviewed_at=created_at WHERE id=?",
                              (cur.lastrowid,))
        self.conn.commit()
        return no

    def review(self, kb_no: str, reviewer: Person, approve: bool, note: str = "",
               edits: dict | None = None) -> dict:
        if not reviewer.is_approver:
            raise Denied("Only MIS approvers (Dy, Manuel and Giovanni) can approve or reject "
                         "knowledge base fixes.")
        art = self.get(kb_no)
        if art["status"] != "pending":
            raise Denied(f"{kb_no} is already {art['status']}.")
        if self.four_eyes and art["created_by"] == reviewer.person_id:
            raise Denied("Another MIS person must approve this fix (nobody approves their own).")
        if self.four_eyes and reviewer.person_id in self._editors(art):
            raise Denied("You edited this fix, so another MIS person must approve it.")
        changes = self._changes(art, edits) if approve else {}
        if changes:
            # Approving with new text would mean nobody else checked that text.
            # Save the edit and leave the article pending for another person.
            for k, v in changes.items():
                self.conn.execute(f"UPDATE kb_articles SET {k}=? WHERE kb_no=?", (v, kb_no))
            editors = self._editors(art) + [reviewer.person_id]
            self.conn.execute(
                "UPDATE kb_articles SET edited_by=?, edited_at=? WHERE kb_no=?",
                (",".join(dict.fromkeys(editors)), self.clock().isoformat(), kb_no))
            if self.four_eyes:
                self.conn.execute("UPDATE kb_articles SET review_note=? WHERE kb_no=?",
                                  (note, kb_no))
                self.conn.commit()
                return self.get(kb_no)
        self.conn.execute(
            "UPDATE kb_articles SET status=?, reviewed_by=?, reviewed_at=?, review_note=?"
            " WHERE kb_no=?",
            ("approved" if approve else "rejected", reviewer.person_id,
             self.clock().isoformat(), note, kb_no))
        if approve:
            self._retire_replaced(art, reviewer.person_id)
        self.conn.commit()
        return self.get(kb_no)

    def _retire_replaced(self, art: dict, by: str) -> list[str]:
        """An approved rewrite takes the place of the article(s) it replaces."""
        done = []
        for old in [x for x in (art.get("replaces") or "").split(",") if x]:
            r = self.conn.execute("SELECT status FROM kb_articles WHERE kb_no=?", (old,)).fetchone()
            if r is not None and r["status"] == "approved" and old != art["kb_no"]:
                self.conn.execute(
                    "UPDATE kb_articles SET status='retired', review_note=? WHERE kb_no=?",
                    (f"Replaced by {art['kb_no']} ({by})", old))
                done.append(old)
        return done

    def apply_pack(self, name: str, data: dict, status: str = "approved",
                   author_id: str = "MA01") -> dict | None:
        """Load a shipped article pack once (frime/data/kb_packs/*.json): seed.json's
        article fields, plus `_replaces` {new title: old title}. Approved packs retire
        the articles they rewrite at once; pending ones when each is approved. Only
        untouched seed articles are retired: one MIS has edited stays as it is."""
        if self.conn.execute("SELECT 1 FROM kb_packs WHERE name=?", (name,)).fetchone():
            return None
        replaces = data.get("_replaces") or {}
        added, retired, skipped = [], [], []
        for a in data.get("kb_articles", []):
            old_title = replaces.get(a["title"])
            old = None
            if old_title:
                r = self.conn.execute(
                    "SELECT * FROM kb_articles WHERE lower(title)=lower(?) AND status='approved'"
                    " AND source='seed' AND edited_by='' ORDER BY id LIMIT 1",
                    (old_title,)).fetchone()
                old = dict(r) if r else None
            dup = self.find_by_title(a["title"])
            if dup and not (old and dup["kb_no"] == old["kb_no"]):
                skipped.append(a["title"])
                continue
            no = self.add(title=a["title"], category=a.get("category", "other"),
                          steps=a["steps"], keywords=a.get("keywords", ""),
                          symptoms=a.get("symptoms", ""), escalate=a.get("escalate", ""),
                          tags=a.get("tags", ""), model=a.get("model", ""),
                          property=a.get("property", ""),
                          department=a.get("department", DEFAULT_DEPARTMENT),
                          status=status, source="pack", created_by=author_id,
                          replaces=old["kb_no"] if old else "")
            added.append(no)
            if status == "approved" and old:
                retired += self._retire_replaced(self.get(no), "pack " + name)
        self.conn.execute("INSERT INTO kb_packs (name,applied_at,status,added,retired)"
                          " VALUES (?,?,?,?,?)",
                          (name, self.clock().isoformat(), status, json.dumps(added),
                           json.dumps(retired)))
        self.conn.commit()
        return {"name": name, "status": status, "added": added, "retired": retired,
                "skipped": skipped}

    @staticmethod
    def _editors(art: dict) -> list[str]:
        return [p for p in (art.get("edited_by") or "").split(",") if p]

    def _changes(self, art: dict, edits: dict | None) -> dict:
        """Fields whose new text actually differs (the page always sends its boxes)."""
        out = {}
        for k, v in (edits or {}).items():
            if k not in EDITABLE or not isinstance(v, str):
                continue
            # Empty boxes keep the old text, except the optional fields, which
            # an editor may clear on purpose ("all sites", no model, no tags).
            if not v.strip() and k not in ("tags", "model", "property", "escalate", "keywords"):
                continue
            if k == "category":
                v = v.strip()
                self._check_category(v)   # an approver can't set a made-up category
            elif k == "property":
                v = self.check_property(v)
            elif k == "department":
                v = self.check_department(v)
            else:
                v = redact_secrets(_limit(k, v.strip()))[0]
            if v != (art.get(k) or "").strip():
                out[k] = v
        return out

    def retire(self, kb_no: str, admin: Person, note: str = "") -> dict:
        if not admin.is_admin:
            raise Denied("Only the MIS Head can retire an article.")
        self.conn.execute("UPDATE kb_articles SET status='retired', review_note=? WHERE kb_no=?",
                          (note, kb_no))
        self.conn.commit()
        return self.get(kb_no)

    def feedback(self, kb_no: str, helpful: bool, person_id: str | None = None) -> bool:
        """One vote per person, on approved articles only (FR-14). A person who
        changes their mind moves their vote. Returns whether a count changed."""
        art = self.get(kb_no)
        if art["status"] != "approved":
            raise Denied(f"{kb_no} is {art['status']}; only approved articles take feedback.")
        col = "helpful" if helpful else "not_helpful"
        if person_id:
            prev = self.conn.execute("SELECT helpful FROM kb_votes WHERE kb_no=? AND person_id=?",
                                     (kb_no, person_id)).fetchone()
            if prev is not None and bool(prev["helpful"]) == helpful:
                return False
            if prev is not None:
                old = "helpful" if prev["helpful"] else "not_helpful"
                self.conn.execute(f"UPDATE kb_articles SET {old}=MAX({old}-1,0) WHERE kb_no=?",
                                  (kb_no,))
            self.conn.execute(
                "INSERT INTO kb_votes (kb_no,person_id,helpful,ts) VALUES (?,?,?,?)"
                " ON CONFLICT(kb_no,person_id) DO UPDATE SET helpful=excluded.helpful, ts=excluded.ts",
                (kb_no, person_id, int(helpful), self.clock().isoformat()))
        self.conn.execute(f"UPDATE kb_articles SET {col}={col}+1 WHERE kb_no=?", (kb_no,))
        self.conn.commit()
        return True

    def _check_category(self, category: str) -> None:
        if not self.conn.execute("SELECT 1 FROM categories WHERE code=?", (category,)).fetchone():
            raise ValueError(f"unknown category {category!r}")

    def check_property(self, value: str) -> str:
        """'' (all sites) or comma-separated site codes; "all" means all sites."""
        codes = [c.strip().upper() for c in re.split(r"[,\s]+", value or "") if c.strip()]
        if not codes or codes == ["ALL"]:
            return ""
        known = {r["code"] for r in self.conn.execute("SELECT code FROM properties")}
        bad = [c for c in codes if c not in known]
        if bad:
            raise ValueError(f"unknown property {', '.join(bad)} (use site codes like SMR, "
                             "or leave it empty for all sites)")
        return ",".join(dict.fromkeys(codes))

    @staticmethod
    def check_department(value: str) -> str:
        v = re.sub(r"[^A-Za-z0-9 &/-]", "", (value or "").strip())[:40]
        return v.upper() if v else DEFAULT_DEPARTMENT

    def create(self, author: Person, fields: dict, source: str = "manual",
               replaces: str = "") -> str:
        """An article an MIS person writes in the app or imports. It starts PENDING:
        another MIS approver must approve it before SoDesk answers from it."""
        if not author.is_mis:
            raise Denied("Only MIS staff can write knowledge base articles.")
        f = {k: (fields.get(k) or "") for k in EDITABLE}
        if not isinstance(f["title"], str) or not str(f["title"]).strip():
            raise ValueError("An article needs a title.")
        if not str(f["steps"]).strip():
            raise ValueError("An article needs steps.")
        return self.add(title=str(f["title"]).strip(), category=str(f["category"] or "other"),
                        steps=str(f["steps"]).strip(), keywords=str(f["keywords"]),
                        symptoms=str(f["symptoms"]), escalate=str(f["escalate"]),
                        tags=str(f["tags"]), model=str(f["model"]),
                        property=str(f["property"]), department=str(f["department"]),
                        status="pending", source=source, created_by=author.person_id,
                        replaces=replaces)

    def edit(self, kb_no: str, editor: Person, edits: dict, note: str = "") -> dict:
        """Change an article's text. With the four-eyes rule on, an approved article
        goes back to PENDING (out of answers) until another MIS approver, who is
        neither its author nor an editor, approves the new text."""
        if not editor.is_mis:
            raise Denied("Only MIS staff can edit knowledge base articles.")
        art = self.get(kb_no)
        if art["status"] not in ("approved", "pending"):
            raise Denied(f"{kb_no} is {art['status']}; it can't be edited.")
        changes = self._changes(art, edits)
        if not changes:
            return art
        for k, v in changes.items():
            self.conn.execute(f"UPDATE kb_articles SET {k}=? WHERE kb_no=?", (v, kb_no))
        editors = self._editors(art) + [editor.person_id]
        self.conn.execute("UPDATE kb_articles SET edited_by=?, edited_at=? WHERE kb_no=?",
                          (",".join(dict.fromkeys(editors)), self.clock().isoformat(), kb_no))
        if art["status"] == "approved" and self.four_eyes:
            self.conn.execute(
                "UPDATE kb_articles SET status='pending', reviewed_by=NULL, review_note=?"
                " WHERE kb_no=?", (note or "Edited; waiting for another approver.", kb_no))
        self.conn.commit()
        return self.get(kb_no)

    def find_by_title(self, title: str) -> dict | None:
        r = self.conn.execute(
            "SELECT * FROM kb_articles WHERE lower(trim(title))=lower(trim(?))"
            " AND status IN ('pending','approved') ORDER BY id LIMIT 1", (title,)).fetchone()
        return dict(r) if r else None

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

    def search(self, query: str, limit: int = 5, property: str | None = None,
               department: str | None = None) -> list[dict]:
        """Approved articles for a question. property: the asker's site; articles
        written for other sites only are left out (empty property = all sites).
        department: only that department's articles (None = all)."""
        docs = [d for d in self.list("approved")
                if (not property or not d.get("property")
                    or property in d["property"].split(","))
                and (not department or (d.get("department") or DEFAULT_DEPARTMENT) == department)]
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
        specific = any(t not in DEVICE | JUST_BROKEN for t in q_terms)

        def idf(t: str) -> float:
            rare = math.log(1 + n / (1 + df.get(t, 0)))
            return rare * DEVICE_WEIGHT if specific and t in DEVICE else rare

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
                    "symptoms": d["symptoms"], "model": d.get("model") or "",
                    "tags": d.get("tags") or "", "property": d.get("property") or "",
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
