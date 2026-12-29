"""Reading the texts the Informacje section is built from: road authorities' posts and news articles.

Every text becomes a Text: its address, date, title and its whole body as plain text (the AI reads the whole of it,
never a teaser). Sites built on WordPress answer their REST API (/wp-json/wp/v2/posts) with full posts, searchable
and a year back; the rest are read from their feeds, or from their own lists of articles (type: archive).
"""

from __future__ import annotations

import html
import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import unquote, urljoin, urlparse
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree

import httpx
from unidecode import unidecode

from .. import http
from ..htmltext import html_to_text

log = logging.getLogger(__name__)

TEXT_CHARS = 12000  # a long post is cut here; road notices are far shorter
PER_PAGE = 50
GAP_SECONDS = 1.5  # between two requests to one site: a search burst got "429 Too Many Requests"


class Busy(Exception):
    """A site asked us to slow down (429): it is left for the next build."""


_last: dict[str, float] = {}


def _polite(url: str) -> None:
    host = (urlparse(url).hostname or "")
    wait = GAP_SECONDS - (time.monotonic() - _last.get(host, 0))
    if wait > 0:
        time.sleep(wait)
    _last[host] = time.monotonic()


@dataclass
class Text:
    url: str
    date: str  # YYYY-MM-DD
    title: str
    body: str
    src: str  # the source's id (sources.yaml, informacje:)
    name: str  # the source's name as shown (the Kronika and the button to its notice)
    kind: str  # "board" (a road authority) or "news"
    extra: dict = field(default_factory=dict)  # a source's own fields (a map line, dates) kept as they come

    def as_dict(self) -> dict:
        return {"url": self.url, "date": self.date, "title": self.title, "body": self.body, "src": self.src,
                "name": self.name, "kind": self.kind, **({"extra": self.extra} if self.extra else {})}


def plain(markup: str, base: str) -> str:
    text = html_to_text(markup or "", base)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)  # links: their words only
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()[:TEXT_CHARS]


def _wp_text(post: dict, src: dict, kind: str) -> Text | None:
    try:
        url = post["link"]
        date = post["date"][:10]
        title = html.unescape(re.sub(r"<[^>]+>", "", post["title"]["rendered"])).strip()
        body = plain(post.get("content", {}).get("rendered", ""), url)
    except (KeyError, TypeError):
        return None
    return Text(url, date, title, body, src["id"], src.get("name", src["id"]), kind)


def wordpress(src: dict, kind: str, *, since: datetime, search: str | None = None, pages: int = 6) -> list[Text]:
    """Posts of a WordPress site since a date, newest first, through its REST API; search: WordPress's own full-text
    search (title and content). Stops at the first error: what came so far is kept."""
    base = src["url"].rstrip("/")
    out: list[Text] = []
    params = {"per_page": PER_PAGE, "after": since.strftime("%Y-%m-%dT00:00:00"), "orderby": "date", "order": "desc",
              "_fields": "link,date,title,content"}
    if search:
        params["search"] = search
    for page in range(1, pages + 1):
        _polite(base)
        try:
            resp = http.get(f"{base}/wp-json/wp/v2/posts", params={**params, "page": page}, bare=True, retries=1, direct=True)
            posts = resp.json()
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                raise Busy(base) from e
            if page == 1:
                log.debug("informacje: %s%s: %s", src["id"], f" ({search})" if search else "", str(e)[:120])
            break
        except (httpx.HTTPError, ValueError) as e:
            if page == 1:
                log.debug("informacje: %s%s: %s", src["id"], f" ({search})" if search else "", e)
            break
        if not isinstance(posts, list):
            break
        out += [t for p in posts if (t := _wp_text(p, src, kind))]
        if len(posts) < PER_PAGE:
            break
    return out


def feed(src: dict, kind: str, *, since: datetime, pages: int = 4) -> list[Text]:
    """An RSS feed's items since a date; WordPress feeds page back with ?paged=N. Items without their full text
    (content:encoded) keep the summary; the AI is told which is which by the length."""
    out: list[Text] = []
    ns = {"content": "http://purl.org/rss/1.0/modules/content/"}
    for page in range(1, pages + 1):
        url = src["url"] + (("&" if "?" in src["url"] else "?") + f"paged={page}" if page > 1 else "")
        _polite(url)
        try:
            root = ElementTree.fromstring(http.get(url, bare=True, retries=1, direct=True).content)
        except (httpx.HTTPError, ElementTree.ParseError) as e:
            if page == 1:
                log.debug("informacje: %s: %s", src["id"], e)
            break
        items = root.findall(".//item")
        older = False
        for it in items:
            link = (it.findtext("link") or "").strip()
            try:
                when = datetime.strptime((it.findtext("pubDate") or "").strip()[:25], "%a, %d %b %Y %H:%M:%S")
            except ValueError:
                continue
            if when < since:
                older = True
                continue
            body = it.findtext("content:encoded", namespaces=ns) or it.findtext("description") or ""
            out.append(Text(link, when.date().isoformat(), html.unescape(it.findtext("title") or "").strip(),
                            plain(body, link), src["id"], src.get("name", src["id"]), kind))
        if older or not items:
            break
    return out


def board_texts(src: dict, since: datetime) -> list[Text]:
    """A road authority's posts since a date."""
    kind = src.get("type", "wordpress")
    if kind == "wordpress":
        return wordpress(src, "board", since=since, pages=10)
    if kind == "rss":
        return feed(src, "board", since=since, pages=12)
    if kind == "roadworks_json":
        return roadworks_json(src, since)
    log.warning("informacje: a source of unknown type %s", kind)
    return []


def news_search(src: dict, words: list[str], since: datetime) -> tuple[list[Text], bool]:
    """A news site's articles that mention any of the words, since a date, and whether the search is complete (False:
    some pages wait for the proxy's copy, the search is asked again next time). Sites without a search (feeds) give
    their recent items and the caller keeps those that mention the words."""
    kind = src.get("type", "wordpress")
    if kind == "wordpress":
        seen: dict[str, Text] = {}
        for w in words:
            for t in wordpress(src, "news", since=since, search=w, pages=3):
                seen.setdefault(t.url, t)
        return list(seen.values()), True
    if kind == "search_page":
        return search_page(src, words, since)
    if kind == "archive":
        return Archive.of(src).search(words, since), True
    return feed(src, "news", since=since, pages=3), True


def _proxied(url: str, src: dict, follow: tuple[str, int] | None = None) -> str | None:
    """A page of a site read through the proxy (rendered), from its copy only; None while the copy is not there."""
    http.route_via_proxy(url, render=src.get("proxy") == "render", host=False, copy_only=True, hours=60, follow=follow)  # searched every few days, and the build takes a copy of three
    try:
        return http.get(url, retries=0).text
    except http.ProxyLimitReached:
        return None
    except httpx.HTTPError as e:
        log.debug("informacje: %s: %s", src["id"], str(e)[:120])
        return None


def _search(src: dict, word: str) -> tuple[str, tuple[str, int] | None]:
    """A search page's address, and what of it the proxy opens in the same round: the articles, at most ten a search
    (asked for only once the search was read, they came days later)."""
    from urllib.parse import quote_plus
    part = src.get("article") or "/ar/"
    return src["search"].replace("{q}", quote_plus(word)), (part, min(int(src.get("max_articles", 40)), 10)) if re.fullmatch(r"[\w/-]+", part) else None


def ask_searches(src: dict, words: list[str]) -> None:
    """Puts the searches on the proxy's list, whether or not this build gets to reading them."""
    for w in words:
        url, follow = _search(src, w)
        http.route_via_proxy(url, render=src.get("proxy") == "render", host=False, copy_only=True, hours=60, follow=follow)


def search_page(src: dict, words: list[str], since: datetime) -> tuple[list[Text], bool]:
    """A site's own search page for each word (options: search, the address with {q}; article, a pattern its articles'
    addresses match), its results' articles read whole. Through the proxy, from its copies only: what is not there
    yet is asked for and comes with a later build."""
    from urllib.parse import urljoin

    art = re.compile(src.get("article") or r"/ar/")
    complete, found, out = True, {}, []
    for w in words:
        url, follow = _search(src, w)
        page = _proxied(url, src, follow)
        if page is None:
            complete = False
            continue
        for href, label in re.findall(r'<a[^>]+href="([^"#]+)"[^>]*>(.*?)</a>', page, re.S):
            href = urljoin(url, html.unescape(href))
            if art.search(href) and urlparse(href).hostname == urlparse(url).hostname:
                found.setdefault(href.split("?")[0], re.sub(r"<[^>]+>", " ", label))
    for href in list(found)[:int(src.get("max_articles", 40))]:
        page = _proxied(href, src)
        if page is None:
            complete = False
            continue
        if t := article_text(page, href, src):
            if t.date >= since.date().isoformat():
                out.append(t)
    return out, complete


def article_text(page: str, url: str, src: dict) -> Text | None:
    """A news article's page: its title (og:title or h1), date (article:published_time or <time datetime>) and text."""
    from selectolax.lexbor import LexborHTMLParser

    tree = LexborHTMLParser(page)
    meta = lambda prop: (tree.css_first(f'meta[property="{prop}"]') or tree.css_first(f'meta[name="{prop}"]'))
    said = lambda css: node.text(strip=True) if css and (node := tree.css_first(css)) else ""
    title = said(src.get("title")) or (meta("og:title").attributes.get("content") if meta("og:title") else None) or \
            (tree.css_first("h1").text(strip=True) if tree.css_first("h1") else "")
    when = (meta("article:published_time").attributes.get("content") if meta("article:published_time") else None) or \
           (tree.css_first("time[datetime]").attributes.get("datetime") if tree.css_first("time[datetime]") else "")
    if src.get("date"):  # "2026-12-18 10:33:00" or "18.12.2026"
        day = re.search(r"(\d{4})-(\d\d)-(\d\d)|(\d\d)\.(\d\d)\.(\d{4})", said(src["date"]))
        when = "" if not day else f"{day[1]}-{day[2]}-{day[3]}" if day[1] else f"{day[6]}-{day[5]}-{day[4]}"
    if not title or not re.match(r"\d{4}-\d\d-\d\d", when or ""):
        return None
    if src.get("body"):
        body = plain("".join(n.html or "" for n in tree.css(src["body"])), url)
        return Text(url, when[:10], html.unescape(title).strip(), body, src["id"], src.get("name", src["id"]), "news") if body else None
    paras = [p.text(strip=True) for p in tree.css("article p, main p")]
    body = "\n\n".join(p for p in paras if len(p) > 30) or plain(page, url)
    return Text(url, when[:10], html.unescape(title).strip(), body[:TEXT_CHARS], src["id"], src.get("name", src["id"]), "news")


# ── a site's own list of articles, searched here (type: archive) ──────────────────────────────
ARCHIVE_READS = 250  # articles read from one site in one run: its past year comes over a few of them
ARCHIVE_TRIES = 3  # an article that gives no text this many times is left alone
ARCHIVE_KEEP = 6000  # the newest addresses of a site kept
# What an address has to say to be opened: roads, building, places. Without accents, a stem each.
ARCHIVE_TITLE = re.compile(
    r"remont|budow|modernizac|rewitaliz|rewoluc|inwest|dewelop|osiedl|\bblok|mieszkan|mieszkal|utrudn|objazd|drog|ulic|\bul\b|kierowc|\brond|"
    r"wiadukt|skrzyzowan|sygnalizac|asfalt|nawierzchn|chodnik|kladk|\bmost|\bplac|zamkn|otwar|otworz|powsta|przetarg|wykonawc|pozwolen|"
    r"rozbior|wyburz|\bteren|dzialk|\bhal[aieo]|sklep|market|galeri|handlow|hotel|mlyn|kamienic|szpital|przychodn|zlob|spalarn|kremator|spopiel|"
    r"obwodnic|parking|dworz|dworc|muze|mediatek|akademi|stadion|organizacj\w* ruchu")


def local(src: dict) -> bool:
    """Searched among the articles already read here: a search costs the site nothing, and may go back as far as it likes."""
    return src.get("type") == "archive"


def _plain_words(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", unidecode(unquote(text or "")).lower()).strip()


def _said(phrase: str, words: str) -> bool:
    """Every word of the phrase begins a word of the text, in any case form (the callers look closer)."""
    stems = [w[:-2] if len(w) > 6 else w[:-1] if len(w) > 4 else w for w in _plain_words(phrase).split() if len(w) > 2]
    return bool(stems) and all(re.search(rf"\b{s}", words) for s in stems)


class Archive:
    """The articles of a site that has no usable search. Its lists give the addresses, which carry the titles; the ones
    that speak of roads or building are opened once, whole, and kept in the caller's folder. Options:
      list: addresses read in every run (a feed, a sitemap, a page of news)
      history: addresses read once, for the past year; {n} in one with `history_pages: [from, to]` is a page's number
      article: regex of an article's address: its number and its words, in either order
      open_all: every article is opened (titles that do not say what they are about)
      body, title, date: CSS selectors on its page (without them og:title, h1 and article:published_time)
      insecure_tls: true for a site with a broken certificate chain (public pages only)"""

    _open: dict[tuple[str, str], Archive] = {}

    @classmethod
    def of(cls, src: dict) -> Archive:
        """This run's archive of the site, brought up to date once."""
        key = (str(src.get("dir")), src["id"])
        if key not in cls._open:
            cls._open[key] = cls(src)
            cls._open[key].update()
        return cls._open[key]

    def __init__(self, src: dict):
        self.src, self.reads = src, 0
        self._words: dict[str, str] = {}  # number → its text's plain words, made once a run
        self.path = Path(src["dir"]) / f"archiwum-{src['id']}.json"
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, ValueError):
            raw = {}
        self.known: dict[str, list[str]] = raw.get("known", {})  # the article's number → its address, its words
        self.texts: dict[str, dict] = raw.get("texts", {})  # number → d, t, b; or only d (too old), or n (failed so often)
        self.past: list[str] = raw.get("past", [])  # the addresses of `history` already read

    def save(self) -> None:
        for n in sorted(self.known, key=int)[:-ARCHIVE_KEEP]:
            del self.known[n]
            self.texts.pop(n, None)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"known": self.known, "texts": self.texts, "past": self.past}, ensure_ascii=False))
        tmp.replace(self.path)

    def _get(self, url: str) -> str:
        _polite(url)
        try:
            return http.get(url, retries=1, insecure=bool(self.src.get("insecure_tls")), direct=True).text
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                raise Busy(url) from e
            raise

    def _listed(self, page: str) -> None:
        for m in re.finditer(self.src["article"], html.unescape(page)):
            number = next((g for g in m.groups() if g and g.isdigit()), None)
            words = next((g for g in m.groups() if g and not g.isdigit()), "")
            if number:
                self.known.setdefault(number, [urljoin(self.src["url"], m[0].split("#")[0]), _plain_words(words)])

    def update(self) -> None:
        since = since_days(int(self.src.get("history_days", 370))).date().isoformat()
        history = []
        for url in self.src.get("history", []):
            first, last = self.src.get("history_pages") or (0, 0)
            history += [url.replace("{n}", str(n)) for n in range(first, last + 1)] if "{n}" in url else [url]
        try:
            for url in [*self.src["list"], *(u for u in history if u not in self.past)]:
                try:
                    self._listed(self._get(url))
                except httpx.HTTPError as e:
                    log.debug("informacje: %s: %s", self.src["id"], str(e)[:120])
                    continue
                if url in history:
                    self.past.append(url)
            for number in sorted(self.known, key=int, reverse=True):
                if self.reads >= ARCHIVE_READS:
                    break
                if self.src.get("open_all") or ARCHIVE_TITLE.search(self.known[number][1]):
                    self._read(number)
        except Busy:
            log.debug("informacje: %s asked to slow down", self.src["id"])
            self.reads = ARCHIVE_READS
        for number, t in self.texts.items():
            if "b" in t and t["d"] < since:
                self.texts[number] = {"d": t["d"]}
        self.save()

    def _read(self, number: str) -> None:
        """One article, once; an article of an earlier year than the past we keep is remembered by its day only."""
        was = self.texts.get(number) or {}
        if "d" in was or was.get("n", 0) >= ARCHIVE_TRIES or self.reads >= ARCHIVE_READS:
            return
        self.reads += 1
        url = self.known[number][0]
        try:
            t = article_text(self._get(url), url, self.src)
        except httpx.HTTPError as e:
            log.debug("informacje: %s: %s", self.src["id"], str(e)[:120])
            t = None
        self.texts[number] = {"d": t.date, "t": t.title, "b": t.body} if t else {"n": was.get("n", 0) + 1}

    def search(self, words: list[str], since: datetime) -> list[Text]:
        """The articles that say all the words of any phrase; one whose address says them is opened now."""
        phrases, before = [w for w in words if _plain_words(w)], self.reads
        try:
            for number in sorted((n for n in self.known if n not in self.texts), key=int, reverse=True):
                if any(_said(p, self.known[number][1]) for p in phrases):
                    self._read(number)
        except Busy:
            self.reads = ARCHIVE_READS
        if self.reads != before:
            self.save()
        return [Text(self.known[n][0], t["d"], t["t"], t["b"], self.src["id"], self.src.get("name", self.src["id"]), "news")
                for n, t in self.texts.items() if "b" in t and t["d"] >= since.date().isoformat()
                and any(_said(p, self._plain(n, t)) for p in phrases)]

    def _plain(self, number: str, t: dict) -> str:
        if number not in self._words:
            self._words[number] = _plain_words(f"{t['t']} {t['b']}")
        return self._words[number]


def kept_in(sites: list[dict], folder: Path) -> list[dict]:
    """The news sites with the folder their articles are kept in (one of the part's own: the parts are read side by side)."""
    return [{**s, "dir": str(folder)} for s in sites]


def update_archives(sites: list[dict]) -> None:
    """Every such site brought up to date at once, each at its own pace."""
    if mine := [s for s in sites if local(s)]:
        with ThreadPoolExecutor(len(mine)) as pool:
            list(pool.map(Archive.of, mine))


def roadworks_json(src: dict, since: datetime) -> list[Text]:
    """A road authority's list of works as JSON (one item per work, with its road, section, dates, description and
    line): each item becomes a text of its own, its line kept for the map. The request is the one its map page
    makes; options: body (the POST body), items (the path to the list, dotted), fields (our name → theirs)."""
    opts = src.get("options", {})
    try:
        resp = httpx.post(src["url"], json=opts.get("body", {}), timeout=40, verify=not opts.get("insecure"),
                          headers={"User-Agent": http.BROWSER_HEADERS["User-Agent"], "Accept": "application/json"})
        resp.raise_for_status()
        data = resp.json()
    except (httpx.HTTPError, ValueError) as e:
        log.debug("informacje: %s: %s", src["id"], e)
        return []
    for key in (opts.get("items") or "").split("."):
        if key:
            data = data.get(key, []) if isinstance(data, dict) else []
    f = {"id": "Id", "title": "Title", "text": "Description", "start": "StartDate", "end": "EndDate", "line": "Points",
         **opts.get("fields", {})}
    out = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict):
            continue
        start = str(item.get(f["start"]) or "")[:10]
        end = str(item.get(f["end"]) or "")[:10]
        if end and end < since.date().isoformat():
            continue
        title = str(item.get(f["title"]) or "").strip()
        body = "\n".join(str(item.get(k) or "") for k in (f["title"], f["text"], *opts.get("more", [])) if item.get(k))
        url = (opts.get("link") or src["url"]).replace("{id}", str(item.get(f["id"], "")))
        if "{id}" not in (opts.get("link") or ""):
            url += f"#{item.get(f['id'], len(out))}"
        out.append(Text(url, start or since.date().isoformat(), title, body[:TEXT_CHARS], src["id"],
                        src.get("name", src["id"]), "board", extra={"start": start, "end": end, "line": item.get(f["line"])}))
    return out


def since_days(days: int, now: datetime | None = None) -> datetime:
    return (now or datetime.now()).replace(tzinfo=None) - timedelta(days=days)
