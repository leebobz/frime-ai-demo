"""FRIME AI's own database (SQLite for the prototype).

Production: the same tables on PostgreSQL, with the pgvector extension adding an
embedding column to kb_articles for semantic search (see README).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS properties (
  code TEXT PRIMARY KEY, name TEXT NOT NULL, aliases TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS categories (code TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS people (
  person_id TEXT PRIMARY KEY, name TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('staff','tech','admin')),
  property TEXT NOT NULL, dept TEXT NOT NULL, tier TEXT,
  covers TEXT NOT NULL DEFAULT '[]', categories TEXT NOT NULL DEFAULT '[]',
  active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS kb_articles (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kb_no TEXT UNIQUE,
  title TEXT NOT NULL, category TEXT NOT NULL, keywords TEXT NOT NULL DEFAULT '',
  symptoms TEXT NOT NULL DEFAULT '', steps TEXT NOT NULL, escalate TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL CHECK (status IN ('pending','approved','rejected','retired')),
  source TEXT NOT NULL DEFAULT 'seed', source_ticket TEXT,
  created_by TEXT, created_at TEXT NOT NULL, reviewed_by TEXT, reviewed_at TEXT,
  review_note TEXT, views INTEGER NOT NULL DEFAULT 0,
  helpful INTEGER NOT NULL DEFAULT 0, not_helpful INTEGER NOT NULL DEFAULT 0);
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
  resolution TEXT, kb_ref TEXT);
CREATE TABLE IF NOT EXISTS ticket_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER NOT NULL REFERENCES tickets(id),
  ts TEXT NOT NULL, actor_id TEXT NOT NULL, kind TEXT NOT NULL,
  internal INTEGER NOT NULL DEFAULT 0, body TEXT NOT NULL DEFAULT '', meta TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS chat_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, ts TEXT NOT NULL,
  person_id TEXT NOT NULL, speaker TEXT NOT NULL, text TEXT NOT NULL,
  answer_source TEXT, kb_no TEXT, ticket_no TEXT, lang TEXT);
CREATE TABLE IF NOT EXISTS kb_gaps (
  id INTEGER PRIMARY KEY AUTOINCREMENT, question TEXT NOT NULL, category TEXT,
  times_asked INTEGER NOT NULL DEFAULT 1, first_asked TEXT NOT NULL, last_asked TEXT NOT NULL,
  last_answer TEXT, status TEXT NOT NULL DEFAULT 'open', article_no TEXT);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, actor_id TEXT, role TEXT,
  event TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS ix_tickets_status ON tickets(status);
CREATE INDEX IF NOT EXISTS ix_events_ticket ON ticket_events(ticket_id);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def is_seeded(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT COUNT(*) FROM people").fetchone()[0] > 0


def load_reference(conn: sqlite3.Connection, seed: dict) -> None:
    """Properties, categories and people. Tickets and KB go through the services."""
    for p in seed["properties"]:
        conn.execute("INSERT INTO properties VALUES (?,?,?)",
                     (p["code"], p["name"], json.dumps(p.get("aliases", []))))
    for c in seed["categories"]:
        conn.execute("INSERT INTO categories VALUES (?,?)", (c["code"], c["name"]))
    for p in seed["people"]:
        conn.execute(
            "INSERT INTO people (person_id,name,role,property,dept,tier,covers,categories)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (p["person_id"], p["name"], p["role"], p["property"], p["dept"], p.get("tier"),
             json.dumps(p.get("covers", [])), json.dumps(p.get("categories", []))))
    conn.commit()
