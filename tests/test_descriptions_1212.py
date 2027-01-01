"""Reported 12.12.2026: Hotel Tarnovia shown as the mall, allevents' "You may also like" trailer, prices in Facebook
texts, a library page's link to its rules lost, and short descriptions: the event page's text, short texts rewritten."""

import json
from datetime import datetime, timedelta

from tarnow_events import images, mdtext, seo
from tarnow_events.describe import clean, improve_descriptions, with_contacts
from tarnow_events.images import full_text, price_in_text
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.prices import price_parts
from tarnow_events.venues import match_venue

T = datetime(2026, 12, 15, 17, 30, tzinfo=TZ)


def ev(title, src="a", url=None, place=None, address=None, source_name=None):
    return Event(title=title, start=T, town="Tarnów", location_name=place, address=address,
                 source=SourceRef(src, source_name or src.upper(), url or f"https://{src}.pl/{title}"))


def test_hotel_tarnovia_is_not_the_mall():
    assert match_venue(ev("Salsoteka", place="Hotel Tarnovia")) is None
    assert match_venue(ev("Salsoteka", place="Hotel Tarnovia", address="ul. Kościuszki 10")) is None
    assert match_venue(ev("Fabryka Elfów", place="Galeria Tarnovia", address="ul. Krakowska 149")).key == "tarnovia"
    assert match_venue(ev("Film", place="Multikino Tarnów")).key == "tarnovia"


def test_allevents_you_may_also_like_dropped():
    html = ('<div class="event-description-html"><p>Ponad 100 wystawców z całej Polski.</p>'
            "<p>You may also like the following events from Organizacja imprez decor's:</p>"
            "<p>This Friday, 4th December, 12:00 pm, Jarmark Mikołajkowy w Chełmie in Torun</p></div>")
    assert full_text(html, ".event-description-html") == "Ponad 100 wystawców z całej Polski."


def test_price_from_a_line_of_the_text():
    salsa = "📍 Adres: Hotel Tarnovia, ul. Kościuszki 10\n🎟️ Bilet: 40 zł (jeden bilet daje wstęp na wszystkie 3 parkiety)"
    assert price_in_text(salsa) == "40 zł (jeden bilet daje wstęp na wszystkie 3 parkiety)"
    assert price_parts(price_in_text(salsa), None).amount == "40 zł"
    assert price_in_text("Zapraszamy na Premier do GiKa!\n\nWpisowe: 20 PLN (booster od gracza)\nStart: 17:30") \
        == "20 PLN (booster od gracza)"
    assert price_in_text("Bilety: w kasie teatru") is None  # no amount
    assert price_in_text("📍 Piwnica Przepraszam\n🎟️ Bilety - 30zł") == "30zł"  # a dash for the colon (Econ, 19.12.2026)
    assert price_in_text("Wstęp – wolny") == "Wolny"
    assert price_in_text("Bilety - w sprzedaży od piątku") is None
    assert price_in_text("Koszt wycieczki obejmuje przejazd i wynosi 120 zł") is None  # not a label
    assert price_in_text(None) is None


def test_link_to_the_rules_kept_and_shown():
    page = "https://www.biblioteka.tarnow.pl/wydarzenia/muminki"
    html = ('<div class="mec-single-event-description"><p>Kontakt: tel. 14 696 51 02</p>'
            '<p>Prosimy o zapoznanie się z <a href="/wp-content/uploads/regulamin.pdf">Regulaminem imprez MBP [PDF 600 KB]</a></p>'
            '<p><a href="mailto:a@b.pl">a@b.pl</a> <a href="https://www.biblioteka.tarnow.pl/">https://www.biblioteka.tarnow.pl/</a></p>'
            f'<p><a href="{page}">Muminki</a></p></div>')
    text = full_text(html, ".mec-single-event-description", page)
    rules = "[Regulaminem imprez MBP (PDF 600 KB)](https://www.biblioteka.tarnow.pl/wp-content/uploads/regulamin.pdf)"
    assert rules in text
    assert "[a@b.pl]" not in text and "[https://" not in text and "[Muminki]" not in text  # mail, bare address, itself
    shown = mdtext.desc_html(text, seo._linkify)
    assert '<a href="https://www.biblioteka.tarnow.pl/wp-content/uploads/regulamin.pdf" target="_blank" ' \
           'rel="noopener nofollow">Regulaminem imprez MBP (PDF 600 KB)</a>' in shown
    assert "](" not in shown
    assert "Regulaminem imprez MBP (PDF 600 KB) (https://www.biblioteka.tarnow.pl/wp-content/uploads/regulamin.pdf)" \
        in mdtext.plain(text)
    # A bare address is still a link, shortened.
    assert '>melee.gg/Tournament/View/511029</a>' in seo._linkify("Zapisy: https://melee.gg/Tournament/View/511029.")


def test_skip_rule_sees_the_links_words():
    html = ('<div class="x"><p>Medytacja w piwnicy.</p>'
            '<p><a href="https://www.facebook.com/events/1/">Link do wydarzenia na Facebooku</a></p></div>')
    assert full_text(html, {"selector": ".x", "skip": "^Link do wydarzenia"}, "https://w.pl/e") == "Medytacja w piwnicy."


def test_auto_block_takes_the_article_not_the_furniture():
    prose_ = ("Zapraszamy dzieci powyżej 10 roku życia, młodzież oraz dorosłych na cykliczne warsztaty szydełkowania. "
              "Warsztaty skierowane są do wszystkich, którzy mają za sobą pierwsze realizacje.")
    html = f"""<html><body>
      <nav><p>{'Menu strony z długim opisem nawigacji i linkami do wszystkich działów. ' * 3}</p></nav>
      <div class="cookie-consent"><p>{'Twoje dane osobowe będą przetwarzane przez dostawców i partnerów. ' * 5}</p></div>
      <div class="post-12 post tag-warsztaty"><h1>Brzask</h1><article><p>{prose_}</p>
        <p>Karnet na 5 spotkań warsztatów szydełkowania lub robienia na drutach - 150 zł</p></article></div>
      <div class="sidebar"><p>{'Inne wydarzenia w tym miesiącu, w tym stroiki i warsztaty chemika. ' * 2}</p></div>
      <footer><p>{'Centrum Sztuki Mościce, ul. Traugutta 1, wszelkie prawa zastrzeżone. ' * 3}</p></footer>
    </body></html>"""
    text = full_text(html, "auto", "https://csm.tarnow.pl/wydarzenia/1690")
    assert text.startswith("Zapraszamy dzieci") and "150 zł" in text
    assert "Menu" not in text and "dane osobowe" not in text and "Inne wydarzenia" not in text
    assert full_text("%PDF-1.7 binary", "auto") is None
    assert full_text("<html><body><p>Krótko.</p></body></html>", "auto") is None


def test_clean_drops_a_label_left_without_its_link_and_links_come_back():
    answer = clean("Turniej rangi Premier w grze karcianej *Star Wars: Unlimited* w sklepie GiKa:\n- wpisowe: 20 PLN\n"
                   "- Zapisy:\n- format: Swiss (Best of 3)\n- czas na rundę: 55 minut")
    assert "- Zapisy" not in answer and "- format: Swiss (Best of 3)" in answer
    texts = [("Facebook", "Zapraszamy na Premier do GiKa! 🎉\nZapisy: https://melee.gg/Tournament/View/511029\n"
                          "Profil: https://www.facebook.com/gryikartytarnow\nStart: 17:30")]
    full = with_contacts(answer, texts, {"facebook.com/events/1495786839163099/"})
    assert full.endswith("\n\nZapisy: https://melee.gg/Tournament/View/511029.")
    assert "gryikartytarnow" not in full  # a profile, not a page about the event
    # The event's own links are buttons already.
    assert with_contacts(answer, [("Evenea", "Bilety: https://evenea.pl/e/x")], {"evenea.pl/e/x"}) == answer
    assert clean("Zapoznaj się z [regulaminem](https://b.pl/r.pdf) przed zapisem na zajęcia w bibliotece.") \
        == "Zapoznaj się z regulaminem przed zapisem na zajęcia w bibliotece."


def test_short_texts_rewritten_with_their_place_and_source(tmp_path):
    class FakeAI:
        enabled, cache_dir = True, tmp_path

        def __init__(self):
            self.calls = []

        def describe(self, items, short=False):
            self.calls.append((short, items))
            return {it["id"]: "Turniej rangi Premier w grze karcianej Star Wars: Unlimited w sklepie GiKa." for it in items}

    text = "Zapraszamy na Premier do GiKa!\n\nWpisowe: 20 PLN (booster od gracza)\nZapisy: https://melee.gg/T/1\nStart: 17:30"
    sw = ev("Star Wars: Unlimited - Premier", "fb-search", "https://www.facebook.com/events/1/", place="Gry i Karty",
            source_name="Facebook - Gry i Karty Tarnów")
    sw.description, sw.source_texts = text, [("fb-search", "Facebook - Gry i Karty Tarnów", text)]
    plain_ = "Gminny Ośrodek Kultury w Sękowej zaprasza na otwarcie sezonu w Centrum Narciarstwa Biegowego."
    ski = ev("Otwarcie sezonu", "halo")
    ski.description, ski.source_texts = plain_, [("halo", "HALO", plain_)]
    ai = FakeAI()
    stats = improve_descriptions([sw, ski], ai, T - timedelta(days=1))
    assert len(ai.calls) == 1  # both short texts in one request, prose too (17.12.2026), with the one prompt
    item, _ = ai.calls[0][1]
    assert item["title"] == sw.title and item["facts"] == {"Miejsce": "Gry i Karty, Tarnów", "Źródło": "Gry i Karty Tarnów"}
    assert sw.description == ("Turniej rangi Premier w grze karcianej Star Wars: Unlimited w sklepie GiKa.\n\n"
                              "Zapisy: https://melee.gg/T/1.")
    assert ski.description.startswith("Turniej") and stats["descriptions_new"] == 2
    # Cached: the next build asks nothing.
    again = ev("Star Wars: Unlimited - Premier", "fb-search", "https://www.facebook.com/events/1/", place="Gry i Karty",
               source_name="Facebook - Gry i Karty Tarnów")
    again.description, again.source_texts = text, [("fb-search", "Facebook - Gry i Karty Tarnów", text)]
    ai2 = FakeAI()
    improve_descriptions([again], ai2, T - timedelta(days=1))
    assert not ai2.calls and again.description == sw.description


def test_short_source_text_completed_from_its_page_is_rewritten(tmp_path):
    class FakeAI:
        enabled, cache_dir = True, tmp_path
        calls = 0

        def describe(self, items, short=False):
            FakeAI.calls += 1
            return {}

    page = ("Zapraszamy dzieci powyżej 10 roku życia, młodzież oraz dorosłych na cykliczne warsztaty szydełkowania "
            "i robienia na drutach. Karnet na 5 spotkań warsztatów kosztuje 150 zł.")
    e = ev('"Brzask" - warsztaty szydełkowania', "csm")
    e.source_texts = [("csm", "CSM", "Warsztaty szydełkowania i robienia na drutach.")]
    e.description = page  # images.full_text took the page's text
    improve_descriptions([e], FakeAI(), T - timedelta(days=1))
    # Rewritten like any page's text (17.12.2026); no answer: the page's text meanwhile, not the one-line lead.
    assert FakeAI.calls == 1 and e.description == page
    assert images.TEXT_VERSION >= 2


def test_allevents_trailer_with_its_links_dropped():
    html = ('<div class="event-description-html"><p>Ponad 100 wystawców z całej Polski.</p>'
            '<p>You may also like the following <a href="https://allevents.in/org/decor/1">events from Organizacja imprez '
            "decor's</a>:</p><p>Next Friday, <a href=\"https://allevents.in/wawelno/x/2\">Jarmark w Nysie</a></p></div>")
    assert full_text(html, ".event-description-html", "https://allevents.in/tarnow/targi/3") \
        == "Ponad 100 wystawców z całej Polski."


def test_page_text_rewritten_and_its_lead_shown_meanwhile(tmp_path):
    from tarnow_events.describe import messy
    class FakeAI:
        enabled, cache_dir = True, tmp_path

        def __init__(self, ok=True):
            self.ok, self.calls = ok, []

        def describe(self, items, short=False):
            self.calls.append(short)
            return {it["id"]: "Wycieczka do Ołomuńca: zwiedzanie z przewodnikiem i jarmark." for it in items} \
                if self.ok else None

    programme = ("🚌 PROGRAM WYCIECZKI:\n⏰ Godz. 07:30 – wyjazd z Tarnowa z ul. Lwowskiej.\n"
                 "🏛️ Ok. godz. 11:00 – przyjazd do Ołomuńca i zwiedzanie miasta z przewodnikiem.\n"
                 "🎄 Ok. godz. 13:00 – czas wolny i Jarmark Bożonarodzeniowy.")
    lead = "Wycieczka krajoznawcza z Tarnowa do czeskiego Ołomuńca, ze zwiedzaniem miasta."
    assert messy(programme) and not messy(lead)

    def trip():
        e = ev("OŁOMUNIEC (Czechy): JARMARK", "organizer")
        e.source_texts, e.description = [("organizer", "Organizer", lead)], programme  # the page's text
        return e
    waiting = trip()
    improve_descriptions([waiting], FakeAI(ok=False), T - timedelta(days=1))
    assert waiting.description == lead  # not the emoji programme while the rewrite waits
    done, ai = trip(), FakeAI()
    improve_descriptions([done], ai, T - timedelta(days=1))
    assert ai.calls == [False] and done.description.startswith("Wycieczka do Ołomuńca")
    # A Facebook post in emoji lines: rewritten too; until then it stays as written.
    post = ("🎄 Ponad 100 wystawców z całej Polski, rękodzieło, dekoracje i prezenty\n🎅 Domek Świętego Mikołaja\n"
            "🎨 Bezpłatne animacje dla dzieci w hali Areny\n🚂 Kolejka świąteczna\n🍪 Regionalne przysmaki i słodkości\n"
            "❄️ Wszystko pod dachem, w komfortowych warunkach, z dużym i bezpłatnym parkingiem przy Arenie Jaskółka w Tarnowie.")
    assert len(post) > 300  # a long text, ten to a request
    fb = ev("Targi Bożonarodzeniowe", "fb-search")
    fb.description, fb.source_texts = post, [("fb-search", "FB", post)]
    ai = FakeAI()
    improve_descriptions([fb], ai, T - timedelta(days=1))
    assert ai.calls == [False]


def test_one_series_shares_its_page_a_programme_does_not(tmp_path, monkeypatch):
    import json as _json

    page = "https://csm.tarnow.pl/wydarzenia/warsztaty,1690,brzask"
    text = "Zapraszamy dzieci powyżej 10 roku życia, młodzież oraz dorosłych na cykliczne warsztaty. " * 2
    (tmp_path / "images.json").write_text(_json.dumps({page: {
        "i": None, "t": 9e12, "k": [], "pv": 99, "pl": 99, "n": '"Brzask" - warsztaty', "d": text, "dv": images.TEXT_VERSION, "h": []}}))
    monkeypatch.setattr(images.http, "gone", lambda url: False)

    def day(title, d):
        e = ev(title, "csm", page)
        e.start = T + timedelta(days=d)
        e.description, e.tickets, e.image, e.price = "Warsztaty szydełkowania.", "https://x.pl/t", "https://x.pl/i.jpg", "1 zł"
        return e
    series = [day('"Brzask" - warsztaty szydełkowania', 0), day('"Brzask" - warsztaty szydełkowania', 1)]
    images.enrich_images(series, tmp_path, set(), full_text={"csm": "auto"})
    assert all(e.description == text.strip() for e in series)
    other = [day('"Brzask" - warsztaty szydełkowania', 0), day("Stroiki - warsztaty dla przedszkoli", 1)]
    images.enrich_images(other, tmp_path, set(), full_text={"csm": "auto"})
    assert other[0].description == "Warsztaty szydełkowania."  # the page is a programme of several


def test_cut_text_keeps_the_links_of_its_end():
    from tarnow_events.pipeline import DESC_CHARS, DESC_WHOLE, short_desc

    rules = "[Regulaminem imprez MBP (PDF 600 KB)](https://www.biblioteka.tarnow.pl/wp-content/uploads/regulamin.pdf)"
    text = "Klub spotyka się co tydzień w filii. " * (DESC_WHOLE // 36) + "\n\nProsimy o zapoznanie się z " + rules
    out = short_desc(text)
    assert out.endswith("…\n\n" + rules) and out.count(rules) == 1
    # Never cut inside a link: the link goes whole below the cut instead.
    inside = "a" * (DESC_CHARS - 20) + " " + rules + " i dalej tekst." + " Słowo" * 60
    out = short_desc(inside)
    assert "](" not in out.split("…")[0] and out.endswith(rules)


def test_another_sites_page_two_runs_of_one_fair_link(tmp_path, monkeypatch):
    """A city's calendar links the city's article as both runs' page ("Kiermasz Świąteczny" on the 12th, "Kupuj lokalnie
    na święta" on the 18th): the run its heading names gets the article; an organiser's front page, no event."""
    import json as _json

    article = "https://www.miasto.pl/aktualnosci/kupuj-lokalnie-na-swieta"
    home = "https://www.organizator.pl/"
    text = "Wydarzenie odbywa się w ramach projektu i jest dofinansowane, by promować lokalnych producentów. " * 3
    (tmp_path / "images.json").write_text(_json.dumps({
        url: {"i": None, "t": 9e12, "k": [], "pv": 99, "pl": 99, "n": heading, "d": text, "dv": images.TEXT_VERSION, "h": []}
        for url, heading in ((article, "Kupuj lokalnie na święta - Miasto"), (home, "Organizator - strona główna"))}))
    monkeypatch.setattr(images.http, "gone", lambda url: False)

    def run(title, d, page):
        e = ev(title, "city", "https://www.kalendarz.pl/wydarzenie/" + str(d))
        e.sources = [e.source, SourceRef("city", "Strona wydarzenia", page)]
        e.start = T + timedelta(days=d)
        e.description, e.tickets, e.image, e.price = "Szczegóły wkrótce.", "https://x.pl/t", "https://x.pl/i.jpg", "1 zł"
        return e
    first, second = run("Kiermasz Świąteczny", 0, article), run("Kupuj lokalnie na święta", 6, article)
    fronts = [run("Koncert", 1, home), run("Spektakl", 2, home)]
    images.enrich_images([first, second, *fronts], tmp_path, set(), full_text={"city": ".opis"},
                         homes={"city": "https://www.kalendarz.pl"})
    assert second.description == text.strip() and first.description == "Szczegóły wkrótce."
    assert all(f.description == "Szczegóły wkrótce." for f in fronts)


def test_a_series_programme_page_goes_to_the_ai_not_on_the_page(tmp_path, monkeypatch):
    """A mall's "Mikołajkowa Fabryka Elfów": one page for four days, each listed under its own name. Each day's AI
    description is written from the programme too; the page never shows the whole programme as one day's text."""
    import json as _json

    page = "https://galeria.example/aktualnosci/mikolajkowa-fabryka-elfow/"
    text = ("Elfy zakasały rękawy, warsztat pachnie piernikiem! 5 grudnia dekorujemy pierniczki, 19 grudnia tworzymy "
            "własne mikołajkowe czapki. Fabryka działa w godz. 12:00-17:00, wstęp jest darmowy.")
    (tmp_path / "images.json").write_text(_json.dumps({page: {
        "i": None, "t": 9e12, "k": [], "pv": 99, "pl": 99, "n": "Mikołajkowa Fabryka Elfów", "d": text,
        "dv": images.TEXT_VERSION, "h": []}}))
    monkeypatch.setattr(images.http, "gone", lambda url: False)

    def day(title, d, own):
        e = ev(title, "mall", page)
        e.start = T + timedelta(days=d)
        e.description, e.source_texts = own, [("mall", "Galeria", own)]
        e.tickets, e.image, e.price = "https://x.pl/t", "https://x.pl/i.jpg", "Wstęp wolny"
        return e
    hats = day("Mikołajkowa Fabryka Elfów - własne mikołajkowe czapki", 0, "Warsztaty tworzenia czapek.")
    cookies = day("Mikołajkowa Fabryka Elfów - dekorujemy pierniczki", 1, "Dekorowanie pierniczków.")
    other = day("Stroiki - warsztaty dla przedszkoli", 2, "Stroiki świąteczne.")
    images.enrich_images([hats, cookies, other], tmp_path, set(), full_text={"mall": "auto"})
    assert hats.description == "Warsztaty tworzenia czapek." and other.description == "Stroiki świąteczne."
    assert [n for _, n, _ in hats.source_texts] == ["Galeria", hats.source.source_name + ", cały program"]
    assert len(cookies.source_texts) == 2 and len(other.source_texts) == 1
    assert images.named_by(hats, "Mikołajkowa Fabryka Elfów") and not images.named_by(other, '"Brzask" - warsztaty')


def test_line_breaks_escaped_twice_become_paragraphs(tmp_path):
    """18.12.2026: "…mieszkańcach.\\n\\nAtrakcja…" came from the model escaped twice and was shown as it came."""
    from tarnow_events.describe import _load
    answer = ("Na tarnowskim Rynku zakręci się tradycyjna **karuzela wenecka**.\\n\\n"
              "Atrakcja dostępna jest dla dzieci do 12. roku życia.")
    assert clean(answer) == answer.replace("\\n", "\n")
    path = tmp_path / "descriptions.json"
    path.write_text(json.dumps({"k": {"d": answer, "t": 1.0}, "uid": 2.0}))
    assert _load(path)["k"]["d"] == answer.replace("\\n", "\n")
