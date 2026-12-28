"""Reading the texts the Informacje section is built from: road authorities' posts and news articles.

Every text becomes a Text: its address, date, title and its whole body as plain text (the AI reads the whole of it,
never a teaser). Sites built on WordPress answer their REST API (/wp-json/wp/v2/posts) with full posts, searchable
and a year back; the rest are read from their feeds.
"""

from __future__ import annotations

import html
import logging
import re
import time
from urllib.parse import urlparse
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from xml.etree import ElementTree

import httpx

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
    title = (meta("og:title").attributes.get("content") if meta("og:title") else None) or \
            (tree.css_first("h1").text(strip=True) if tree.css_first("h1") else "")
    when = (meta("article:published_time").attributes.get("content") if meta("article:published_time") else None) or \
           (tree.css_first("time[datetime]").attributes.get("datetime") if tree.css_first("time[datetime]") else "")
    if not title or not re.match(r"\d{4}-\d\d-\d\d", when or ""):
        return None
    paras = [p.text(strip=True) for p in tree.css("article p, main p")]
    body = "\n\n".join(p for p in paras if len(p) > 30) or plain(page, url)
    return Text(url, when[:10], html.unescape(title).strip(), body[:TEXT_CHARS], src["id"], src.get("name", src["id"]), "news")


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
