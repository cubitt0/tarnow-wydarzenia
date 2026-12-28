"""Documents an event links, read like its page (user, 21.12.2026: every AI step reads the whole text, never a teaser).

A PDF: its text (a first-aid school's offer gave 7 lesson hours and 150 zł only in its PDF; a rural group's article
gave the hours and the school's address only in the timetable it linked). A Google Form: its title, its description
and its choices, from the data the form's page carries (a workshop's sign-up form described the programme,
08:00–16:00 and 300 zł; read as a page it gave Google's footer as the text and a screenshot of the form as the
picture). A document is never a picture's source.

Which documents: an event's own link, and those its page's text links for the event's details
(sources.base.document_links); images.enrich_images reads them like the event's pages, sources/articles.py joins them
to an article's text for the AI that reads it.
"""

from __future__ import annotations

import io
import json
import logging
import re

log = logging.getLogger(__name__)
logging.getLogger("pypdf").setLevel(logging.ERROR)  # a damaged file's warnings, page by page

FORM_LINK = re.compile(r"^https?://(?:docs\.google\.com/forms/|forms\.gle/)", re.I)
PDF_LINK = re.compile(r"\.pdf(?:$|[?#])", re.I)
MAX_BYTES = 10_000_000  # a bigger file is a brochure or a scan, not an event's details
MAX_PAGES = 30
MAX_CHARS = 4000  # as images.FULL_TEXT_MAX
# 1: PDFs' text, Google Forms' title, description and choices (21.12.2026)
VERSION = 1


def kind(url: str | None, resp=None) -> str | None:
    """"form", "pdf" or None (a page): by the address, else by what came (a PDF served from an address without .pdf)."""
    if FORM_LINK.match(url or ""):
        return "form"
    if PDF_LINK.search(url or ""):
        return "pdf"
    if resp is not None:
        content = getattr(resp, "content", None)
        ctype = str((getattr(resp, "headers", None) or {}).get("content-type", ""))
        if "application/pdf" in ctype or (isinstance(content, bytes) and content.lstrip()[:5] == b"%PDF-"):
            return "pdf"
    return None


def is_document(url: str | None) -> bool:
    return kind(url) is not None


def label(url: str) -> str:
    """The name of the event's link to the document."""
    return "Formularz zapisów" if kind(url) == "form" else "Szczegóły (PDF)"


def read(url: str, resp) -> tuple[str, str] | None:
    """(heading, text) of the document that came; None when it has none (a scan, a closed form, not a document)."""
    k = kind(url, resp)
    if k == "form":
        return form_text(getattr(resp, "text", "") or "")
    if k == "pdf":
        content = getattr(resp, "content", None)
        return pdf_text(content if isinstance(content, bytes) else None)
    return None


_BULLET = re.compile(r"^[•▪◦●■□➢➤►\-–*]\s*")
_LOWER = re.compile(r"^[a-ząćęłńóśźż(]")


def tidy(pages: list[str]) -> str:
    """A PDF's lines as paragraphs: a line the layout wrapped joins the one before it, bullets are "- " items, a line
    every page repeats (a letterhead, a footer) is kept once."""
    lines_of = [[" ".join(line.split()) for line in (p or "").split("\n")] for p in pages]
    repeated = set.intersection(*(set(filter(None, ls)) for ls in lines_of)) if len(lines_of) > 1 else set()
    out: list[str] = []
    seen: set[str] = set()
    for lines in lines_of:
        for line in lines:
            if not line:
                if out and out[-1]:
                    out.append("")
                continue
            if line in repeated:
                if line in seen:
                    continue
                seen.add(line)
            if _BULLET.match(line) and len(line) > 2:
                out.append("- " + _BULLET.sub("", line))
            elif out and out[-1] and not out[-1].endswith((".", ":", ";", "!", "?")) and _LOWER.match(line):
                out[-1] += " " + line  # "…w sytuacjach zagrożenia" / "zdrowia lub życia."
            else:
                out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def pdf_text(data: bytes | None) -> tuple[str, str] | None:
    """("", the PDF's text): its heading is not known (its title field is mostly the file it was made from)."""
    if not data or len(data) > MAX_BYTES or data.lstrip()[:5] != b"%PDF-":
        return None
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages[:MAX_PAGES]]
    except Exception as e:  # noqa: BLE001 - a damaged or encrypted file: no text
        log.info("documents: PDF not read: %s", type(e).__name__)
        return None
    text = tidy(pages)
    return ("", text[:MAX_CHARS]) if len(text) >= 40 else None  # a scan has no text layer


# An offer's table as a PDF gives its lines without a colon: "Cena 150 zł od osoby", "CENA SZKOLENIA: 150 zł od osoby".
_PRICE = re.compile(r"^(?:cen[ay]|koszt|op[lł]ata)(?:\s+[^\W\d]+){0,2}\s*:?\s*(\d[\d\s]*(?:[,.]\d{2})?\s*(?:zł|pln)\b.*)$",
                    re.I)


def price(text: str | None) -> str | None:
    """The price a document states on a line of its own."""
    for line in (text or "").split("\n"):
        if (m := _PRICE.match(" ".join(line.split()).lstrip("- "))) and len(m.group(1)) <= 80:
            return m.group(1).strip(" .;")
    return None


_FORM_DATA = re.compile(r"FB_PUBLIC_LOAD_DATA_\s*=\s*(\[.*?\]);\s*</script>", re.S)
TEXT_ITEMS = {6, 8}  # a block of text, a section's heading
CHOICE_ITEMS = {2, 3, 4}  # one of, a list, several of: "TERMIN: 16 maja; 6 czerwca"
_YES_NO = re.compile(r"^(tak|nie|yes|no)$", re.I)


def form_text(html: str) -> tuple[str, str] | None:
    """(the form's title, its description, then its text blocks and its choices). Not its questions for one's name,
    phone or consent: they say nothing of the event."""
    m = _FORM_DATA.search(html or "")
    try:
        data = json.loads(m.group(1)) if m else None
        form = data[1]
    except (ValueError, TypeError, IndexError):
        return None
    if not isinstance(form, list):
        return None
    title = form[8] if len(form) > 8 and isinstance(form[8], str) else (data[3] if len(data) > 3 and isinstance(data[3], str) else "")
    parts = [form[0].strip()] if isinstance(form[0], str) and form[0].strip() else []
    for item in form[1] if len(form) > 1 and isinstance(form[1], list) else []:
        try:
            name, note, kind_ = (item[1] or "").strip(), (item[2] or "").strip(), item[3]
            if kind_ in TEXT_ITEMS:
                parts += [p for p in (f"### {name}" if name else "", note) if p]
            elif kind_ in CHOICE_ITEMS and name:
                options = [o[0].strip() for o in item[4][0][1] if o and isinstance(o[0], str) and o[0].strip()]
                if len(options) >= 2 and not all(_YES_NO.match(o) for o in options):
                    parts.append(f"{name}: {'; '.join(options)}")
        except (IndexError, TypeError, AttributeError):
            continue
    text = "\n\n".join(parts).strip()
    return (" ".join(title.split()), text[:MAX_CHARS]) if text else None
