"""Cinema showtimes: Filmweb (cinemas around Tarnów, incl. Multikino), Helios, Kino Marzenie and
Kino Millenium. One event per screening ("Film X (Multikino Tarnów)" at 10:00, another at 12:45…),
each with its booking link where the cinema publishes one. They only go to the cinema calendar
(main_feed: false).
"""

from __future__ import annotations

import html as htmllib
import logging
import re
import time
from datetime import date, timedelta

from selectolax.lexbor import LexborHTMLParser as HTMLParser
from unidecode import unidecode

from .. import http
from .base import Source

log = logging.getLogger(__name__)
HM = re.compile(r"(\d{1,2}:\d{2})\s*$")
# Filmweb posters (fwcdn.pl/fpo/…/<id>.<size>.<ext>): the listing hands out 140×200 (.7.webp);
# size 8 (webp) / 3 (jpg) is the same poster at 500×625.
FW_POSTER = re.compile(r"^(https://fwcdn\.pl/fpo/.+\.)\d+\.(webp|jpg)$")


# Kino Millenium and Kino Marzenie resize their uploads on the fly (LiipImagine): …/media/cache/resolve/widen_300/
# uploads/… or …/cache/images/widen_200/uploads/…; without that part it is the uploaded file (540×810).
RESIZED = re.compile(r"/(?:media/cache/resolve|cache/images)/[^/]+/(?=uploads/)")


def big_poster(url: str | None) -> str | None:
    m = FW_POSTER.match(url or "")
    if m:
        return f"{m.group(1)}{'8' if m.group(2) == 'webp' else '3'}.{m.group(2)}"
    return RESIZED.sub("/", url) if url else url


def _film_key(title: str) -> str:
    return re.sub(r"[^a-z0-9]", "", unidecode(htmllib.unescape(title or "")).lower())


def _screening(src: Source, *, film: str, cinema: str, day: str, hm: str, url: str, kinds: list[str],
               image: str | None = None, extra: str | None = None, tickets: str | None = None, **loc):
    kinds = [k for k in dict.fromkeys(k.strip() for k in kinds) if k]
    desc = "Seans" + (": " + " / ".join(kinds) if kinds else "")
    if extra:
        desc += "\n" + extra
    ev = src.make_event(title=f"{film} ({cinema})", start=f"{day}T{hm.zfill(5)}", url=url, description=desc,
                        image=image, categories=["kino"], **loc)
    if ev:
        ev.in_main = False
        ev.tickets = tickets
    return ev


class FilmwebSource(Source):
    """Filmweb cinema pages (/showtimes/<city>/<cinema>-<id>?day=N) carry every showtime as
    `seanceTile` elements with data-date / data-value (HH:MM) / data-lang / data-type, and for some
    cinemas (Multikino) a link to the screening's booking page.

    Each screening links to the cinema's Filmweb page for that day, scrolled to the film. Filmweb only
    takes a day offset from today (?day=N); the web calendar recomputes it from the event's date.

    Options:
      cinemas: list of {path, name, town, lat, lon}
      days: how many days ahead (default 7)
    """

    type = "filmweb"

    def fetch(self):
        days = int(self.cfg.options.get("days", 7))
        today = date.today()
        for cinema in self.cfg.options.get("cinemas", []):
            loc = {"location_name": cinema["name"], "town": cinema.get("town"), "lat": cinema.get("lat"), "lon": cinema.get("lon")}
            shows: dict[tuple[str, str, str], dict] = {}
            for day in range(days):
                url = f"https://www.filmweb.pl{cinema['path']}" + (f"?day={day}" if day else "")
                try:
                    page = HTMLParser(http.get(url).text)
                except Exception as e:
                    log.info("filmweb %s day %d: %s", cinema["name"], day, e)
                    break
                time.sleep(0.3)
                for item in page.css(".ShowtimesFilmsItem"):
                    title_a = item.css_first(".preview__title a")
                    if not title_a:
                        continue
                    title = htmllib.unescape(title_a.text(strip=True))
                    poster = item.css_first(".poster[data-image]")
                    film_id = (item.css_first("[data-film-id]") or title_a).attributes.get("data-film-id")
                    for t in item.css(".seanceTiles .seanceTile[data-date][data-value]"):
                        d, hm = t.attributes["data-date"], t.attributes["data-value"]
                        offset = (date.fromisoformat(d) - today).days
                        page_url = f"https://www.filmweb.pl{cinema['path']}" + (f"?day={offset}" if offset > 0 else "") \
                            + (f"#{film_id}" if film_id else "")
                        # Two halls at the same minute (2D and 3D) are one entry with both versions.
                        rec = shows.setdefault((title, d, hm), {"url": page_url, "img": big_poster(poster.attributes.get("data-image")) if poster else None,
                                                                "kinds": [], "buy": None})
                        rec["kinds"].append(" ".join(x for x in (t.attributes.get("data-type"), t.attributes.get("data-lang")) if x))
                        link = t.css_first("a.seanceTile__link[href]")
                        if link and link.attributes["href"].startswith("http") and not rec["buy"]:
                            rec["buy"] = link.attributes["href"]
            for (title, d, hm), rec in sorted(shows.items()):
                ev = _screening(self, film=title, cinema=cinema["name"], day=d, hm=hm, url=rec["url"], kinds=rec["kinds"],
                                image=rec["img"], tickets=rec["buy"], **loc)
                if ev:
                    yield ev


class KinoMarzenieSource(Source):
    """Kino Marzenie, Tarnów, read from its ticket shop (marzenieonline.tck.pl, MSI): /AllDates lists the
    days that have screenings, and each day's page (?sort=Date&date=D) has every film with its poster,
    running time and each screening's time and booking link. The cinema's own site (kinomarzenie.pl)
    sits on TCK's server, which answers GitHub's runners after ~9 s with an empty page; the shop is on
    another host. A screening links to the cinema's repertoire for its day.

    Options: days (default 14).
    """

    type = "kinomarzenie"
    SITE = "https://www.kinomarzenie.pl"
    SHOP = "https://marzenieonline.tck.pl/MSI"

    def fetch(self):
        days = int(self.cfg.options.get("days", 14))
        today = date.today()
        dates = []
        for row in http.get(f"{self.SHOP}/mvc/pl/AllDates", params={"sort": "Date"}).json():
            try:
                d, m, y = (int(x) for x in str(row[0]).split("/"))
                dates.append(date(y, m, d))
            except (ValueError, TypeError, IndexError):
                continue
        days_ahead = sorted(x for x in set(dates) if 0 <= (x - today).days < days)
        self._posters = self._site_posters(days_ahead)  # every day shown: a film starting later has its poster too
        for d in days_ahead:
            try:
                page = HTMLParser(http.get(f"{self.SHOP}/mvc/pl", params={"sort": "Date", "date": d.isoformat(),
                                                                          "datestart": 0}).text)
            except Exception as e:
                log.info("kino marzenie %s: %s", d, e)
                continue
            time.sleep(0.3)
            yield from self.parse_day(page, d.isoformat())

    def _site_posters(self, days: list) -> dict[str, str]:
        """{film key: its full poster} from the cinema's repertoire pages (through the home tablet: TCK's server
        answers GitHub's runners with an empty page). A day not fetched yet: the shop's thumbnail for now."""
        out: dict[str, str] = {}
        for d in days:
            try:
                page = HTMLParser(http.get(f"{self.SITE}/repertuar",
                                           params={"start_date": d.isoformat(), "end_date": d.isoformat()}).text)
            except Exception as e:
                log.info("kino marzenie: posters of %s not read: %s", d, e)
                continue
            for row in page.css("#events-container .item"):
                img, name = row.css_first("img[src]"), row.css_first("h4 a")
                if img and name:
                    title = name.text(strip=True).removeprefix("Zobacz więcej na temat:").strip()
                    out.setdefault(_film_key(title), big_poster(img.attributes["src"]))
        log.info("kino marzenie: %d full posters from the cinema's site", len(out))
        return out

    def parse_day(self, page: HTMLParser, d: str):
        day_url = f"{self.SITE}/repertuar?start_date={d}&end_date={d}"
        for item in page.css(".js-event-details-filter"):
            h3 = item.css_first(".movies-movie__single__title")
            if not h3:
                continue
            title = " ".join(h3.text(strip=True).split())
            img = item.css_first(".movies-movie__single__poster img[src]")
            # The shop's poster is 260×380; the cinema's site has the uploaded file (by the film's title).
            image = getattr(self, "_posters", {}).get(_film_key(title)) \
                or (self.SHOP + img.attributes["src"].removeprefix("/MSI") if img else None)
            info = [li.text(strip=True) for li in item.css(".movies-movie__single__moreinfo li")]
            seen: set[str] = set()  # the desktop and the mobile layout list the same screenings
            for a in item.css("a.js-link-popup[data-event]"):
                eid = a.attributes["data-event"]
                m = HM.search(a.text(strip=True))
                if eid in seen or not m:
                    continue
                seen.add(eid)
                ev = _screening(self, film=title, cinema=self.cfg.name, day=d, hm=m.group(1), url=day_url, kinds=[],
                                image=image, extra=", ".join(i for i in info if i) or None,
                                tickets=f"{self.SHOP}/Default.aspx?event_id={eid}&returnlink={self.SITE}&typetran=0")
                if ev:
                    yield ev


class KinoTarnowSource(Source):
    """Kino Millenium (Centrum Sztuki Mościce), kino.tarnow.pl: the per-day listing
    (/wydarzenia/embed/list?categoryId=5&startDate=D&endDate=D) has each film with its screenings:
    time, hall, version and a booking link (bilety.csm.tarnow.pl). A screening links to the
    cinema's repertoire for its day.

    Options: days (default 14), category_id (default 5: films).
    """

    type = "kinotarnow"
    BASE = "https://kino.tarnow.pl"

    def fetch(self):
        days = int(self.cfg.options.get("days", 14))
        cat = self.cfg.options.get("category_id", 5)
        for n in range(days):
            d = (date.today() + timedelta(days=n)).isoformat()
            try:
                page = HTMLParser(http.get(f"{self.BASE}/wydarzenia/embed/list",
                                           params={"categoryId": cat, "startDate": d, "endDate": d}).text)
            except Exception as e:
                log.info("kino.tarnow.pl %s: %s", d, e)
                break
            time.sleep(0.3)
            yield from self.parse_day(page, d)

    def parse_day(self, page: HTMLParser, d: str):
        day_url = f"{self.BASE}/wydarzenia/repertuar?startDate={d}&endDate={d}"
        for item in page.css(".item-box-1"):
            h3 = item.css_first("h3")
            if not h3:
                continue
            title = h3.text(strip=True)
            img = item.css_first("img[src]")
            genre = item.css_first(".meta-tags li span:last-child")
            for a in item.css("a.btn-ticket[href]"):
                when = a.css_first(".display-4")
                m = HM.search(when.text(separator=" ", strip=True)) if when else None
                if not m:
                    continue
                hall = a.css_first(".text-white")
                version = a.css_first(".text-secondary-300")
                kinds = [" ".join(version.text(strip=True).split()) if version else "", hall.text(strip=True).lower() if hall else ""]
                buy = a.attributes["href"].replace("returnlink=http://localhost/", f"returnlink={self.BASE}/")
                ev = _screening(self, film=title, cinema=self.cfg.name, day=d, hm=m.group(1), url=day_url, kinds=kinds,
                                image=big_poster(img.attributes["src"]) if img else None,
                                extra=genre.text(strip=True) if genre else None,
                                tickets=buy)
                if ev:
                    yield ev


class HeliosSource(Source):
    """Helios cinemas (restapi.helios.pl): screenings for a date range, titles from /api/movie/{id}.
    Helios publishes no booking links; screenings link to the cinema's page.

    Options: cinema_id, days (default 7), and the usual location for the cinema.
    """

    type = "helios"
    API = "https://restapi.helios.pl/api"

    def fetch(self):
        cid = self.cfg.options["cinema_id"]
        start = date.today()
        end = start + timedelta(days=int(self.cfg.options.get("days", 7)))
        screenings = http.get(
            f"{self.API}/cinema/{cid}/screening",
            params={"dateTimeFrom": f"{start}T00:00:00", "dateTimeTo": f"{end}T00:00:00"},
            bare=True,
        ).json()
        titles: dict[str, dict] = {}
        # Two halls at the same minute (dubbing and subtitles) are one entry with both versions.
        slots: dict[tuple[str, str], list[str]] = {}
        for s in sorted(screenings, key=lambda s: s["screeningTimeFrom"]):
            kind = f"{s.get('printType') or ''} {s.get('speakingType') or s.get('language') or ''}".strip()
            slots.setdefault((s["movieId"], s["screeningTimeFrom"]), []).append(kind)
        for (movie_id, ts), kinds in slots.items():
            if movie_id not in titles:
                try:
                    titles[movie_id] = http.get(f"{self.API}/movie/{movie_id}", bare=True).json()
                except Exception as e:
                    log.info("helios movie %s: %s", movie_id, e)
                    titles[movie_id] = {}
            movie = titles[movie_id]
            name = movie.get("title") or movie.get("name") or movie.get("originalTitle")
            if not name:
                continue
            ev = _screening(self, film=name, cinema=self.cfg.name, day=ts[:10], hm=ts[11:16], url=self.cfg.url,
                            kinds=kinds, image=(movie.get("posters") or [None])[0])
            if ev:
                yield ev
