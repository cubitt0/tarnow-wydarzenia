"""An exhibition shown in another city, and three carol concerts that were one event of three weeks (30.12.2026)."""
from datetime import datetime, timedelta

import httpx

from tarnow_events import archive
from tarnow_events.dedup import deduplicate
from tarnow_events.geo import correct_tarnow, postal_town
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.sources import articles
from tarnow_events.sources.base import first_of_several
from tarnow_events.sources.html_ai import _at_box

ARTICLE = ("Ekspozycja swoją premierę miała w maju tego roku w Tarnowie w siedzibie współorganizatora. "
           "To wystawa o emocjach doprowadzonych do granic intensywności, o przesterze jako stanie współczesności.")
PAGE = """<html><body><main><div><h1> CRASH </h1></div>
<div><p>Centrum Sztuki Galeria EL</p><p>{address}</p><ul><li>Termin:</li><li>08.10.2026 - 10.01.2027</li></ul></div>
<div class="text"><p>""" + ARTICLE + """</p><p>""" + ARTICLE + """</p></div></main>
<footer>ul. Miejska 1, 33-100 Tarnów</footer></body></html>"""
URL = "https://galeria.example/crash"
LOC = {"name": "Galeria Miejska", "address": "ul. Miejska 1", "town": "Tarnów"}
BOX = "Miejsce: Centrum Sztuki Galeria EL, ul. Kuśnierska 6, 82-300 Elbląg"


def _read(monkeypatch, tmp_path, html):
    monkeypatch.setattr(articles.http, "get", lambda url, **kw: httpx.Response(200, text=html))
    return articles.read_articles("s", {}, [URL], tmp_path)[URL]


def test_the_box_above_the_article_gives_the_place(monkeypatch, tmp_path):
    text = _read(monkeypatch, tmp_path, PAGE.format(address="ul. Kuśnierska 6, 82-300 Elbląg"))
    assert text.startswith(BOX + "\n\nEkspozycja")


def test_an_address_in_the_footer_is_no_box(monkeypatch, tmp_path):
    assert _read(monkeypatch, tmp_path, PAGE.format(address="")).startswith("Ekspozycja")


def test_the_box_wins_over_the_sources_default_place():
    for given in ({"location_name": "Galeria Miejska", "address": "ul. Miejska 1", "town": "Tarnów"},
                  {"location_name": "Centrum Sztuki Galeria EL"}, {}):
        got = _at_box({"title": "CRASH", **given}, f"{BOX}\n\n{ARTICLE}", LOC, "Tarnów")
        assert (got["location_name"], got["address"], got["town"]) == (
            "Centrum Sztuki Galeria EL", "ul. Kuśnierska 6, 82-300 Elbląg", "Elbląg")


def test_a_box_in_the_sources_town_changes_nothing():
    item = {"title": "Trigger", "location_name": "MCA", "address": None, "town": "Tarnów"}
    assert _at_box(item, f"Miejsce: MCA, ul. Wałowa 25, 33-100 Tarnów\n\n{ARTICLE}", LOC, "Tarnów") is item
    assert _at_box(item, ARTICLE, LOC, "Tarnów") is item


def test_a_postal_code_names_any_town():
    assert correct_tarnow("Tarnów", "Galeria EL ul. Kuśnierska 6, 82-300 Elbląg") == "Elbląg"
    assert correct_tarnow("Tarnów", "Krakowska 5, 33-100 Tarnów") == "Tarnów"
    assert postal_town("ul. Leśna 1, 33-113 Zgłobice") is None  # by Tarnów: placed by its pin
    assert postal_town("Galeria EL, 82-300 Elbląg, 33-100 Tarnów") is None


def _ev(sid, title, day, hour=None, end=None, text=None, **place):
    start = datetime(2027, 1, day, hour or 0, 30 if hour == 12 else 0, tzinfo=TZ)
    return Event(title=title, start=start, end=datetime(2027, 1, end, tzinfo=TZ) if end else None, all_day=hour is None,
                 town="Tarnów", source=SourceRef(sid, sid, f"https://{sid}.example/{day}"), description=text, priority=50, **place)


PARISH = dict(location_name="Kościół Matki Bożej Fatimskiej", address="al. Matki Bożej Fatimskiej 39", lat=50.0194966, lon=20.9938901)
CATHEDRAL = dict(location_name="Bazylika Katedralna", lat=50.01306, lon=20.98714)
THIRD = dict(location_name="Kościół Chrystusa Dobrego Pasterza", address="ul. 16 Pułku Piechoty", lat=50.0290, lon=20.9700)
FIRST = "W Bazylice odbędzie się pierwsze z dwóch styczniowych spotkań w ramach „Kolędowania przy żłóbku”. Drugie 24 stycznia."


def test_the_first_of_two_meetings_is_on_its_own_day():
    ev = _ev("portal", "Kolędowanie przy żłóbku", 3, end=24, text=FIRST, **CATHEDRAL)
    assert first_of_several(ev) and ev.end is None and ev.start.day == 3
    run = _ev("portal", "Wystawa szopek", 3, end=24, text="Wystawa szopek potrwa do 24 stycznia. Pierwsza taka od lat.")
    assert not first_of_several(run) and run.end.day == 24


def test_three_carol_singings_are_three_events():
    portal = _ev("portal", "Kolędowanie przy żłóbku", 3, end=24, text=FIRST, **CATHEDRAL)
    first_of_several(portal)
    out = deduplicate([_ev("parafia-a", "Parafialne Kolędowanie przy Żłóbku", 3, 12, **PARISH), portal,
                       _ev("miasto", "Kolędowanie przy żłóbku", 3, 16, **CATHEDRAL),
                       _ev("miasto", "Kolędowanie przy żłóbku", 24, 10, **THIRD)], {}, homes={"parafia-a"})
    assert [(e.start.day, e.start.hour, e.end, e.location_name) for e in out] == [
        (3, 12, None, PARISH["location_name"]), (3, 16, None, CATHEDRAL["location_name"]), (24, 10, None, THIRD["location_name"])]


def test_the_same_church_named_by_a_portal_still_joins():
    near = dict(location_name="Kościół pw. MB Fatimskiej", lat=50.0190, lon=20.9945)
    out = deduplicate([_ev("parafia-a", "Kolędowanie przy żłóbku", 3, 12, **PARISH),
                       _ev("portal", "Kolędowanie przy żłóbku", 3, **near)], {}, homes={"parafia-a"})
    assert len(out) == 1


def test_earlier_copies_of_a_page_now_known_to_be_elsewhere_go_too():
    now = datetime(2026, 12, 31, 12, tzinfo=TZ)
    old = Event(title="CRASH", start=datetime(2026, 12, 21, tzinfo=TZ), all_day=True, source=SourceRef("g", "g", URL), uid="a")
    listing = Event(title="Koncert", start=datetime(2026, 12, 20, tzinfo=TZ), all_day=True, source=SourceRef("l", "l", "https://l.example/"), uid="b")
    other = Event(title="Bal", start=datetime(2026, 12, 19, tzinfo=TZ), all_day=True, source=SourceRef("l", "l", "https://l.example/"), uid="c")
    kept = {e.uid: {"event": archive.dump(e), "path": f"wydarzenie/{e.uid}/", "old": [], "gone": False,
                    "seen": e.start.isoformat()} for e in (old, listing, other)}
    far = {URL, "https://l.example/"}
    out = {e.uid: rec for e, rec in archive.update(kept, [], {}, now, far=far)}
    assert out["a"]["gone"] and out["a"]["why"] == "far"
    assert not out["b"]["gone"] and not out["c"]["gone"]  # a list of several events says nothing of the past ones
    assert "a" not in {e.uid for e, _ in archive.update(kept, [], {}, now + timedelta(days=8), far=set())}


def test_an_address_the_map_does_not_find_is_not_put_in_the_sources_town():
    from types import SimpleNamespace

    from tarnow_events.pipeline import locate, placeless_reason

    geo = SimpleNamespace(query=lambda q: None, town=lambda t: (50.0121, 20.9858) if t == "Tarnów" else None)
    cfg = SimpleNamespace(town="Tarnów")
    ev = Event(title="CRASH", start=datetime(2026, 10, 8, tzinfo=TZ), all_day=True, source=SourceRef("g", "g", URL),
               location_name="Centrum Sztuki Galeria EL", address="ul. Kuśnierska 6, 82-300 Elbląg", town="Elbląg")
    assert locate(ev, cfg, geo, 50) is None and placeless_reason(ev) == "elsewhere"
    ours = Event(title="Bal", start=datetime(2026, 10, 8, tzinfo=TZ), source=SourceRef("g", "g", URL), location_name="Remiza", town="Nieznana")
    assert locate(ours, cfg, geo, 50) < 1  # no postal address elsewhere: the source's town, as before


def test_forgotten_articles_are_read_again_but_kept_until_then(monkeypatch, tmp_path):
    assert _read(monkeypatch, tmp_path, PAGE.format(address="")).startswith("Ekspozycja")
    new = PAGE.format(address="ul. Kuśnierska 6, 82-300 Elbląg")
    assert _read(monkeypatch, tmp_path, new).startswith("Ekspozycja")  # read this week: not asked for
    assert articles.forget_articles("s", tmp_path) == 1 and articles.forget_articles("none", tmp_path) == 0

    def down(url, **kw):
        raise httpx.ConnectTimeout("down")
    with monkeypatch.context() as m:
        m.setattr(articles.http, "get", down)
        assert articles.read_articles("s", {}, [URL], tmp_path)[URL].startswith("Ekspozycja")
    articles.forget_articles("s", tmp_path)
    assert _read(monkeypatch, tmp_path, new).startswith(BOX)


def test_the_first_of_three_screenings_known_from_the_full_text():
    ev = _ev("portal", "Cinemarzenie: Film", 17, end=31, text="17 stycznia w ramach cyklu pokazany zostanie film.")
    assert not first_of_several(ev)
    ev.source_texts = [("portal", "Portal", "To pierwszy z trzech styczniowych seansów specjalnych zaplanowanych w kinie; "
                        "kolejne odbędą się 24 i 31 stycznia.")]
    assert first_of_several(ev) and ev.end is None
