"""Printer and device manuals (PDF) in SoDesk's knowledge base.

* Only MIS staff upload. Each manual is tagged with the device model it is for,
  the site(s) that have that device (empty = all sites) and free tags.
* The PDF itself is kept in the database (so the server needs no new folder) and
  its text is read once, at upload, passed through the password filter and cut
  into short chunks for search. Manuals often print default admin passwords;
  those never reach search, chat or the model.
* SoDesk never sends a whole manual to the model. For a question it can't answer
  from an approved article, it picks the few chunks that match best and sends only
  those, inside a fixed character budget (see `snippets()`).
* Manuals don't need the four-eyes approval that articles do: they are the maker's
  own text, they are never shown as an MIS-approved answer, and staff can open the
  PDF itself. Approved articles stay the only "no AI" answers.
"""

from __future__ import annotations

import base64
import hashlib
import math
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from .config import DEFAULT_DEPARTMENT
from .guardrails import redact_secrets
from .lang import concepts, raw_tokens
from .pdftext import PDFError, extract_pages
from .roster import Denied, NotFound, Person

CHUNK_CHARS = 700          # stored chunk size; snippets sent to the model are cut further
MAX_CHUNKS = 4000          # per manual (about 2,800 characters a page x 1,000 pages)
MIN_SCORE = 1.0


@dataclass
class FileResult:
    """A file to send as-is (the web server) or as base64 (the in-browser build)."""
    data: bytes
    filename: str
    content_type: str = "application/pdf"

    def as_json(self) -> dict:
        return {"file": base64.b64encode(self.data).decode("ascii"), "filename": self.filename,
                "content_type": self.content_type}


def _man_no(rowid: int) -> str:
    return f"MAN-{rowid:04d}"


def model_keys(model: str) -> set[str]:
    """The parts of a model name that identify it: words with a digit in them
    ("L3210", "M404dn", "TM-T82"), so "Epson L3210" matches "yung L3210 namin"."""
    keys = set()
    for tok in raw_tokens(model or ""):
        tok = tok.strip("-'")
        if len(tok) >= 3 and any(c.isdigit() for c in tok) and any(c.isalpha() for c in tok):
            keys.add(tok)
    return keys


def mentions_model(text: str, model: str) -> bool:
    keys = model_keys(model)
    if not keys:
        return False
    words = {t.strip("-'") for t in raw_tokens(text or "")}
    for k in keys:
        for w in words:
            if w == k or (len(w) >= 4 and (k.startswith(w) or w.startswith(k))):
                return True
    return False


def chunk_pages(pages: list[tuple[int | None, str]], size: int = CHUNK_CHARS) -> list[tuple[int | None, str]]:
    """Cut page text into chunks of about `size` characters, on paragraph or line
    breaks where possible, never across pages."""
    out: list[tuple[int | None, str]] = []
    for page, text in pages:
        buf = ""
        for para in re.split(r"\n\s*\n|\n", text):
            para = para.strip()
            if not para:
                continue
            while len(para) > size:            # one very long line
                cut = para.rfind(" ", 0, size)
                cut = cut if cut > size // 2 else size
                if buf:
                    out.append((page, buf))
                    buf = ""
                out.append((page, para[:cut].strip()))
                para = para[cut:].strip()
            if len(buf) + len(para) + 1 > size and buf:
                out.append((page, buf))
                buf = ""
            buf = (buf + "\n" + para).strip()
        if buf:
            out.append((page, buf))
    return out


class ManualStore:
    def __init__(self, conn: sqlite3.Connection, clock: Callable[[], datetime],
                 max_mb: int = 20):
        self.conn = conn
        self.clock = clock
        self.max_mb = max_mb

    # ---------- writing ----------
    def upload(self, person: Person, data: bytes, filename: str, title: str, model: str = "",
               property: str = "", tags: str = "", department: str = DEFAULT_DEPARTMENT,
               check_property: Callable[[str], str] | None = None) -> dict:
        if not person.is_mis:
            raise Denied("Only MIS staff can upload manuals.")
        filename = re.sub(r"[^\w.() -]", "_", (filename or "manual.pdf").strip())[-120:] or "manual.pdf"
        if not filename.lower().endswith(".pdf"):
            raise ValueError("Only PDF manuals can be uploaded (the file name must end in .pdf).")
        if not data:
            raise ValueError("The file is empty.")
        if len(data) > self.max_mb * 1024 * 1024:
            raise ValueError(f"The file is larger than {self.max_mb} MB.")
        title = redact_secrets((title or "").strip()[:200])[0]
        if not title:
            raise ValueError("A manual needs a title, e.g. \"Epson L3210 user guide\".")
        model = redact_secrets((model or "").strip()[:200])[0]
        tags = redact_secrets((tags or "").strip()[:300])[0]
        property = check_property(property) if check_property else (property or "")
        department = (department or DEFAULT_DEPARTMENT).strip().upper()[:40] or DEFAULT_DEPARTMENT
        sha = hashlib.sha256(data).hexdigest()
        dup = self.conn.execute("SELECT man_no FROM kb_manuals WHERE sha256=? AND status='active'",
                                (sha,)).fetchone()
        if dup:
            raise ValueError(f"This manual is already uploaded as {dup['man_no']}.")
        try:
            pages, reader = extract_pages(data)
        except PDFError:
            raise
        # The password filter runs on every chunk before it is stored.
        chunks = [(pg, redact_secrets(t)[0]) for pg, t in chunk_pages(pages)][:MAX_CHUNKS]
        text_chars = sum(len(t) for _, t in chunks)
        page_count = max((p for p, _ in pages if p), default=None)
        cur = self.conn.execute(
            "INSERT INTO kb_manuals (title,model,property,tags,department,filename,size,sha256,"
            "content,pages,reader,text_chars,uploaded_by,uploaded_at) VALUES"
            " (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (title, model, property, tags, department, filename, len(data), sha,
             sqlite3.Binary(data), page_count, reader, text_chars, person.person_id,
             self.clock().isoformat()))
        mid = cur.lastrowid
        self.conn.execute("UPDATE kb_manuals SET man_no=? WHERE id=?", (_man_no(mid), mid))
        self.conn.executemany(
            "INSERT INTO kb_chunks (manual_id,seq,page,text,terms) VALUES (?,?,?,?,?)",
            [(mid, i, pg, t, " ".join(concepts(t))) for i, (pg, t) in enumerate(chunks)])
        self.conn.commit()
        return self.get(_man_no(mid))

    def retire(self, man_no: str, person: Person) -> dict:
        m = self.get(man_no)
        if not (person.is_approver or person.is_admin or person.person_id == m["uploaded_by"]):
            raise Denied("Only the person who uploaded a manual, or an MIS approver, can remove it.")
        self.conn.execute("UPDATE kb_manuals SET status='retired', retired_by=?, retired_at=?"
                          " WHERE man_no=?", (person.person_id, self.clock().isoformat(), man_no))
        self.conn.commit()
        return self.get(man_no)

    # ---------- reading ----------
    def get(self, man_no: str) -> dict:
        r = self.conn.execute(
            "SELECT id,man_no,title,model,property,tags,department,filename,size,pages,reader,"
            "text_chars,status,uploaded_by,uploaded_at FROM kb_manuals WHERE man_no=?",
            (man_no,)).fetchone()
        if r is None:
            raise NotFound(f"No manual {man_no}.")
        d = dict(r)
        d["chunks"] = self.conn.execute("SELECT COUNT(*) FROM kb_chunks WHERE manual_id=?",
                                        (d["id"],)).fetchone()[0]
        d["searchable"] = d["text_chars"] > 0
        return d

    def list(self, status: str | None = "active") -> list[dict]:
        rows = self.conn.execute("SELECT man_no FROM kb_manuals" +
                                 (" WHERE status=?" if status else "") + " ORDER BY id",
                                 (status,) if status else ())
        return [self.get(r["man_no"]) for r in rows]

    def file(self, man_no: str) -> FileResult:
        r = self.conn.execute("SELECT content, filename, status FROM kb_manuals WHERE man_no=?",
                              (man_no,)).fetchone()
        if r is None or r["status"] != "active":
            raise NotFound(f"No manual {man_no}.")
        return FileResult(bytes(r["content"]), r["filename"])

    def _visible(self, m: dict, property: str | None, department: str | None) -> bool:
        if m["status"] != "active":
            return False
        if property and m["property"] and property not in m["property"].split(","):
            return False
        if department and (m["department"] or DEFAULT_DEPARTMENT) != department:
            return False
        return True

    def for_text(self, text: str, property: str | None = None, models: list[str] | None = None,
                 limit: int = 3) -> list[dict]:
        """Manuals for a device the person named, or for an article's model."""
        out = []
        for r in self.conn.execute("SELECT man_no,title,model,property,department,status"
                                   " FROM kb_manuals WHERE status='active' ORDER BY id"):
            m = dict(r)
            if not self._visible(m, property, None) or not m["model"]:
                continue
            if mentions_model(text, m["model"]) or any(
                    mentions_model(x, m["model"]) for x in (models or []) if x):
                out.append({"man_no": m["man_no"], "title": m["title"], "model": m["model"]})
        return out[:limit]

    def snippets(self, query: str, property: str | None = None, models: list[str] | None = None,
                 count: int = 3, chars: int = 600, budget: int = 1500) -> list[dict]:
        """The best few manual chunks for a question, inside a character budget.
        A chunk from the manual of a model the question (or the matched article)
        names counts double."""
        q_terms = [t for t in dict.fromkeys(concepts(query)) if len(t) > 1]
        if not q_terms or count <= 0 or budget <= 0:
            return []
        manuals = {r["id"]: dict(r) for r in self.conn.execute(
            "SELECT id,man_no,title,model,property,department,status FROM kb_manuals"
            " WHERE status='active' AND text_chars>0")}
        manuals = {k: m for k, m in manuals.items() if self._visible(m, property, None)}
        if not manuals:
            return []
        marks = ",".join("?" * len(manuals))
        rows = self.conn.execute(f"SELECT manual_id,seq,page,text,terms FROM kb_chunks"
                                 f" WHERE manual_id IN ({marks})", tuple(manuals)).fetchall()
        if not rows:
            return []
        docs = [Counter(r["terms"].split()) for r in rows]
        df: Counter = Counter()
        for d in docs:
            df.update(set(d))
        n = len(docs)
        avg = sum(sum(d.values()) for d in docs) / n or 1.0
        wanted = {mid for mid, m in manuals.items()
                  if mentions_model(query, m["model"])
                  or any(mentions_model(x, m["model"]) for x in (models or []) if x)}
        scored = []
        for r, d in zip(rows, docs):
            length = sum(d.values()) or 1
            score = 0.0
            matched = 0
            for t in q_terms:
                tf = d.get(t, 0)
                if not tf:
                    continue
                matched += 1
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * length / avg))
            if not matched:
                continue
            score *= matched / len(q_terms) + 0.5     # cover more of the question
            if r["manual_id"] in wanted:
                score *= 2.0
            if score >= MIN_SCORE:
                scored.append((score, r))
        scored.sort(key=lambda x: -x[0])
        out, used = [], 0
        for score, r in scored:
            if len(out) >= count or used >= budget:
                break
            m = manuals[r["manual_id"]]
            room = min(chars, budget - used)
            text = redact_secrets(r["text"])[0]
            if len(text) > room:
                cut = text.rfind(" ", 0, room - 1)
                text = text[:cut if cut > room // 2 else room - 1].rstrip() + "…"
            used += len(text)
            out.append({"source": m["man_no"] + (f" p.{r['page']}" if r["page"] else ""),
                        "man_no": m["man_no"], "title": m["title"], "model": m["model"],
                        "page": r["page"], "text": text, "score": round(score, 3)})
        return out
