"""The owner's quality report (quality.py, 21.12.2026): every upcoming event scored, the worst per source, each dropped
event by title, what changed since the last report, and when each event was first seen. An audit found 155 visibly
poor events by browsing the site; the build should find them itself."""

import gzip
import json
from datetime import datetime, timedelta

import httpx
from PIL import Image

from tarnow_events import http as http_mod, quality
from tarnow_events.config import Settings, SourceConfig
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.pipeline import run
from tarnow_events.sources import rss as rss_mod
from tarnow_events.sources.base import Source

from test_partial_build import settings  # noqa: F401 - the fixture: three fake sources, offline

NOW = datetime(2026, 12, 21, 12, tzinfo=TZ)
BASE = "https://example.org/img/"
LONG = "**Koncert** kolęd w wykonaniu chóru.\n\n- program: kolędy polskie\n" + "Opis wydarzenia. " * 30


def ev(uid, title, start="2026-12-28T18:00:00+01:00", src="venue", desc=LONG, image=None, images=(), all_day=False,
       end=None, place="Sala", town="Tarnów", cats=("koncerty",), url=None):
    return {"uid": uid, "title": title, "start": start, "end": end, "all_day": all_day, "description": desc,
            "location_name": place, "address": None, "venue": None, "town": town, "image": image,
            "images": list(images), "price": None, "tickets": None, "categories": list(cats), "in_main": True,
            "sources": [{"source_id": src, "url": url or f"https://{src}.example.org/{uid}"}]}


def picture(folder, name, size, darker=None):
    """A picture file of ours: name is 20 hex digits + .webp, as the site's copies. darker: a gradient getting darker
    to the right (True) or to the left (False): the same artwork in any size, or another one."""
    im = Image.new("RGB", size, (200, 30, 30))
    if darker is not None:
        for x in range(size[0]):
            v = int(255 * x / size[0])
            for y in range(size[1]):
                im.putpixel((x, y), (255 - v,) * 3 if darker else (v,) * 3)
    folder.mkdir(exist_ok=True)
    im.save(folder / name, "WEBP")
    return BASE + name


def report(events, tmp_path, **kw):
    return quality.build(events, NOW, quality.Pictures(tmp_path / "img"), **kw)


def test_a_bare_event_scores_poor_with_its_reasons_and_a_full_one_does_not(tmp_path):
    big = picture(tmp_path / "img", "a" * 20 + ".webp", (800, 1100))
    bare = ev("1", "Spotkanie", desc="Zapraszamy!", all_day=True, start="2026-12-28T00:00:00+01:00", place=None,
              town=None)
    good = ev("2", "Koncert kolęd", image=big)
    rep, _ = report([bare, good], tmp_path)
    pts, why = quality.score(bare, quality.Pictures(tmp_path / "img"), {})
    assert pts >= quality.POOR and why == ["text 11", "not rewritten", "no picture", "no hour", "no place", "no town"]
    assert quality.score(good, quality.Pictures(tmp_path / "img"), {})[1] == []
    assert rep["poor"] == 1 and rep["worst"][0]["title"] == "Spotkanie"
    assert rep["sources"]["venue"]["events"] == 2 and rep["sources"]["venue"]["poor"] == 1


def test_films_and_past_events_are_not_scored(tmp_path):
    rep, _ = report([ev("1", "Film", cats=["kino"]), ev("2", "Było", start="2026-12-01T18:00:00+01:00"),
                     ev("3", "Koncert z filmem", cats=["kino", "koncerty"])], tmp_path)
    assert rep["scored"] == 1 and [e["title"] for e in rep["events"]] == ["Koncert z filmem"]


def test_small_tiny_banner_and_shared_pictures(tmp_path):
    folder = tmp_path / "img"
    tiny = picture(folder, "b" * 20 + ".webp", (240, 157))
    small = picture(folder, "c" * 20 + ".webp", (600, 399))
    banner = picture(folder, "d" * 20 + ".webp", (1200, 400))
    stock = picture(folder, "e" * 20 + ".webp", (900, 900))
    pics = quality.Pictures(folder)
    events = [ev(str(i), f"Kurs {name}", src="courses", image=stock)
              for i, name in enumerate(["szycia", "tańca", "rysunku", "angielskiego"])]
    events.append(ev("9", "Kurs szycia", start="2027-01-04T18:00:00+01:00", src="courses", image=stock))
    shared = quality.shared_pictures(events)
    assert shared[("courses", stock)] == 4  # four titles: the repeated "Kurs szycia" counts once
    assert "picture shared x4" in quality.score(events[0], pics, shared)[1]
    assert quality.score(ev("t", "A", image=tiny), pics, {})[1] == ["tiny picture 240x157"]
    assert quality.score(ev("s", "B", image=small), pics, {})[1] == ["small picture 600x399"]
    assert quality.score(ev("w", "C", image=banner), pics, {})[1] == ["small picture 1200x400", "banner picture"]
    assert quality.score(ev("r", "D", image="https://elsewhere.example.org/p.jpg"), pics, {})[1] == ["remote picture"]
    # Another source's events with the same picture: not this source's stock photo.
    assert quality.shared_pictures([ev("x", "Inny", src="other", image=stock)] + events[:3])[("courses", stock)] == 3


def test_the_index_size_is_used_when_it_has_one(tmp_path):
    name = "f" * 20 + ".webp"
    url = picture(tmp_path / "img", name, (300, 200))
    (tmp_path / "index.json").write_text(json.dumps({"urls": {"https://venue.example.org/p.jpg":
                                                              {"f": name, "size": [1600, 1000]}}}))
    assert quality.Pictures(tmp_path / "img", tmp_path / "index.json").size(url) == (1600, 1000)
    assert quality.Pictures(tmp_path / "img").size(url) == (300, 200)


def test_a_main_picture_smaller_than_an_extra_and_look_alike_extras(tmp_path):
    folder = tmp_path / "img"
    main = picture(folder, "1" * 20 + ".webp", (240, 157), darker=True)  # a listing's thumbnail…
    poster = picture(folder, "2" * 20 + ".webp", (1024, 576), darker=True)  # …of the page's picture
    other = picture(folder, "3" * 20 + ".webp", (1024, 576), darker=False)
    pts, why = quality.score(ev("1", "Wystawa", image=main, images=[poster, other]), quality.Pictures(folder), {})
    assert "main picture 240x157 smaller than an extra 1024x576" in why and "look-alike pictures x1" in why
    _, why = quality.score(ev("2", "Wystawa", image=poster, images=[other]), quality.Pictures(folder), {})
    assert why == []


def test_worst_lists_hold_distinct_titles(tmp_path):
    plays = [ev(str(i), "Spektakl", start=f"2027-01-{i + 1:02d}T19:00:00+01:00", src="theatre", desc="",
                place=None) for i in range(8)]
    plays.append(ev("x", "Koncert", src="theatre", desc=""))
    rep, _ = report(plays, tmp_path)
    assert [r["title"] for r in rep["sources"]["theatre"]["worst"]] == ["Spektakl", "Koncert"]
    assert rep["sources"]["theatre"]["poor"] == 9


# --- changes since the last report ---------------------------------------------------------------------------------

def test_changes_new_poor_worse_and_shrunk_sources_disappeared_and_moved(tmp_path):
    before = [ev("1", "Koncert", src="hall"), ev("2", "Wystawa", src="hall"), ev("3", "Spektakl", src="hall"),
              ev("4", "Rajd", src="club", start="2027-01-09T09:00:00+01:00"),
              ev("5", "Jarmark", src="club", start="2027-01-10T10:00:00+01:00"),
              *[ev(f"p{i}", f"Kurs {i}", src="courses") for i in range(6)]]
    prev, ledger = report(before, tmp_path, dropped={"items": [
        {"title": "Kurs w Krakowie", "start": "2027-01-11T09:00:00+01:00", "source": "courses", "reason": "too_far"}]})
    after = [ev("1", "Koncert", src="hall", desc="Krótko."),  # rewritten text lost: poor now
             ev("2", "Wystawa", src="hall", desc="Krótko."), ev("3", "Spektakl", src="hall"),
             ev("4", "Rajd", src="club", start="2027-01-16T09:00:00+01:00"),  # a week later, same page
             *[ev(f"p{i}", f"Kurs {i}", src="courses") for i in range(2)]]  # 6 -> 2; "Jarmark" gone
    after.append(ev("n", "Nowe spotkanie", src="hall", desc=""))
    dropped = {"items": [
        {"title": "Kurs w Krakowie", "start": "2027-01-11T09:00:00+01:00", "source": "courses", "reason": "too_far"},
        {"title": "Jarmark", "start": "2027-01-10T10:00:00+01:00", "source": "club", "reason": "no_location"}]}
    rep, _ = report(after, tmp_path, previous=prev, ledger=ledger, dropped=dropped)
    ch = rep["changes"]
    # Known before and poor now: looking worse, with what it did not have before; a new poor event is new
    assert {r["title"] for r in ch["got_worse"]} == {"Koncert", "Wystawa"}
    assert ch["got_worse"][0]["was"] < quality.POOR and ch["got_worse"][0]["new_reasons"][0] == "text 7"
    assert [r["title"] for r in ch["new_poor"]] == ["Nowe spotkanie"]
    # Dropped by this build and not by the last one; a disappeared event says why when this build dropped it
    assert [i["title"] for i in ch["newly_dropped"]] == ["Jarmark"]
    assert ch["disappeared"][0] == {**ch["disappeared"][0], "title": "Jarmark", "dropped": "no_location"}
    assert ch["sources_worse"]["hall"]["why"] == "average worse"
    assert ch["sources_worse"]["courses"] == {"events": [6, 2], "average": [27.0, 27.0], "why": "fewer upcoming events"}
    assert "club" not in ch["sources_worse"]  # 2 -> 1: too few to say
    assert [r["title"] for r in ch["disappeared"]] == ["Jarmark", "Kurs 2", "Kurs 3", "Kurs 4", "Kurs 5"]
    assert "dropped" not in ch["disappeared"][1]
    assert [(r["title"], r["was"][:10], r["now"][:10]) for r in ch["day_changed"]] == [
        ("Rajd", "2027-01-09", "2027-01-16")]
    md = quality.markdown(rep)
    assert "### 📉 Looking worse (2)" in md and "### 🆕 New poor events (1)" in md and "📍 No place found" in md
    assert "| [Jarmark](https://club.example.org/5) | 10.01.2027 10:00 | club | 📍 No place found |" in md
    # What changed first, then the poorest events, everything dropped, the sources
    heads = [md.index(h) for h in ("## 🔔 Changes", "## 🔎 The", "## 🗑️ Everything", "## 📊 Sources")]
    assert heads == sorted(heads)
    # An event's marks in its columns: text, picture, when/where
    assert "| 🔴" in md and "| ✂️\u20607 ✍️ | 🚫 |" in md


def test_the_first_report_has_no_changes(tmp_path):
    rep, _ = report([ev("1", "Spotkanie", desc="")], tmp_path)
    assert rep["changes"] == {} and "## Changes" not in quality.markdown(rep)


def test_an_hour_moved_on_the_same_day_is_not_a_day_change(tmp_path):
    prev, ledger = report([ev("1", "Koncert")], tmp_path)
    rep, _ = report([ev("1", "Koncert", start="2026-12-28T19:00:00+01:00")], tmp_path, previous=prev, ledger=ledger)
    assert rep["changes"] == {}


# --- first-seen ledger ---------------------------------------------------------------------------------------------

def test_the_ledger_carries_first_seen_and_counts_events_found_late(tmp_path):
    first, ledger = report([ev("1", "Koncert"), ev("2", "Stary")], tmp_path)
    assert first["sources"]["venue"]["new"] is None  # no ledger before: nothing to measure yet
    rec = ledger["events"]["1"]
    assert rec["first_seen"] == rec["last_seen"] == NOW.isoformat(timespec="seconds") == ledger["started"]
    # Forgotten after LEDGER_DAYS unseen
    ledger["events"]["old"] = {"first_seen": "2026-09-01T12:00:00+01:00", "last_seen": "2026-10-01T12:00:00+01:00",
                               "title": "Dawno", "start": "2026-10-02T18:00:00+01:00", "sources": ["venue"]}

    later = NOW + timedelta(days=1)
    events = [ev("1", "Koncert"), ev("3", "Jutro", start="2026-12-23T18:00:00+01:00"),
              ev("4", "Za tydzień", start="2026-12-30T18:00:00+01:00")]
    rep, new_ledger = quality.build(events, later, quality.Pictures(None), first, ledger)
    assert new_ledger["events"]["1"]["first_seen"] == NOW.isoformat(timespec="seconds")
    assert new_ledger["events"]["1"]["last_seen"] == later.isoformat(timespec="seconds")
    assert "2" in new_ledger["events"] and "old" not in new_ledger["events"]  # unseen a day: kept
    assert rep["sources"]["venue"]["new"] == 2 and rep["sources"]["venue"]["late"] == 1  # "Jutro" found a day before


def test_the_command_writes_its_files_and_reads_the_last_report(tmp_path):
    pub = tmp_path / "public"
    pub.mkdir()
    (pub / "events.json").write_text(json.dumps([ev("1", "Koncert", desc="")]))
    (pub / "archive.json.gz").write_bytes(gzip.compress(json.dumps({"events": {"1": {
        "path": "wydarzenie/2026-12-28/koncert/", "event": {}}}}).encode()))
    (tmp_path / "dropped.json").write_text(json.dumps({"generated_at": NOW.isoformat(), "items": [
        {"title": "Kurs w innym mieście", "start": "2027-01-10T09:00:00+01:00", "source": "courses",
         "reason": "too_far", "distance_km": 62.4, "url": "https://courses.example.org/k"}]}))
    one = quality.run(pub / "events.json", tmp_path / "q1", NOW, dropped_path=tmp_path / "dropped.json",
                      site="https://site.example.org")
    assert {p.name for p in (tmp_path / "q1").iterdir()} == {"quality.json", "quality.md", "first_seen.json.gz"}
    md = (tmp_path / "q1" / "quality.md").read_text()
    # The title opens the event's page on our site, the source the page it came from
    assert "[Koncert](https://site.example.org/wydarzenie/2026-12-28/koncert/)" in md
    assert "[venue](https://venue.example.org/1)" in md
    assert "🗺️ Too far (1)" in md and "[Kurs w innym mieście](https://courses.example.org/k)" in md and "62.4" in md
    assert "Koncert" not in quality.counts(one) and "venue" not in quality.counts(one)

    (pub / "events.json").write_text(json.dumps([ev("2", "Wystawa", start="2026-12-29T18:00:00+01:00", desc="")]))
    two = quality.run(pub / "events.json", tmp_path / "q2", NOW + timedelta(hours=3), previous=tmp_path / "q1")
    assert two["changes"]["disappeared"][0]["title"] == "Koncert"
    assert "Koncert" in (tmp_path / "q2" / "changes.md").read_text()
    ledger = json.loads(gzip.decompress((tmp_path / "q2" / "first_seen.json.gz").read_bytes()))
    assert set(ledger["events"]) == {"1", "2"} and ledger["started"] == NOW.isoformat(timespec="seconds")


# --- dropped events by title ---------------------------------------------------------------------------------------

class DroppingSource(Source):
    type = "dropping"

    def fetch(self):
        self.skipped = [{"title": "Artykuł bez daty", "url": "https://portal.example.org/a", "reason": "no_date_before_ai"}]
        start = (datetime.now(TZ) + timedelta(days=3)).replace(hour=18, minute=0, second=0, microsecond=0)
        ref = SourceRef(self.cfg.id, self.cfg.name, "https://portal.example.org/1")
        yield Event(title="Koncert w Tarnowie", start=start, source=ref, location_name="Sala", town="Tarnów",
                    lat=50.0121, lon=20.9858, priority=50)
        yield Event(title="Przerwa w dostawie prądu", start=start, source=ref, town="Tarnów", priority=50)
        yield Event(title="Koncert nad morzem", start=start, source=ref, location_name="Filharmonia", town="Gdańsk",
                    lat=54.352, lon=18.646, priority=50)
        yield Event(title="Dawny koncert", start=start - timedelta(days=30), source=ref, town="Tarnów", priority=50)


def test_the_build_records_each_dropped_event_but_those_outside_the_dates(settings, monkeypatch):  # noqa: F811
    from tarnow_events.sources import REGISTRY
    monkeypatch.setitem(REGISTRY, "dropping", DroppingSource)
    (settings.sources_file).write_text("sources:\n  - {id: portal, name: Portal, type: dropping, "
                                       "url: 'https://portal.example.org/', group: media}\n")
    run(settings)
    saved = json.loads((settings.cache_dir / quality.DROPPED_FILE).read_text())
    got = {(i["title"], i["reason"]) for i in saved["items"]}
    assert got == {("Artykuł bez daty", "no_date_before_ai"), ("Przerwa w dostawie prądu", "junk"),
                   ("Koncert nad morzem", "too_far")}
    far = next(i for i in saved["items"] if i["reason"] == "too_far")
    assert far["source"] == "portal" and far["distance_km"] > 400 and far["url"] == "https://portal.example.org/1"
    assert not (settings.out_dir / quality.DROPPED_FILE).exists()
    assert not any("dropped" in p.name for p in settings.out_dir.rglob("*") if p.is_file())


def test_a_partial_build_keeps_the_items_skipped_by_sources_it_did_not_read(tmp_path):
    old = [{"title": "A", "source": "feed", "reason": "junk_before_ai"},
           {"title": "B", "source": "feed", "reason": "too_far"},
           {"title": "C", "source": "read", "reason": "no_date_before_ai"}]
    quality.save_dropped(tmp_path, old, NOW)
    quality.save_dropped(tmp_path, [{"title": "D", "source": "read", "reason": "junk"}], NOW, keep_from={"feed"})
    assert [i["title"] for i in quality.load_dropped(tmp_path / quality.DROPPED_FILE)["items"]] == ["D", "A"]


def test_a_feed_records_the_items_it_skips_before_the_ai(tmp_path, monkeypatch):
    feed = ('<?xml version="1.0"?><rss version="2.0"><channel><title>Portal</title>'
            '<item><title>Wypadek na skrzyżowaniu</title><link>https://portal.example.org/w</link>'
            '<description>Dziś rano 14 grudnia o 8:00</description></item>'
            '<item><title>Nowa elewacja szkoły</title><link>https://portal.example.org/e</link>'
            '<description>Szkoła ma nową elewację.</description></item></channel></rss>')
    monkeypatch.setattr(http_mod, "get", lambda url, **kw: httpx.Response(200, text=feed))

    class AI:
        cache_dir = tmp_path / "ai"

        def budget_left(self):
            return False

        def load(self, key):
            return None

    AI.cache_dir.mkdir()
    monkeypatch.setattr(rss_mod, "gemini", lambda settings: AI())
    settings = Settings(root=tmp_path, out_dir=tmp_path, cache_dir=tmp_path, sources_file=tmp_path / "s",
                        gemini_api_key=None, gemini_models=["m"], ai_max_calls=0, ai_daily_limit=0, radius_km=50,
                        days_back=7, days_ahead=365, public_base_url="https://x.example.org")
    src = rss_mod.RssSource(SourceConfig("portal", "Portal", "rss", "https://portal.example.org/feed/",
                                         options={"fetch_full": False}), settings)
    assert list(src.fetch()) == []
    assert src.skipped == [
        {"title": "Wypadek na skrzyżowaniu", "url": "https://portal.example.org/w", "reason": "junk_before_ai"},
        {"title": "Nowa elewacja szkoły", "url": "https://portal.example.org/e", "reason": "no_date_before_ai"}]
