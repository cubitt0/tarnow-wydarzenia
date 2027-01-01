"""A Facebook picture's address ends after a few days (oe=): a party showed no poster (24.12.2026)."""

import io
import json
import time
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image

from tarnow_events import http, mirror
from tarnow_events.config import SourceConfig
from tarnow_events.models import Event, SourceRef
from tarnow_events.sources.facebook import FacebookPagesSource

BASE = "https://site.example"
DAY = 86400


def address(name="1_2_n.jpg", days=3.0, size="", sig="a"):
    return f"https://scontent.xx.fbcdn.net/v/{name}?stp=dst-jpg{size}&oh={sig}&oe={int(time.time() + days * DAY):08X}"


def jpeg(size):
    out = io.BytesIO()
    Image.linear_gradient("L").resize(size).convert("RGB").save(out, "JPEG")
    return out.getvalue()


def event(image, *images):
    return Event(title="Sylwester", start="2026-12-31T21:00:00+01:00", image=image, images=list(images),
                 source=SourceRef("fb-club", "Facebook - Club", "https://www.facebook.com/events/1/"))


@pytest.fixture
def site(monkeypatch):
    files, asked = {}, []

    def download(url):
        asked.append(url)
        if url not in files:
            raise ValueError("403")
        return files[url]

    monkeypatch.setattr(mirror, "_download", download)
    monkeypatch.setattr(mirror.http, "get", lambda *a, **k: (_ for _ in ()).throw(ValueError("404")))
    return SimpleNamespace(files=files, asked=asked)


def run(tmp_path, ev):
    mirror.mirror_pictures([ev], {}, tmp_path / "out", tmp_path / "cache", BASE)
    return ev


def test_expired():
    assert mirror.expired(address(days=-1)) and not mirror.expired(address(days=1))
    assert not mirror.expired("https://scontent.xx.fbcdn.net/full.jpg") and not mirror.expired(None)
    assert not mirror.expired("https://venue.example/x.jpg?oe=6B1FAD77")  # not Facebook's


def test_an_expired_address_without_a_copy_is_not_published_nor_asked_for(tmp_path, site):
    ev = run(tmp_path, event(address(days=-1), address("9_n.jpg", days=-2)))
    assert ev.image is None and ev.images == [] and site.asked == []


def test_an_address_that_only_failed_stays(tmp_path, site):
    url = address()
    assert run(tmp_path, event(url)).image == url


def test_an_expired_address_shows_the_largest_copy_of_its_photo(tmp_path, site):
    whole, crop = address(sig="b"), address(size="_c", sig="c")
    site.files.update({whole: jpeg((1080, 1080)), crop: jpeg((1080, 745))})
    run(tmp_path, event(crop))
    # The crop's copy stands in for the whole one's address only when that has none
    store = tmp_path / "cache" / "img"
    index = json.loads((store / "index.json").read_text())
    (store / mirror.file_name(whole)).write_bytes(mirror.encode(site.files[whole]))
    index["urls"][whole] = {"f": mirror.file_name(whole), "t": time.time(), "size": [1080, 1080]}
    (store / "index.json").write_text(json.dumps(index))
    ev = run(tmp_path, event(address(days=-1)))
    assert ev.image == f"{BASE}/img/{mirror.file_name(whole)}"
    assert mirror.copied_photos(tmp_path / "cache") == {"1_2_n.jpg"}


def source(tmp_path, monkeypatch, stored, listed):
    card = {"__typename": "Event", "id": "2602444163551539", "name": "Sylwester", "is_canceled": False,
            "event_creator": {"name": "Club"}, "event_place": {"contextual_name": "Club"},
            "day_time_sentence": "Czw, 31 gru o 21:00 CET"}
    listing = json.dumps(card, separators=(",", ":")) + ',"image":{"uri":' + json.dumps(listed) + "}"
    data = {"title": "Sylwester", "start": 1798747200, "end": None, "description": "x", "place": "Club",
            "address": None, "town": "Tarnów", "lat": None, "lon": None, "online": False, "image": stored,
            "cancelled": False, "hosts": [], "tickets": None}
    (tmp_path / "facebook_pages.json").write_text(json.dumps({"2602444163551539": {"t": 0, "data": data}}))
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(200, text=listing, headers={"X-Proxy-Day": "2026-12-24"}))
    cfg = SourceConfig(id="fb-club", name="Facebook - Club", type="facebook_pages", town="Tarnów",
                       url="https://www.facebook.com/club/upcoming_hosted_events", options={"proxy_login": True})
    return lambda: list(FacebookPagesSource(cfg, SimpleNamespace(cache_dir=tmp_path)).fetch())[0].image


def test_the_lists_picture_replaces_an_expired_one_never_copied(tmp_path, monkeypatch):
    fresh = address(size="_c")
    fetch = source(tmp_path, monkeypatch, address(days=-10), fresh)
    assert fetch() == fresh
    kept = json.loads((tmp_path / "facebook_pages.json").read_text())["2602444163551539"]["data"]
    assert kept["image"] == fresh  # one address from now on: copied once, not a new one every day


def test_a_picture_with_a_copy_or_still_valid_stays(tmp_path, monkeypatch):
    valid = address(days=2, sig="v")
    assert source(tmp_path, monkeypatch, valid, address(size="_c"))() == valid
    old = address(days=-10)
    store = tmp_path / "img"
    store.mkdir()
    (store / "a.webp").write_bytes(b"x")
    (store / "index.json").write_text(json.dumps({"urls": {address(sig="z"): {"f": "a.webp", "t": 0}}}))
    assert source(tmp_path, monkeypatch, old, address(size="_c"))() == old


CROP = "https://scontent.xx.fbcdn.net/v/{}?stp=c0.195.1254.865a_dst-jpg_tt6&ctp=s180x540&oh={}&oe={:08X}"


def crop(days=3.0, sig="c"):
    return CROP.format("1_2_n.jpg", sig, int(time.time() + days * DAY))


def test_a_cut_out_part_of_a_photo():
    assert mirror.cut_out(crop()) and not mirror.cut_out(address()) and not mirror.cut_out(None)
    assert not mirror.cut_out("https://venue.example/x.jpg?stp=c0.1.2.3a")


def test_the_lists_crop_makes_way_for_the_whole_poster(tmp_path, monkeypatch):
    """A list's card is the middle of a square poster, its heading cut off. Once it stood in for an expired address, it
    stayed for good (1.1.2027)."""
    store = tmp_path / "img"
    store.mkdir()
    (store / "a.webp").write_bytes(b"x")
    (store / "index.json").write_text(json.dumps({"urls": {crop(sig="z"): {"f": "a.webp", "t": 0}}}))
    card, asked = crop(), []
    fetch = source(tmp_path, monkeypatch, address(days=-10), card)

    def page(image):
        def read(self, event_id):
            asked.append(event_id)
            return image and {**json.loads((tmp_path / "facebook_pages.json").read_text())[event_id]["data"], "image": image}
        monkeypatch.setattr(FacebookPagesSource, "_read_from_proxy", read)

    page(None)
    assert fetch() == card and not asked  # only the crop was copied: the list's fresh one, which marks it as such
    assert fetch() == card and len(asked) == 1  # read again at the next build; nothing came: the event keeps its data
    page(address(days=-1, sig="old"))
    assert fetch() == card and len(asked) == 2
    whole = address(days=3, sig="w")
    page(whole)
    assert fetch() == whole and len(asked) == 3
    page(None)
    assert fetch() == whole and len(asked) == 3  # kept for good


def test_a_lost_cache_gets_an_expired_addresss_copy_back_from_our_site(tmp_path, site, monkeypatch):
    old = address(days=-10)
    ours = f"{BASE}/img/{mirror.file_name(old)}"
    copy = mirror.encode(jpeg((800, 800)))

    def get(url, **kw):
        assert url == ours
        return SimpleNamespace(content=copy)

    monkeypatch.setattr(mirror.http, "get", get)
    assert run(tmp_path, event(old)).image == ours and site.asked == []
