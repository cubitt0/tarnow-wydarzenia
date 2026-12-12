"""Facebook Pages shown by their picture and bare name instead of Facebook's logo (fbpages.py)."""

import io
import json
from dataclasses import replace
from types import SimpleNamespace

import httpx
from PIL import Image

from tarnow_events import fbpages, http
from tarnow_events.models import SourceRef
from tarnow_events.sources.facebook import host_page, parse_event_page

PIC40 = "https://scontent-waw2-1.xx.fbcdn.net/v/t39.30808-1/278574414_n.jpg?stp=cp0_dst-jpg_tt6&cstp=mx1920x1920&ctp=s40x40&oe=6B233441"
OG720 = ("https://scontent-waw2-1.xx.fbcdn.net/v/t39.30808-1/907436281_n.jpg?stp=dst-jpg_s720x720_tt6&amp;"
         "_nc_cat=105&amp;oe=6B230826")


def jpeg(px: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (px, px), "gold").save(out, "JPEG")
    return out.getvalue()


def event_page(owner: bool) -> str:
    node = {"id": "1609982747816869", "name": "DKF", "start_timestamp": 1797440400,
            "event_hosts_that_can_view_guestlist": [
                {"__typename": "User", "id": "100027999746644", "name": "Kino Marzenie",
                 "url": "https://www.facebook.com/kinomarzenie", "profile_picture": {"uri": PIC40}}]}
    if owner:
        node["page_as_owner"] = {"id": "152080111940264"}
    return f'<script type="application/json">{json.dumps({"data": node})}</script>'


def test_bare_name_and_picture_size():
    assert fbpages.label("Facebook - Gold Angels") == "Gold Angels"
    assert fbpages.label("Facebook") == "Facebook"  # a photo link: no Page named
    assert fbpages.label("Kultura Tarnów (kultura.tarnow.pl)") == "Kultura Tarnów (kultura.tarnow.pl)"
    assert fbpages.picture_size(PIC40) == 40
    assert fbpages.picture_size(OG720.replace("&amp;", "&")) == 720


def test_page_keys():
    from tarnow_events.sources.facebook import page_key

    assert page_key("https://www.facebook.com/goldangelsnightclub/upcoming_hosted_events") == "goldangelsnightclub"
    assert page_key("https://www.facebook.com/profile.php?id=61585022370398&sk=upcoming_hosted_events") == "61585022370398"
    assert page_key("https://www.facebook.com/people/Piek%C5%82oniebo/61566244504738/") == "61566244504738"


def test_page_picture_from_its_events_list():
    html = f'<meta property="og:image" content="{OG720}" /><meta property="og:title" content="Gold Angels | Tarnów" />'
    url, px = fbpages.page_picture(html)
    assert px == 720 and "&amp;" not in url
    html = '"profilePicLarge":{"uri":"https:\\/\\/scontent.xx.fbcdn.net\\/v\\/p.jpg?stp=dst-jpg_s320x320"}'
    assert fbpages.page_picture(html) == ("https://scontent.xx.fbcdn.net/v/p.jpg?stp=dst-jpg_s320x320", 320)


def test_only_a_page_held_event_names_its_page():
    fbpages._offered.clear()
    data = parse_event_page(event_page(owner=True), "1609982747816869")
    assert data["page_owned"] and data["hosts"][0]["pic"] == PIC40
    assert host_page(data) == "kinomarzenie" and fbpages._offered["kinomarzenie"] == (PIC40, 40)
    # made by a person (no page_as_owner): no picture of theirs on the site
    assert host_page(parse_event_page(event_page(owner=False), "1609982747816869")) is None
    assert host_page({"hosts": [{"url": "https://www.facebook.com/x"}]}) is None  # read before 12.12.2026


def test_resolve_prefers_the_list_then_graph_then_the_event_page(tmp_path, monkeypatch):
    settings = SimpleNamespace(cache_dir=tmp_path)
    asked = []
    silhouette = "https://scontent.xx.fbcdn.net/v/t1.30497-1/84628273_176159830277856_972693363922829312_n.jpg"

    def get(url, **kw):
        asked.append(url)
        if "graph.facebook.com/61585022370398/" in url:  # a new kind of Page asked by number: the silhouette
            return httpx.Response(200, content=jpeg(720), request=httpx.Request("GET", silhouette))
        size = 320 if "graph" in url else 180 if "bombay" in url else fbpages.picture_size(url)
        return httpx.Response(200, content=jpeg(size), request=httpx.Request("GET", url))

    monkeypatch.setattr(http, "get", get)
    fbpages._offered.clear()
    fbpages.offer("goldangelsnightclub", OG720.replace("&amp;", "&"))  # its events list: 720 px
    fbpages.offer("goldangelsnightclub", PIC40)  # and an event page: the smaller one is not kept
    fbpages.offer("61585022370398", PIC40)
    bombay = "https://scontent.xx.fbcdn.net/v/bombay.jpg?stp=dst-jpg_s320x320"  # "320", but a 180 px picture
    fbpages.offer("restauracjabombaymusic", bombay)
    keys = {"goldangelsnightclub", "kinomarzenie", "61585022370398", "restauracjabombaymusic"}
    have = fbpages.resolve(keys, settings, kept={"old-page"})
    assert have == keys
    store = json.loads((tmp_path / "fb_pages.json").read_text())
    assert store["goldangelsnightclub"]["src"] == "page" and store["goldangelsnightclub"]["px"] == 720
    assert store["kinomarzenie"]["src"] == "graph" and store["kinomarzenie"]["px"] == 320
    assert store["61585022370398"]["src"] == "event" and store["61585022370398"]["px"] == 40  # not the silhouette
    assert Image.open(tmp_path / "fb_pages" / "goldangelsnightclub.jpg").size == (96, 96)
    assert fbpages.shown(SourceRef("fb", "Facebook - Gold Angels", "u", page="goldangelsnightclub")) == "goldangelsnightclub"
    assert fbpages.shown(SourceRef("fb", "Facebook", "u")) is None

    assert store["restauracjabombaymusic"]["px"] == 180

    # the next build, offered the same pictures: nothing asked again (graph for the small one waits a week)
    asked.clear()
    fbpages.offer("goldangelsnightclub", OG720.replace("&amp;", "&"))
    fbpages.offer("restauracjabombaymusic", bombay)
    fbpages.offer("61585022370398", PIC40)
    fbpages.resolve(keys, settings)
    assert asked == []

    out = tmp_path / "public"
    fbpages.publish(settings, out)
    assert sorted(p.name for p in (out / "ikony" / "fb").iterdir()) == [
        "61585022370398.jpg", "goldangelsnightclub.jpg", "kinomarzenie.jpg", "restauracjabombaymusic.jpg"]


def test_the_same_event_linked_twice_keeps_its_page():
    from tarnow_events.dedup import link_key  # noqa: F401 - the module that merges them

    a = SourceRef("fb-search", "Facebook - Kino Marzenie", "https://www.facebook.com/events/1/?ref=x", page="kinomarzenie")
    assert replace(a, url="https://www.facebook.com/events/1/").page == "kinomarzenie"


def test_a_page_without_a_name_is_opened_by_the_tablet(tmp_path, monkeypatch):
    settings = SimpleNamespace(cache_dir=tmp_path)
    silhouette = "https://scontent.xx.fbcdn.net/v/t1.30497-1/84628273_176159830277856_972693363922829312_n.jpg"
    downloads, tablet_asks, copies = [], [], {}

    def get(url, **kw):
        downloads.append(url)
        if "graph.facebook.com" in url:
            return httpx.Response(200, content=jpeg(720), request=httpx.Request("GET", silhouette))
        size = 720 if "og720" in url else fbpages.picture_size(url)
        return httpx.Response(200, content=jpeg(size), request=httpx.Request("GET", url))

    def from_tablet(url, render=True):
        tablet_asks.append(url)
        return copies.get(url)

    monkeypatch.setattr(http, "get", get)
    monkeypatch.setattr(http, "from_tablet", from_tablet)
    key, page = "61566244504738", "https://www.facebook.com/profile.php?id=61566244504738"

    # build 1: graph gives the silhouette → the Page goes on the tablet's list; the event page's 40 px meanwhile
    fbpages.offer(key, PIC40)
    assert fbpages.resolve({key}, settings) == {key}
    store = json.loads((tmp_path / "fb_pages.json").read_text())
    assert tablet_asks == [page] and store[key]["src"] == "event" and store[key]["px"] == 40

    # build 2: the tablet's copy has come: its 720 px picture
    copies[page] = httpx.Response(200, text='<meta property="og:image" content="https://scontent.xx.fbcdn.net/v/og720.jpg?stp=dst-jpg_s720x720" />')
    fbpages.offer(key, PIC40)
    fbpages.resolve({key}, settings)
    store = json.loads((tmp_path / "fb_pages.json").read_text())
    assert store[key]["src"] == "tablet" and store[key]["px"] == 720

    # build 3: nothing asked of anyone (graph again only after a month, the tablet with it)
    downloads.clear(), tablet_asks.clear()
    fbpages.offer(key, PIC40)
    fbpages.resolve({key}, settings)
    assert downloads == [] and tablet_asks == []


def test_the_tablet_is_given_up_on_after_a_few_days(tmp_path, monkeypatch):
    settings = SimpleNamespace(cache_dir=tmp_path)
    silhouette = "https://scontent.xx.fbcdn.net/v/t1.30497-1/84628273_176159830277856_972693363922829312_n.jpg"
    asks = []
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(200, content=jpeg(720), request=httpx.Request("GET", silhouette)))
    monkeypatch.setattr(http, "from_tablet", lambda url, render=True: asks.append(url))
    clock = [1_800_000_000.0]
    monkeypatch.setattr(fbpages.time, "time", lambda: clock[0])
    fbpages.resolve({"61566244504738"}, settings)
    clock[0] += 2 * 86400
    fbpages.resolve({"61566244504738"}, settings)  # still waiting: kept on the list
    clock[0] += 3 * 86400
    fbpages.resolve({"61566244504738"}, settings)  # no copy in 4 days: given up until the month is over
    clock[0] += 86400
    fbpages.resolve({"61566244504738"}, settings)
    assert len(asks) == 2


def test_a_merged_event_keeps_the_page_its_pages_list_knows():
    from datetime import datetime

    from tarnow_events.dedup import merge
    from tarnow_events.models import TZ, Event

    url = "https://www.facebook.com/events/1639311217940819/"
    start = datetime(2026, 12, 12, 17, 0, tzinfo=TZ)
    # the event search (read before the Page was known) comes first, the Page's list second
    search = Event(title="Pokémon TCG", start=start, source=SourceRef("fb-search", "Facebook - Gry i Karty Tarnów", url))
    listed = Event(title="Pokémon TCG", start=start,
                   source=SourceRef("fb-gry-i-karty", "Facebook - Gry i Karty Tarnów", url, page="gryikartytarnow"))
    merged = merge([search, listed])
    assert [r.page for r in merged.all_sources()] == ["gryikartytarnow"]
