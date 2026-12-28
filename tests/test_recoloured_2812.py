"""One poster in two colours (28.12.2026): a print file turned into a web picture by two programs came out in two
greens, and "Mościce kolędują" showed it twice. A poster of the same series with another hour stays a second picture."""

import io
from datetime import datetime

import pytest
from PIL import Image, ImageDraw, ImageFont

from tarnow_events import mirror
from tarnow_events.models import TZ, Event, SourceRef

BASE = "https://tarnow-wydarzenia.pl"
VIVID = ((0, 72, 40), (228, 30, 37), (255, 214, 120))
DULL = ((42, 77, 46), (196, 36, 42), (238, 208, 125))


def poster(colours, hour="18:00", size=(990, 1400)) -> io.BytesIO:
    ground, bar, name = colours
    im = Image.new("RGB", (990, 1400), ground)
    d = ImageDraw.Draw(im)
    for i in range(11):
        d.ellipse((40 + i * 82, 180, 110 + i * 82, 520), fill=bar if i % 2 else name)
    d.text((495, 800), "MOŚCICE", font=ImageFont.load_default(170), fill="white", anchor="mm")
    d.text((495, 960), "KOLĘDUJĄ", font=ImageFont.load_default(170), fill="white", anchor="mm")
    d.rectangle((70, 1118, 922, 1202), fill=bar)
    d.text((495, 1160), f"WTOREK, 29.12.2026 | GODZ. {hour}", font=ImageFont.load_default(46), fill="white", anchor="mm")
    d.rectangle((0, 1306, 990, 1400), fill="white")
    out = io.BytesIO()
    im.resize(size, Image.Resampling.LANCZOS).save(out, "JPEG", quality=88)
    return out


def test_one_poster_in_two_colours_is_the_same_picture():
    a, b = mirror._Look(poster(VIVID)), mirror._Look(poster(DULL))
    diff = mirror.ImageChops.difference(a.areas, b.areas).resize((32, 32), Image.Resampling.BOX)
    assert max(diff.tobytes()) > mirror.SAME_AREA_DIFF  # the plain comparison calls them two
    assert a.same(b) and b.same(a)


def test_a_smaller_copy_in_other_colours_is_the_same_picture():
    a, b = mirror._Look(poster(VIVID)), mirror._Look(poster(DULL, size=(700, 990)))
    assert a.same(b) and b.same(a)


@pytest.mark.parametrize("size", [(990, 1400), (600, 849)])
@pytest.mark.parametrize("hour", ["19:00", "16:00", "18:30"])
def test_another_hour_in_other_colours_is_another_poster(hour, size):
    a, b = mirror._Look(poster(VIVID)), mirror._Look(poster(DULL, hour, size))
    assert not a.same(b) and not b.same(a)


def test_copies_too_small_to_show_a_changed_digit_are_left_alone():
    a, b = mirror._Look(poster(VIVID)), mirror._Look(poster(DULL, size=(300, 424)))
    assert not a.recoloured(b)


def test_the_event_shows_the_poster_once(tmp_path, monkeypatch):
    first, second = "https://venue.example.org/plakat.jpg", "https://city.example.org/koledy.jpg"
    pics = {first: poster(VIVID).getvalue(), second: poster(DULL).getvalue()}
    monkeypatch.setattr(mirror, "_download", pics.__getitem__)
    e = Event("Mościce kolędują", datetime(2026, 12, 29, 18, tzinfo=TZ),
              SourceRef("venue", "venue", "https://venue.example.org/1"), image=first, images=[second])
    e.uid = "koledy"
    stats = mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert (e.image, e.images, stats["pictures_same"]) == (f"{BASE}/img/{mirror.file_name(first)}", [], 1)
