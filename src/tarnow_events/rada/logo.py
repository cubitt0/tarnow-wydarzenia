"""The logo of a club of the council, found by the club's name alone: a party's own site (the address Wikidata has for it), or the
site of a local group named like the group itself, or else the club's page on the city's own site (a group with no site of its own;
the owner's find, 31.12.2026). Only a site that calls itself by the club's name is believed, and only a picture that says it is a
logo, or one on a plain ground. No logo is better than somebody else's: the page then sets the
club's name in its place. Looked for anew every few months, as parties change theirs."""

from __future__ import annotations

import html
import io
import logging
import re
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urljoin

from .. import http
from .protokol import fold
from .sklad import CITY

log = logging.getLogger(__name__)

AGAIN, RETRY = 90, 14  # days after which a logo found, or not found, is looked for again
WIDE, HEAVY = 480, 400_000  # the width of our copy; the most bytes of a drawing (SVG)
WIKI = "https://www.wikidata.org/w/api.php"
POLAND = "Q36"
COUNCIL = f"{CITY}/Miasto/Samorzad/Rada-Miejska"  # links the clubs of each term
_NOT = re.compile(r"(?i)white|bial[eya]|negatyw|partner|footer|stopk|facebook|instagram|youtube|mailerlite|powered|created|ue[-_ ]|unia|epp|sponsor")


def _stems(name: str) -> list[str]:
    return [w[:max(4, len(w) - 3)] for w in re.findall(r"[a-z0-9]{3,}", fold(name))]


def party_site(name: str) -> str:
    """The official site of the Polish party or coalition of that very name, by Wikidata; "" when there is none."""
    ask = lambda **k: http.get(WIKI, params={**k, "format": "json"}).json()  # noqa: E731
    found = [x["id"] for x in ask(action="wbsearchentities", search=name, language="pl", uselang="pl", type="item", limit=6).get("search", []) if fold(x.get("match", {}).get("text") or x.get("label") or "") == fold(name)]
    if not found:
        return ""
    time.sleep(2)  # it refuses quick questions
    for x in (e for i in found if (e := ask(action="wbgetentities", ids="|".join(found), props="claims").get("entities", {}).get(i))):
        value = lambda p, x=x: [s["mainsnak"]["datavalue"]["value"] for s in sorted(x.get("claims", {}).get(p, []), key=lambda s: s["rank"] != "preferred") if s["rank"] != "deprecated" and s["mainsnak"].get("datavalue")]  # noqa: E731
        if POLAND in [v.get("id") for v in value("P17")] and (value("P1142") or value("P1387") or value("P3602") or value("P488") or value("P112")) and (sites := value("P856")):
            return sites[0]
    return ""


def own_sites(name: str) -> list[str]:
    word = "".join(re.findall(r"[a-z0-9]+", fold(name)))
    return [f"https://{word}.pl"] if len(word) > 5 else []


def pictures(page: str, base: str) -> list[tuple[str, bool]]:
    """[(address, is it only the share picture)] of a site's page, the likeliest logo first."""
    tag = lambda t, k: html.unescape(m[1]) if (m := re.search(rf'(?i)\b{k}\s*=\s*"([^"]*)"', t)) else ""  # noqa: E731
    logos = []
    for i, t in enumerate(re.findall(r"(?i)<img\b[^>]*>", page)):
        src, says = tag(t, "src") or tag(t, "data-src"), f"{tag(t, 'src')} {tag(t, 'alt')} {tag(t, 'title')} {tag(t, 'class')}"
        if src and not src.startswith("data:") and re.search(r"(?i)logo", says) and not _NOT.search(says):
            logos.append((not re.search(r"(?i)\.svg", src), i, src))
    share = next((c for t in re.findall(r"(?i)<meta\b[^>]*>", page) if re.search(r"(?i)og:image[\"']", t) and (c := tag(t, "content"))), "")
    return [(urljoin(base, src), False) for *_, src in sorted(logos)[:4]] + ([(urljoin(base, share), True)] if share else [])


def named(page: str, name: str) -> bool:
    """Does the site call itself by the club's name, in its title or its heading for shares?"""
    said = fold(" ".join(re.findall(r"(?is)<title[^>]*>(.*?)</title>", page)[:1] + re.findall(r'(?i)<meta[^>]*(?:og:title|og:site_name)"[^>]*content="([^"]*)"', page)))
    return bool(stems := _stems(name)) and all(s in said for s in stems)


def city_pictures(name: str) -> list[str]:
    """The picture on the club's page of the city's site, in the newest term that has clubs."""
    links = lambda page, of: {urljoin(CITY, html.unescape(h)) for h in re.findall(r'(?i)href="([^"]+)"', page) if re.search(of, h)}  # noqa: E731
    terms = links(http.get(COUNCIL).text, r"(?i)/Kluby-i-Kola-Radnych-\d{4}-\d{4}/?$")
    if not terms:
        return []
    term = max(terms).rstrip("/")
    for club in sorted(links(http.get(term).text, re.escape(term.removeprefix(CITY)) + "/[^/]+$")):
        if not all(w in fold(club.rsplit("/", 1)[1]) for w in _stems(name)):
            continue
        page = http.get(club).text
        heading = re.search(r"(?is)<h1[^>]*>(.*?)</h1>", page)
        if heading and all(w in fold(html.unescape(heading[1])) for w in _stems(name)):
            return [urljoin(CITY, html.unescape(u)) for u in re.findall(r'(?i)<img[^>]*\bsrc="([^"]*/storage/images/[^"]+)"', page[heading.end():])[:1]]
    return []


def drawn(raw: bytes) -> bytes | None:
    """An SVG that can be seen on a white floor."""
    text = raw.decode("utf-8", "replace")
    if "<svg" not in text[:4000].lower() or len(raw) > HEAVY:
        return None
    inks = {c.lower() for c in re.findall(r"(?i)(?:fill|stroke|stop-color)\s*[:=]\s*[\"']?\s*(#[0-9a-f]{3,8}|[a-z]+|rgb\([^)]*\))", text)} - {"none", "currentcolor", "inherit", "url", "evenodd", "nonzero", "transparent"}
    white = {"#fff", "#ffffff", "white", "#fefefe", "rgb(255,255,255)", "rgb(255, 255, 255)"}
    return raw if not inks or inks - white else None


def photographed(raw: bytes, share: bool, city: bool = False) -> bytes | None:
    """A picture on white with its empty margins cut away. share: a page's share picture, a logo only when its ground is plain.
    city: the picture of a club on the city's page, which could as well be a photograph of its people: a logo only on white."""
    from PIL import Image, ImageChops
    im = Image.open(io.BytesIO(raw)).convert("RGBA")
    flat = Image.new("RGBA", im.size, "white")
    flat.alpha_composite(im)
    flat = flat.convert("RGB")
    corners = {flat.getpixel(p) for p in ((0, 0), (flat.width - 1, 0), (0, flat.height - 1), (flat.width - 1, flat.height - 1))}
    ground = flat.getpixel((0, 0))
    if (share or city) and (any(max(abs(a - b) for a, b in zip(c, ground, strict=True)) > 8 for c in corners) or min(ground) < 235):
        return None
    box = ImageChops.difference(flat, Image.new("RGB", flat.size, ground)).convert("L").point(lambda v: 255 if v > 24 else 0).getbbox()
    if not box or box[2] - box[0] < 90 or box[3] - box[1] < 24:
        return None
    if share and (box[2] - box[0]) * (box[3] - box[1]) > .8 * flat.width * flat.height:  # a photograph fills its frame
        return None
    flat = flat.crop(box)
    if city and sum(flat.convert("L").histogram()[245:]) < .15 * flat.width * flat.height:
        return None
    if flat.width > WIDE:
        flat = flat.resize((WIDE, round(flat.height * WIDE / flat.width)))
    out = io.BytesIO()
    flat.save(out, "WEBP", quality=88)
    return out.getvalue()


def find(name: str) -> tuple[bytes, str] | None:
    """(the logo, its extension)."""
    for ask in (lambda: [party_site(name)], lambda: own_sites(name)):
        try:
            sites = [s for s in ask() if s]
        except Exception as e:  # noqa: BLE001 - the other way may still work
            log.info("rada: logo of %s: %s", name, type(e).__name__)
            continue
        for site in sites:
            try:
                r = http.get(site)
                page = r.text
            except Exception as e:  # noqa: BLE001
                log.info("rada: logo of %s: its site: %s", name, type(e).__name__)
                continue
            if not named(page, name):
                continue
            for url, share in pictures(page, str(r.url)):
                try:
                    raw = http.get(url).content
                    svg = raw.lstrip()[:200].lower().startswith((b"<svg", b"<?xml", b"<!doctype svg")) or url.lower().split("?")[0].endswith(".svg")
                    if got := drawn(raw) if svg else photographed(raw, share):
                        return got, "svg" if svg else "webp"
                except Exception as e:  # noqa: BLE001
                    log.info("rada: logo of %s: a picture: %s", name, type(e).__name__)
    try:
        for url in city_pictures(name):
            if got := photographed(http.get(url).content, False, city=True):
                return got, "webp"
    except Exception as e:  # noqa: BLE001
        log.info("rada: logo of %s: the city's page: %s", name, type(e).__name__)
    return None


def refresh(store, clubs: dict[str, str], today: str) -> None:
    """Looks for the logos of the clubs {address: name} whose turn it is. One found before stays until there is a new one."""
    kept, folder, ago = store.d.setdefault("loga", {}), store.dir / "foto", lambda n: (date.fromisoformat(today) - timedelta(days=n)).isoformat()
    for s, name in clubs.items():
        was = kept.get(s) or {}
        if s == "bez-klubu" or was and was["d"] > ago(AGAIN if was.get("f") and (folder / was["f"]).exists() else RETRY):
            continue
        got = store.attempt(f"logo of {name}", lambda name=name: find(name))
        if got:
            f = f"klub-{s}.{got[1]}"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f).write_bytes(got[0])
            if was.get("f") and was["f"] != f:
                Path(folder / was["f"]).unlink(missing_ok=True)
            was = {"f": f}
        kept[s] = {**was, "d": today}
        log.info("rada: logo of %s: %s", name, "found" if got else "none")


def of(store, s: str) -> str:
    """The file of a club's logo in foto/, "" when it has none."""
    f = (store.d.get("loga", {}).get(s) or {}).get("f") or ""
    return f if f and (store.dir / "foto" / f).exists() else ""
