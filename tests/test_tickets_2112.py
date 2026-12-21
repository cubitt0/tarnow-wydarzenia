"""XV Koncert Skrzyszowskich Serc (21.12.2026): GCKiB Skrzyszów's feed gave two lines; its article, read for the full text,
sold the tickets at Evently, a shop not on the list when the page was first read. No "Kup bilet" button."""
import json
import time
from datetime import datetime
from types import SimpleNamespace

from tarnow_events import http, images
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.tickets import SHOPS_VERSION

URL = "https://gckib-skrzyszow.pl/aktualnosci/zapraszamy-na-xv-koncert-skrzyszowskich-serc/"
SHOP = "https://app.evently.pl/events/16005-xv-koncert-skrzyszowskich-serc-skolim-elektryczne-gitary"
TEXT = ("Zapraszamy na XV Koncert Skrzyszowskich Serc pod patronatem Wójta Gminy Skrzyszów. Wystąpią Skolim oraz "
        "Elektryczne Gitary, a cały dochód wesprze potrzebujących mieszkańców gminy.\n\n"
        f"Bilety w cenie 70 zł (w tym 8% VAT) do nabycia: {SHOP} oraz w bibliotekach na terenie gminy Skrzyszów.")
PAGE = f"""<html><head><meta property="og:title" content="Zapraszamy na XV Koncert Skrzyszowskich Serc"></head><body>
<article><p>{TEXT.split(chr(10))[0]}</p><p>Bilety w cenie 70 zł do nabycia: <a href="{SHOP}
">{SHOP}</a> oraz w bibliotekach.</p><img src="https://gckib-skrzyszow.pl/plakat-skolim-a3.png"></article></body></html>"""


def _ev():
    return Event(title="XV Koncert Skrzyszowskich Serc", start=datetime(2027, 2, 7, tzinfo=TZ), all_day=True,
                 town="Skrzyszów", price="70 zł", description="XV koncert charytatywny w Skrzyszowie. Wystąpią SKOLIM oraz "
                 "ELEKTRYCZNE GITARY.", source=SourceRef("gckib-skrzyszow", "GCKiB Skrzyszów", URL))


def _cache(tmp_path, **entry):
    base = {"i": "https://gckib-skrzyszow.pl/plakat-skolim-a3.png", "t": time.time(), "k": [], "h": [], "f": False,
            "n": "Zapraszamy na XV Koncert Skrzyszowskich Serc", "p": None, "pr": None, "pv": images.PAGE_VERSION,
            "pl": images.PLACE_VERSION, "hv": images.HINTS_VERSION, "d": TEXT, "dv": images.TEXT_VERSION}
    (tmp_path / "images.json").write_text(json.dumps({URL: {**base, **entry}}))


def test_a_shop_link_in_the_page_text_is_the_ticket(tmp_path, monkeypatch):
    """The page was read with today's shops and gave no candidate; its text, completing the lead, names the shop."""
    _cache(tmp_path, kv=SHOPS_VERSION)
    monkeypatch.setattr(http, "get", lambda url, **kw: (_ for _ in ()).throw(AssertionError(f"fetched {url}")))
    e = _ev()
    images.enrich_images([e], tmp_path, listing_urls=set(), full_text={"gckib-skrzyszow": "auto"})
    assert SHOP in e.description and e.tickets == SHOP


def test_a_page_read_under_an_older_list_of_shops_is_read_again(tmp_path, monkeypatch):
    _cache(tmp_path, d=None)  # no "kv": its links were picked before Evently was a shop
    fetched = []
    monkeypatch.setattr(http, "get", lambda url, **kw: fetched.append(url) or SimpleNamespace(text=PAGE))
    e = _ev()
    images.enrich_images([e], tmp_path, listing_urls=set())
    assert fetched == [URL] and e.tickets == SHOP
    assert json.loads((tmp_path / "images.json").read_text())[URL]["kv"] == SHOPS_VERSION

    fetched.clear()  # next build: read under this list, not again
    images.enrich_images([_ev()], tmp_path, listing_urls=set())
    assert fetched == []
