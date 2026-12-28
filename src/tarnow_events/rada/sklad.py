"""Who sits in the council and who is the president, from the city's own pages: the councillors of each term with their
photographs, the clubs, the chair. Every page is found by its name and term, so a new council needs nothing from us."""

from __future__ import annotations

import html
import io
import logging
import re
from pathlib import Path
from urllib.parse import quote, urljoin

from PIL import Image, ImageOps

from .. import http
from .protokol import NAME, fold, slug

log = logging.getLogger(__name__)

CITY = "https://tarnow.pl"
COUNCIL = CITY + "/Miasto/Samorzad/Rada-Miejska"
PRESIDENT = CITY + "/Miasto/Samorzad/Prezydent"
SIZE = 320


def page(url: str) -> str:
    return http.get(url).text


def _main(t: str) -> str:
    """The page's own part, without the menus and the foot."""
    i = t.find("content-view-full")
    j = t.find("<footer", i)
    return re.sub(r"<!--.*?-->", "", t[i if i > 0 else 0:j if j > 0 else None], flags=re.S)


def text(t: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", t)).split())


def _pictures(t: str) -> dict[str, str]:
    """{name: its picture} of a page that lists people."""
    out = {}
    for m in re.finditer(r'<a[^>]*href="[^"]+"[^>]*title="([^"]+)"[^>]*>\s*<figure[^>]*>\s*<img[^>]*src="([^"]+)"', t):
        out.setdefault(html.unescape(m[1]).strip(), quote(html.unescape(urljoin(CITY, m[2])), safe=":/()%"))
    return out


def term_pages() -> dict[str, str]:
    """{"2024-2029": the page of that term's councillors}."""
    found = re.findall(r'href="([^"]*/Radni-Kadencji-(20\d\d)-(20\d\d))"', page(COUNCIL))
    if not found:  # the list is linked from a councillors' page's own menu too
        raise ValueError("no page of a term's councillors")
    return {f"{a}-{b}": urljoin(CITY, u) for u, a, b in found}


def council(term: str, url: str) -> dict:
    """{people: {name: {foto, www: the page about them}}, clubs: [{n, typ, r: [names], sz: who leads it}], chair: {name: post}}."""
    listed = page(url)
    pics = _pictures(listed)
    own = {" ".join(html.unescape(n).split()): urljoin(CITY, html.unescape(u)) for u, n in re.findall(rf'href="([^"]*Radni-Kadencji-{term}/[^"]+)"[^>]*title="([^"]+)"', listed)}
    names = list(own)
    if len(names) < 15:
        raise ValueError(f"{len(names)} councillors on the page of {term}")
    out = {"people": {n: {"foto": pics.get(n), "www": own[n]} for n in names}, "clubs": [], "chair": {}}
    top = page(COUNCIL)
    if term.split("-")[0] in text(_main(top)):  # the page shows the council in office
        out["chair"] = posts(text(_main(top)), names)
    clubs = next((urljoin(CITY, u) for u in re.findall(r'href="([^"]*Kluby-i-Kola[^"]*)"', top) if term in u), None)
    for u in sorted(set(re.findall(rf'href="([^"]*Kluby-i-Kola[^"]*{term}/[^"]+)"', page(clubs)))) if clubs else ():
        if c := club(text(re.sub(r"</(?:li|p|div|h\d)>|<br\s*/?>", ", ", _main(page(urljoin(CITY, u))))), names):
            out["clubs"].append(c)
    out["clubs"].sort(key=lambda c: (-len(c["r"]), c["n"]))
    return out


def posts(t: str, names: list[str]) -> dict[str, str]:
    """{name: "Przewodnicząca Rady"} from "Przewodnicząca Rady Miejskiej A B Zastępcy Przewodniczącego … C D Skład Rady …"."""
    out: dict[str, str] = {}
    m = re.search(r"(Przewodnicząc[ay]|Przewodniczący) Rady Miejskiej (.*?)(?:Zastępc\w+|Wiceprzewodnicz\w+) (.*?)Skład Rady", t)
    if not m:
        return out
    for part, post in ((m[2], m[1] + " Rady"), (m[3], None)):
        for n in names:
            if n in part:
                out[n] = post or ("Wiceprzewodnicząca Rady" if n.split()[0].endswith("a") else "Wiceprzewodniczący Rady")
    return out


def club(t: str, names: list[str]) -> dict | None:
    """A club's page: its name stands before "Skład klubu", the people after."""
    m = re.search(r"(Klub|Koło) Radnych ([^,]+?)[ ,]+Skład (?:klubu|koła)\s*:?(.*)", t)
    if not m:
        return None
    who: list[str] = []
    lead = None
    for q in NAME.finditer(m[3]):
        # the page's own slips, a wrong first name: known by a surname nobody else has
        near = [n for n in names if fold(n) == fold(q[0])] or [n for n in names if fold(n).split()[-1] == fold(q[0]).split()[-1]]
        if len(near) == 1 and near[0] not in who:
            who.append(near[0])
            if re.match(r"\s*[-–]\s*przewodnicz", m[3][q.end():]):
                lead = near[0]
    n = m[2].strip()
    return {"n": n, "typ": f"{m[1]} Radnych", "sk": "".join(w[0] for w in n.split()), "s": slug(n), "r": who, "sz": lead or who[0]} if who else None


def president() -> dict:
    """{n, foto}: the first person under "PREZYDENT", before the deputies."""
    t = _main(page(PRESIDENT))
    head = re.split(r"ZASTĘPC", t, maxsplit=1)[0]
    pics = _pictures(head)
    names = [n for n in pics if NAME.fullmatch(n)]
    if not names:
        got = NAME.search(text(head).split("PREZYDENT")[-1])
        img = re.search(r'<img[^>]*src="([^"]+)"', head)
        if not got:
            raise ValueError("no president on the page")
        return {"n": got[0], "foto": quote(html.unescape(urljoin(CITY, img[1])), safe=":/()%") if img else None}
    return {"n": names[0], "foto": pics[names[0]]}


def square(data: bytes) -> Image.Image:
    """A portrait's square with the face: the upper part of a tall picture, the middle of a wide one."""
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    w, h = im.size
    if h > w:
        top = int(min(h * .06, h - w))
        im = im.crop((0, top, w, top + w))
    elif w > h:
        im = im.crop(((w - h) // 2, 0, (w - h) // 2 + h, h))
    return im.resize((SIZE, SIZE), Image.LANCZOS)


def photo(url: str | None, name: str, folder: Path, known: dict[str, str]) -> str | None:
    """The file of a person's picture: fetched when it is new or the city changed it, else the one there is.
    known: {file: the address it came from}."""
    f = f"{slug(name)}.webp"
    if url and (known.get(f) != url or not (folder / f).exists()):
        try:
            im = square(http.get(url).content)
            folder.mkdir(parents=True, exist_ok=True)
            im.save(folder / f, quality=80)
            known[f] = url
        except Exception as e:  # noqa: BLE001 - the last picture stays
            log.warning("rada: photo of %s: %s", name, str(e)[:120])
    return f if (folder / f).exists() else None
