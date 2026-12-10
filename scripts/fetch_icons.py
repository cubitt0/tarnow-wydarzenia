"""Download the icon of every site the calendar links to into src/tarnow_events/web/ikony/<host>.png.

The pages show a small icon next to each source. Google's favicon service knows only some of our sites
(it answers czchow.pl or bochnianin.pl with a 16 px icon that looks like its "unknown site" globe), so we
keep our own copies: 128×128 PNG, transparent padding, the host without "www." as the file name.

Per host, in this order:
  1. the icons the home page declares (<link rel="icon" / "apple-touch-icon" …), the largest that decodes;
  2. only when it declares none that works: /favicon.ico;
  3. no icon at all: the site's logo or coat of arms (<img> with "logo"/"herb" in it, schema.org logo,
     an og:image named like a logo), shrunk to fit;
  4. nothing on a subdomain: the parent domain's (bilety.csm.tarnow.pl → csm.tarnow.pl).
Every file is decoded and checked (not blank, not tiny) before it is kept.

Hosts: sources.yaml, docs/sources-catalogue.json and the event links in cache/archive.json.gz (or --archive,
a file or the live site's: --archive https://tarnow-wydarzenia.pl/archive.json.gz).
Existing icons are kept unless --force; --only takes hosts. Run it from a Polish IP (some sites refuse
others) with scripts/fetch_icons.sh, which brings the libraries (Pillow, cairosvg for SVG icons).
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx
import yaml
from PIL import Image, ImageStat
from selectolax.lexbor import LexborHTMLParser as HTMLParser

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "src" / "tarnow_events" / "web" / "ikony"
SIZE = 128
MIN_SIDE = 12
SHARED_SUFFIX = {"com.pl", "org.pl", "net.pl", "edu.pl", "gov.pl", "info.pl", "biz.pl", "waw.pl"}
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,image/avif,image/webp,image/*,*/*;q=0.8",
    "Accept-Language": "pl,en;q=0.5",
}
LOGO_WORD = re.compile(r"logo|herb|godlo|godło|emblem|brand", re.I)
HERB = re.compile(r"\bherb|_herb|-herb|herb[_-]|coat.?of.?arms", re.I)
# Pictures on a site that are someone else's mark: EU and state funding badges, the region's logo, BIP,
# ePUAP, social buttons, menu tiles.
NOT_THE_SITE = re.compile(
    r"malopolsk|ma[lł]opolsk|\bbip\b|bip[_-]|[_-]bip|epuap|facebook|\bfb\b|fb[_.-]|instagram|youtube|twitter|tiktok"
    r"|\bue\b|[_-]ue[_.-]|unia|eu[_-]|[_-]eu\b|fundusz|feder|efrr|efs|pfron|wcag|nfos|kprm|rpo|mkidn|godlo.?polski"
    r"|flag|menu|banner|baner|ikony|icons?/|sponsor|partner|slider|herb.?polski|gov|polska.?cyfrowa|niepodleg|dofinans|sfinans|qr", re.I)
# Hand-picked, checked by eye: hosts with no home page of their own, and municipal sites whose pages have
# no icon and no logo of their own (only BIP/ePUAP badges, menu tiles, news photos): their coat of arms.
COA = "https://commons.wikimedia.org/wiki/Special:FilePath/{}?width=256"
# A Facebook page's picture (320 px): for sites whose own icon is 16 px or broken.
FB = "https://graph.facebook.com/{}/picture?type=large&width=256&height=256"
# Link shorteners: not anyone's site, never an icon of their own (scripts and the pipeline resolve them).
SHORTENERS = {"tiny.pl", "fb.me", "bit.ly", "tinyurl.com", "goo.gl", "t.ly", "shorturl.at"}
# host → picture URL, or (picture URL, crop box in its pixels: left, top, right, bottom, or None[, tile colour
# for a white logo]).
OVERRIDES: dict[str, str | tuple] = {
    "forms.gle": "https://www.gstatic.com/images/branding/product/2x/forms_2020q4_48dp.png",  # Google Forms links
    "docs.google.com": "https://www.gstatic.com/images/branding/product/2x/sheets_2020q4_48dp.png",  # a Sheets CSV
    "biecz.pl": COA.format("POL_Biecz_COA.svg"),
    "bck.biecz.pl": COA.format("POL_Biecz_COA.svg"),
    "gromnik.pl": COA.format("POL_gmina_Gromnik_COA.svg"),
    "gminapilzno.pl": COA.format("POL_Pilzno_COA.svg"),  # its logo is white, for a dark header
    "mielec.pl": COA.format("POL_Mielec_COA.svg"),  # the site rate-limits
    "moknowywisnicz.pl": COA.format("POL_Nowy_Wiśnicz_COA.svg"),
    "bip.malopolska.pl": COA.format("POL_województwo_małopolskie_COA.svg"),
    # The favicon is the CMS's default (WordPress, HTML5), not the town's.
    "ryglice.pl": COA.format("POL_Ryglice_COA.svg"),
    "zakliczyn.pl": COA.format("POL_Zakliczyn_COA.svg"),
    "gminaolesno.pl": COA.format("POL_gmina_Olesno_(powiat_dąbrowski)_COA.png"),
    # Only a wide text logo, unreadable at icon size.
    "gorlice.pl": COA.format("POL_Gorlice_COA.svg"),
    "skrzyszow.pl": COA.format("POL_gmina_Skrzyszów_COA.svg"),
    "szczucin.pl": COA.format("POL_Szczucin_COA.svg"),
    "ck.zabno.pl": COA.format("POL_Żabno_COA.svg"),
    "kultura.ciezkowice.pl": COA.format("POL_Ciężkowice_COA.svg"),
    # Only a 16–36 px icon on the site; the same mark, bigger, from elsewhere (picked one by one, 2026-12-01).
    "90minut.pl": "http://img.90minut.pl/img/reklama90/logo_fb.gif",  # the site's 100×118 badge
    "alfaclub24.pl": (FB.format("alfaclub24"), (72, 72, 248, 248)),  # site broken; the wordmark from Facebook
    "bochnianin.pl": FB.format("101521293240037"),  # the yellow "B" tile
    "czchow.pl": COA.format("POL_Czchów_COA.svg"),
    "debica24.pl": ("https://debica24.pl/static/files/portal_logos/907.png", (155, 5, 242, 87)),  # the "24" oval
    "gminaradlow.pl": COA.format("POL_Radłów_COA.svg"),
    "gok.luzna.pl": "https://www.gok.luzna.pl/images/logo-start.png",
    "kwintesencja.art": FB.format("103321425605919"),  # the gallery's "Q"
    "laroca.pl": "https://storage.mlcdn.com/account_image/605661/ha9M0RVkKK4hoscnU5YXp6yBjS3r4oRPNRs1DEkv.png",
    "maratonypolskie.pl": (FB.format("maratonypolskie"), (56, 50, 276, 156)),  # the runner, without the name
    "powiat.tarnow.pl": COA.format("POL_powiat_tarnowski_COA.svg"),
    "powiatbrzeski.pl": "https://www.powiatbrzeski.pl/media/assets/Szablon/logo-powiat-brzeski.png",
    "tarnow.net.pl": FB.format("tarnownetpl"),  # the red shield with a cursor
    "tarnowiak.pl": FB.format("tarnowiakpl"),  # the star
    "tosir.com.pl": ("https://www.tosir.com.pl/wp-content/uploads/2016/03/logo_tosir.png", (0, 0, 110, 40)),  # no bigger one
    "wsd.tarnow.pl": FB.format("wsdtarnow"),  # the seminary's seal (the site's logos are white, for a dark header)
    "zakliczyninfo.pl": ("https://www.zakliczyninfo.pl/images/Administrator/header2022/logo_zck.png", (5, 0, 178, 120)),
    "zegocina.pl": "https://zegocina.pl/uploads/logo.png",
    "centrumpaderewskiego.pl": FB.format("centrum.paderewskiego"),  # on the site only a wide strip
    # The symbol, red to the edges, from a 447 px picture of the logo (Google's image thumbnail; the site's own
    # logo is 121×75 with the name beside it).
    "kultura.mielec.pl": ("https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRPqw98VPRfBkSqrYWReoFCaFgR863d095qKwfmUmQ96kyqIkq7GGK4TBfk&s=10",
                          (88, 30, 358, 300)),
    "lgdbeskidgorlicki.pl": ("https://www.lgdbeskidgorlicki.pl/images/images/logo1.png", (3, 0, 62, 61)),
    "powiat.bochnia.pl": COA.format("POL_powiat_bocheński_COA.svg"),
    "regiowyniki.pl": "https://regiowyniki.pl/static/gfx/rw.jpg",
    "visitmalopolska.pl": ("https://visitmalopolska.pl/msit-theme/images/logo.png", (97, 0, 166, 82)),  # crowned "i"
    "elektronicznezapisy.pl": FB.format("elektronicznezapisy"),  # on the site a 260×40 strip
    # The favicon is the theme's (BeTheme's "Be"); the hotel's monogram is white, for a dark header.
    "hotelbristol.com.pl": ("https://hotelbristol.com.pl/wp-content/uploads/2022/02/cropped-Group-1867.png", None, "#1e1e1e"),
    # The favicon is someone else's: the web agency's (iDel), not the diocese's.
    "kwestionariusz.diecezjatarnow.pl": "https://kwestionariusz.diecezjatarnow.pl/assets/img/logo-new.png",
    # The site's square icon is a crop that cuts the logo in half.
    "gckib-skrzyszow.pl": "https://gckib-skrzyszow.pl/wp-content/uploads/2021/01/logo-gckib-nowe-750x749.png",
    # The favicon is Joomla's; the branch has no logo of its own, so PTTK's emblem.
    "azoty.pttk.pl": "https://pttk.pl/wp-content/uploads/2022/11/cropped-@Logo_600-192x192.png",
}


def key(host: str) -> str:
    return host.lower().removeprefix("www.")


def hosts_to_fetch(archive: str | None) -> set[str]:
    urls: list[str] = []
    for s in yaml.safe_load((ROOT / "sources.yaml").read_text())["sources"]:
        urls += [v for v in s.values() if isinstance(v, str) and v.startswith("http")]
    try:
        for c in json.loads((ROOT / "docs" / "sources-catalogue.json").read_text()):
            urls += [c[k] for k in ("u", "fb") if c.get(k)]
    except (OSError, ValueError):
        pass
    archive = archive or str(ROOT / "cache" / "archive.json.gz")
    try:
        raw = httpx.get(archive, timeout=60).content if archive.startswith("http") else Path(archive).read_bytes()
        data = json.loads(gzip.decompress(raw))
        rows = data if isinstance(data, list) else data.get("events", data)
        rows = list(rows.values()) if isinstance(rows, dict) else rows
        urls += [s["url"] for r in rows for s in (r.get("event") or r).get("sources") or [] if s.get("url")]
    except (OSError, ValueError, httpx.HTTPError) as e:
        print(f"archive {archive}: {e}", file=sys.stderr)
    return {key(h) for u in urls if (h := urlparse(u).hostname)}


@dataclass
class Got:
    url: str
    content: bytes
    content_type: str

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", "replace")


# Wikimedia refuses browser-like agents from scripts and asks for one that says who is asking.
BOT_UA = {"User-Agent": "tarnow-wydarzenia-icons/1.0 (https://tarnow-wydarzenia.pl/)"}


def get(url: str) -> Got | None:
    extra = BOT_UA if (urlparse(url).hostname or "").endswith("wikimedia.org") else None
    for client in (_client, _insecure):  # a few municipal sites have a broken certificate chain
        try:
            r = client.get(url, headers=extra)
        except httpx.ConnectError:  # TLS errors are ConnectErrors too
            continue
        except httpx.HTTPError:
            return None
        if r.status_code == 200 and r.content:
            return Got(str(r.url), r.content, r.headers.get("content-type", ""))
        if r.status_code in (403, 429, 503):
            break  # bot protection that lets curl through (running.life)
        return None
    try:
        p = subprocess.run(["curl", "-sSLk", "--max-time", "20", "-A", HEADERS["User-Agent"], "-o", "-",
                            "-w", "\n%{http_code} %{url_effective} %{content_type}", url],
                           capture_output=True, timeout=30, check=True)
    except (subprocess.SubprocessError, OSError):
        return None
    body, _, meta = p.stdout.rpartition(b"\n")
    code, final, *ctype = meta.decode(errors="replace").split(" ")
    return Got(final, body, " ".join(ctype)) if code == "200" and body else None


def decode(data: bytes, url: str, content_type: str = "") -> Image.Image | None:
    """The picture as RGBA, or None when it is not a usable one (HTML error page, blank, tiny)."""
    head = data[:400].lstrip().lower()
    if head.startswith((b"<!doctype html", b"<html")):
        return None
    try:
        if b"<svg" in data[:2000].lower() or "svg" in content_type:  # by content: a .svg URL may serve a PNG
            import cairosvg
            data = cairosvg.svg2png(bytestring=data, output_width=SIZE * 2)
        img = Image.open(io.BytesIO(data))
        if getattr(img, "format", "") == "ICO":  # the largest size inside
            img.size = max(img.ico.sizes())
        img.load()
    except Exception:
        return None
    img = img.convert("RGBA")
    if min(img.size) < MIN_SIDE:
        return None
    alpha = img.getchannel("A")
    if alpha.getextrema()[1] < 30:  # fully transparent
        return None
    rgb = Image.composite(img, Image.new("RGBA", img.size, "white"), alpha).convert("RGB")
    if max(hi - lo for lo, hi in ImageStat.Stat(rgb).extrema) < 12 and alpha.getextrema()[0] > 200:
        return None  # one flat colour, no shape
    return img


def square(img: Image.Image) -> Image.Image:
    """Trim transparent margins, fit into SIZE×SIZE, centre on transparency."""
    if (box := img.getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox()):
        img = img.crop(box)
    w, h = img.size
    if max(w, h) <= 24:  # pixel art (a 16 px favicon): whole pixels ×5–8, crisp instead of blurred
        f = SIZE // max(w, h)
        img = img.resize((w * f, h * f), Image.NEAREST)
    elif max(w, h) != SIZE:  # fill the canvas: a 70 px icon must not show at half the size of the others
        f = SIZE / max(w, h)
        img = img.resize((max(1, round(w * f)), max(1, round(h * f))), Image.LANCZOS)
    out = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    out.paste(img, ((SIZE - img.width) // 2, (SIZE - img.height) // 2), img)
    return out


def _sizes(node) -> int:
    best = 0
    for s in (node.attributes.get("sizes") or "").lower().split():
        if s == "any":
            return 512
        if "x" in s and s.split("x")[0].isdigit():
            best = max(best, int(s.split("x")[0]))
    return best


def _home(href: str, base: str) -> bool:
    u, b = urlparse(urljoin(base, href)), urlparse(base)
    return u.netloc == b.netloc and u.path.rstrip("/") in ("", "/index.php", "/pl", "/index.html", "/start")


def candidates(html: str, base: str) -> tuple[list[str], list[str]]:
    """(declared icons, largest first; logos, likeliest first) on a page."""
    tree = HTMLParser(html)
    icons: list[tuple[int, str]] = []
    for node in tree.css("link[rel][href]"):
        rel = (node.attributes.get("rel") or "").lower().split()
        if "icon" in rel or "apple-touch-icon" in rel or "apple-touch-icon-precomposed" in rel:
            href = urljoin(base, node.attributes["href"].strip())
            size = _sizes(node) or (180 if "apple-touch-icon" in " ".join(rel) else 32 if href.endswith(".svg") else 16)
            icons.append((size, href))
    if (man := tree.css_first('link[rel="manifest"][href]')):  # web-app icons: often 192/512 px (cinema-city.pl)
        murl = urljoin(base, man.attributes["href"].strip())
        try:
            for icon in json.loads((get(murl) or Got("", b"{}", "")).content).get("icons") or []:
                size = max((int(x.split("x")[0]) for x in (icon.get("sizes") or "").split() if x.split("x")[0].isdigit()), default=0)
                if icon.get("src") and "maskable" not in (icon.get("purpose") or ""):
                    icons.append((size, urljoin(murl, icon["src"])))
        except (ValueError, AttributeError):
            pass
    icons.sort(key=lambda x: -x[0])
    # Logos, best first: a coat of arms; the picture that links to the home page (the site's own logo);
    # one named or classed "logo" in the header; schema.org's; any other named "logo".
    ranked: list[tuple[int, int, str]] = []
    for n, node in enumerate(tree.css("img")):
        a = node.attributes
        src = (a.get("src") or a.get("data-src") or "").strip()
        if not src or src.startswith("data:"):
            continue
        url = urljoin(base, src)
        if NOT_THE_SITE.search("/".join(urlparse(url).path.rsplit("/", 2)[-2:]) + " " + (a.get("alt") or "")):
            continue  # EU funds, the region's or BIP's badge, social buttons
        own = " ".join(a.get(k) or "" for k in ("src", "alt", "class", "id", "title"))
        around, link, depth, p = "", None, 0, node.parent
        while p is not None and depth < 4:
            around += " " + " ".join(p.attributes.get(k) or "" for k in ("class", "id")) + " " + p.tag
            if p.tag == "a" and link is None:
                link = p.attributes.get("href") or ""
            p, depth = p.parent, depth + 1
        if HERB.search(own):
            rank = 0
        elif link is not None and _home(link, base) and LOGO_WORD.search(own + around):
            rank = 1
        elif LOGO_WORD.search(own) and re.search(r"header|logo|brand|top", around, re.I):
            rank = 2
        elif LOGO_WORD.search(own + around):
            rank = 4
        else:
            continue
        ranked.append((rank, n, url))
    for script in tree.css('script[type="application/ld+json"]'):
        for m in re.finditer(r'"logo"\s*:\s*(?:\{[^}]*?"url"\s*:\s*)?"([^"]+)"', script.text() or ""):
            ranked.append((3, 0, urljoin(base, m.group(1).replace("\\/", "/"))))
    og = tree.css_first('meta[property="og:image"]')
    if og and LOGO_WORD.search(og.attributes.get("content") or ""):
        ranked.append((4, 999, urljoin(base, og.attributes["content"])))
    logos = [u for _, _, u in sorted(ranked)]
    return [u for _, u in icons], list(dict.fromkeys(logos))[:8]


def best_of(urls: list[str], largest: bool = True) -> tuple[Image.Image, str] | None:
    """The largest picture among the urls that decodes (largest=False: the first one, at least 32 px: a logo)."""
    found: list[tuple[int, Image.Image, str]] = []
    for u in dict.fromkeys(urls):
        r = get(u)
        if r is not None and (img := decode(r.content, u, r.content_type)) and (largest or min(img.size) >= 32):
            found.append((min(img.size), img, u))
            if min(img.size) >= SIZE or not largest:
                break  # big enough; declared icons come largest first
    if not found:
        return None
    _, img, u = max(found, key=lambda f: f[0])
    return img, u


def fetch(host: str) -> tuple[str, Image.Image | None, str]:
    """(host, icon, where it came from)."""
    if host in OVERRIDES:
        url, box, tile = (*OVERRIDES[host], None)[:3] if isinstance(OVERRIDES[host], tuple) else (OVERRIDES[host], None, None)
        if not (hit := best_of([url])):
            return host, None, f"override {url} failed"
        img = hit[0].crop(box) if box else hit[0]
        if tile:  # a white logo: on its own square tile, a little margin around it
            side = round(max(img.size) * 1.15)
            back = Image.new("RGBA", (side, side), tile)
            back.alpha_composite(img, ((side - img.width) // 2, (side - img.height) // 2))
            img = back
        return host, img, url + (f" crop {box}" if box else "") + (f" on {tile}" if tile else "")
    if host in SHORTENERS:
        return host, None, "a link shortener, not a site"
    tried: list[str] = []
    parts = host.split(".")
    for i in range(len(parts) - 1):
        h = ".".join(parts[i:])
        if i and h in SHARED_SUFFIX:
            break
        via = "" if i == 0 else f"{h}: "
        for origin in (f"https://www.{h}/", f"https://{h}/", f"http://{h}/") if i == 0 else (f"https://{h}/",):
            page = get(origin)
            if page is None:
                continue
            icons, logos = candidates(page.text, page.url)
            root = f"{urlparse(page.url).scheme}://{urlparse(page.url).netloc}/favicon.ico"
            # What the page declares is what browsers show; /favicon.ico can be a forgotten leftover
            # (bochnianin.pl: a 256 px gear under a 16 px "B").
            if (hit := best_of(icons) or best_of([root])):
                return host, hit[0], via + hit[1]
            if (hit := best_of(logos, largest=False)):
                return host, hit[0], via + "logo " + hit[1]
            tried.append(origin)
            break  # the home page answered: www./http variants would say the same
        else:
            if (hit := best_of([f"https://{h}/favicon.ico"])):  # no home page, maybe still an icon
                return host, hit[0], via + hit[1]
    return host, None, "nothing found (" + ", ".join(tried or ["no home page"]) + ")"


_client = httpx.Client(headers=HEADERS, follow_redirects=True, timeout=20)
_insecure = httpx.Client(headers=HEADERS, follow_redirects=True, timeout=20, verify=False)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", help="these hosts only")
    ap.add_argument("--force", action="store_true", help="fetch again even when the icon is there")
    ap.add_argument("--archive", help="archive.json.gz (file or URL) with the event links (default: cache/)")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    hosts = {key(h) for h in args.only} if args.only else hosts_to_fetch(args.archive)
    todo = sorted(h for h in hosts if args.force or args.only or not (OUT / f"{h}.png").exists())
    print(f"{len(hosts)} hosts, {len(todo)} to fetch")
    missing = []
    with ThreadPoolExecutor(8) as pool:
        for host, img, where in pool.map(fetch, todo):
            if img is None:
                missing.append(host)
                if not where.startswith("override"):  # a hand-picked picture gone: keep the copy we have
                    (OUT / f"{host}.png").unlink(missing_ok=True)  # an earlier pick that no longer holds
                print(f"  ✗ {host}: {where}")
                continue
            square(img).save(OUT / f"{host}.png", optimize=True)
            print(f"  ✓ {host} ← {where} ({img.width}×{img.height})")
    print(f"done: {len(todo) - len(missing)} saved, {len(missing)} missing" + (": " + " ".join(missing) if missing else ""))


if __name__ == "__main__":
    main()
