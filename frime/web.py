"""FRIME AI web app (standard library only).

    python -m frime.web                 # then open http://127.0.0.1:8770

Prototype sign-in: you pick a sample person from a list and the browser sends
their ID in a header. Anyone can send any ID that way, so the server only accepts
it in demo mode (FRIME_DEMO_MODE=1 or --demo) and refuses every API call
otherwise. Production puts Solea's sign-in in front (see README).

    python -m frime.web --demo          # sample people, this machine only
"""

from __future__ import annotations

import argparse
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .app import FrimeApp
from .guardrails import IDENTITY_METHODS, redact_secrets
from .roster import Denied, NotFound

PAGE = (Path(__file__).parent / "static" / "index.html")


def meta(app: FrimeApp) -> dict:
    c = app.conn
    return {
        "backend": app.model.name,
        "people": [p.__dict__ | {"covers": list(p.covers), "categories": list(p.categories)}
                   for p in app.roster.all()],
        "properties": [dict(r) for r in c.execute("SELECT code,name FROM properties")],
        "categories": [dict(r) for r in c.execute("SELECT code,name FROM categories")],
        "identity_methods": IDENTITY_METHODS,
    }


def route(app: FrimeApp, method: str, path: str, q: dict, person_id: str, body: dict):
    """All JSON endpoints. Identity comes from person_id, checked against the roster."""
    me = app.roster.get(person_id)
    T, K = app.tickets, app.kb

    if path == "/api/chat" and method == "POST":
        return app.frime.handle(me, str(body["message"])[:2000], body.get("session_id"))
    if path == "/api/kb/search":
        query, redacted = redact_secrets(q.get("q", "")[:500])
        hits = K.search(query)
        app.audit.log("kb.search", me.person_id, me.role, q=query, secret_redacted=redacted,
                      top=hits[0]["kb_no"] if hits else None)
        return hits
    if path == "/api/kb" and method == "GET":
        status = q.get("status", "approved")
        if status != "approved":
            app.roster.require_mis(me)
        return K.list(status or None)
    m = re.fullmatch(r"/api/kb/(KB-\d{4})(?:/(\w+))?", path)
    if m:
        no, action = m.groups()
        if method == "GET" and not action:
            art = K.get(no)
            if art["status"] != "approved":
                app.roster.require_mis(me)
            else:
                K.record_view(no)
            return art
        if action == "feedback":
            counted = K.feedback(no, bool(body.get("helpful")), me.person_id)
            app.audit.log("kb.feedback", me.person_id, me.role, kb_no=no,
                          helpful=bool(body.get("helpful")), counted=counted)
            return {"ok": True, "counted": counted}
        if action == "review":
            art = K.review(no, me, bool(body.get("approve")), body.get("note", ""),
                           body.get("edits"))
            if art["status"] == "pending":
                app.audit.log("kb.edited", me.person_id, me.role, kb_no=no,
                              note="edited text waits for another MIS approver")
            else:
                app.audit.log("kb.reviewed", me.person_id, me.role, kb_no=no,
                              approved=art["status"] == "approved")
            return art
        if action == "retire":
            art = K.retire(no, me, body.get("note", ""))
            app.audit.log("kb.retired", me.person_id, me.role, kb_no=no)
            return art
    if path == "/api/gaps":
        app.roster.require_mis(me)
        return K.gaps(q.get("status", "open"))
    m = re.fullmatch(r"/api/gaps/(\d+)/draft", path)
    if m and method == "POST":
        no = K.draft_from_gap(int(m.group(1)), me, body["title"], body["steps"],
                              body.get("category", "other"), body.get("keywords", ""))
        app.audit.log("kb.drafted", me.person_id, me.role, kb_no=no, gap=int(m.group(1)))
        return K.get(no)

    if path == "/api/tickets" and method == "POST":
        return T.create(me, body.get("subject", ""), body.get("description", ""),
                        location=body.get("location", ""),
                        asset_tag=body.get("asset_tag", ""),
                        category=body.get("category") or None,
                        property_code=body.get("property") or None,
                        contact_name=body.get("contact_name", ""),
                        contact_number=body.get("contact_number", ""))
    if path == "/api/tickets/mine":
        return T.mine(me)
    if path == "/api/queue":
        return T.queue(me, q.get("status", "active") or None, q.get("property") or None,
                       q.get("assigned") or None)
    m = re.fullmatch(r"/api/tickets/(MIS-\d{4}-\d{4})(?:/(\w+))?", path, re.IGNORECASE)
    if m:
        no, action = m.groups()
        if method == "GET" and not action:
            t = T.view(no, me)
            app.audit.log("ticket.viewed", me.person_id, me.role, number=t["number"], via="web")
            return t
        if method != "POST":
            raise ValueError("Use POST for ticket actions.")
        actions = {
            "comment": lambda: T.comment(no, me, body["body"], bool(body.get("internal"))),
            "attend": lambda: T.attend(no, me),
            "assign": lambda: T.assign(no, me, body["to"]),
            "status": lambda: T.set_status(no, me, body["status"], body.get("note", "")),
            "retriage": lambda: T.retriage(no, me, body.get("category") or None,
                                           body.get("priority") or None, body.get("note", "")),
            "verify": lambda: T.verify_identity(no, me, body["method"]),
            "resolve": lambda: T.resolve(no, me, body["resolution"], body.get("kb") or None),
            "confirm": lambda: T.confirm_fixed(no, me),
            "reopen": lambda: T.reopen(no, me, body.get("reason", "")),
        }
        if action not in actions:
            raise NotFound(f"Unknown action {action}.")
        return actions[action]()
    if path == "/api/dashboard":
        app.roster.require_mis(me)
        return app.dashboard()
    if path == "/api/audit":
        app.roster.require_mis(me)
        return app.audit.recent(int(q.get("n", 60)))
    raise NotFound(f"No such endpoint {method} {path}.")


def handle(app: FrimeApp, method: str, raw_path: str, person_id: str,
           body_text: str = "") -> tuple[int, object]:
    """One API call: (HTTP status, JSON-able result). Used by the web server and
    by the in-browser build (frime/browser.py)."""
    url = urlparse(raw_path)
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    if not getattr(app.settings, "demo_mode", False):
        # The "Signed in as" picker is trust-me sign-in. Outside demo mode there
        # is no sign-in yet, so nobody gets in.
        return 401, {"error": "Sign-in is not set up on this server. FRIME AI only runs "
                              "with sample people in demo mode (FRIME_DEMO_MODE=1)."}
    try:
        if url.path == "/api/meta":
            return 200, meta(app)
        if len(body_text) > 64_000:
            raise ValueError("Request too large.")
        body = json.loads(body_text) if (method == "POST" and body_text) else {}
        return 200, route(app, method, url.path, q, person_id, body)
    except Denied as exc:
        # FR-06: every refusal is in the audit log, with who tried what.
        try:
            role = app.roster.get(person_id).role
        except NotFound:
            role = None
        app.audit.log("access.denied", person_id or None, role, method=method, path=url.path,
                      reason=str(exc))
        return 403, {"error": str(exc)}
    except NotFound as exc:
        return 404, {"error": str(exc)}
    except (ValueError, KeyError, TypeError) as exc:
        return 400, {"error": f"Bad request: {exc}"}


def make_handler(app: FrimeApp, lock: threading.Lock):
    class Handler(BaseHTTPRequestHandler):
        server_version = "FRIME-AI-prototype"

        def log_message(self, fmt, *args):  # quiet console
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _dispatch(self, method: str) -> None:
            if method == "GET" and urlparse(self.path).path in ("/", "/index.html"):
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            n = int(self.headers.get("Content-Length") or 0)
            body_text = self.rfile.read(min(n, 64_001)).decode("utf-8", "replace") if n else ""
            with lock:
                code, obj = handle(app, method, self.path, self.headers.get("X-Person", ""), body_text)
            self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode(),
                       "application/json; charset=utf-8")

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description="FRIME AI web prototype")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--reset", action="store_true", help="delete the database and reseed")
    ap.add_argument("--demo", action="store_true",
                    help="demo mode: trust the sample-person picker (this machine only)")
    args = ap.parse_args()
    from dataclasses import replace
    from .config import load_settings
    settings = load_settings()
    if args.demo:
        settings = replace(settings, demo_mode=True)
    if args.reset and settings.db_path.exists():
        settings.db_path.unlink()
    app = FrimeApp(settings)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(app, threading.Lock()))
    print(f"FRIME AI on http://{args.host}:{args.port}  (model: {app.model.name}, "
          f"db: {settings.db_path})")
    if not settings.demo_mode:
        print("Demo mode is off and there is no real sign-in yet, so every API call is "
              "refused. Use --demo or FRIME_DEMO_MODE=1 to try it with sample people.")
    elif args.host not in ("127.0.0.1", "localhost", "::1"):
        print("WARNING: demo mode on a non-local address. Anyone who can reach this port "
              "can act as any sample person, including the MIS Head.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
