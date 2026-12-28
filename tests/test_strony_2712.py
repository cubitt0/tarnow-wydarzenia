"""An investor's address: a lookup that failed is not "has no website"."""
import pytest

from tarnow_events import strony as S

NAME = "DINO POLSKA S.A."


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(S, "check_site", lambda url, name: (0, ""))
    monkeypatch.setattr(S, "wikidata", lambda name: "")
    monkeypatch.setattr(S, "there", lambda url: "")


def test_none_only_when_everybody_answered(quiet):
    assert S.find_site(NAME) == ""


def test_wikidata_that_did_not_answer_leaves_it_open(quiet, monkeypatch):
    def down(name):
        raise S.Unsure("wikidata: 429")
    monkeypatch.setattr(S, "wikidata", down)
    with pytest.raises(S.Unsure):
        S.find_site(NAME)
    monkeypatch.setattr(S, "check_site", lambda url, name: (2, "https://dino.example/"))
    assert S.find_site(NAME) == "https://dino.example/"  # found another way


def test_a_known_address_that_did_not_answer_leaves_it_open(quiet, monkeypatch):
    monkeypatch.setattr(S, "wikidata", lambda name: "https://marketdino.pl/")
    with pytest.raises(S.Unsure):
        S.find_site(NAME)
    with pytest.raises(S.Unsure):
        S.find_site("Abc", "https://abc.example/")


LOGO = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200"><rect width="200" height="200" fill="#fff"/><path fill="#a22" d="M20 20h80v160H20z"/></svg>'


def test_an_icon_that_is_only_a_drawing(monkeypatch):
    pytest.importorskip("resvg_py")
    monkeypatch.setattr(S, "_open", lambda url: ("https://x.pl/", "", '<link rel="icon" href="/logo.svg" sizes="32x32">'))
    asked = []

    def read(url):
        asked.append(url)
        if not url.endswith(".svg"):
            raise OSError("404")
        return url, LOGO, "utf-8"
    monkeypatch.setattr(S.inwestor, "read", read)
    assert S.icon("https://x.pl/")[:4] == b"\x89PNG" and asked == ["https://x.pl/logo.svg"]


def test_a_drawing_that_names_other_files_is_left_alone():
    assert S.small_png(LOGO.replace(b"<path", b'<image href="/etc/hostname"/><path')) is None
    assert S.small_png(LOGO.replace(b"#a22", b"url(file:///etc/hostname)")) is None


def test_a_white_logo_gets_a_dark_tile():
    import io
    im = S.Image.new("RGBA", (64, 64))
    im.paste((255, 255, 255, 255), (10, 10, 40, 54))
    im.putpixel((12, 12), (250, 250, 250, 255))
    raw = io.BytesIO()
    im.save(raw, "PNG")
    got = S.Image.open(io.BytesIO(S.small_png(raw.getvalue())))
    assert got.getpixel((1, 1)) == (28, 27, 26, 255) and min(got.getpixel((48, 48))[:3]) > 225
