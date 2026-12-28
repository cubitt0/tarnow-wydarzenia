"""The council's papers in the public bulletin (bip.malopolska.pl), through its open JSON: the terms of the council, the
minutes, drafts, signed resolutions and notices of sessions. A new term is found by its folder's name, "Kadencja 2029-2034"."""

from __future__ import annotations

import html
import logging
import re

from .. import http

log = logging.getLogger(__name__)

SITE = "https://bip.malopolska.pl/"
API = SITE + "api/"
MINUTES, DRAFTS, NOTICES, SIGNED = "423024", "261287", "261316", "261298"  # the folders that hold a folder per term or year
TERM = re.compile(r"kadencj\w+ (20\d\d)\s*[-–]\s*(20\d\d)", re.I)
FIRST = 2024  # the terms from this one on are read
TEXTS = ("pdf", "doc", "docx", "rtf", "odt")


def api(path: str, **params):
    return http.get(API + path, params=params or None, direct=True).json()


def file_url(attachment) -> str:
    return f"{SITE}e,pobierz,get.html?id={attachment}"


def download(attachment) -> bytes:
    """The file itself, or the proxy's copy when the bulletin does not answer here."""
    url = file_url(attachment)
    try:
        return http.get(url, direct=True).content
    except Exception:  # noqa: BLE001
        return http.get(url).content


def _nodes(menu: str):
    def walk(n):
        yield n
        for c in n.get("children") or []:
            yield from walk(c)
    for n in api(f"menu/{menu}"):
        yield from walk(n)


def terms(menu: str) -> dict[str, str]:
    """{"2024-2029": the folder's number} under a list kept by terms."""
    top = next((n for n in _nodes(menu) if str(n["id"]) == menu), {})
    out = {}
    for c in top.get("children") or []:
        if (m := TERM.search(c["name"])) and int(m[1]) >= FIRST:
            out[f"{m[1]}-{m[2]}"] = str(c["id"])
    return out


def resolution_folders() -> list[str]:
    """The folders of signed resolutions, one a year: "Uchwała-2025", "Uchwała-2024 IX kadencja"."""
    return [str(n["id"]) for n in _nodes(SIGNED) if (m := re.match(r"Uchwała[- ]+(20\d\d)", n["name"])) and int(m[1]) >= FIRST]


def articles(menu: str, most: int | None = None) -> list[dict]:
    """A folder's articles, newest first: {id, link, t (title), d (day), f (all its columns)}."""
    out, total = [], most or 1
    while len(out) < total:
        got = api(f"menu/{menu}/articles", limit=100 if most is None else min(most, 100), offset=len(out))
        total = min(got["total"], most) if most else got["total"]
        if not got["articles"]:
            break
        for a in got["articles"]:
            cols = [html.unescape(re.sub(r"<[^>]+>", " ", str(f.get("value") or ""))).replace("\xa0", " ").strip() for f in a["columnFields"]]
            out.append({"id": str(a["id"]), "link": SITE + a["link"], "t": " ".join(max(cols, key=len).split()),
                        "d": next((c[:10] for c in cols if re.match(r"20\d\d-\d\d-\d\d", c)), "")})
    return out


def article(ident: str) -> dict:
    """{t, link, html, pub (the first day it was shown), files: [[number, name, extension, size]]}."""
    d = api(f"articles/{ident}")
    return {"t": html.unescape(d["title"]), "link": SITE + d["link"], "html": d.get("content") or "",
            "pub": ((d.get("basicData") or {}).get("originActive") or "")[:10],
            "files": [[a["id"], a["name"], a["extension"].lower(), a["size"]] for a in d["attachments"] if not a["deleted"]]}


def text_file(files: list[list]) -> list | None:
    return next((f for f in files if f[2] in TEXTS), None)
