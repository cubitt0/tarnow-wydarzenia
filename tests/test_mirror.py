import base64
import io
import json
from datetime import datetime, timedelta

import httpx
import pytest
from PIL import Image

from tarnow_events import mirror
from tarnow_events.models import TZ, Event, SourceRef

BASE = "https://tarnow-wydarzenia.pl"


def jpeg(w=3000, h=4000, color=(200, 30, 30)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (w, h), color).save(out, "JPEG")
    return out.getvalue()


def noisy_jpeg(w, h) -> bytes:
    """A photo-like picture: unlike a flat colour, it does not compress to a few hundred bytes."""
    out = io.BytesIO()
    Image.effect_noise((w, h), 60).convert("RGB").save(out, "JPEG")
    return out.getvalue()


def event(image=None, images=()) -> Event:
    e = Event("Koncert", datetime(2026, 12, 10, 19, tzinfo=TZ), SourceRef("a", "A", "https://a.pl/1"),
              image=image, images=list(images))
    e.uid = "u1"
    return e


@pytest.fixture
def site(monkeypatch):
    """Organisers' pictures by URL; every download is recorded. Our own site serves `ours`."""
    pics: dict[str, bytes] = {}
    ours: dict[str, bytes] = {}
    calls: list[str] = []

    def download(url):
        calls.append(url)
        if url not in pics:
            raise httpx.HTTPError("404")
        return pics[url]

    def get(url, **kw):
        calls.append(url)
        if url not in ours:
            raise httpx.HTTPError("404")
        return httpx.Response(200, content=ours[url])

    monkeypatch.setattr(mirror, "_download", download)
    monkeypatch.setattr(mirror.http, "get", get)
    return pics, ours, calls


def test_encode_shrinks_to_webp():
    data = mirror.encode(jpeg())
    with Image.open(io.BytesIO(data)) as im:
        assert im.format == "WEBP" and max(im.size) == mirror.MAX_SIDE and im.size[0] < im.size[1]
    assert len(data) < 100_000


def test_encode_takes_the_picture_out_of_an_svg_poster():
    svg = (b'<svg xmlns="http://www.w3.org/2000/svg"><image href="data:image/jpeg;base64,'
           + base64.encodebytes(jpeg(600, 800)) + b'"/></svg>')
    with Image.open(io.BytesIO(mirror.encode(svg))) as im:
        assert im.size == (600, 800)
    with pytest.raises(ValueError):
        mirror.encode(b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0"/></svg>')
    with pytest.raises(Exception):
        mirror.encode(b"<!doctype html><p>Not found</p>")


def test_encode_reads_base64_broken_with_xml_newline_entities():
    """Inkscape writes long base64 lines as "...AAAE&#10;..." (the library's wtz.svg, sp8.svg): the
    entities are line breaks, not the end of the picture."""
    png = io.BytesIO()
    Image.new("RGB", (600, 600), (20, 120, 200)).save(png, "PNG")
    b64 = base64.b64encode(png.getvalue())
    wrapped = b"&#10;".join(b64[i:i + 76] for i in range(0, len(b64), 76))
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><image xlink:href="data:image/png;base64,' + wrapped + b'"/></svg>'
    with Image.open(io.BytesIO(mirror.encode(svg))) as im:
        assert im.size == (600, 600)


def test_pictures_are_copied_once_and_served_from_our_site(tmp_path, site):
    pics, _, calls = site
    poster, extra = "https://teatr.pl/plakat.jpg", "https://teatr.pl/program.jpg"
    pics[poster], pics[extra] = jpeg(), jpeg(800, 600)
    archived_poster = "https://bwa.pl/wystawa.png"
    pics[archived_poster] = jpeg(500, 500)
    e = event(poster, [extra])
    arch = {"old": {"event": {"title": "Wystawa", "image": archived_poster, "images": []}, "path": "wydarzenie/x/"}}

    stats = mirror.mirror_pictures([e], arch, tmp_path / "out", tmp_path / "cache", BASE)
    assert e.image == f"{BASE}/img/{mirror.file_name(poster)}"
    assert e.images == [f"{BASE}/img/{mirror.file_name(extra)}"]
    assert arch["old"]["event"]["image"] == f"{BASE}/img/{mirror.file_name(archived_poster)}"
    assert sorted(p.name for p in (tmp_path / "out" / "img").iterdir()) == sorted(
        mirror.file_name(u) for u in (poster, extra, archived_poster))
    assert stats["pictures_copied"] == 3 and stats["pictures_remote"] == 0
    # The first build had no index, so it looked on our site first; the organisers were asked once each.
    assert sorted(u for u in calls if not u.startswith(BASE)) == sorted([poster, extra, archived_poster])

    # Next build: the same events from the sources, the archive as saved. Nothing is downloaded again.
    calls.clear()
    e2 = event(poster, [extra])
    stats = mirror.mirror_pictures([e2], arch, tmp_path / "out2", tmp_path / "cache", BASE)
    assert calls == [] and e2.image == e.image and stats["pictures_published"] == 3


def test_a_picture_that_cannot_be_downloaded_keeps_its_address_until_the_next_build(tmp_path, site, monkeypatch):
    pics, _, calls = site
    pics["https://ok.pl/a.jpg"] = jpeg(400, 400)
    mirror.mirror_pictures([event("https://ok.pl/a.jpg")], {}, tmp_path / "out", tmp_path / "cache", BASE)
    calls.clear()

    e = event("https://down.pl/plakat.jpg")
    stats = mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert e.image == "https://down.pl/plakat.jpg" and stats["pictures_failed"] == 1 and stats["pictures_remote"] == 1
    calls.clear()
    mirror.mirror_pictures([event("https://down.pl/plakat.jpg")], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert calls == []  # same day: not asked again
    now = mirror.time.time()
    monkeypatch.setattr(mirror.time, "time", lambda: now + mirror.RETRY_AFTER + 1)
    pics["https://down.pl/plakat.jpg"] = jpeg(400, 400)
    e = event("https://down.pl/plakat.jpg")
    mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert e.image.startswith(f"{BASE}/img/")


def test_lost_cache_takes_our_copies_back_from_our_site(tmp_path, site):
    pics, ours, calls = site
    poster = "https://teatr.pl/plakat.jpg"
    pics[poster] = jpeg(400, 400)
    e = event(poster)
    arch = {"x": {"event": {"image": f"{BASE}/img/{'a' * 20}.webp", "images": [f"{BASE}/img/{'b' * 20}.webp"]}}}
    webp = mirror.encode(jpeg(300, 300))
    ours[f"{BASE}/img/{mirror.file_name(poster)}"] = webp
    ours[f"{BASE}/img/{'a' * 20}.webp"] = webp

    stats = mirror.mirror_pictures([e], arch, tmp_path / "out", tmp_path / "cache", BASE)
    assert poster not in calls  # the organiser is not asked: our site still had it
    assert e.image == f"{BASE}/img/{mirror.file_name(poster)}"
    assert arch["x"]["event"]["image"] == f"{BASE}/img/{'a' * 20}.webp"
    assert arch["x"]["event"]["images"] == []  # ours, lost everywhere: no picture rather than a broken one
    assert stats["pictures_fetched_back"] == 1


def test_copies_nothing_uses_for_a_month_are_deleted(tmp_path, site, monkeypatch):
    pics, _, _ = site
    pics["https://a.pl/x.jpg"] = jpeg(400, 400)
    mirror.mirror_pictures([event("https://a.pl/x.jpg")], {}, tmp_path / "out", tmp_path / "cache", BASE)
    store = tmp_path / "cache" / "img"
    assert (store / mirror.file_name("https://a.pl/x.jpg")).exists()
    now = mirror.time.time()
    monkeypatch.setattr(mirror.time, "time", lambda: now + mirror.KEEP_UNUSED + 1)
    mirror.mirror_pictures([], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert not (store / mirror.file_name("https://a.pl/x.jpg")).exists()
    assert json.loads((store / "index.json").read_text()) == {"urls": {}, "used": {}, "small": {}}


def test_pages_and_feeds_show_our_copy(tmp_path, site):
    from tarnow_events.config import Settings
    from tarnow_events.pipeline import write_outputs

    pics, _, _ = site
    poster = "https://teatr.pl/plakat.jpg"
    pics[poster] = jpeg(800, 1100)
    settings = Settings(root=tmp_path, out_dir=tmp_path / "out", cache_dir=tmp_path / "cache", sources_file=tmp_path / "s.yaml",
                        gemini_api_key=None, gemini_models=[], ai_max_calls=0, ai_daily_limit=0, radius_km=50,
                        days_back=1, days_ahead=3650, public_base_url=BASE)
    e = event(poster)
    e.start = datetime(2099, 1, 1, 19, tzinfo=TZ)
    e.categories, e.lat, e.lon, e.town = ["koncerty"], 50.0125, 20.9886, "Tarnów"
    stats = write_outputs(settings, [e], [], {})
    ours = f"{BASE}/img/{mirror.file_name(poster)}"
    out = settings.out_dir
    assert stats["pictures_published"] == 1 and (out / "img" / mirror.file_name(poster)).exists()
    assert json.loads((out / "calendar.json").read_text())["events"][0]["img"] == ours
    assert ours.encode() in (out / "wszystkie.ics").read_bytes().replace(b"\r\n ", b"")
    page = next((out / "wydarzenie").rglob("index.html")).read_text(encoding="utf-8")
    assert poster not in page and f'property="og:image" content="{ours}"' in page


def test_a_poster_pasted_into_the_page_is_taken_out_of_it(tmp_path, site):
    """Pałac Młodzieży pastes posters into its feed and articles as src="data:image/jpeg;base64,…"."""
    from tarnow_events.pictures import content_images, feed_picture, same_picture

    pics, _, _ = site
    article = "https://www.pm.tarnow.pl/pracownie/1778-judo"
    poster, photo = (base64.b64encode(noisy_jpeg(w, h)).decode() for w, h in ((600, 800), (800, 600)))
    placeholder = base64.b64encode(b"GIF89a" + b"\0" * 30).decode()
    body = (f'<p><img src="data:image/gif;base64,{placeholder}"><img src="data:image/jpeg;base64,{poster}"></p>'
            f'<p><img src="data:image/jpeg;base64,{photo}"></p>')
    found = content_images(body, article)
    assert len(found) == 2 and all(u.startswith(article + "#obraz-") for u in found)  # the placeholder is left out
    assert not same_picture(*found)
    assert feed_picture({"summary": body}, article) == found[0]

    pics[article] = f"<!doctype html><html><body>{body}</body></html>".encode()
    e = event(found[0], [found[1]])
    stats = mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert stats["pictures_copied"] == 2
    assert e.image == f"{BASE}/img/{mirror.file_name(found[0])}"
    with Image.open(tmp_path / "out" / "img" / mirror.file_name(found[0])) as im:
        assert im.size == (600, 800)  # the poster, not the photo

    # A pasted picture with no copy yet has no address a browser could show: the event goes without.
    gone = event(article + "#obraz-0000000000000000")
    stats = mirror.mirror_pictures([gone], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert gone.image is None and stats["pictures_failed"] == 1


def test_a_page_whose_picture_is_pasted_in_names_it():
    from tarnow_events.images import page_image

    poster = base64.b64encode(noisy_jpeg(600, 800)).decode()
    html = f'<html><body><article><h1>Judo</h1><img src="data:image/jpeg;base64,{poster}"></article></body></html>'
    assert page_image(html, "https://www.pm.tarnow.pl/a/1778").startswith("https://www.pm.tarnow.pl/a/1778#obraz-")


def poster(w, h, date_box=(0, 0, 0)) -> bytes:
    """A poster: picture-like noise, a title band and, near the bottom, a line with the date."""
    from PIL import ImageDraw
    import random
    rnd = random.Random(7)
    im = Image.new("RGB", (990, 1400), (240, 220, 40))
    d = ImageDraw.Draw(im)
    for _ in range(60):
        x, y = rnd.randrange(990), rnd.randrange(250, 1000)
        d.ellipse((x, y, x + rnd.randrange(40, 200), y + rnd.randrange(40, 200)), fill=tuple(rnd.randrange(256) for _ in range(3)))
    d.rectangle((80, 60, 910, 200), fill=(20, 20, 20))
    d.rectangle((330, 1250, 660, 1300), fill=date_box)  # "6 grudnia 2026": the line two posters of a series differ in
    out = io.BytesIO()
    im.resize((w, h), Image.Resampling.LANCZOS).save(out, "JPEG", quality=85)
    return out.getvalue()


def test_two_sites_copies_of_one_poster_are_shown_once(tmp_path, site):
    """it.tarnow.pl and kultura.tarnow.pl each had the concert's poster under their own file name."""
    pics, _, _ = site
    a, b = "https://www.it.tarnow.pl/wp-content/uploads/TOK-2.webp", "https://kultura.tarnow.pl/wp-content/uploads/plakat-tok.jpg"
    pics[a], pics[b] = poster(700, 990), poster(1086, 1536)
    e = event(a, [b])
    stats = mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    # One picture, the sharper copy, in the poster's place; the other is not published.
    assert e.image == f"{BASE}/img/{mirror.file_name(b)}" and e.images == []
    assert [p.name for p in (tmp_path / "out" / "img").iterdir()] == [mirror.file_name(b)]
    assert stats["pictures_same"] == 1


def test_posters_of_one_series_with_another_date_both_stay(tmp_path, site):
    pics, _, _ = site
    a, b, c = "https://mbp.pl/filia-12.jpg", "https://mbp.pl/filia-8.jpg", "https://mbp.pl/program.jpg"
    pics[a], pics[b], pics[c] = poster(990, 1400), poster(990, 1400, date_box=(200, 0, 120)), noisy_jpeg(990, 1400)
    e = event(a, [b, c])
    stats = mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert len(e.images) == 2 and stats["pictures_same"] == 0


# --- the owner's form pictures (sheet.py): extra addresses, private Drive links, a size floor ---

DRIVE = "https://drive.google.com/uc?export=download&id=SECRETFILEID"


def test_an_extra_picture_is_copied_and_published(tmp_path, site):
    pics, _, _ = site
    pics["https://ok.pl/plakat.jpg"] = jpeg(1000, 1500)
    extra = {"https://ok.pl/plakat.jpg": None}
    stats = mirror.mirror_pictures([], {}, tmp_path / "out", tmp_path / "cache", BASE, extra=extra)
    name = mirror.file_name("https://ok.pl/plakat.jpg")
    assert extra == {"https://ok.pl/plakat.jpg": f"{BASE}/img/{name}"}
    assert (tmp_path / "out" / "img" / name).exists() and stats["pictures_published"] == 1


def test_a_small_extra_picture_is_rejected_and_not_downloaded_again(tmp_path, site, caplog):
    pics, _, calls = site
    pics[DRIVE] = jpeg(600, 400)
    extra = {DRIVE: None}
    caplog.set_level("INFO")
    stats = mirror.mirror_pictures([], {}, tmp_path / "out", tmp_path / "cache", BASE, extra=extra)
    assert extra == {DRIVE: None} and stats["pictures_too_small"] == 1
    assert "za mały (600×400)" in caplog.text and "SECRETFILEID" not in caplog.text
    assert not list((tmp_path / "out" / "img").iterdir())

    calls.clear()
    extra = {DRIVE: None}
    mirror.mirror_pictures([], {}, tmp_path / "out2", tmp_path / "cache", BASE, extra=extra)
    assert calls == [] and extra == {DRIVE: None}


def test_a_drive_picture_that_fails_is_left_out_and_not_logged(tmp_path, monkeypatch, caplog):
    def download(url):
        raise httpx.ConnectError(f"cannot reach {url}")
    monkeypatch.setattr(mirror, "_download", download)
    monkeypatch.setattr(mirror.http, "get", lambda url, **kw: (_ for _ in ()).throw(httpx.HTTPError("404")))
    caplog.set_level("INFO")
    e = event(DRIVE, ["https://ok.pl/b.jpg"])
    extra = {DRIVE: None}
    mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE, extra=extra)
    # The private address is gone from the event; the public one stays (now the main picture) until copied.
    assert e.image == "https://ok.pl/b.jpg" and e.images == [] and extra == {DRIVE: None}
    assert "SECRETFILEID" not in caplog.text and "drive.google.com" not in caplog.text
    assert "prywatny obraz" in caplog.text


def test_a_large_drive_picture_is_copied(tmp_path, site):
    pics, _, _ = site
    pics[DRIVE] = jpeg(1000, 1500)
    e = event(DRIVE)
    extra = {DRIVE: None}
    mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE, extra=extra)
    assert e.image == extra[DRIVE] == f"{BASE}/img/{mirror.file_name(DRIVE)}"


def test_heic_is_encoded_to_webp():
    pillow_heif = pytest.importorskip("pillow_heif", reason="pillow-heif not installed: HEIC is skipped as unreadable")
    out = io.BytesIO()
    try:
        pillow_heif.from_pillow(Image.new("RGB", (1200, 900), (10, 160, 90))).save(out, quality=80)
    except Exception as e:  # a libheif build without an encoder can still read
        pytest.skip(f"cannot write a HEIC test file: {e}")
    assert mirror.source_size(out.getvalue()) == (1200, 900)
    with Image.open(io.BytesIO(mirror.encode(out.getvalue()))) as im:
        assert im.format == "WEBP" and im.size == (1200, 900)


def test_an_events_cached_picture_is_measured_before_a_promotion_uses_it(tmp_path, site):
    """The poster an event already uses (copied by an earlier build, before sizes were recorded) pasted into a
    promotion: measured from our copy, rejected for the banner, kept for the event (review, 2026-12-09)."""
    pics, _, calls = site
    url = "https://ok.pl/maly.jpg"
    pics[url] = jpeg(600, 400)
    mirror.mirror_pictures([event(url)], {}, tmp_path / "out", tmp_path / "cache", BASE)
    index = tmp_path / "cache" / "img" / "index.json"
    data = json.loads(index.read_text())
    data["urls"][url].pop("size", None)  # as an older build wrote it
    index.write_text(json.dumps(data))
    calls.clear()
    e, extra = event(url), {url: None}
    stats = mirror.mirror_pictures([e], {}, tmp_path / "out2", tmp_path / "cache", BASE, extra=extra)
    assert calls == [] and extra == {url: None} and stats["pictures_too_small"] == 1
    assert e.image == f"{BASE}/img/{mirror.file_name(url)}"


def test_a_picture_too_small_for_the_banner_still_serves_its_event(tmp_path, site):
    pics, _, _ = site
    pics[DRIVE] = jpeg(600, 400)
    e, extra = event(DRIVE), {DRIVE: None}
    mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE, extra=extra)
    assert extra == {DRIVE: None} and e.image == f"{BASE}/img/{mirror.file_name(DRIVE)}"


def test_only_pictures_of_events_over_for_half_a_year_are_made_smaller(tmp_path, site):
    # The owner, 28.12.2026: every picture stays, those of old events smaller; a year of whole ones fills the site's 1 GB.
    pics, _, calls = site
    urls = {k: f"https://a.pl/{k}.jpg" for k in ("old", "recent", "shared", "back")}
    for i, u in enumerate(urls.values()):
        pics[u] = noisy_jpeg(1000 + i, 1400)
    now = datetime.now(TZ)

    def rec(url, days):
        return {"event": {"title": "X", "image": url, "images": [], "start": (now - timedelta(days=days)).isoformat(),
                          "end": None}, "path": "wydarzenie/x/"}

    def side(folder, key):
        with Image.open(tmp_path / folder / "img" / mirror.file_name(urls[key])) as im:
            return max(im.size)

    arch = {"a": rec(urls["old"], 200), "b": rec(urls["recent"], 170), "c": rec(urls["shared"], 300), "d": rec(urls["back"], 300)}
    stats = mirror.mirror_pictures([event(urls["shared"])], arch, tmp_path / "out", tmp_path / "cache", BASE)
    assert stats["pictures_shrunk"] == 2 and stats["pictures_published"] == 4
    assert [side("out", k) for k in ("old", "recent", "shared", "back")] == [800, 1400, 1400, 800]
    # The next build leaves them alone, a poster used again by an event of today is copied whole once more.
    index = tmp_path / "cache" / "img" / "index.json"
    kept = json.loads(index.read_text())
    kept["small"] = {n: t - 2 * 86400 for n, t in kept["small"].items()}
    index.write_text(json.dumps(kept))
    calls.clear()
    stats = mirror.mirror_pictures([event(urls["back"])], arch, tmp_path / "out2", tmp_path / "cache", BASE)
    assert calls == [urls["back"]] and side("out2", "back") == 1400 and side("out2", "old") == 800
    assert stats["pictures_shrunk"] == 1 and side("out2", "shared") == 800  # its event of today is gone: old now
