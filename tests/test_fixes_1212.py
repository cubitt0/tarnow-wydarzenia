"""News reports after the event, and Facebook events with several cover pictures."""

import json
from datetime import datetime
from types import SimpleNamespace

from tarnow_events.models import TZ
from tarnow_events.sources.facebook import parse_event_page
from tarnow_events.sources.rss import is_report


def ts(*a):
    return datetime(*a, tzinfo=TZ).timestamp()


def test_article_after_the_event_is_a_report():
    from tarnow_events.models import Event, SourceRef

    def SimpleNamespace(**kw):  # a real event: is_report reads Event.over_at
        return Event(title="Wydarzenie", source=SourceRef("s", "S", "u"), **kw)
    day = SimpleNamespace(start=datetime(2026, 12, 9, tzinfo=TZ), end=None, all_day=True)
    assert is_report(day, ts(2026, 12, 9, 19, 13))       # "zapalono świece [zdjęcia]", that evening
    assert not is_report(day, ts(2026, 12, 8, 10, 0))    # announced the day before
    evening = SimpleNamespace(start=datetime(2026, 12, 9, 18, tzinfo=TZ), end=None, all_day=False)
    assert not is_report(evening, ts(2026, 12, 9, 12, 0)) and is_report(evening, ts(2026, 12, 9, 20, 0))
    show = SimpleNamespace(start=datetime(2026, 11, 1, tzinfo=TZ), end=datetime(2026, 12, 30, tzinfo=TZ), all_day=True)
    assert not is_report(show, ts(2026, 12, 9, 12, 0))   # an exhibition still open: news to come
    assert not is_report(day, None)


def test_several_cover_pictures():
    node = {"id": "1522285656478287", "name": "Dzień Otwarty", "start_timestamp": 1797066000,
            "cover_media_renderer": {"__typename": "EventMultiCoverMediaRenderer", "cover_media": [
                {"__typename": "Photo", "full_image": {"uri": "https://scontent.xx.fbcdn.net/v/box.jpg", "height": 1920}}]}}
    html = f'<script type="application/json">{json.dumps({"data": {"event": node}})}</script>'
    data = parse_event_page(html, "1522285656478287")
    assert data and data["image"] == "https://scontent.xx.fbcdn.net/v/box.jpg"


def test_two_library_branches_are_two_events():
    from tarnow_events.dedup import same_event
    from tarnow_events.models import Event, SourceRef

    def ev(title, hour, place, sid):
        return Event(title=title, start=datetime(2026, 12, 10, hour, tzinfo=TZ), location_name=place, town="Tarnów",
                     source=SourceRef(sid, sid, f"https://x/{sid}"))

    knit = ev("Spotkanie Klubu", 15, "Filia nr 12 „Klikowska”", "biblioteka-tarnow")
    hillar = ev("Spotkanie Klubu „13” - o Małgorzacie Hillar", 16, "Filia nr 13 MBP, ul. Starodąbrowska", "portal")
    assert not same_event(knit, hillar)


def test_o_godzinie():
    from tarnow_events.timeinfer import time_candidates
    text = "Szkolenie rozpocznie się o godzinie 17:00 i potrwa do 20:00. Miejsce: Słoneczna 32/9"
    assert len(time_candidates(text, bare=False)) == 1


def test_cinema_posters_full_size():
    from tarnow_events.sources.cinemas import _film_key, big_poster
    assert big_poster("https://kino.tarnow.pl/media/cache/resolve/widen_300/uploads/site/event/hokus-6aec.jpg") \
        == "https://kino.tarnow.pl/uploads/site/event/hokus-6aec.jpg"
    assert big_poster("https://www.kinomarzenie.pl/cache/images/widen_200/uploads/kinomarzenie/event/2b2b.jpeg") \
        == "https://www.kinomarzenie.pl/uploads/kinomarzenie/event/2b2b.jpeg"
    assert big_poster("https://fwcdn.pl/fpo/12/34/1234/7.7.webp") == "https://fwcdn.pl/fpo/12/34/1234/7.8.webp"
    assert _film_key("HOKUS: KR&#211;LESTWO MAGII") == _film_key("Hokus: Królestwo magii")


def test_resized_upload_gives_the_original():
    from tarnow_events.mirror import unsized
    assert unsized("https://gckib-skrzyszow.pl/wp-content/uploads/2026/11/plakat-skolim-a3-272x175.png") \
        == "https://gckib-skrzyszow.pl/wp-content/uploads/2026/11/plakat-skolim-a3.png"
    assert unsized("https://x.pl/a/zdjecie.jpg") is None
    # the size as a folder (skrzyszow.pl's RSS thumbnails)
    assert unsized("https://skrzyszow.pl/mfiles/271/3/3093/i/272-175/plakat-skolim-a3-1796025846.png") \
        == "https://skrzyszow.pl/mfiles/271/3/3093/i/plakat-skolim-a3-1796025846.png"
    assert unsized("https://skrzyszow.pl/mfiles/510/44/54/i/500-0/sip-1665126923.jpg") \
        == "https://skrzyszow.pl/mfiles/510/44/54/i/sip-1665126923.jpg"
    assert unsized("https://x.pl/wp-content/uploads/2026-11/plakat.jpg") is None
    # eZ Publish's resized copies (tarnow.pl)
    assert unsized("https://www.tarnow.pl/var/ezwebin_site/storage/images/_aliases/heighten_200_filter/8/5/3/2/"
                   "2042358-1-pol-PL/koncert.jpg") \
        == "https://www.tarnow.pl/var/ezwebin_site/storage/images/8/5/3/2/2042358-1-pol-PL/koncert.jpg"
    assert unsized("https://www.tarnow.pl/var/ezwebin_site/storage/images/8/5/3/2/2042358-1-pol-PL/koncert.jpg") is None


def test_tiny_picture_replaced_by_the_pages_kept_without_one(tmp_path, monkeypatch):
    import json as _json
    from tarnow_events import images
    from tarnow_events.models import Event, SourceRef
    (tmp_path / "img").mkdir()
    (tmp_path / "img" / "index.json").write_text(_json.dumps({"urls": {
        "https://radlow.pl/t135.jpg": {"f": "a.webp", "size": [135, 135]},
        "https://other.pl/t200.jpg": {"f": "b.webp", "size": [200, 150]}}}))
    page, other = "https://radlow.pl/wigilia,art-4627", "https://other.pl/x"
    now = __import__("time").time()
    (tmp_path / "images.json").write_text(_json.dumps({
        page: {"i": "https://radlow.pl/wigilia.jpg", "t": now, "k": [], "pv": 6, "h": [], "n": "Wigilia"},
        other: {"i": None, "t": now, "k": [], "pv": 6, "h": [], "n": "X"}}))
    def ev(url, img):
        return Event(title="Wigilia na Rynku", start=datetime(2026, 12, 20, 15, tzinfo=TZ), image=img, tickets="x",
                     source=SourceRef("s", "s", url))
    a, b = ev(page, "https://radlow.pl/t135.jpg"), ev(other, "https://other.pl/t200.jpg")
    monkeypatch.setattr(images.http, "get", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no network")))
    images.enrich_images([a, b], tmp_path, set())
    assert a.image == "https://radlow.pl/wigilia.jpg" and b.image == "https://other.pl/t200.jpg"
