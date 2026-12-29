"""Text out of a PDF manual, for knowledge base search.

Two readers:
* pypdf, when it is installed (`pip install pypdf`, pure Python, BSD licence):
  page numbers, font maps and compressed object streams, so it reads almost
  every manufacturer manual.
* A small standard-library reader otherwise (also used in the in-browser demo):
  it reads the text drawn by plain and Flate-compressed content streams. It has
  no page numbers and cannot read fonts that only map glyph numbers, so some
  manuals come out with little or no text. The upload still works: the manual is
  kept and linked, it is just not searchable until it is read again with pypdf.

A scanned manual (pictures of pages) has no text for either reader; it needs OCR,
which SoDesk does not do.
"""

from __future__ import annotations

import io
import re
import zlib

PDF_MAGIC = b"%PDF-"


class PDFError(ValueError):
    """Not a PDF, or a PDF we cannot open (encrypted, broken)."""


def is_pdf(data: bytes) -> bool:
    return data[:1024].lstrip().startswith(PDF_MAGIC) or PDF_MAGIC in data[:1024]


def extract_pages(data: bytes) -> tuple[list[tuple[int | None, str]], str]:
    """[(page number or None, text)], and the reader used ("pypdf" or "basic")."""
    if not is_pdf(data):
        raise PDFError("This file is not a PDF.")
    try:
        import pypdf  # noqa: F401
    except ImportError:
        return _basic(data), "basic"
    return _pypdf(data), "pypdf"


def _pypdf(data: bytes) -> list[tuple[int | None, str]]:
    import pypdf
    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")       # many manuals are "encrypted" with no password
            except Exception as exc:
                raise PDFError("This PDF is password-protected.") from exc
        pages = []
        for i, page in enumerate(reader.pages, 1):
            try:
                text = page.extract_text() or ""
            except Exception:
                text = ""
            pages.append((i, _clean(text)))
        return pages
    except PDFError:
        raise
    except Exception as exc:
        raise PDFError(f"This PDF could not be read ({type(exc).__name__}).") from exc


# ---------- standard-library reader ----------
_STREAM_RE = re.compile(rb"<<(?P<dict>(?:(?!>>\s*stream).){0,2000}?)>>\s*stream\r?\n", re.S)
_TOKEN_RE = re.compile(rb"\((?:\\.|[^\\()]|\((?:\\.|[^\\()])*\))*\)|<[0-9A-Fa-f\s]*>|\[|\]"
                       rb"|/[^\s/\[\]()<>]+|[-+]?\d*\.?\d+|[A-Za-z'\"*]+")
_ESC = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f",
        b"(": b"(", b")": b")", b"\\": b"\\"}


def _basic(data: bytes) -> list[tuple[int | None, str]]:
    out = []
    for m in _STREAM_RE.finditer(data):
        head = m.group("dict")
        start = m.end()
        end = data.find(b"endstream", start)
        if end < 0:
            break
        raw = data[start:end].rstrip(b"\r\n")
        if b"/FlateDecode" in head or b"/Fl " in head or b"/Fl/" in head:
            try:
                raw = zlib.decompressobj().decompress(raw)
            except zlib.error:
                continue
        elif b"/Filter" in head:
            continue                      # pictures (DCT, JBIG2) and other filters
        if b"BT" not in raw or (b"Tj" not in raw and b"TJ" not in raw and b"'" not in raw):
            continue
        text = _clean(_text_ops(raw))
        if text:
            out.append((None, text))
    return out


def _literal(tok: bytes) -> bytes:
    body, out, i = tok[1:-1], bytearray(), 0
    while i < len(body):
        c = body[i:i + 1]
        if c == b"\\" and i + 1 < len(body):
            n = body[i + 1:i + 2]
            if n in _ESC:
                out += _ESC[n]
                i += 2
                continue
            octal = re.match(rb"[0-7]{1,3}", body[i + 1:i + 4])
            if octal:
                out.append(int(octal.group(0), 8) & 0xFF)
                i += 1 + len(octal.group(0))
                continue
            i += 2                        # line continuation or unknown escape
            continue
        out += c
        i += 1
    return bytes(out)


def _decode(b: bytes) -> str:
    if b.startswith(b"\xfe\xff"):
        return b[2:].decode("utf-16-be", "ignore")
    text = b.decode("cp1252", "replace")
    printable = sum(1 for ch in text if ch.isprintable() or ch in "\n\t")
    return text if text and printable / len(text) >= 0.85 else ""


def _text_ops(stream: bytes) -> str:
    parts: list[str] = []
    operands: list[bytes] = []
    in_array: list[bytes] | None = None
    in_text = False
    for tok in _TOKEN_RE.findall(stream):
        if tok == b"[":
            in_array = []
            continue
        if tok == b"]":
            operands.append(b"\0ARRAY" + b"\0".join(in_array or []))
            in_array = None
            continue
        if tok[:1] in (b"(", b"<"):
            s = _literal(tok) if tok[:1] == b"(" else _hex(tok)
            (in_array if in_array is not None else operands).append(s)
            continue
        if in_array is not None:
            # A big negative kerning number inside TJ is usually a word space.
            try:
                if float(tok) < -200:
                    in_array.append(b" ")
            except ValueError:
                pass
            continue
        if tok[:1].isdigit() or tok[:1] in (b"-", b"+", b".", b"/"):
            operands.append(tok)
            continue
        op = tok
        if op == b"BT":
            in_text = True
        elif op == b"ET":
            in_text = False
            parts.append("\n")
        elif in_text and op in (b"Tj", b"'", b'"'):
            if op != b"Tj":
                parts.append("\n")
            strings = [o for o in operands if not o.startswith(b"\0ARRAY") and o[:1] not in b"/"
                       and not re.fullmatch(rb"[-+]?\d*\.?\d+", o)]
            if strings:
                parts.append(_decode(strings[-1]))
        elif in_text and op == b"TJ":
            arrays = [o for o in operands if o.startswith(b"\0ARRAY")]
            if arrays:
                pieces = arrays[-1][len(b"\0ARRAY"):].split(b"\0")
                parts.append("".join(_decode(p) if p != b" " else " " for p in pieces))
        elif in_text and op in (b"Td", b"TD", b"T*", b"Tm"):
            parts.append("\n" if op != b"Tm" else " ")
        operands = []
    return "".join(parts)


def _hex(tok: bytes) -> bytes:
    h = re.sub(rb"\s", b"", tok[1:-1])
    if len(h) % 2:
        h += b"0"
    try:
        return bytes.fromhex(h.decode())
    except ValueError:
        return b""


def _clean(text: str) -> str:
    text = text.replace("\x00", "").replace("\r", "\n")
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
