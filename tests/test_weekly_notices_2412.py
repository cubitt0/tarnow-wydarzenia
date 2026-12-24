"""A list of weekly notices with no dates of their own: the AI is told the day we first saw each, and a notice that is
a PDF is read as one (24.12.2026)."""

import dataclasses
from datetime import datetime
from types import SimpleNamespace

import pytest

from tarnow_events import documents, http
from tarnow_events.ai import Gemini
from tarnow_events.config import Settings, SourceConfig
from tarnow_events.models import TZ
from tarnow_events.sources.rss import RssSource

LIST = '<a href="/ogloszenia/iv-niedziela/2">IV niedziela</a><a href="/pliki/gablota.pdf">Gablota</a>'
PAGE = "<main><p>We wtorek spowiedź w godz. 9:00 do 12:00.</p></main>"


@pytest.fixture
def sent(monkeypatch, tmp_path):
    def get(url, **kw):
        if url.endswith(".pdf"):
            return SimpleNamespace(text="%PDF-1.5 xx", content=b"%PDF-1.5 xx", headers={})
        html = LIST if url.endswith("/ogloszenia") else PAGE
        return SimpleNamespace(text=html, content=html.encode(), headers={})
    monkeypatch.setattr(http, "get", get)
    monkeypatch.setattr(documents, "read", lambda url, resp: ("Ogłoszenia", "W środę spowiedź o godz. 15:00."))
    texts = []
    monkeypatch.setattr(Gemini, "extract_events", lambda self, *, text, **kw: texts.append(text) or [])
    settings = dataclasses.replace(Settings.from_env(), cache_dir=tmp_path, gemini_api_key="x",
                                   ai_daily_limit=99, ai_max_calls=99)

    def run(**options):
        cfg = SourceConfig(id="p", name="P", type="rss", url="https://p.example/ogloszenia", options={
            "format": "html_links", "follow": r"/ogloszenia/[^/]+/\d+$|\.pdf$", **options})
        list(RssSource(cfg, settings).fetch())
        return "\n".join(texts)
    return run


def test_the_day_first_seen_is_given(sent):
    assert f"Opublikowano: około {datetime.now(TZ).date().isoformat()}" in sent(first_seen=True)


def test_without_the_option_nothing_changes(sent):
    assert "około" not in sent()


def test_a_linked_pdf_is_read_as_one(sent):
    text = sent()
    assert "W środę spowiedź o godz. 15:00." in text and "%PDF" not in text
