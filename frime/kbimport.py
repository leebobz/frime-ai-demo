"""Import knowledge base articles from Markdown files (e.g. Paige's basic PC
troubleshooting set).

Format: one or more articles per file. Each article is a front-matter block
between two `---` lines, then the steps in plain Markdown:

    ---
    title: Mouse not working
    category: pc
    tags: mouse, hardware, wireless
    keywords: mouse ayaw mo gana hindi gumagana dili mo lihok
    model:
    property: all
    department: MIS
    symptoms: The pointer doesn't move or the clicks do nothing.
    escalate: If a new battery and another USB port don't help, open a ticket.
    ---
    1. Check the cable or the USB receiver is pushed in all the way.
    2. ...

Only `title`, `category` and the steps are required. Use `property: all` (or leave
it out) for every site, or site codes such as `SMR, SSR`. Don't put a `---` line
inside the steps: it starts the next article.

A JSON file in seed.json's shape works too: {"kb_articles": [{title, category,
keywords, symptoms, steps, escalate, ...}], "_replaces": {new title: old title}}
(Paige's troubleshooting-kb.json is one).

Imported articles start PENDING, like any new article: another MIS approver
approves them in the Knowledge base tab before SoDesk answers from them. With
`--status approved --approved-by ID` the second person's approval is recorded at
import (they must be an approver and not the author). An article that rewrites
another (`_replaces`) retires the old one when it is approved. An article whose
title is already in the knowledge base is skipped, unless it replaces it.

    python3 -m frime.kbimport docs/kb-import-sample.md --by MT01
    python3 -m frime.kbimport paige/*.md --by MT01 --dry-run
    python3 -m frime.kbimport troubleshooting-kb.json --by MT01 --status approved --approved-by MT04
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

MAX_FILE_BYTES = 1_000_000
MAX_ARTICLES = 300
KEYS = {"title", "category", "tags", "keywords", "model", "property", "department",
        "symptoms", "escalate"}
ALIASES = {"device": "model", "printer": "model", "site": "property", "sites": "property",
           "properties": "property", "dept": "department", "search words": "keywords",
           "when to call mis": "escalate", "symptom": "symptoms"}
_FENCE = re.compile(r"^---\s*$", re.M)


class ImportError_(ValueError):
    pass


def parse(text: str) -> list[dict]:
    """Articles in a Markdown import file, as dicts with a `line` (where each starts)."""
    if len(text.encode("utf-8")) > MAX_FILE_BYTES:
        raise ImportError_("The file is larger than 1 MB; split it into smaller files.")
    text = text.replace("\r\n", "\n").lstrip("\ufeff")
    fences = list(_FENCE.finditer(text))
    if len(fences) < 2 or text[:fences[0].start()].strip():
        raise ImportError_("An import file starts with a '---' line, then title: and "
                           "category: lines, then another '---' line, then the steps.")
    articles = []
    i = 0
    while i + 1 < len(fences):
        head = text[fences[i].end():fences[i + 1].start()]
        body_end = fences[i + 2].start() if i + 2 < len(fences) else len(text)
        body = text[fences[i + 1].end():body_end]
        start_line = text.count("\n", 0, fences[i].start()) + 1
        art: dict = {"line": start_line}
        for n, raw in enumerate(head.strip("\n").split("\n"), start_line + 1):
            if not raw.strip() or raw.lstrip().startswith("#"):
                continue
            if ":" not in raw:
                raise ImportError_(f"Line {n}: expected 'name: value', got {raw.strip()[:60]!r}.")
            k, v = raw.split(":", 1)
            k = k.strip().lower()
            k = ALIASES.get(k, k)
            if k not in KEYS:
                raise ImportError_(f"Line {n}: unknown field {k!r} (use {', '.join(sorted(KEYS))}).")
            art[k] = v.strip().strip('"').strip("'")
        art["steps"] = body.strip("\n").strip()
        if not art.get("title"):
            raise ImportError_(f"Article at line {start_line} has no title.")
        if not art["steps"]:
            raise ImportError_(f"Article {art['title']!r} (line {start_line}) has no steps.")
        art.setdefault("category", "other")
        articles.append(art)
        i += 2
        if len(articles) > MAX_ARTICLES:
            raise ImportError_(f"More than {MAX_ARTICLES} articles in one file.")
    return articles


def parse_json(text: str) -> tuple[list[dict], dict]:
    """seed.json-shaped file: (articles, {new title: old title})."""
    if len(text.encode("utf-8")) > MAX_FILE_BYTES:
        raise ImportError_("The file is larger than 1 MB; split it into smaller files.")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ImportError_(f"Not valid JSON: {exc}") from exc
    arts = data.get("kb_articles") if isinstance(data, dict) else data
    if not isinstance(arts, list):
        raise ImportError_("A JSON import needs a \"kb_articles\" list.")
    out = []
    for i, a in enumerate(arts, 1):
        if not isinstance(a, dict) or not str(a.get("title") or "").strip() \
                or not str(a.get("steps") or "").strip():
            raise ImportError_(f"Article {i} needs a title and steps.")
        unknown = set(a) - KEYS - {"steps"}
        if unknown:
            raise ImportError_(f"Article {i}: unknown field(s) {', '.join(sorted(unknown))}.")
        out.append({k: str(v) for k, v in a.items()} | {"line": i})
        out[-1].setdefault("category", "other")
    if len(out) > MAX_ARTICLES:
        raise ImportError_(f"More than {MAX_ARTICLES} articles in one file.")
    replaces = data.get("_replaces") if isinstance(data, dict) else None
    return out, {str(k).lower(): str(v) for k, v in (replaces or {}).items()}


def import_text(kb, author, text: str, filename: str = "", dry_run: bool = False,
                status: str = "pending", approved_by=None) -> dict:
    """Import one file's articles, authored by `author` (an MIS person). PENDING by
    default; "approved" records `approved_by`'s approval (four-eyes still applies).
    Returns {"added": [...], "skipped": [...], "errors": [...], "retired": [...]}."""
    from .roster import Denied
    if not author.is_mis:
        raise Denied("Only MIS staff can import knowledge base articles.")
    if status not in ("pending", "approved"):
        raise ValueError("status must be pending or approved")
    if status == "approved" and not dry_run:
        if approved_by is None or not approved_by.is_approver:
            raise Denied("Importing as approved needs an MIS approver (Dy, Manuel or "
                         "Giovanni) as --approved-by.")
        if kb.four_eyes and approved_by.person_id == author.person_id:
            raise Denied("The approver must be someone other than the person importing.")
    report = {"file": filename, "added": [], "skipped": [], "errors": [], "retired": []}
    try:
        if text.lstrip("\ufeff \n\t").startswith(("{", "[")):
            articles, replaces = parse_json(text)
        else:
            articles, replaces = parse(text), {}
    except ImportError_ as exc:
        report["errors"].append(str(exc))
        return report
    for a in articles:
        old = None
        if a["title"].lower() in replaces:
            old = kb.find_by_title(replaces[a["title"].lower()])
            old = old if old and old["status"] == "approved" else None
        dup = kb.find_by_title(a["title"])
        if dup and not (old and dup["kb_no"] == old["kb_no"]):
            report["skipped"].append({"title": a["title"], "reason": f"already in the KB as {dup['kb_no']}"})
            continue
        try:
            if dry_run:
                kb._check_category(a.get("category", "other"))
                kb.check_property(a.get("property", ""))
                report["added"].append({"title": a["title"], "kb_no": None,
                                        "replaces": old["kb_no"] if old else None})
                continue
            no = kb.create(author, a, source="import", replaces=old["kb_no"] if old else "")
            if status == "approved":
                kb.review(no, approved_by, True, note=f"Approved at import ({filename})")
                if old and kb.get(old["kb_no"])["status"] == "retired":
                    report["retired"].append(old["kb_no"])
            report["added"].append({"title": a["title"], "kb_no": no,
                                    "replaces": old["kb_no"] if old else None})
        except (ValueError, Denied) as exc:
            report["errors"].append(f"{a['title']!r} (line {a['line']}): {exc}")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Import knowledge base articles from Markdown.")
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--by", required=True, help="person ID of the MIS author, e.g. MT01")
    ap.add_argument("--dry-run", action="store_true", help="check the files, change nothing")
    ap.add_argument("--status", choices=("pending", "approved"), default="pending",
                    help="pending (default): an approver signs each off in the app")
    ap.add_argument("--approved-by", help="with --status approved: the MIS approver's ID")
    args = ap.parse_args(argv)
    from .app import FrimeApp
    app = FrimeApp()
    author = app.roster.get(args.by)
    approver = app.roster.get(args.approved_by) if args.approved_by else None
    total = 0
    bad = False
    for f in args.files:
        rep = import_text(app.kb, author, f.read_text(encoding="utf-8"), f.name, args.dry_run,
                          args.status, approver)
        app.audit.log("kb.imported", author.person_id, author.role, file=f.name,
                      added=[x["kb_no"] for x in rep["added"]], dry_run=args.dry_run,
                      status=args.status, approved_by=args.approved_by,
                      retired=rep["retired"], skipped=len(rep["skipped"]),
                      errors=len(rep["errors"]))
        for x in rep["added"]:
            rep_note = f" (replaces {x['replaces']})" if x.get("replaces") else ""
            print(f"{f.name}: {'would add' if args.dry_run else 'added ' + x['kb_no']}  "
                  f"{x['title']}{rep_note}")
        for x in rep["skipped"]:
            print(f"{f.name}: skipped  {x['title']}  ({x['reason']})")
        for e in rep["errors"]:
            print(f"{f.name}: ERROR  {e}", file=sys.stderr)
            bad = True
        total += len(rep["added"])
    if args.dry_run:
        print(f"{total} article(s) checked.")
    elif args.status == "approved":
        print(f"{total} article(s) imported as approved by {args.approved_by}.")
    else:
        print(f"{total} article(s) imported as pending. Another MIS approver approves them "
              "in the Knowledge base tab.")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
