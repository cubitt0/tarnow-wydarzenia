"""Yearly PDF calendars found through a page: the link in the page's own charset, and the source's note."""

from types import SimpleNamespace

import httpx

from tarnow_events import http
from tarnow_events.config import SourceConfig
from tarnow_events.sources import pdf_ai
from tarnow_events.sources.pdf_ai import PdfAiSource

PAGE = ('<html><head><meta http-equiv="Content-type" content="text/html; charset=iso-8859-2"></head><body>'
        '<a href="2027/2027%20Kalendarz%20wydarzeń.pdf">2027 (wstępny)</a>'
        '<a href="2026/2026%20Kalendarz%20wydarzeń_18.pdf">2026</a></body></html>').encode("iso-8859-2")


class FakeAi:
    def __init__(self):
        self.calls = []

    def extract_events_pdf(self, **kw):
        self.calls.append(kw)
        return [{"title": "Koncert noworoczny", "start": "2027-11-11"}]


def test_pdf_link_read_in_the_pages_charset_and_note_sent(tmp_path, monkeypatch):
    fetched = []

    def get(url, **kw):
        fetched.append(url)
        if url.endswith("plan.html"):  # no charset in the header
            return httpx.Response(200, content=PAGE, headers={"content-type": "text/html"})
        return httpx.Response(200, content=b"%PDF-1.4", headers={"content-type": "application/pdf"})

    ai = FakeAi()
    monkeypatch.setattr(http, "get", get)
    monkeypatch.setattr(pdf_ai, "gemini", lambda settings: ai)
    cfg = SourceConfig(id="calendar", name="Kalendarz", type="pdf_ai", url="https://calendar.example/plan.html", town="Tarnów",
                       options={"link": r"/20\d\d/[^/]+\.pdf$", "ai_note": "pomiń zebrania"})
    events = list(PdfAiSource(cfg, SimpleNamespace(cache_dir=tmp_path)).fetch())

    assert fetched[1] == "https://calendar.example/2027/2027%20Kalendarz%20wydarzeń.pdf"
    assert ai.calls[0]["note"] == "pomiń zebrania"
    assert [e.title for e in events] == ["Koncert noworoczny"]
