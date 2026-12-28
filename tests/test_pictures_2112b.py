"""Audit of 21.12.2026 (afternoon), pictures: the main picture chosen by how it looks, a source's stock picture and a
site's placeholder never the main one, every copy measured, thumbnails' addresses taken back to the upload, a play's
page giving its poster to every performance, pictures of sites only the proxy reaches copied from its copy, and a
Facebook post's event keeping the post's other photos."""

import io
import json
import random
import time
from datetime import datetime, timedelta

import httpx
import pytest
from PIL import Image, ImageDraw

from tarnow_events import images, mirror
from tarnow_events.images import tidy_gallery
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.pictures import logo_like, named_placeholder
from tarnow_events.sources.facebook_posts import _more_photos

BASE = "https://tarnow-wydarzenia.pl"


def artwork(seed=7) -> Image.Image:
    """A poster-like picture, 990×1400: shapes in many colours, a title band."""
    rnd = random.Random(seed)
    im = Image.new("RGB", (990, 1400), (240, 220, 40))
    d = ImageDraw.Draw(im)
    for _ in range(90):
        x, y = rnd.randrange(990), rnd.randrange(0, 1400)
        d.ellipse((x, y, x + rnd.randrange(40, 220), y + rnd.randrange(40, 220)),
                  fill=tuple(rnd.randrange(256) for _ in range(3)))
    d.rectangle((80, 60, 910, 200), fill=(20, 20, 20))
    return im


def jpeg(im: Image.Image, size=None) -> bytes:
    out = io.BytesIO()
    (im.resize(size, Image.Resampling.LANCZOS) if size else im).save(out, "JPEG", quality=88)
    return out.getvalue()


@pytest.fixture
def site(monkeypatch):
    pics: dict[str, bytes] = {}

    def download(url):
        if url not in pics:
            raise httpx.HTTPError("404")
        return pics[url]

    monkeypatch.setattr(mirror, "_download", download)
    return pics


def event(title, image=None, extras=(), source="venue", day=10) -> Event:
    e = Event(title, datetime(2027, 1, day, 19, tzinfo=TZ), SourceRef(source, source, f"https://{source}.example.org/{day}"),
              image=image, images=list(extras))
    e.uid = f"{source}-{title}-{day}"
    return e


def mine(url: str) -> str:
    return f"{BASE}/img/{mirror.file_name(url)}"


# --- one picture cut to another shape is the same picture ---

def test_a_ticket_shops_wide_crop_of_the_poster_is_shown_once_as_the_whole_poster(tmp_path, site):
    poster, crop = "https://venue.example.org/plakat.jpg", "https://ticket-shop.example.org/baner.jpg"
    whole = artwork()
    site[poster] = jpeg(whole, (700, 990))
    site[crop] = jpeg(whole.crop((0, 300, 990, 857)), (1200, 675))  # the middle, 16:9, sharper than the poster
    e = event("Koncert", crop, [poster])
    stats = mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert (e.image, e.images, stats["pictures_same"]) == (mine(poster), [], 1)


def test_another_poster_cut_to_another_shape_stays(tmp_path, site):
    a, b = "https://venue.example.org/a.jpg", "https://venue.example.org/b.jpg"
    site[a] = jpeg(artwork(1), (700, 990))
    site[b] = jpeg(artwork(2).crop((0, 300, 990, 857)), (1200, 675))
    e = event("Koncert", a, [b])
    mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert (e.image, e.images) == (mine(a), [mine(b)])


def test_a_plain_strip_is_never_a_crop_of_anything():
    plain = Image.new("L", (1200, 300), 250)
    path = io.BytesIO()
    plain.save(path, "PNG")
    look = mirror._Look(io.BytesIO(path.getvalue()))
    other = io.BytesIO(jpeg(artwork(), (700, 990)))
    assert look.crop_of(mirror._Look(other)) is None


# --- the main picture by how it looks ---

def test_a_plays_poster_from_another_source_wins_over_the_theatres_small_banner(tmp_path, site):
    banner, poster = "https://theatre.example.org/WWW-PLAY-B.jpg", "https://city.example.org/plakat-b.jpg"
    site[banner] = jpeg(artwork(3).crop((0, 0, 990, 660)), (600, 399))
    site[poster] = jpeg(artwork(4), (1075, 1536))
    e = event("Zimowa Opowieść", banner, [poster])
    mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert (e.image, e.images) == (mine(poster), [mine(banner)])  # the banner stays, below


def test_a_small_picture_gives_way_to_one_much_larger(tmp_path, site):
    small, large = "https://city.example.org/wystawa-mala.jpg", "https://museum.example.org/wystawa.jpg"
    site[small] = jpeg(artwork(5).crop((0, 0, 990, 648)), (240, 157))
    site[large] = jpeg(artwork(6).crop((0, 0, 990, 557)), (1024, 576))
    e = event("Stała wystawa", small, [large])
    mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert (e.image, e.images) == (mine(large), [mine(small)])


def test_a_large_cover_keeps_its_place_before_a_programme(tmp_path, site):
    cover, programme = "https://venue.example.org/cover.jpg", "https://venue.example.org/program.jpg"
    site[cover] = jpeg(artwork(7).crop((0, 0, 990, 547)), (1738, 960))
    site[programme] = jpeg(artwork(8), (1000, 1414))
    e = event("Koncert", cover, [programme])
    mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert e.image == mine(cover)


def test_a_sources_stock_picture_is_no_events_main_picture_while_it_has_another(tmp_path, site):
    stock, own = "https://school.example.org/uploads/3.webp", "https://school.example.org/kurs-e.jpg"
    site[stock] = jpeg(artwork(9).crop((0, 0, 990, 660)), (1400, 933))
    site[own] = jpeg(artwork(10), (700, 990))
    courses = [event(t, stock, source="school", day=i + 1)
               for i, t in enumerate(["Kurs A", "Kurs B", "Kurs C", "Kurs D"])]
    courses.append(event("Kurs E", stock, [own], source="school", day=9))
    mirror.mirror_pictures(courses, {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert (courses[-1].image, courses[-1].images) == (mine(own), [mine(stock)])
    assert courses[0].image == mine(stock)  # nothing else: it stays


def test_one_plays_performances_sharing_a_picture_is_no_stock():
    shows = [event("Zimowa Opowieść", "https://theatre.example.org/a.jpg", day=d) for d in range(1, 6)]
    assert mirror.stock_pictures(shows) == set()
    assert mirror.stock_pictures(shows[:1] + [event(t, "https://theatre.example.org/a.jpg", day=2)
                                              for t in ("Wiosenna Burza", "Letnia Noc", "Jesienny Walc")]) == {"https://theatre.example.org/a.jpg"}


def test_a_sites_placeholder_is_not_a_picture():
    for url in ("https://church.example.org/static/placeholder.webp", "https://shop.example.org/img/not-found.png",
                "https://x.example.org/no-image.png", "https://x.example.org/default.jpg"):
        assert named_placeholder(url) and logo_like(url, declared=True)
    assert not named_placeholder("https://x.example.org/casino_photo.jpg")
    assert not named_placeholder("https://evenea.example.org/file/event/380818/logo/logo2_380818.png")
    e = event("Spotkanie")
    e.listing_image = "https://church.example.org/static/placeholder.webp"
    tidy_gallery(e)
    assert e.image is None


def test_a_placeholder_gives_way_to_a_real_picture(tmp_path, site):
    placeholder, poster = "https://church.example.org/static/placeholder.webp", "https://church.example.org/plakat.jpg"
    site[placeholder] = jpeg(artwork(11).crop((0, 0, 990, 565)), (1200, 685))
    site[poster] = jpeg(artwork(12), (700, 990))
    e = event("Kolędowanie", placeholder, [poster])
    mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert e.image == mine(poster)


# --- sizes and thumbnails' addresses ---

def test_a_copy_made_before_sizes_were_recorded_is_measured(tmp_path, site):
    url = "https://city.example.org/wp-content/uploads/2019/02/wystawa-mala.jpg"
    site[url] = jpeg(artwork(), (240, 157))
    e = event("Wystawa", url)
    mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    index_path = tmp_path / "cache" / "img" / "index.json"
    index = json.loads(index_path.read_text())
    del index["urls"][url]["size"]
    index_path.write_text(json.dumps(index))
    mirror.mirror_pictures([event("Wystawa", url)], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert json.loads(index_path.read_text())["urls"][url]["size"] == [240, 157]


def test_thumbnails_addresses_lead_to_the_upload():
    assert mirror.unsized("https://venue.example.org/media/cache/widen_768/media/event/79/ab12.jpg") \
        == "https://venue.example.org/media/event/79/ab12.jpg"
    assert mirror.unsized("https://venue.example.org/media/cache/resolve/thumb_200/uploads/x.png") \
        == "https://venue.example.org/uploads/x.png"
    card = ("https://scontent-waw2-1.xx.fbcdn.net/v/t39.30808-6/1_2_n.jpg?stp=c229.0.1590.1096a_dst-jpg_tt6"
            "&cstp=mx1590x1096&ctp=s173x172&_nc_cat=102&oh=00_A&oe=6B2EC175")
    assert mirror.unsized(card) == ("https://scontent-waw2-1.xx.fbcdn.net/v/t39.30808-6/1_2_n.jpg?stp=c229.0.1590.1096a"
                                    "_dst-jpg_tt6&cstp=mx1590x1096&_nc_cat=102&oh=00_A&oe=6B2EC175")
    assert mirror.unsized("https://x.example.org/media/plakat.jpg?ctp=s1") is None  # not Facebook's


def test_a_facebook_card_is_copied_at_its_largest(tmp_path, site):
    card = "https://scontent.xx.fbcdn.net/v/1_n.jpg?stp=dst-jpg_tt6&cstp=mx1590x1096&ctp=s173x172&oh=1"
    site[card] = jpeg(artwork(), (173, 119))
    site[mirror.unsized(card)] = jpeg(artwork(), (1590, 1096))
    e = event("Koncert", card)
    mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    with Image.open(tmp_path / "out" / "img" / mirror.file_name(card)) as im:
        assert im.size == (1400, 965)


def test_a_failed_second_try_at_the_original_keeps_the_copy(tmp_path, site):
    card = "https://scontent.xx.fbcdn.net/v/1_n.jpg?stp=dst-jpg_tt6&ctp=s173x172&oh=1"
    site[card] = jpeg(artwork(), (173, 119))
    name = mirror.file_name(card)
    store = tmp_path / "cache" / "img"
    store.mkdir(parents=True)
    (store / name).write_bytes(mirror.encode(site[card]))
    (store / "index.json").write_text(json.dumps({"urls": {card: {"f": name, "t": time.time()}}}))  # before the rule
    del site[card]  # its address has expired since
    e = event("Koncert", card)
    mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert e.image == mine(card)
    assert json.loads((store / "index.json").read_text())["urls"][card]["f"] == name


def test_a_listings_cropped_card_is_replaced_by_its_pages_picture(tmp_path, monkeypatch):
    page = "https://pilgrimages.example.org/trip/12"
    card = "https://pilgrimages.example.org/storage/app/uploads/public/thumb_1234_450_300_0_0_crop.png"
    whole = "https://pilgrimages.example.org/storage/app/uploads/public/thumb_1234_800_0_0_0_auto.png"
    (tmp_path / "images.json").write_text(json.dumps({page: {
        "i": whole, "t": time.time() - 3600, "k": [], "pv": 99, "pl": 99, "hv": 99, "h": [], "x": [],
        "n": "Pielgrzymka"}}))
    monkeypatch.setattr(images.http, "gone", lambda url: False)
    e = Event("Pielgrzymka", datetime.now(TZ) + timedelta(days=30),
              SourceRef("pilgrimages", "Trips", page), image=card, tickets="https://x.example.org/t",
              price="3000 zł", location_name="Sanktuarium")
    images.enrich_images([e], tmp_path, set())
    assert e.image == whole


# --- a play's page gives its poster to every performance ---

def test_a_page_linked_by_every_performance_of_one_play_gives_each_its_poster(tmp_path, monkeypatch):
    page = "https://theatre.example.org/spektakle/play-a/"
    banner = "https://theatre.example.org/wp-content/uploads/WWW-PLAY-A.jpg"
    poster = "https://theatre.example.org/wp-content/uploads/PLAKAT-A-717x1024.jpg"
    (tmp_path / "images.json").write_text(json.dumps({page: {
        "i": banner, "t": time.time() - 3600, "k": [], "pv": 99, "pl": 99, "hv": 99, "h": ["19:00"], "x": [poster],
        "pr": "60 zł", "n": "Zimowa Opowieść"}}))
    monkeypatch.setattr(images.http, "gone", lambda url: False)
    start = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=5)
    shows = [Event("Zimowa Opowieść", start + timedelta(days=d, hours=18 if d else 0), SourceRef("theatre", "Teatr", page),
                   image=banner, tickets="https://x.example.org/t", location_name="Teatr", all_day=not d)
             for d in range(3)]
    images.enrich_images(shows, tmp_path, set())
    assert all(s.images == [poster] for s in shows)
    assert shows[0].all_day and shows[0].price is None  # the page's hour and price are not each performance's
    other = Event("Wiosenna Burza", start, SourceRef("theatre", "Teatr", page), image=banner, tickets="https://x.example.org/t",
                  location_name="Teatr")
    mixed = [Event("Zimowa Opowieść", start, SourceRef("theatre", "Teatr", page), image=banner,
                   tickets="https://x.example.org/t", location_name="Teatr"), other]
    images.enrich_images(mixed, tmp_path, set())
    assert mixed[0].images == []  # a page two titles link is a programme, not this event's


# --- pictures on a site only the proxy reaches ---

def test_a_picture_on_a_proxied_site_is_copied_from_the_proxys_copy(tmp_path, monkeypatch):
    url = "https://portal.example.org/static/files/gallery/5/123.webp"
    asked: list[str] = []
    monkeypatch.setattr(mirror.http, "_on_proxied_host", lambda u: "portal.example.org" in u)

    def from_proxy(u, render=True):
        asked.append(u)
        return httpx.Response(200, content=jpeg(artwork(), (840, 452)), request=httpx.Request("GET", u))

    monkeypatch.setattr(mirror.http, "from_proxy", from_proxy)
    monkeypatch.setattr(mirror.http, "client", lambda: pytest.fail("fetched directly"))
    monkeypatch.setattr(mirror.http, "get", lambda u, **kw: (_ for _ in ()).throw(httpx.HTTPError("404")))
    e = event("Kolędowanie", url)
    stats = mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert e.image == mine(url) and stats["pictures_copied"] == 1 and asked == [url]


def test_a_failed_picture_on_a_proxied_site_is_tried_again_once_the_proxy_has_it(tmp_path, monkeypatch, site):
    url = "https://portal.example.org/static/files/x.webp"
    store = tmp_path / "cache" / "img"
    store.mkdir(parents=True)
    (store / "index.json").write_text(json.dumps({"urls": {url: {"f": None, "t": time.time() - 60}}}))
    monkeypatch.setattr(mirror.http, "_on_proxied_host", lambda u: True)
    wanted: list[str] = []
    monkeypatch.setattr(mirror.http, "want", lambda u, **kw: wanted.append(u))
    monkeypatch.setattr(mirror.http, "proxy_has", lambda u: False)
    mirror.mirror_pictures([event("Kolędowanie", url)], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert wanted == [url]  # kept on the proxy's list, not retried before its copy comes
    monkeypatch.setattr(mirror.http, "proxy_has", lambda u: True)
    site[url] = jpeg(artwork(), (840, 452))
    e = event("Kolędowanie", url)
    mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert e.image == mine(url)


# --- a Facebook post's photos ---

def test_a_posts_event_keeps_the_posts_other_photos():
    post = {"photos": [("https://fb.example.org/plakat.jpg", ""), ("https://fb.example.org/program.jpg", "")]}
    assert _more_photos(post, [{}], "https://fb.example.org/plakat.jpg") == ["https://fb.example.org/program.jpg"]
    # A timetable on five weekly pages for twenty classes: every class gets all the pages
    pages = {"photos": [(f"https://fb.example.org/week{i}.jpg", "") for i in range(5)]}
    assert len(_more_photos(pages, [{}] * 20, "https://fb.example.org/week2.jpg")) == 4
    # Five posters of five concerts: each concert its own only
    posters = {"photos": [(f"https://fb.example.org/concert{i}.jpg", "") for i in range(5)]}
    assert _more_photos(posters, [{}] * 5, "https://fb.example.org/concert0.jpg") == []
