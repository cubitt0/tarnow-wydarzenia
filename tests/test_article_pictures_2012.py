"""Reported 20.12.2026: Żegocina's jarmark article says "Szczegółowy program na 20 grudnia dostępny poniżej" and the
programme is the picture below it (lazy-loaded, data-lazyimage); the event showed only the cover, the 19th's fair.
And Centrum Sztuki Mościce's events read before the venue added their text kept only their titles for 30 days."""

import json
import time
from datetime import datetime, timedelta

from tarnow_events import images
from tarnow_events.images import article_pictures, tidy_gallery
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.pictures import content_images, unwrap_resizer

ZEG = "https://zegocina.pl/zaproszenie-swieta-2026"
COVER = "https://zegocina.pl/modules/blog/dataimages/IMG_EDC37E.jpg"
PROGRAMME = "https://zegocina.pl/uploads/user_file/Aktualno%C5%9Bci/2026/12/jarmark/9397n.jpg"
ZEG_PAGE = f"""<html><head><meta property="og:image" content="{COVER}">
<meta property="og:title" content="Zaproszenie na II Żegociński Jarmark Bożonarodzeniowy"></head><body>
<article id="article" class="clearfix"><picture>
<img class="picture" data-lazyimage="https://zegocina.pl/thumbmaker.php?src={COVER}&q=80&w=951.5" alt=""></picture>
<div class="description"><b>Już w&nbsp;ten weekend serdecznie zapraszamy na II Żegociński Jarmark Bożonarodzeniowy.
Szczegółowy program na 20 grudnia dostępny poniżej.</b>
<div class="os-grid clearfix"><picture><source type="image/webp"
data-lazyimage="https://zegocina.pl/joinimage.php?images=uploads/user_file/Aktualności/2026/12/jarmark/9397n.jpg&w=1448">
<img data-lazyimage="https://zegocina.pl/thumbmaker.php?src=uploads/user_file/Aktualności/2026/12/jarmark/9397n.jpg&w=1448&q=80">
</picture></div></div></article>
<div id="blog_widgets"><img data-lazyimage="https://zegocina.pl/thumbmaker.php?src=uploads/images/BIP2.png&w=100"></div>
</body></html>"""

CSM_PAGE = """<html><body><main><section><div class="col"><a><img src="/uploads/site/event/PLAKAT-SDG.jpg"></a></div>
<div class="col"><article><p>Świąteczne melodie, młode talenty i radość wspólnego muzykowania na scenie.</p>
<p><img src="/uploads/site/NowyFolder/stopka%20na%20stronie%20o%20dofinansowaniu2.jpg"></p></article></div></section>
<div class="items-swiper-slider"><div class="swiper-wrapper"><div class="swiper-slide">
<article class="article-box-1"><img src="/uploads/site/event/Grinch-3.jpg"></article></div></div></div>
<div class="items-swiper-slider"><div class="swiper-slide"><a class="box-photo" href="/uploads/site/media/event/1707/Choinka193.jpg">
<img src="/uploads/site/media/event/1707/Choinka193.jpg"></a></div></div></main></body></html>"""


def test_a_resizer_script_gives_its_upload():
    assert unwrap_resizer(f"https://zegocina.pl/thumbmaker.php?src={COVER}&q=80&w=951.5") == COVER
    assert unwrap_resizer("https://zegocina.pl/joinimage.php?images=uploads/user_file/Aktualności/2026/12/jarmark/"
                          "9397n.jpg&w=1448") == PROGRAMME
    assert unwrap_resizer("https://x.pl/joinimage.php?images=a.jpg,b.jpg") == "https://x.pl/joinimage.php?images=a.jpg,b.jpg"
    assert unwrap_resizer("https://x.pl/plakat.jpg?w=300") == "https://x.pl/plakat.jpg?w=300"


def test_the_article_s_lazy_loaded_programme_is_its_picture():
    assert article_pictures(ZEG_PAGE, ZEG) == [COVER, PROGRAMME]  # not the sidebar's BIP icon
    assert images.page_image(ZEG_PAGE, ZEG) == COVER
    assert content_images(ZEG_PAGE, ZEG)[:2] == [COVER, PROGRAMME]  # a source's HTML with such pictures too


def test_sliders_and_a_funding_banner_are_not_the_article_s():
    assert article_pictures(CSM_PAGE, "https://csm.tarnow.pl/wydarzenia/koncerty,1707,koncert") == []


def _ev(title, url, start):
    e = Event(title=title, start=start, town="Żegocina", source=SourceRef("zegocina", "Gmina Żegocina", url))
    e.description = "Już w ten weekend serdecznie zapraszamy. Szczegółowy program na 20 grudnia dostępny poniżej."
    e.tickets, e.price, e.image = "https://x.pl/t", "Wstęp wolny", COVER
    return e


def test_an_event_shows_its_article_s_programme(tmp_path, monkeypatch):
    soon = datetime.now(TZ) + timedelta(days=2)
    (tmp_path / "images.json").write_text(json.dumps({ZEG: {  # read before article pictures were kept
        "i": COVER, "t": time.time() - 3600, "k": [], "pv": 99, "pl": 99, "hv": 99, "h": [],
        "n": "Zaproszenie na II Żegociński Jarmark Bożonarodzeniowy"}}))
    monkeypatch.setattr(images.http, "gone", lambda url: False)
    monkeypatch.setattr(images.http, "get", lambda url, **kw: type("R", (), {"text": ZEG_PAGE})())
    ev = _ev("II Żegociński Jarmark Bożonarodzeniowy", ZEG, soon)
    stats = images.enrich_images([ev], tmp_path, set())
    assert stats["image_pages_fetched"] == 1 and stats["pictures_from_articles"] == 1
    tidy_gallery(ev)
    assert (ev.image, ev.images) == (COVER, [PROGRAMME])
    assert images.enrich_images([_ev("II Żegociński Jarmark Bożonarodzeniowy", ZEG, soon)], tmp_path,
                                set())["image_pages_fetched"] == 0  # read once


def test_a_page_without_text_is_read_again_while_its_event_is_to_come(tmp_path, monkeypatch):
    page = "https://csm.tarnow.pl/wydarzenia/koncerty,1707,koncert-swiateczny"
    text = ("Świąteczne melodie, młode talenty i radość wspólnego muzykowania! Na scenie wystąpią uczestnicy "
            "Strefy Dobrego Grania i Studia Wokalnego z kolędami i piosenkami bożonarodzeniowymi.")
    entry = {"i": "https://csm.tarnow.pl/p.jpg", "k": [], "pv": 99, "pl": 99, "hv": 99, "h": [], "x": [],
             "n": "Koncert Świąteczny", "d": None, "dv": images.TEXT_VERSION}
    monkeypatch.setattr(images.http, "gone", lambda url: False)
    monkeypatch.setattr(images.http, "get", lambda url, **kw: type("R", (), {
        "text": f"<html><body><h1>Koncert Świąteczny</h1><article><p>{text}</p></article></body></html>"})())

    def run(read_ago, start):
        (tmp_path / "images.json").write_text(json.dumps({page: {**entry, "t": time.time() - read_ago}}))
        ev = Event(title="Koncert Świąteczny", start=start, town="Tarnów", source=SourceRef("csm", "CSM", page))
        ev.description, ev.tickets, ev.price = "Koncert Świąteczny.", "https://x.pl/t", "25 zł"
        images.enrich_images([ev], tmp_path, set(), full_text={"csm": "auto"})
        return ev.description

    soon = datetime.now(TZ) + timedelta(days=1)
    assert run(3600, soon) == "Koncert Świąteczny."  # read an hour ago: not yet
    assert run(2 * 86400, soon) == text  # a day later the page has its text
    assert run(2 * 86400, datetime.now(TZ) - timedelta(days=1)) == "Koncert Świąteczny."  # over: left alone


def test_a_read_aloud_spinner_and_the_post_s_date_are_not_the_text():
    """Reported 20.12.2026: debica.pl's articles showed "15 grudnia 2026" and "Loading..." above their text."""
    lead = "Burmistrz Dębicy zaprasza mieszkańców do udziału w Dębickim Miasteczku Bożonarodzeniowym w dniach 18–20 grudnia."
    page = f"""<html><body><div class="container single-content"><div class="row"><div class="col-12">
<div class="post__data-wrapper"><div class="data text-left">15 grudnia 2026</div><button class="read read__btn"
data-text="{lead}">Przeczytaj</button><div class="spinner-border read__spinner d-none" role="status">
<span class="sr-only">Loading...</span></div></div>
<p><strong>{lead}</strong></p><p>Swój udział w jarmarku zapowiedziało ponad 120 wystawców z całej Polski!</p>
</div></div></div></body></html>"""
    text = images.full_text(page, "auto")
    assert text.startswith("Burmistrz") and "Loading" not in text and "15 grudnia 2026" not in text
    assert "Loading" not in images.full_text(page, "div.col-12")


def test_pictures_named_by_their_size_are_told_apart_by_their_id():
    from tarnow_events.pictures import same_picture
    a = "https://samorzad.gov.pl/photo/format/00025cff-f1d3-4cad-8a02-7cdbbb1c144e/resolution/"
    b = "https://samorzad.gov.pl/photo/format/9f1e0a11-0000-4cad-8a02-7cdbbb1c0000/resolution/"
    assert same_picture(a + "1328x560", a + "1920x810") and not same_picture(a + "1920x810", b + "1920x810")


def test_an_ai_read_end_at_the_start_s_hour_is_the_whole_last_day():
    """The organiser's "19–20 grudnia, Start: godz. 14:00" came back as ending on the 20th at 14:00 (20.12.2026)."""
    from types import SimpleNamespace
    from tarnow_events.config import SourceConfig
    from tarnow_events.sources.base import Source
    def src(kind):
        return Source(SourceConfig(id="c", name="CKSiT", type=kind, url="https://c.pl/"), SimpleNamespace())
    e = src("rss").make_event(title="Jarmark", start="2026-12-19T14:00", end="2026-12-20T14:00")
    assert e.end == datetime(2026, 12, 21, tzinfo=TZ)
    assert src("rss").make_event(title="Rajd", start="2026-12-19T14:00", end="2026-12-20T18:00").end.hour == 18
    assert src("tribe").make_event(title="Obóz", start="2026-12-19T14:00", end="2026-12-20T14:00").end.hour == 14
