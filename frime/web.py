"""SoDesk web app (standard library only).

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

import base64
import binascii

from .app import FrimeApp
from .config import PRODUCT_FULL, PRODUCT_NAME
from .guardrails import IDENTITY_METHODS, redact_secrets
from .kbimport import import_text
from .manuals import FileResult
from .roster import Denied, NotFound
from .tickets import PHOTO_MAX_BYTES, PHOTO_MAX_COUNT

BODY_LIMIT = 64_000
IMPORT_LIMIT = 1_100_000
PHOTO_LIMIT = PHOTO_MAX_BYTES * 4 // 3 + 1_000      # base64 JSON; under nginx's default 1 MB
PHOTO_PATH = re.compile(r"/api/tickets/(MIS-\d{4}-\d{4})/photos(?:/(\d{1,9})(/remove)?)?",
                        re.IGNORECASE)


def body_limit(app: FrimeApp, method: str, path: str) -> int:
    """Most bytes a request body may have: manual uploads (base64 JSON) and
    imports and ticket photos are bigger than everything else."""
    if method == "POST" and path == "/api/kb/manuals":
        return int(getattr(app.settings, "manual_max_mb", 20) * 1024 * 1024 * 4 / 3) + 64_000
    if method == "POST" and path == "/api/kb/import":
        return IMPORT_LIMIT
    if method == "POST" and PHOTO_PATH.fullmatch(path):
        return PHOTO_LIMIT
    return BODY_LIMIT

PAGE = (Path(__file__).parent / "static" / "index.html")
BRAND = Path(__file__).parent / "static" / "brand"


def data_uri(name: str) -> str:
    """A brand SVG as a data: URI, so the page and the GitHub Pages demo need no extra files."""
    import base64 as b64
    return "data:image/svg+xml;base64," + b64.b64encode((BRAND / name).read_bytes()).decode("ascii")


APP_ICONS = ("app-icon-180.png", "app-icon-192.png", "app-icon-512.png")      # full squares, drawn from sodesk-icon.svg


def app_manifest(name: str = PRODUCT_NAME) -> str:
    """What a phone reads on "Add to Home Screen": name, icon, and opening without the browser bar.
    Addresses are relative, so the GitHub Pages demo can use it under its own folder. There is no
    service worker on purpose: nothing is kept offline, so an update shows on the next open."""
    icon = lambda px, **kw: {"src": f"brand/app-icon-{px}.png", "sizes": f"{px}x{px}",  # noqa: E731
                             "type": "image/png", **kw}
    return json.dumps({
        "name": name, "short_name": name, "description": "Solea Help Desk", "lang": "en",
        "start_url": "./", "scope": "./", "display": "standalone",
        "background_color": "#ffffff", "theme_color": "#1d79b8",
        "icons": [icon(192), icon(512), icon(512, purpose="maskable")],
    }, indent=1)


def product_mark(name: str) -> str:
    """The wordmark: the second word of a CamelCase name in the light colour ("So<span>Desk</span>")."""
    import html
    cut = next((i for i in range(len(name) - 1, 0, -1) if name[i].isupper()), 0)
    if not cut:
        return html.escape(name)
    return f"{html.escape(name[:cut])}<span>{html.escape(name[cut:])}</span>"


def page_html(text: str | None = None) -> str:
    """The page with the product name and brand art filled in."""
    import html
    text = PAGE.read_text(encoding="utf-8") if text is None else text
    return (text.replace("{{PRODUCT_FULL}}", html.escape(PRODUCT_FULL))
                .replace("{{PRODUCT_MARK}}", product_mark(PRODUCT_NAME))
                .replace("{{PRODUCT}}", html.escape(PRODUCT_NAME))
                .replace("{{AVATAR}}", data_uri("sodesk-avatar.svg"))
                .replace("{{ICON}}", data_uri("sodesk-icon.svg")))


def meta(app: FrimeApp) -> dict:
    c = app.conn
    return {
        "backend": app.model.name,
        "people": [p.__dict__ | {"covers": list(p.covers), "categories": list(p.categories)}
                   for p in app.roster.all()],
        "properties": [dict(r) for r in c.execute("SELECT code,name FROM properties")],
        "categories": [dict(r) for r in c.execute("SELECT code,name FROM categories")],
        "identity_methods": IDENTITY_METHODS,
        "product": PRODUCT_NAME,
        "product_full": PRODUCT_FULL,
        "manual_max_mb": getattr(app.settings, "manual_max_mb", 20),
        "photo_max_bytes": PHOTO_MAX_BYTES,
        "photo_max_count": PHOTO_MAX_COUNT,
    }


def b64_data(body: dict) -> bytes:
    """The file in an upload's JSON body."""
    try:
        return base64.b64decode(str(body.get("data") or ""), validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("The file did not arrive in one piece; try the upload again.")


def route(app: FrimeApp, method: str, path: str, q: dict, person_id: str, body: dict):
    """All JSON endpoints. Identity comes from person_id, checked against the roster."""
    me = app.roster.get(person_id)
    T, K = app.tickets, app.kb

    if path == "/api/chat" and method == "POST":
        return app.frime.handle(me, str(body.get("message") or "")[:2000], body.get("session_id"),
                                ask_ai=bool(body.get("ask_ai")))
    if path == "/api/kb/search":
        query, redacted = redact_secrets(q.get("q", "")[:500])
        # Staff see articles for all sites and their own; MIS see every site's.
        hits = K.search(query, property=None if me.is_mis else me.property)
        app.audit.log("kb.search", me.person_id, me.role, q=query, secret_redacted=redacted,
                      top=hits[0]["kb_no"] if hits else None)
        return hits
    if path == "/api/kb" and method == "POST":
        no = K.create(me, body)
        app.audit.log("kb.drafted", me.person_id, me.role, kb_no=no, via="kb_page")
        return K.get(no)
    if path == "/api/kb/import" and method == "POST":
        rep = import_text(K, me, str(body.get("text") or ""), str(body.get("filename") or "")[:120],
                          dry_run=bool(body.get("dry_run")))
        app.audit.log("kb.imported", me.person_id, me.role, file=rep["file"],
                      added=[x["kb_no"] for x in rep["added"]], skipped=len(rep["skipped"]),
                      errors=len(rep["errors"]), dry_run=bool(body.get("dry_run")))
        return rep
    M = app.manuals
    if path == "/api/kb/manuals" and method == "GET":
        status = q.get("status", "active")
        if status != "active":
            app.roster.require_mis(me)
        return M.list(status or None)
    if path == "/api/kb/manuals" and method == "POST":
        if not me.is_mis:
            raise Denied("Only MIS staff can upload manuals.")
        man = M.upload(me, b64_data(body), str(body.get("filename") or ""), str(body.get("title") or ""),
                       str(body.get("model") or ""), str(body.get("property") or ""),
                       str(body.get("tags") or ""), str(body.get("department") or "MIS"),
                       check_property=K.check_property)
        app.audit.log("kb.manual_uploaded", me.person_id, me.role, man_no=man["man_no"],
                      size=man["size"], chunks=man["chunks"], reader=man["reader"])
        return man
    m = re.fullmatch(r"/api/kb/manuals/(MAN-\d{4})(?:/(\w+))?", path)
    if m:
        no, action = m.groups()
        if method == "GET" and not action:
            man = M.get(no)
            if man["status"] != "active":
                app.roster.require_mis(me)
            return man
        if method == "GET" and action == "file":
            f = M.file(no)
            app.audit.log("kb.manual_opened", me.person_id, me.role, man_no=no)
            return f
        if method == "POST" and action == "retire":
            man = M.retire(no, me)
            app.audit.log("kb.manual_retired", me.person_id, me.role, man_no=no)
            return man
        raise NotFound(f"Unknown action {action}.")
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
            art["manuals"] = app.manuals.for_text(art.get("model") or "",
                                                  None if me.is_mis else me.property)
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
        if action == "edit" and method == "POST":
            before = K.get(no)["status"]
            art = K.edit(no, me, body.get("edits") or {}, str(body.get("note") or ""))
            app.audit.log("kb.edited", me.person_id, me.role, kb_no=no, was=before,
                          now=art["status"])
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
    m = PHOTO_PATH.fullmatch(path)
    if m:
        no, pid, remove = m.groups()
        if method == "POST" and not pid:
            return T.add_photo(no, me, b64_data(body))
        if method == "GET" and pid and not remove:
            data, name = T.photo(no, int(pid), me)
            return FileResult(data, name, "image/jpeg")
        if method == "POST" and remove:
            return T.remove_photo(no, int(pid), me)
        raise NotFound(f"No such endpoint {method} {path}.")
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
        return 401, {"error": f"Sign-in is not set up on this server. {PRODUCT_NAME} only runs "
                              "with sample people in demo mode (FRIME_DEMO_MODE=1)."}
    try:
        if url.path == "/api/meta":
            return 200, meta(app)
        if len(body_text) > body_limit(app, method, url.path):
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
        server_version = "SoDesk-prototype"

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
                return self._send(200, page_html().encode(), "text/html; charset=utf-8")
            if method == "GET" and urlparse(self.path).path == "/manifest.webmanifest":
                return self._send(200, app_manifest().encode(), "application/manifest+json; charset=utf-8")
            icon = urlparse(self.path).path.removeprefix("/brand/")
            if method == "GET" and icon in APP_ICONS:       # only these names, nothing else in the folder
                return self._send(200, (BRAND / icon).read_bytes(), "image/png")
            n = int(self.headers.get("Content-Length") or 0)
            limit = body_limit(app, method, urlparse(self.path).path)
            if n > limit:
                return self._send(413, json.dumps({"error": "Request too large."}).encode(),
                                  "application/json; charset=utf-8")
            body_text = self.rfile.read(n).decode("utf-8", "replace") if n else ""
            with lock:
                code, obj = handle(app, method, self.path, self.headers.get("X-Person", ""), body_text)
            if isinstance(obj, FileResult):
                return self._send_file(obj)
            self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode(),
                       "application/json; charset=utf-8")

        def _send_file(self, f: FileResult) -> None:
            self.send_response(200)
            self.send_header("Content-Type", f.content_type)
            self.send_header("Content-Length", str(len(f.data)))
            self.send_header("Content-Disposition",
                             'inline; filename="' + re.sub(r'[^\w.() -]', "_", f.filename) + '"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "sandbox")
            self.end_headers()
            self.wfile.write(f.data)

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description=f"{PRODUCT_NAME} web prototype")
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
    print(f"{PRODUCT_NAME} on http://{args.host}:{args.port}  (model: {app.model.name}, "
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
