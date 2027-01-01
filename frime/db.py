"""SoDesk's own database (SQLite for the prototype).

Production: the same tables on PostgreSQL, with the pgvector extension adding an
embedding column to kb_articles for semantic search (see README).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS properties (
  code TEXT PRIMARY KEY, name TEXT NOT NULL, aliases TEXT NOT NULL DEFAULT '[]',
  area_head TEXT);
CREATE TABLE IF NOT EXISTS categories (code TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS people (
  person_id TEXT PRIMARY KEY, name TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('staff','tech','admin')),
  property TEXT NOT NULL, dept TEXT NOT NULL, tier TEXT,
  covers TEXT NOT NULL DEFAULT '[]', categories TEXT NOT NULL DEFAULT '[]',
  active INTEGER NOT NULL DEFAULT 1, title TEXT NOT NULL DEFAULT '',
  approver INTEGER NOT NULL DEFAULT 0, all_sites TEXT NOT NULL DEFAULT '[]',
  contact TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS kb_articles (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kb_no TEXT UNIQUE,
  title TEXT NOT NULL, category TEXT NOT NULL, keywords TEXT NOT NULL DEFAULT '',
  symptoms TEXT NOT NULL DEFAULT '', steps TEXT NOT NULL, escalate TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL CHECK (status IN ('pending','approved','rejected','retired')),
  source TEXT NOT NULL DEFAULT 'seed', source_ticket TEXT,
  created_by TEXT, created_at TEXT NOT NULL, reviewed_by TEXT, reviewed_at TEXT,
  review_note TEXT, edited_by TEXT NOT NULL DEFAULT '', edited_at TEXT,
  views INTEGER NOT NULL DEFAULT 0,
  helpful INTEGER NOT NULL DEFAULT 0, not_helpful INTEGER NOT NULL DEFAULT 0,
  tags TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '',
  property TEXT NOT NULL DEFAULT '', department TEXT NOT NULL DEFAULT 'MIS',
  replaces TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS kb_packs (
  name TEXT PRIMARY KEY, applied_at TEXT NOT NULL, status TEXT NOT NULL,
  added TEXT NOT NULL DEFAULT '[]', retired TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS kb_manuals (
  id INTEGER PRIMARY KEY AUTOINCREMENT, man_no TEXT UNIQUE,
  title TEXT NOT NULL, model TEXT NOT NULL DEFAULT '', property TEXT NOT NULL DEFAULT '',
  tags TEXT NOT NULL DEFAULT '', department TEXT NOT NULL DEFAULT 'MIS',
  filename TEXT NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL,
  content BLOB NOT NULL, pages INTEGER, reader TEXT NOT NULL DEFAULT '',
  text_chars INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','retired')),
  uploaded_by TEXT NOT NULL, uploaded_at TEXT NOT NULL, retired_by TEXT, retired_at TEXT);
CREATE TABLE IF NOT EXISTS kb_chunks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, manual_id INTEGER NOT NULL REFERENCES kb_manuals(id),
  seq INTEGER NOT NULL, page INTEGER, text TEXT NOT NULL, terms TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tickets (
  id INTEGER PRIMARY KEY AUTOINCREMENT, number TEXT UNIQUE NOT NULL,
  requester_id TEXT NOT NULL, property TEXT NOT NULL, dept TEXT NOT NULL,
  location TEXT NOT NULL DEFAULT '', asset_tag TEXT NOT NULL DEFAULT '',
  category TEXT NOT NULL, priority TEXT NOT NULL, subject TEXT NOT NULL,
  description TEXT NOT NULL, status TEXT NOT NULL, assigned_to TEXT,
  channel TEXT NOT NULL DEFAULT 'portal', triage_reason TEXT NOT NULL DEFAULT '',
  identity_required INTEGER NOT NULL DEFAULT 0, identity_verified_by TEXT,
  identity_method TEXT, created_at TEXT NOT NULL, attend_due TEXT NOT NULL,
  resolve_due TEXT NOT NULL, first_attended_at TEXT, resolved_at TEXT, closed_at TEXT,
  resolution TEXT, kb_ref TEXT, reopened_at TEXT,
  contact_name TEXT NOT NULL DEFAULT '', contact_number TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS ticket_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER NOT NULL REFERENCES tickets(id),
  ts TEXT NOT NULL, actor_id TEXT NOT NULL, kind TEXT NOT NULL,
  internal INTEGER NOT NULL DEFAULT 0, body TEXT NOT NULL DEFAULT '', meta TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS ticket_photos (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER NOT NULL REFERENCES tickets(id),
  uploaded_by TEXT NOT NULL, uploaded_at TEXT NOT NULL, size INTEGER NOT NULL,
  content BLOB, removed_by TEXT, removed_at TEXT);
CREATE TABLE IF NOT EXISTS chat_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, ts TEXT NOT NULL,
  person_id TEXT NOT NULL, speaker TEXT NOT NULL, text TEXT NOT NULL,
  answer_source TEXT, kb_no TEXT, ticket_no TEXT, lang TEXT);
CREATE TABLE IF NOT EXISTS kb_gaps (
  id INTEGER PRIMARY KEY AUTOINCREMENT, question TEXT NOT NULL, category TEXT,
  times_asked INTEGER NOT NULL DEFAULT 1, first_asked TEXT NOT NULL, last_asked TEXT NOT NULL,
  last_answer TEXT, status TEXT NOT NULL DEFAULT 'open', article_no TEXT);
CREATE TABLE IF NOT EXISTS kb_votes (
  kb_no TEXT NOT NULL, person_id TEXT NOT NULL, helpful INTEGER NOT NULL, ts TEXT NOT NULL,
  PRIMARY KEY (kb_no, person_id));
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, actor_id TEXT, role TEXT,
  event TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS ix_tickets_status ON tickets(status);
CREATE INDEX IF NOT EXISTS ix_events_ticket ON ticket_events(ticket_id);
CREATE INDEX IF NOT EXISTS ix_photos_ticket ON ticket_photos(ticket_id);
CREATE INDEX IF NOT EXISTS ix_chunks_manual ON kb_chunks(manual_id);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns that older prototype databases don't have yet."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(kb_articles)")}
    if "edited_by" not in cols:
        conn.execute("ALTER TABLE kb_articles ADD COLUMN edited_by TEXT NOT NULL DEFAULT ''")
    if "edited_at" not in cols:
        conn.execute("ALTER TABLE kb_articles ADD COLUMN edited_at TEXT")
    # Knowledge base fields added Dec 29 2026: tags, device model, site, department.
    for col, ddl in (("tags", "TEXT NOT NULL DEFAULT ''"), ("model", "TEXT NOT NULL DEFAULT ''"),
                     ("property", "TEXT NOT NULL DEFAULT ''"),
                     ("department", "TEXT NOT NULL DEFAULT 'MIS'"),
                     ("replaces", "TEXT NOT NULL DEFAULT ''")):
        if col not in cols:
            conn.execute(f"ALTER TABLE kb_articles ADD COLUMN {col} {ddl}")
    pcols = {r["name"] for r in conn.execute("PRAGMA table_info(people)")}
    for col, ddl in (("title", "TEXT NOT NULL DEFAULT ''"),
                     ("approver", "INTEGER NOT NULL DEFAULT 0"),
                     ("all_sites", "TEXT NOT NULL DEFAULT '[]'"),
                     ("contact", "TEXT NOT NULL DEFAULT ''")):
        if col not in pcols:
            conn.execute(f"ALTER TABLE people ADD COLUMN {col} {ddl}")
    if "area_head" not in {r["name"] for r in conn.execute("PRAGMA table_info(properties)")}:
        conn.execute("ALTER TABLE properties ADD COLUMN area_head TEXT")
    tcols = {r["name"] for r in conn.execute("PRAGMA table_info(tickets)")}
    if "reopened_at" not in tcols:
        conn.execute("ALTER TABLE tickets ADD COLUMN reopened_at TEXT")
    for col in ("contact_name", "contact_number"):
        if col not in tcols:
            conn.execute(f"ALTER TABLE tickets ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
    conn.commit()


def is_seeded(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT COUNT(*) FROM people").fetchone()[0] > 0


def load_reference(conn: sqlite3.Connection, seed: dict) -> None:
    """Properties, categories and people. Tickets and KB go through the services."""
    for p in seed["properties"]:
        conn.execute("INSERT INTO properties (code,name,aliases,area_head) VALUES (?,?,?,?)",
                     (p["code"], p["name"], json.dumps(p.get("aliases", [])), p.get("area_head")))
    for c in seed["categories"]:
        conn.execute("INSERT INTO categories VALUES (?,?)", (c["code"], c["name"]))
    for p in seed["people"]:
        conn.execute(
            "INSERT INTO people (person_id,name,role,property,dept,tier,covers,categories,title,"
            "approver,all_sites,contact) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (p["person_id"], p["name"], p["role"], p["property"], p["dept"], p.get("tier"),
             json.dumps(p.get("covers", [])), json.dumps(p.get("categories", [])),
             p.get("title", ""), int(bool(p.get("approver"))), json.dumps(p.get("all_sites", [])),
             p.get("contact", "")))
    conn.commit()
