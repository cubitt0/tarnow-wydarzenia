"""Why descriptions were short (audit 21.12.2026, part 4b): details in a linked PDF or sign-up form, a page two courses
share, a course page a listing does not link, a trip's departure among several hours."""

import json
from datetime import datetime, timedelta
from types import SimpleNamespace

from tarnow_events import documents, images
from tarnow_events.config import SourceConfig
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.sources import articles
from tarnow_events.sources.base import Source, document_links
from tarnow_events.timeinfer import departure_time

NOW = datetime.now(TZ)


def pdf(lines: list[str]) -> bytes:
    """A one-page PDF with these lines of text (Latin-1)."""
    ops = "BT /F1 11 Tf 14 TL 50 780 Td " + " ".join(f"({line}) Tj T*" for line in lines) + " ET"
    stream = ops.encode("latin-1")
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> "
               b"/Contents 5 0 R >>",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
               b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return out


OFFER = pdf(["OFERTA SZKOLENIOWA", "KURS PIERWSZEJ POMOCY", "Czas trwania 1 dzien - 7 godzin lekcyjnych",
             "Cena 150 PLN od osoby", "CEL KURSU", "Kurs przygotowuje uczestnikow do udzielania pierwszej pomocy w",
             "sytuacjach zagrozenia zdrowia lub zycia."])


def form_page(title: str, description: str, questions: list) -> str:
    data = [None, [description, questions, None, None, None, None, None, None, title], "/forms", title]
    return (f'<html><head><meta property="og:image" content="https://lh3.example/form-preview.png"></head><body>'
            f'<script>var FB_PUBLIC_LOAD_DATA_ = {json.dumps(data, ensure_ascii=False)};</script>'
            f'<div>Ta treść nie została utworzona ani zatwierdzona przez Google.</div></body></html>')


FORM = form_page(
    "Warsztaty: Elektroterapia w stanach nagłych",
    "Warsztaty dla ratowników.\nGodziny: 08:00–16:00\nMiejsce: sala szkoleniowa, al. Przykładowa 2\n"
    "Koszt udziału: 300 zł\nProgram: kardiowersja, stymulacja, defibrylacja.",
    [[1, "Imię", None, 0, [[11, None, 0]]],
     [2, "TERMIN", None, 2, [[12, [["15 stycznia 2027", None], ["16 stycznia 2027", None]], 0]]],
     [3, "Faktura", None, 2, [[13, [["TAK", None], ["NIE", None]], 0]]],
     [4, "Informacje", "Zabierz wygodny strój.", 6]])
FORM_URL = "https://docs.google.com/forms/d/e/1FAIpQ-example/viewform"


def test_a_sign_up_form_is_read_for_its_title_description_and_choices():
    heading, text = documents.form_text(FORM)
    assert heading == "Warsztaty: Elektroterapia w stanach nagłych"
    assert "08:00–16:00" in text and "300 zł" in text and "TERMIN: 15 stycznia 2027; 16 stycznia 2027" in text
    assert "Imię" not in text and "Faktura" not in text and "Zabierz wygodny strój." in text
    assert "Google" not in text  # never its footer
    assert documents.form_text("<html>closed</html>") is None


def test_a_pdf_is_read_as_its_text():
    heading, text = documents.pdf_text(OFFER)
    assert heading == "" and "7 godzin lekcyjnych" in text and "Cena 150 PLN od osoby" in text
    assert "w sytuacjach zagrozenia" in text  # a line the layout wrapped joins the one before it
    assert documents.price(text) == "150 PLN od osoby"  # a table's line, no colon
    assert documents.pdf_text(b"<html>not a pdf</html>") is None


def _ev(title, url, text, source="school", day=5, cats=None):
    e = Event(title=title, start=(NOW + timedelta(days=day)).replace(hour=0, minute=0, second=0, microsecond=0),
              all_day=True, town="Tarnów", source=SourceRef(source, "Szkoła", url), description=text)
    e.source_texts = [(source, "Szkoła", text)]
    e.tickets, e.price = "https://x.example/t", None
    if cats:
        e.categories = cats
    return e


def fake_get(pages: dict):
    def get(url, **kw):
        body = pages[url]
        if isinstance(body, bytes):
            return SimpleNamespace(text=body.decode("latin-1"), content=body, headers={"content-type": "application/pdf"})
        return SimpleNamespace(text=body, content=body.encode(), headers={"content-type": "text/html"})
    return get


def test_an_event_whose_link_is_its_sign_up_form_gets_its_text_and_hours_never_its_screenshot(tmp_path, monkeypatch):
    # Read before as a page: Google's footer as the text, the form's preview as the picture
    (tmp_path / "images.json").write_text(json.dumps({FORM_URL: {
        "i": "https://lh3.example/form-preview.png", "t": NOW.timestamp(), "k": [], "pv": 99, "pl": 99, "hv": 99,
        "d": "Ta treść nie została utworzona ani zatwierdzona przez Google.", "dv": images.TEXT_VERSION, "h": [],
        "x": [], "n": "Warsztaty: Elektroterapia w stanach nagłych"}}))
    monkeypatch.setattr(images.http, "get", fake_get({FORM_URL: FORM}))
    monkeypatch.setattr(images.http, "gone", lambda url: False)
    e = _ev("Warsztaty: Elektroterapia w stanach nagłych", FORM_URL, "Warsztaty 15.01.")
    images.enrich_images([e], tmp_path, set(), full_text={"school": "auto"})
    assert e.image is None and not e.images
    assert "Koszt udziału: 300 zł" in e.description and "Google" not in e.description
    assert not e.all_day and f"{e.start:%H:%M}" == "08:00" and f"{e.end:%H:%M}" == "16:00"
    assert e.price == "300 zł"


def test_an_event_whose_link_is_a_pdf_gets_its_text_and_price(tmp_path, monkeypatch):
    url = "https://school.example/media/oferta-kurs.pdf"
    monkeypatch.setattr(images.http, "get", fake_get({url: OFFER}))
    monkeypatch.setattr(images.http, "gone", lambda url: False)
    e = _ev("Pierwsza pomoc BLS + AED", url, "Kurs pierwszej pomocy 04.01.")
    images.enrich_images([e], tmp_path, set(), full_text={"school": "auto"})
    assert "7 godzin lekcyjnych" in e.description and e.price == "150 PLN od osoby"
    assert e.image is None


ARTICLE_URL = "https://group.example/projekty/harmonogram-zajec-swietlica"
ARTICLE = ("<html><head><title>Harmonogram zajęć w świetlicy</title></head><body><article>"
           "<p>Zapraszamy dzieci na zajęcia w świetlicy w ramach projektu wsparcia lokalnej społeczności wiejskiej.</p>"
           '<p>Szczegółowy harmonogram: <a href="/files/08.06_Szczegolowy_harmonogram_wsparcia.pdf">'
           "08.06_Szczegolowy_harmonogram_wsparcia.pdf</a></p><p>Kontakt: <a href=\"/files/regulamin.pdf\">Regulamin "
           "projektu</a></p></article></body></html>")
TIMETABLE = pdf(["21.12.2026 godz. 15:00-18:00", "Miejsce: Szkola Podstawowa, Przykladowo 529"])


def test_a_pdf_the_page_links_for_its_details_joins_the_page_s_text(tmp_path, monkeypatch):
    doc = "https://group.example/files/08.06_Szczegolowy_harmonogram_wsparcia.pdf"
    asked = []
    pages = {ARTICLE_URL: ARTICLE, doc: TIMETABLE}
    monkeypatch.setattr(images.http, "get", lambda url, **kw: asked.append(url) or fake_get(pages)(url))
    monkeypatch.setattr(images.http, "gone", lambda url: False)
    e = _ev("Zajęcia w świetlicy", ARTICLE_URL, "Zajęcia w świetlicy.", source="group")
    stats = images.enrich_images([e], tmp_path, set(), full_text={"group": "auto"})
    assert [r.url for r in e.all_sources()] == [ARTICLE_URL, doc] and e.sources[1].source_name == "Szczegóły (PDF)"
    assert "Zapraszamy dzieci" in e.description and "Szkola Podstawowa, Przykladowo 529" in e.description
    assert stats["documents_read"] == 1 and "https://group.example/files/regulamin.pdf" not in asked  # not the rules
    # The next build: both from the cache, nothing read again
    asked.clear()
    again = _ev("Zajęcia w świetlicy", ARTICLE_URL, "Zajęcia w świetlicy.", source="group")
    images.enrich_images([again], tmp_path, set(), full_text={"group": "auto"})
    assert asked == [] and "Przykladowo 529" in again.description


def test_document_links_are_the_details_and_sign_up_forms_not_rules_or_consents():
    text = ("Szczegółowy program [w pliku](https://a.example/program.pdf). Zapisy: [formularz](https://forms.gle/abc). "
            "Szczegóły w [regulaminie](https://a.example/regulamin-konkursu.pdf). [Zgoda RODO](https://a.example/x.pdf)."
            " Więcej informacji [na stronie](https://a.example/strona).")
    assert document_links(text, "https://a.example/") == ["https://a.example/program.pdf", "https://forms.gle/abc"]


def test_an_article_read_for_the_ai_has_the_documents_it_links(tmp_path, monkeypatch):
    doc = "https://group.example/files/08.06_Szczegolowy_harmonogram_wsparcia.pdf"
    monkeypatch.setattr(articles.http, "get", fake_get({ARTICLE_URL: ARTICLE, doc: TIMETABLE}))
    got = articles.read_articles("group", {}, [ARTICLE_URL], tmp_path)[ARTICLE_URL]
    assert got.index("Zapraszamy dzieci") < got.index("[Szczegóły (PDF)]") < got.index("15:00-18:00")


def test_a_page_whose_heading_names_both_courses_that_link_it_is_their_text(tmp_path, monkeypatch):
    offer = "https://dance.example/oferta/lady-styling/"
    text = ("Zajęcia, na których poprawisz pracę ciała, rąk i bioder, nabierzesz pewności siebie na parkiecie. "
            "Salsa i bachata w kobiecym wydaniu, dla pań na każdym poziomie, zapisy przez formularz na stronie. ") * 3
    (tmp_path / "images.json").write_text(json.dumps({offer: {
        "i": None, "t": NOW.timestamp(), "k": [], "pv": 99, "pl": 99, "hv": 99, "n": "LADY STYLING SALSA/BACHATA",
        "d": text, "dv": images.TEXT_VERSION, "h": [], "x": []}}))
    monkeypatch.setattr(images.http, "gone", lambda url: False)
    spec = {"dance": {"selector": "auto", "keep": True}}
    bachata = _ev("Lady Styling Bachata od podstaw", offer, "Start 11 stycznia, godz. 19:30.", source="dance")
    salsa = _ev("Lady Styling Salsa", offer, "Start 13 stycznia, godz. 19:30.", source="dance")
    images.enrich_images([bachata, salsa], tmp_path, set(), full_text=spec)
    assert bachata.description.startswith("Start 11 stycznia") and "Salsa i bachata" in bachata.description
    assert "Salsa i bachata" in salsa.description
    # A series' name over its days still names none of them: the day's text stays, the page goes to the AI
    assert not images.names_each({"mikolajkowa fabryka elfow - pierniczki", "mikolajkowa fabryka elfow - czapki"},
                                 "Mikołajkowa Fabryka Elfów")


def test_event_pages_give_a_listing_row_without_a_link_its_course_page():
    cfg = SourceConfig(id="dance", name="Szkoła tańca", type="html_ai", url="https://dance.example/",
                       options={"event_pages": {r"doros|weekendow|niedzieln": "https://dance.example/grupowe.html",
                                                r"studni|młodzie": "https://dance.example/mlodziez.html"}})
    src = Source(cfg, SimpleNamespace())
    e = src.make_event(title="Kurs tańca dla dorosłych - weekendowy", start="2027-01-09", url="https://dance.example/")
    assert [r.url for r in e.all_sources()] == ["https://dance.example/", "https://dance.example/grupowe.html"]
    assert e.sources[1].source_name == "Szczegóły (dance.example)"
    assert len(src.make_event(title="Kurs dla singli", start="2027-01-09", url="https://dance.example/").all_sources()) == 1


PROGRAMME = ("Godz. 07:30. Wyjazd z Tarnowa z parkingu przy dworcu. Godz. 10:00 przyjazd do Katowic, zwiedzanie. "
             "Godz. 15:30 wyjazd w drogę powrotną. Około godz. 17:30 powrót do Tarnowa.")


def test_a_trip_starts_at_the_hour_it_leaves():
    assert departure_time(PROGRAMME) == "07:30"
    assert departure_time("Zbiórka uczestników o godz. 6.30 na parkingu, powrót ok. 20:00.") == "06:30"
    assert departure_time("Wyjazd w drogę powrotną o 15:30.") is None
    assert departure_time("Koncert o godz. 18:00, wejście od 17:00.") is None


def test_a_trip_page_with_several_hours_gives_the_departure(tmp_path, monkeypatch):
    page = "https://club.example/wycieczki/katowice/"
    (tmp_path / "images.json").write_text(json.dumps({page: {
        "i": None, "t": NOW.timestamp(), "k": [], "pv": 99, "pl": 99, "hv": 99, "n": "Katowice i Nikiszowiec",
        "d": PROGRAMME, "dv": images.TEXT_VERSION, "h": ["07:30", "10:00", "15:30", "17:30"], "x": []}}))
    monkeypatch.setattr(images.http, "gone", lambda url: False)
    trip = _ev("Katowice i Nikiszowiec", page, "Wycieczka do Katowic.", source="club", cats=["wycieczki"])
    talk = _ev("Katowice i Nikiszowiec", page, "Spotkanie.", source="club", cats=["spotkania"])
    images.enrich_images([trip], tmp_path, set(), full_text={"club": ".bn-text"})
    images.enrich_images([talk], tmp_path, set(), full_text={"club": ".bn-text"})
    assert not trip.all_day and f"{trip.start:%H:%M}" == "07:30" and trip.end is None
    assert talk.all_day  # not a trip: several hours tell nothing
