"""Events that vanished while their organisers still announced them, and builds in which many sources failed
(26.12.2026)."""
import time
from datetime import date, datetime

import httpx
import pytest

from tarnow_events import http, offlist, pipeline, snapshot
from tarnow_events.config import SourceConfig
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.sources.base import names_day
from tarnow_events.sources.html_ai import _dated, _listed_days

TODAY = date(2026, 12, 26)


@pytest.mark.parametrize("text,ok", [
    ("Data: 10.01.2027, godz. 10:00", True), ("Zapraszamy 10 stycznia.", True), ("10.01.2026", False),
    ("w niedzielę", False), ("110.01", False), ("2027-01-10", True), ("10 lutego", False)])
def test_names_day(text, ok):
    assert names_day(text, date(2027, 1, 10)) is ok


def test_a_day_the_pages_answer_left_out():
    listing = [{"title": "Warsztaty rodzinne", "start": "2027-01-10T10:00"}]
    kept = [{"title": "Warsztaty rodzinne", "start": f"2027-0{m}-14", "price": "20 zł", "_listed": "Warsztaty rodzinne"}
            for m in (2, 3)]
    out, back = _listed_days(kept, listing, "Termin: 10.01.2027. Następne spotkania: 14 lutego, 14 marca", TODAY)
    assert sorted(k["start"] for k in out) == ["2027-01-10T10:00", "2027-02-14", "2027-03-14"] and not back
    assert all(k["price"] == "20 zł" for k in out)


def test_a_series_whose_page_text_lacks_the_next_day():
    listing = [{"title": "Warsztaty rodzinne", "start": "2027-01-10T10:00"}]
    kept = [{"title": "Warsztaty rodzinne", "start": f"2027-0{m}-14"} for m in (2, 3)]
    out, _ = _listed_days(kept, listing, "Następne spotkania: 14 lutego, 14 marca", TODAY)
    assert sorted(k["start"] for k in out) == ["2027-01-10T10:00", "2027-02-14", "2027-03-14"]


def test_the_day_it_was_read_is_no_date():
    listing = [{"title": "Kolędowanie", "start": "2026-12-27T16:00"}]
    got = {"title": "Kolędowanie", "start": "2026-12-26", "_listed": "Kolędowanie"}
    assert _dated(got, listing, "Zapraszamy już dziś do wspólnego śpiewania!", TODAY)["start"] == "2026-12-27T16:00"
    assert _dated(got, listing, "Zapraszamy 26 grudnia.", TODAY) == got


def test_a_misread_year():
    listing = [{"title": "Wernisaż", "start": "2027-01-14T17:30"}]
    out, back = _listed_days([{"title": "Wernisaż", "start": "2026-01-14T17:30", "location_name": "Galeria"}], listing,
                             "14.01.2027, godz. 17:30", TODAY)
    assert [(k["start"], k["location_name"]) for k in out] == [("2027-01-14T17:30", "Galeria")] and not back


def test_last_seasons_page_does_not_replace_the_listing():
    listing = [{"title": "Kurs dla singli", "start": "2027-01-03T11:15"}]
    out, back = _listed_days([{"title": "Kurs dla singli", "start": "2026-07-20"}], listing, "Start 20 lipca", TODAY)
    assert out == [] and back == listing


def test_a_page_that_corrects_the_listing_stands():
    listing = [{"title": "Koncert", "start": "2027-01-02T18:00"}]
    kept = [{"title": "Koncert", "start": "2027-01-03T18:00"}]
    assert _listed_days(kept, listing, "Koncert odbędzie się 3 stycznia.", TODAY) == (kept, [])
    fair = [{"title": "Koncert", "start": "2027-01-01", "end": "2027-01-05"}]  # its days hold the listing's
    assert _listed_days(fair, listing, "2 stycznia", TODAY) == (fair, [])


class Src:
    def __init__(self, **kw):
        self.cfg = SourceConfig("s", "S", "html_ai", "https://example.pl/news/", **kw)


def _ev(title, url, day=10):
    return Event(title=title, start=datetime(2027, 5, day, 18, tzinfo=TZ), source=SourceRef("s", "S", url))


PAGE = "<html><body><article><h1>Bieg wiosenny</h1><p>Zapraszamy 10 maja 2027 na bieg. {}</p></article></body></html>"


def _keep(tmp_path, monkeypatch, answer, now=(), ok=True, t=None, src=None, **rec):
    calls = []

    def get(url, **kw):
        calls.append(url)
        if isinstance(answer, int):
            raise httpx.HTTPStatusError("x", request=httpx.Request("GET", url), response=httpx.Response(answer))
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(200, text=answer)

    monkeypatch.setattr(http, "get", get)
    by_source, stats = {"s": list(now)}, {"s": {"ok": ok, "events": len(now)}}
    previous = {"s": {"t": t or time.time(), "events": [snapshot.dump(_ev("Bieg wiosenny", "https://example.pl/news/bieg"))], **rec}}
    got = offlist.keep_announced([src or Src()], stats, by_source, previous, tmp_path, TODAY)
    return [e.title for e in got], calls, by_source, stats


def test_an_event_off_the_list_stays_while_its_page_announces_it(tmp_path, monkeypatch):
    got, _, by_source, stats = _keep(tmp_path, monkeypatch, PAGE.format("Regulamin: zamówienie bez wpłaty jest anulowane."
                                                                       .rjust(400, " ").replace("  ", "x ")))
    assert got == ["Bieg wiosenny"] and len(by_source["s"]) == 1 and stats["s"]["off_list"] == 1


@pytest.mark.parametrize("answer", [PAGE.format("Bieg został odwołany."), PAGE.replace("10 maja", "17 maja"), 404, 410])
def test_an_event_called_off_moved_or_gone_does_not_stay(tmp_path, monkeypatch, answer):
    assert _keep(tmp_path, monkeypatch, answer)[0] == []


def test_a_page_with_no_answer_keeps_it_a_few_days(tmp_path, monkeypatch):
    down = httpx.ConnectTimeout("x")
    assert _keep(tmp_path, monkeypatch, down)[0] == ["Bieg wiosenny"]
    assert _keep(tmp_path, monkeypatch, down, t=time.time() - 4 * 86400)[0] == []


def test_not_looked_up(tmp_path, monkeypatch):
    page = PAGE.format("")
    for now in ([_ev("Bieg wiosenny", "https://example.pl/inny")], [_ev("Bieg", "https://example.pl/news/bieg", 17)]):
        assert _keep(tmp_path, monkeypatch, page, now=now)[:2] == ([], [])  # listed: elsewhere, or with a new day
    assert _keep(tmp_path, monkeypatch, page, ok=False)[1] == []  # a failed source keeps its own way
    changed = Src(options={"skip": "bieg"})  # the owner changed the source since
    assert _keep(tmp_path, monkeypatch, page, src=changed, cfg=offlist.settings_key(Src().cfg))[1] == []


def test_many_failed_sources_are_read_again():
    now = time.time()
    stats = {f"s{i}": {"ok": False} for i in range(6)} | {"fine": {"ok": True}, "long": {"ok": False}}
    previous = {k: {"t": now - 3600, "stats": {"ok": True}} for k in stats} | {"long": {"t": now - 2 * 86400}}
    assert pipeline.read_again(stats, previous) == [f"s{i}" for i in range(6)]
    few = {k: stats[k] for k in ("s0", "s1", "fine", "long")}
    assert pipeline.read_again(few, previous) == []


def test_a_site_that_takes_no_connection_keeps_its_events_longer():
    class Down(Src):
        error = httpx.ConnectTimeout("timed out")

        def fetch(self):
            raise self.error

    for error, days, kept in [(Down.error, 6, 1), (Down.error, 15, 0), (httpx.ConnectError("CERTIFICATE_VERIFY_FAILED"), 6, 0),
                              (RuntimeError("404"), 6, 0)]:
        src, stats = Down(), {}
        src.error = error
        pipeline.run_source(src, stats)
        previous = {"s": {"t": time.time() - days * 86400, "events": [snapshot.dump(_ev("A", "https://example.pl/a"))]}}
        assert len(pipeline.retry_failed([src], stats, {}, previous, {})) == kept, (error, days)
