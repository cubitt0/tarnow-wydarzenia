import json
from types import SimpleNamespace

from tarnow_events import http
from tarnow_events.config import Settings, SourceConfig
from tarnow_events.sources.mec import MecSource

SITE = "https://www.biblioteka.tarnow.pl"
FEED = f"{SITE}/feed/?post_type=mec-events"


def _settings(root):
    return Settings(root=root, out_dir=root / "public", cache_dir=root / "cache", sources_file=root / "s.yaml",
                    gemini_api_key=None, gemini_models=[], ai_max_calls=0, ai_daily_limit=0, radius_km=50,
                    days_back=7, days_ahead=365, public_base_url="http://x")


def _feed(items):
    body = "".join(
        f"""<item><title>{title}</title><link>{SITE}/wydarzenia/{slug}</link>
        <mec:startDate>{day}</mec:startDate><mec:startHour>10:00</mec:startHour>
        <mec:endDate>{day}</mec:endDate><mec:endHour>11:00</mec:endHour>
        <mec:location>Filia nr 8</mec:location></item>"""
        for slug, title, day in items)
    return (f'<?xml version="1.0"?><rss version="2.0" xmlns:mec="http://webnus.net/rss/mec/">'
            f"<channel><title>Events</title>{body}</channel></rss>")


def _page(title, dates, location):
    link = (f"https://calendar.google.com/calendar/render?action=TEMPLATE&amp;text={title}"
            f"&amp;dates={dates}&amp;details=x&amp;location={location}")
    return f'<html><body><h1>{title}</h1><a href="{link}">Dodaj do Kalendarza Google</a></body></html>'


FEED_ITEMS = [(f"ev-{i}", f"Event {i}", "2026-12-08") for i in range(10)]
REST = [
    {"id": 1, "link": f"{SITE}/wydarzenia/ev-0", "modified": "2026-12-01T10:00:00",
     "title": {"rendered": "Event 0"}, "content": {"rendered": "<p>in the feed</p>"}},
    {"id": 2, "link": f"{SITE}/wydarzenia/chlopska-szkola-biznesu", "modified": "2026-12-02T09:03:57",
     "title": {"rendered": "Chłopska Szkoła Biznesu"}, "content": {"rendered": "<p>Filia nr 17 „Westerplatte”</p>"}},
    {"id": 3, "link": f"{SITE}/wydarzenia/smok", "modified": "2026-12-03T08:00:00",
     "title": {"rendered": "Uwaga! Smok w bibliotece!"}, "content": {"rendered": "<p>Filia nr 8</p>"}},
]
PAGES = {
    f"{SITE}/wydarzenia/chlopska-szkola-biznesu": _page("Chłopska", "20261210T093000Z/20261210T113000Z",
                                                         "ul.+Westerplatte+8a"),
    f"{SITE}/wydarzenia/smok": _page("Smok", "20261216/20261217", "ul.+Traugutta+1"),
}


def _fake(fetched):
    def get(url, **kw):
        fetched.append(url)
        if url.startswith(FEED):  # the site ignores &paged=N: every page is the same ten items
            text = _feed(FEED_ITEMS)
        elif "/wp-json/wp/v2/mec-events" in url:
            text = json.dumps(REST)
        else:
            text = PAGES[url]
        return SimpleNamespace(text=text, content=text.encode(), url=url)
    return get


def test_mec_finds_events_past_the_feed_cap(tmp_path, monkeypatch):
    """The library's MEC feed always returns the next ten events, whatever &paged= asks for. Events past
    the tenth are read from the WordPress REST list, with dates from each page's Google Calendar link."""
    fetched = []
    monkeypatch.setattr(http, "get", _fake(fetched))
    cfg = SourceConfig(id="biblioteka-tarnow", name="MBP", type="mec", url=FEED, town="Tarnów",
                       options={"rest_items": 50})
    events = {e.title: e for e in MecSource(cfg, _settings(tmp_path)).fetch()}

    assert len(events) == 12
    csb = events["Chłopska Szkoła Biznesu"]
    assert (csb.start.isoformat(), csb.end.isoformat()) == ("2026-12-10T10:30:00+01:00", "2026-12-10T12:30:00+01:00")
    assert not csb.all_day
    assert csb.location_name == "ul. Westerplatte 8a"
    assert csb.source.url == f"{SITE}/wydarzenia/chlopska-szkola-biznesu"
    smok = events["Uwaga! Smok w bibliotece!"]
    assert smok.all_day and smok.start.date().isoformat() == "2026-12-16"
    # The feed's own event is not fetched again from its page.
    assert f"{SITE}/wydarzenia/ev-0" not in fetched

    # Next build: the pages are unchanged (same `modified`), so none is downloaded again.
    fetched.clear()
    again = {e.title for e in MecSource(cfg, _settings(tmp_path)).fetch()}
    assert again == set(events)
    assert not [u for u in fetched if "/wydarzenia/" in u]


def test_mec_without_rest_api_keeps_the_feed(tmp_path, monkeypatch):
    def get(url, **kw):
        if "/wp-json/" in url:
            raise RuntimeError("404")
        text = _feed(FEED_ITEMS)
        return SimpleNamespace(text=text, content=text.encode(), url=url)
    monkeypatch.setattr(http, "get", get)
    cfg = SourceConfig(id="x", name="X", type="mec", url=FEED, town="Tarnów", options={"rest_items": 50})
    assert len(list(MecSource(cfg, _settings(tmp_path)).fetch())) == 10


def test_mec_rest_list_is_opt_in(tmp_path, monkeypatch):
    fetched = []
    monkeypatch.setattr(http, "get", _fake(fetched))
    cfg = SourceConfig(id="rdn", name="RDN", type="mec", url=FEED)
    assert len(list(MecSource(cfg, _settings(tmp_path)).fetch())) == 10
    assert not [u for u in fetched if "/wp-json/" in u]
