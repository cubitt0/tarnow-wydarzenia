from types import SimpleNamespace

from tarnow_events.config import SourceConfig
from tarnow_events.sources import html_ai
from tarnow_events.sources.html_ai import HtmlAiSource

OFFER = """<html><body><main><h1>Kurs kategorii B</h1><p>Nasza oferta</p>
<div class="eb-pricing"><h2>Standardowy</h2><span>3 600 zł</span></div>
<div class="eb-pricing"><h2>Weekendowy</h2><span>4100 zł</span></div></main></body></html>"""


def source(**options):
    return HtmlAiSource(SourceConfig(id="osk", name="OSK", type="html_ai", url="https://osk.pl/", options=options),
                        SimpleNamespace())


def test_price_cards_given_to_the_ai(monkeypatch):
    monkeypatch.setattr(html_ai.http, "get", lambda url, **kw: SimpleNamespace(text=OFFER))
    text = source(price_pages=[{"url": "https://osk.pl/oferta", "selector": ".eb-pricing"}])._price_text()
    assert text.startswith("Cennik organizatora")
    assert "Standardowy" in text and "3 600 zł" in text and "4100 zł" in text
    assert "Nasza oferta" not in text  # the selector: only the cards


def test_page_not_read_means_no_price_list(monkeypatch):
    def fail(url, **kw):
        raise OSError("timeout")
    monkeypatch.setattr(html_ai.http, "get", fail)
    assert source(price_pages=["https://osk.pl/oferta"])._price_text() == ""
    assert source()._price_text() == ""
