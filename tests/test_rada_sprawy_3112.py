"""The pages of matters (/sprawy/): letters put together, the text, its checks, letters with several matters, the pages. Every name is made up."""

import json
import re
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from tarnow_events import rada
from tarnow_events.rada import dopiski, kontakt, logo, pytania, site, sprawy, strony_spraw, uwagi

T, TODAY = "2024-2029", "2026-12-31"
TYPED = lambda *a, **k: False  # noqa: E731 - no photographed page in any file
SLOPE = [21.0, 50.02, "Górka przy ul. Długiej"]
LETTERS = {
    "7": ("Wniosek o remont toru na Długiej", "2026-12-08", "Tarnów, 2 grudnia 2026 r.\nProszę o remont toru saneczkowego przy ulicy Długiej. " * 4, "Tarnów, 11 grudnia 2026 r. Odpowiadając na pismo z dnia 2 grudnia 2026 r.: zabezpieczenie skarpy kosztuje 50 000 zł. " * 4, ["Anna Nowak"]),
    "9": ("Zapytanie dot. toru saneczkowego", "2026-12-20", "Wiadomość e-mail z 18.12.2026 r. Kiedy tor saneczkowy przy Długiej będzie otwarty? " * 4, "", ["Jan Kowal"]),
    "3": ("Wniosek o ławki w parku", "2026-05-04", "Proszę o ławki w parku. " * 12, "Ławki staną w 2027 roku. " * 12, ["Anna Nowak"]),
    "5": ("Wnioski z IV sesji RM 19 czerwca 2024 r.", "2024-07-01", "1. Proszę o latarnie na Krótkiej. 2. Proszę o kosze na Rynku. 3. Podziękował za pomoc. " * 4, "Latarnie staną w 2025 roku. " * 10, ["Jan Kowal"]),
}


def card(t, m=(), a="Miasto to sprawdzi.", w="a"):
    return {"t": t, "k": "drogi", "q": "Kiedy to będzie?", "a": a, "w": w, "m": [list(m)] if m else []}


@pytest.fixture
def store(tmp_path, monkeypatch):
    s, texts = rada.Store(tmp_path / "rada"), {}
    s.d["pytania"], s.d["pisma"] = {T: {}}, {}
    cards = {"7": card("Remont toru saneczkowego", SLOPE), "9": card("Otwarcie toru saneczkowego", SLOPE, "", ""), "3": card("Ławki w parku")}
    for n, (title, pub, sent, got, who) in LETTERS.items():
        texts[int(n) * 10], texts[int(n) * 10 + 1] = sent, got
        s.d["articles"][f"a{n}"] = {"t": f"{n}. {title}", "link": f"https://bip.example/{n}", "pub": pub, "files": [[int(n) * 10, "pismo", "pdf", 1], *([[int(n) * 10 + 1, "odpowiedź", "pdf", 1]] if got else [])]}
        k = pytania.key(n, title)
        s.d["pytania"][T][k] = {"a": f"a{n}", "d": pub, "kto": who}
        if n in cards:
            s.d["pisma"][f"{T} {k}"] = {"src": "x", "n": 1, "ai": cards[n]}
    monkeypatch.setattr(s, "text", lambda n, ext: texts[n])
    monkeypatch.setattr(sprawy.bip, "download", lambda n: (_ for _ in ()).throw(ValueError("no file")))
    monkeypatch.setattr(pytania, "places", lambda store, geo, ai: ai.update(m=[[*SLOPE[:2], name] for name, _ in ai["m"]]))
    s.texts = texts
    return s


def text_for(numbers, **more):
    return {"tytul": "Tor saneczkowy przy Długiej", "google": "Tor saneczkowy przy Długiej: remont za 50 000 zł", "lead": "Tor czeka na remont.", "wstep": "Tor służył dzieciom. Teraz jest zamknięty.",
            "listy": [{"pismo": n, "pytanie": "Czy miasto wyremontuje tor?", "odpowiedz": ["Skarpę trzeba zabezpieczyć za 50 000 zł."]} for n in numbers], "liczba": {"ile": "50 000 zł", "czego": "zabezpieczenie skarpy"}, "daty": [], "slowo": "tor saneczkowy",
            "adres": "tor-saneczkowy-dlugiej", "obrazek": "sport", **more}


def plain(prompt):
    """What it writes of any matter; the amounts only where the letters have them."""
    numbers = re.findall(r"=== PISMO nr (\d+)", prompt)
    if "50 000" in prompt.rsplit("Dzisiaj jest", 1)[1]:
        return text_for(numbers)
    return text_for(numbers, tytul="Sprawa przy Krótkiej", google="Sprawa przy Krótkiej", adres="", liczba={"ile": "", "czego": ""}, listy=[{"pismo": n, "pytanie": "Czy to będzie?", "odpowiedz": ["Tak, będzie."]} for n in numbers])


class Ai:
    """Our own model: every question it was asked, and answers made for it."""

    def __init__(self, same=lambda p: 0, text=None):
        self.asked, self.same, self.text, self.on = [], same, text or plain, True

    def info_budget_left(self):
        return True

    def ask_ours(self, prompt, schema, brief=False):
        self.asked.append(prompt)
        if not self.on:
            return None
        if "nr" in schema["properties"]:
            return {"nr": self.same(prompt)}
        if "sprawy" in schema["properties"]:
            one = lambda t, a: {"tytul": t, "temat": "drogi", "pytanie": f"Kiedy będą {t.lower()}?", "odpowiedz": a, "wynik": "p", "miejsca": [{"nazwa": "Krótka", "adres": "Krótka"}] if "Krótkiej" in t else []}  # noqa: E731
            return {"sprawy": [one("Latarnie na Krótkiej", "Latarnie staną w 2025 roku."), one("Kosze na Rynku", "")]}
        return self.text(prompt)


def run(store, ai):
    return sprawy.run(store, ai, [T], TYPED, TODAY)


def test_letters_of_one_matter_have_one_page_and_one_address(store):
    ai = Ai(same=lambda p: 1 if "Otwarcie toru" in p.split("Inne pisma")[0] else 0)
    assert run(store, ai) == 0 and {f.rsplit(" ", 1)[0] for f in store.failed} == {"day of the answer"}  # two answers have no day anywhere
    pages = sprawy.public(store, [T], {T: {"Anna Nowak": "anna-nowak", "Jan Kowal": "jan-kowal"}}, TODAY)
    tor = next(p for p in pages if "tor" in p["a"])
    assert tor["a"] == "2026-12-02/tor-saneczkowy-dlugiej"  # the day the first letter was written, not the bulletin's
    assert [(o["n"], o["d"], o["kto"], bool(o["o"])) for o in tor["l"]] == [("7", "2026-12-02", ["anna-nowak"], True), ("9", "2026-12-18", ["jan-kowal"], False)]
    asked = len(ai.asked)
    assert run(store, ai) == 0 and len(ai.asked) == asked  # nothing is asked twice


def test_no_page_before_the_city_has_answered_and_the_address_stays_after(store):
    ai = Ai()
    run(store, ai)  # the second letter is a matter of its own: nobody has answered it
    pages = sprawy.public(store, [T], {}, TODAY)
    assert not any(o["n"] == "9" for p in pages for o in p["l"])
    before = next(p["a"] for p in pages if p["l"][0]["n"] == "7")
    store.d["articles"]["a7"]["files"].append([72, "odpowiedź uzupełniająca", "pdf", 1])
    store.texts[72] = "Dodatkowo informujemy, że prace potrwają długo. " * 9
    ai.text = lambda p: text_for(re.findall(r"=== PISMO nr (\d+)", p), tytul="Zupełnie inny tytuł", adres="zupelnie-inny-tytul")
    run(store, ai)
    page = next(p for p in sprawy.public(store, [T], {}, TODAY) if p["l"][0]["n"] == "7")
    assert page["t"] == "Zupełnie inny tytuł" and page["a"] == before


def test_without_our_own_model_nothing_is_written_and_everything_waits(store):
    ai = Ai()
    ai.on = False
    assert run(store, ai) > 0 and not store.d.get("sprawy") and sprawy.public(store, [T], {}, TODAY) == []


def test_what_is_read_already_has_its_pages_before_the_letters_still_to_be_read(store):
    ai = Ai()
    sprawy.ready(store, ai, [T], TYPED, TODAY)
    assert sprawy.public(store, [T], {}, TODAY) and not any(p.startswith("Radny albo radna Tarnowa zgłosili") for p in ai.asked)
    src = (Path(sprawy.__file__).parent / "__init__.py").read_text()
    assert src.index("sprawy.ready(") < src.index("kontakt.summaries(") < src.index("waiting += matters()")


def test_a_letter_with_several_matters_is_cut_after_all_the_others(store):
    ai = Ai()
    run(store, ai)
    kinds = ["cut" if p.startswith("Radny albo radna Tarnowa zgłosili") else "page" if p.startswith("Radni Tarnowa pisali") else "same" for p in ai.asked]
    assert kinds.index("cut") > kinds.index("page") and kinds.count("cut") == 1
    k = next(k for k in store.d["czesci"])
    assert [p["t"] for p in store.d["czesci"][k]["ai"]] == ["Latarnie na Krótkiej", "Kosze na Rynku"]
    only = next(p for p in ai.asked if "tylko jedną sprawę: „Latarnie na Krótkiej”" in p)
    assert only.startswith("Radni Tarnowa pisali")
    assert not any("tylko jedną sprawę: „Kosze na Rynku”" in p for p in ai.asked)  # the city said nothing about it: no page
    rows = kontakt.questions(store, T, {"Jan Kowal": "jan-kowal", "Anna Nowak": "anna-nowak"}, sprawy.addresses(sprawy.public(store, [T], {}, TODAY)))["jan-kowal"]
    cut = [r for r in rows if r.get("cz")]
    assert [(r["cz"], r["t"], "s" in r) for r in cut] == [(1, "Latarnie na Krótkiej", True), (2, "Kosze na Rynku", False)]


def test_a_letter_cut_anew_keeps_its_numbers():
    a, b, c = ({"t": t, "m": []} for t in ("Latarnie na Krótkiej", "Kosze na Rynku", "Ścieżka nad Wątokiem"))
    assert sprawy.same_places([a, b], [c, {"t": "Kosze koło Rynku", "m": []}, a]) == [a, {"t": "Kosze koło Rynku", "m": []}, c]


# ── what the model may not say ───────────────────────────────────────────────────────────────────
SAID = "Tor kosztuje 50 000 zł. W listopadzie 2026 roku była kontrola, sprawa wróci w 2027 roku. Pismo nr 7 z 2 grudnia 2026 r., 119 psów."
ROW = {"k": "x 7", "n": "7", "d": "2026-12-08", "kto": ["Anna Nowak-Zielińska"], "got": True}


def check(**more):
    return sprawy.checked(text_for(["7"], **more), [ROW], SAID, {"2026-12-02"}, TODAY)


@pytest.mark.parametrize("more, why", [
    ({"lead": "Remont kosztuje 80 000 zł."}, "80"), ({"wstep": "Na odcinku km 1+700 leży nawierzchnia."}, "oznaczenie"), ({"wstep": "Radny pyta o tor."}, "Radny pyta"), ({"lead": "Pani Zielińska czeka na tor."}, "nazwisko"),
    ({"tytul": "Tor " * 30}, "za długie"), ({"listy": []}, "brakuje pisma"), ({"listy": [{"pismo": "7", "pytanie": "Remont toru.", "odpowiedz": ["Tak."]}]}, "nie ma pytania"), ({"listy": [{"pismo": "7", "pytanie": "Czy będzie?", "odpowiedz": []}]}, "pusta odpowiedź")])
def test_a_text_that_says_too_much_or_too_little_is_refused(more, why):
    out, bad = check(**more)
    assert out is None and any(why in b for b in bad)


def test_days_and_numbers_worth_nothing_are_left_out():
    days = [{"kiedy": k, "co": c} for k, c in (("listopad 2026", "kontrola toru"), ("2 grudnia 2026", "pismo radnej"), ("2027", "złożono wniosek o pieniądze"), ("2027", "miasto wróci do sprawy"), ("kiedyś", "remont"))]
    out, _ = check(daty=days, liczba={"ile": "119", "czego": "adresów przy ulicy"}, slowo="tor saneczkowy przy ulicy Długiej")
    assert out["d"] == [["listopad 2026", "kontrola toru"], ["2027", "miasto wróci do sprawy"]] and "n" not in out and out["h"] == "tor saneczkowy"
    assert check()[0]["n"] == ["50 000 zł", "zabezpieczenie skarpy"]


@pytest.mark.parametrize("title, said, words", [
    ("Strona Azylu dla Zwierząt", "strona-azyla-dla-zwierzat", "strona-azylu-dla-zwierzat"), ("Tor saneczkowy przy Wojska Polskiego", "tor-saneczkowy-wojska-polskiego", "tor-saneczkowy-wojska-polskiego"),
    ("Hałas na Osiedlu Nauczycielskim", "tarnow-halas-na-osiedlu-nauczycielskim", "halas-na-osiedlu-nauczycielskim"), ("Komunikacja nocna w Tarnowie", "", "komunikacja-nocna")])
def test_the_address_has_the_title_s_own_words_and_never_the_city(title, said, words):
    assert sprawy.words_of(title, said).replace("-dla", "") == words.replace("-dla", "")


# ── the pages ────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def folder(store):
    run(store, Ai(same=lambda p: 1 if "Otwarcie toru" in p.split("Inne pisma")[0] else 0))
    data = {"terms": [{"n": T, "K": [{"n": "Zielona Lista", "s": "zielona-lista"}], "R": [{"n": "Anna Nowak", "s": "anna-nowak", "k": 0, "f": "", "foto": "anna.webp"}, {"n": "Jan Kowal", "s": "jan-kowal", "k": 0, "f": "Wiceprzewodniczący Rady", "foto": ""}]}]}
    (store.dir / "dane.json").write_text(json.dumps(data))
    (store.dir / "sprawy.json").write_text(json.dumps(sprawy.public(store, [T], {T: {"Anna Nowak": "anna-nowak", "Jan Kowal": "jan-kowal"}}, TODAY)))
    return store.dir.parent


NOW = datetime(2026, 12, 31, 9, tzinfo=timezone.utc)
AROUND = {"events": [{"title": "Koncert <na> górce", "start": "2027-01-05", "at": (21.001, 50.02), "place": "Górka", "url": "/wydarzenie/x/", "image": ""}], "sites": [{"title": "Nowy sklep", "at": [21.002, 50.02], "state": "w budowie", "sign": "storefront", "url": "/co-tu-powstaje/sklep/"}],
          "works": [{"title": "Remont Dalekiej", "at": [[21.2, 50.2]], "state": "trwa", "url": "/informacje/x/"}]}


def test_the_page_of_a_matter(folder, tmp_path):
    out = tmp_path / "out"
    urls = strony_spraw.write_pages(out, "https://x.pl/", folder, AROUND, NOW)
    assert "https://x.pl/sprawy/2026-12-02/tor-saneczkowy-dlugiej/" in [u[0] for u in urls]
    page = (out / "sprawy/2026-12-02/tor-saneczkowy-dlugiej/index.html").read_text()
    assert not re.search(r"__[A-Z]+__|<!--(?:TEXT|MAP|LD)", page)
    assert page.count("Pytanie w skrócie") == 2 and page.count("Miasto jeszcze nie odpowiedziało") == 1 and "Miasto Tarnów" in page
    assert '<link rel="canonical" href="https://x.pl/sprawy/2026-12-02/tor-saneczkowy-dlugiej/">' in page and uwagi.NOTES["sprawa"] in page
    assert "/jak-kto-glosowal/foto/anna.webp" in page and "<i>JK</i>" in page and "Wiceprzewodniczący Rady" in page and "Zielona Lista" in page
    assert "Koncert &lt;na&gt;" in page and "Nowy sklep" in page and "Remont Dalekiej" not in page
    assert all('target="_blank"' in a for a in re.findall(r'<a [^>]*href="https://(?!x\.pl)[^>]*>', page.split("<main", 1)[1].split("</main>")[0]))
    for f in re.findall(r'/miejsca/([\w/-]+\.svg)', page):
        assert (Path(strony_spraw.WEB) / "miejsca" / f).exists()
    assert json.loads((out / "sprawy/sprawy.json").read_text()) and "noindex" in (out / "sprawy/index.html").read_text()
    assert site.answered(folder)["a"].startswith("2026-")


def test_no_matters_no_folder(folder, tmp_path):
    (folder / "rada/sprawy.json").write_text("[]")
    (tmp_path / "out/sprawy/old").mkdir(parents=True)
    assert strony_spraw.write_pages(tmp_path / "out", "https://x.pl", folder, {}, NOW) == [] and not (tmp_path / "out/sprawy").exists() and site.answered(folder) is None


def test_a_lost_cache_takes_the_matters_and_their_addresses_back(folder, store, tmp_path):
    pages = json.loads((store.dir / "sprawy.json").read_text())
    was = {k: x["adr"] for k, x in store.d["sprawy"].items() if x.get("adr")}
    parts = store.d["czesci"]
    store.d["sprawy"], store.d["sprawy_do"], ai = {}, {}, Ai()
    sprawy.recover(store, pages)
    store.d["czesci"] = parts
    assert {k: x["adr"] for k, x in store.d["sprawy"].items()} == was
    sprawy.texts(store, ai, sprawy.letters(store, [T]), 1, TODAY, TYPED)
    assert not ai.asked  # what the site shows is not written again


def test_every_picture_the_model_may_choose_is_drawn():
    assert all((Path(strony_spraw.WEB) / "miejsca/rodzaj" / f"{n}.svg").exists() for n in sprawy.PICTURES) and set(strony_spraw.COLOURS) <= set(sprawy.PICTURES)


def test_a_season_that_goes_on_is_not_after_today():
    now = (2026, 12, 31)
    assert strony_spraw.when("2026/2027", now) < now < strony_spraw.when("2027", now) and strony_spraw.when("22 października 2026", now) == (2026, 10, 22) and strony_spraw.when("listopad 2026", now) == (2026, 11, 0)


# ── the logos ────────────────────────────────────────────────────────────────────────────────────
def test_a_logo_is_taken_only_from_a_site_with_the_club_s_own_name(monkeypatch):
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><path fill="#123456" d="M0 0h9v9z"/></svg>'
    pages = {"https://zielonalista.pl": '<title>Zielona Lista</title><img src="/biale-logo.svg" alt="Białe logo"><img src="/eu.png" alt="Logo UE partner"><img src="/znak.svg" alt="Logo Zielonej Listy">', "https://czerwonalista.pl": "<title>Sklep z farbami</title><img src='/logo.svg' alt='logo'>"}

    def get(url, params=None):
        if params:
            return SimpleNamespace(json=lambda: {"search": []})
        return SimpleNamespace(text=pages.get(url, ""), content=svg, url=url)
    monkeypatch.setattr(logo.http, "get", get)
    assert logo.pictures(pages["https://zielonalista.pl"], "https://zielonalista.pl/") == [("https://zielonalista.pl/znak.svg", False)]
    assert logo.find("Zielona Lista") == (svg, "svg") and logo.find("Czerwona Lista") is None


def test_a_club_without_a_site_has_the_logo_from_the_city_s_page_but_not_a_photograph(monkeypatch):
    from io import BytesIO

    from PIL import Image, ImageDraw
    def picture(paint):
        im = Image.new("RGB", (600, 600), "white")
        paint(ImageDraw.Draw(im))
        out = BytesIO()
        im.save(out, "PNG")
        return out.getvalue()
    ring, people = picture(lambda d: d.ellipse((20, 20, 580, 580), fill="#e8641b")), picture(lambda d: d.rectangle((0, 0, 600, 600), fill="#557799"))
    town, of = "https://tarnow.pl", "/Miasto/Samorzad/Rada-Miejska/Kluby-i-Kola-Radnych-"
    club = lambda n: f'<img src="/storage/images/menu.png"><h1 class="title">Koło Radnych {n}</h1><img src="{town}/storage/images/{n[:4]}.png" alt="">'  # noqa: E731
    pages = {logo.COUNCIL: f'<a href="{of}2018-2023">x</a><a href="{town}{of}2024-2029">y</a><a href="{of}2024-2029">y</a>',
             f"{town}{of}2024-2029": f'<a href="{of}2024-2029/Kolo-Radnych-Niebieska-Grupa">a</a><a href="{of}2024-2029/Kolo-Radnych-Zielona-Lista">b</a>',
             f"{town}{of}2024-2029/Kolo-Radnych-Zielona-Lista": club("Zielona Lista"), f"{town}{of}2024-2029/Kolo-Radnych-Niebieska-Grupa": club("Niebieska Grupa")}

    def get(url, **_):
        if url not in pages and "/storage/" not in url:
            raise OSError(url)
        return SimpleNamespace(text=pages.get(url, ""), url=url, content=ring if "Ziel" in url else people)
    monkeypatch.setattr(logo.http, "get", get)
    monkeypatch.setattr(logo, "party_site", lambda n: "")
    got = logo.find("Zielona Lista")
    assert got and got[1] == "webp" and got[0][8:12] == b"WEBP"
    assert logo.city_pictures("Niebieska Grupa") and logo.find("Niebieska Grupa") is None and logo.city_pictures("Czerwona Lista") == []


def test_a_logo_all_in_white_cannot_be_seen():
    assert logo.drawn(b'<svg><path fill="#fff"/></svg>') is None and logo.drawn(b'<svg><path fill="#e30613"/></svg>') and logo.drawn(b"<html>") is None


def test_logos_are_looked_for_again_after_some_time_and_the_old_one_stays(tmp_path, monkeypatch):
    store, asked = rada.Store(tmp_path / "rada"), []
    found = [(b"<svg/>", "svg")]
    monkeypatch.setattr(logo, "find", lambda n: asked.append(n) or (found[0] if found else None))
    clubs = {"zielona-lista": "Zielona Lista", "bez-klubu": "Bez klubu"}
    logo.refresh(store, clubs, "2026-01-01")
    found.clear()
    logo.refresh(store, clubs, "2026-02-01")
    assert asked == ["Zielona Lista"] and logo.of(store, "zielona-lista") == "klub-zielona-lista.svg"
    logo.refresh(store, clubs, "2026-06-01")
    assert len(asked) == 2 and logo.of(store, "zielona-lista") == "klub-zielona-lista.svg" and logo.of(store, "bez-klubu") == ""


def test_notes_on_ai_stand_in_one_place():
    for f in ("rada.js", "radny.js", "mapapytan.js", "radastrona.js"):
        assert not re.search(r"\bAI\b[^=]", (Path(site.WEB) / f).read_text().replace("AIT", "").replace("__AI__", "")) or f == "radastrona.js"
    assert set(re.findall(r"AIT\.(\w+)", "".join((Path(site.WEB) / f).read_text() for f in ("rada.js", "radny.js", "mapapytan.js")))) <= set(uwagi.NOTES)
    assert date.fromisoformat(TODAY)


def test_a_month_in_capitals_is_a_date_too():
    assert sprawy._dated("TARNÓW, DNIA 29 PAŹDZIERNIKA 2026 R.") == sprawy._dated("Tarnów, dnia 29 października 2026 r.") == "2026-10-29"


def twins(store, answers, number="7"):
    """A second letter about the sledge track, under the very number of the first."""
    texts = [LETTERS["7"][2], answers[0], "Wiadomość e-mail z 18.12.2026 r. Czy abonament na tor obejmie dalsze bloki? " * 4, answers[1]]
    for i, (a, title, pub) in enumerate((("a7", "Wniosek o remont toru na Długiej", "2026-12-08"), ("a8", "Interpelacja ws. abonamentu na tor", "2026-12-20"))):
        store.texts.update({700 + 2 * i: texts[2 * i], 701 + 2 * i: texts[2 * i + 1]})
        n = number if i else "7"
        store.d["articles"][a] = {"t": f"{n}. {title}", "link": f"https://bip.example/{a}", "pub": pub, "files": [[700 + 2 * i, "pismo", "pdf", 5 + i], [701 + 2 * i, "odpowiedź", "pdf", 1]]}
        k = pytania.key(n, title)
        store.d["pytania"][T][k] = {"a": a, "d": pub, "kto": ["Jan Kowal"]}
        store.d["pisma"][f"{T} {k}"] = {"src": "x", "n": 1, "ai": card("Remont toru saneczkowego" if not i else "Abonament na tor saneczkowy", SLOPE)}
    for k in [k for k in store.d["pytania"][T] if k.startswith("9 ")]:
        store.d["pytania"][T].pop(k)


def each_its_own(prompt):
    """Every letter asks something else; the one without an answer of its own gets none."""
    names = re.findall(r"=== PISMO nr (\w+)", prompt)
    if "abonament" not in prompt.rsplit("Dzisiaj jest", 1)[1]:
        return plain(prompt)
    return text_for([], liczba={"ile": "", "czego": ""}, google="Tor saneczkowy przy Długiej", listy=[{"pismo": n, "pytanie": f"Czy to jest pytanie {'pierwsze' if i == 0 else 'drugie'}?", "odpowiedz": [f"Odpowiedź {'pierwsza' if i == 0 else 'druga'}."]} for i, n in enumerate(names)])


def abonament(prompt):
    """Only the second letter belongs to an earlier one."""
    return int("Abonament" in prompt.split("Inne pisma")[0])


def the_track(store):
    return next(x for x in sprawy.public(store, [T], {T: {"Jan Kowal": "jan-kowal"}}, TODAY) if len(x["l"]) == 2)


def test_two_letters_under_one_number_keep_their_own_questions_and_answers(store):
    twins(store, ["Tarnów, 11 grudnia 2026 r. Odpowiadając na pismo z dnia 2 grudnia 2026 r.: tor będzie otwarty.", "Tarnów, 29 grudnia 2026 r. Abonamentu nie będzie."])
    run(store, Ai(same=abonament, text=each_its_own))
    assert [(o["n"], o["q"], o["o"]) for o in the_track(store)["l"]] == [("7", "Czy to jest pytanie pierwsze?", ["Odpowiedź pierwsza."]), ("7", "Czy to jest pytanie drugie?", ["Odpowiedź druga."])]


@pytest.mark.parametrize("number", ["7", "8"])
def test_one_answer_put_under_two_letters_is_told_once_under_the_one_it_names(store, number):
    twins(store, ["Tarnów, 29 grudnia 2026 r. W odpowiedzi na e-mail z dnia 18 grudnia 2026 r.: abonamentu nie będzie."] * 2, number)
    ai = Ai(same=abonament, text=each_its_own)
    run(store, ai)
    first, second = the_track(store)["l"]
    assert not first["o"] and not first["od"] and first["z"] == "2026-12-18" and first["fa"] == [701] and second["o"] and "z" not in second
    prompt = next(p for p in ai.asked if "=== PISMO nr 7" in p and "abonamentu nie będzie" in p)
    assert prompt.count("abonamentu nie będzie") == 1 and "bez osobnej odpowiedzi" in prompt
    said = strony_spraw.talk(first)
    assert "tę samą odpowiedź co do pisma z" in said and "id=701" in said and "jeszcze nie odpowiedziało" not in said
    before = len(ai.asked)
    run(store, ai)
    assert len(ai.asked) == before  # written once


def test_a_page_with_one_question_told_twice_is_written_anew_and_the_others_are_not(store):
    run(store, Ai())
    was = {k: x["src"] for k, x in store.d["sprawy"].items()}
    assert was and not any(":b:" in s for s in was.values())
    twins(store, ["Tarnów, 29 grudnia 2026 r. W odpowiedzi na e-mail z dnia 18 grudnia 2026 r.: nie."] * 2)
    rows = sprawy.letters(store, [T])
    k1, k2 = [k for k in rows if "-tor" in k and k.startswith(f"{T} 7 ")]
    store.d["sprawy_do"].update({k1: {"v": "1", "do": ""}, k2: {"v": "1", "do": k1}})
    l = sprawy.matters(store, rows)[k1]
    store.d["sprawy"][k1] = {"src": "1:" + ";".join(",".join(str(f[0]) for f in r["files"]) for r in l), "n": 1, "ok": True, "adr": "x", "ai": {}}
    assert sprawy.due(store, k1, l)


def test_the_way_of_a_matter_does_not_name_its_letters_twice():
    o = {"k": "a", "n": "1", "d": "2026-06-29", "od": "2026-07-08", "q": "Czy?", "o": ["Tak."], "kad": T, "kto": [], "fq": [], "fa": []}
    x = {"l": [o], "d": [["czerwiec 2026", "pismo o parkingu"], ["lipiec 2026", "miasto odpowiedziało na interpelację"], ["czerwiec 2026", "remont parkingu"], ["maj 2026", "pismo mieszkańców"], ["4 lipca 2026", "spotkanie"]]}
    said = strony_spraw.course(x, None, date(2026, 12, 31))
    assert "pismo o parkingu" not in said and "na interpelację" not in said and all(t in said for t in ("remont parkingu", "pismo mieszkańców", "spotkanie"))


def test_a_note_to_a_letter_is_told_whenever_its_texts_are_written(store, monkeypatch):
    """"Park nie powstanie": the city had not said so (1.1.2027)."""
    k = next(k for k in store.d["pytania"][T] if k.startswith("7 "))
    monkeypatch.setitem(dopiski.NOTES, k, "Miasto nie napisało, że tor powstanie.")
    rows = [{"k": f"{T} {k}", "d": "2026-12-02", "got": True, "files": store.d["articles"]["a7"]["files"], "ai": store.d["pisma"][f"{T} {k}"]["ai"], "kto": []}]
    monkeypatch.setattr(sprawy, "labels", lambda l: {r["k"]: "7" for r in l})
    monkeypatch.setattr(sprawy, "asked_on", lambda *_: "2026-12-02")
    monkeypatch.setattr(sprawy, "answered_on", lambda *_: "2026-12-11")
    told = sprawy.told(store, rows, TODAY)
    card_text = kontakt.written(store, store.d["articles"]["a7"], {70: False, 71: False})
    for text in (told, card_text):
        assert text.endswith("Miasto nie napisało, że tor powstanie.") and text.count("WSKAZÓWKA DO PISMA NR 7") == 1
    assert "WSKAZÓWKA" not in kontakt.written(store, store.d["articles"]["a3"], {30: False, 31: False})
    assert all(re.fullmatch(r"\d+ [a-z0-9-]+", name) for name in dopiski.NOTES)
