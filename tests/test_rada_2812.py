"""/jak-kto-glosowal/: votes read from the minutes, a new council and a new president by themselves, the summaries' check, the
pages. Every name here is made up."""

import json
import re
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from tarnow_events import rada, stages
from tarnow_events.rada import opis, protokol, sklad, site, uchwaly

NAMES = ["Anna Nowak", "Jan Kowal", "Ewa Lis", "Piotr Dąb", "Maria Wilk-Sowa"]
MINUTES = """Protokół Nr II/2024 sesji. Sesja trwała od godziny 0900 do godziny 1330. W sesji wzięło udział 5 radnych.
Ad. 1) Zmiana uchwały budżetowej Gminy Miasta Tarnowa na rok 2024 – podjęcie uchwały. Przystąpiono do głosowania projektu uchwały.
Uchwała nr II/5/2024 Rady Miejskiej w Tarnowie zmieniająca uchwałę budżetową Gminy Miasta Tarnowa na rok 2024 została podjęta.
Za podjęciem uchwały głosowało 3 Radnych (Anna Nowak, Jan Kowal, Ewa Lis), przeciw 1 radny (Piotr Dąb), wstrzymało się 1 radnych (Maria Wilk -Sowa).
Ad. 2) Opłata za psa – podjęcie uchwały. Uchwała Nr II/6/2024 Rady Miejskiej w Tarnowie z dnia 5 czerwca 2024 r. w sprawie opłaty za psa została podjęta.
Za podjęciem uchwały głosowało 4 osoby (Anna Nowak, Jan Kowal, Ewa Lis, Maria Wilk-Sowa), nikt nie był przeciw, 1 radny (Piotr Dąb) nieobecny.
Ad. 3) Wybór delegata do związku gmin – podjęcie uchwały. Uchwała Nr II/7/2024 Rady Miejskiej w Tarnowie została podjęta w głosowaniu tajnym, w którym wzięło udział 5 radnych.
Ad. 4) Zamknięcie obrad."""


def test_votes_are_read_as_written():
    body = protokol.clean(MINUTES)
    got, odd = protokol.votes(body, NAMES, {})
    assert [(v["nr"], v["g"], v["ok"], v["u"]) for v in got] == [("II/5/2024", "ZZZPW", True, True), ("II/6/2024", "ZZZNZ", True, True)] and not odd
    assert got[0]["t"] == "Zmiany w budżecie miasta na 2024 rok"
    s = protokol.session("Protokół Nr II/2024 zwyczajnej sesji z 5 czerwca 2024 r.", body)
    assert (s["nr"], s["d"], s["od"], s["do"], s["ob"]) == (2, "2024-06-05", "9:00", "13:30", 5)


def test_only_what_the_minutes_call_secret_is_secret(caplog):
    body = protokol.clean(MINUTES)
    got, _ = protokol.votes(body, NAMES, {})
    signed = {f"II/{n}/2024": {"id": str(n), "t": f"Uchwała Nr II/{n}/2024 w sprawie {t}", "d": "2024-06-05"} for n, t in ((5, "a"), (7, "wyboru delegata"), (8, "czegoś"))}
    out = rada.secret({"rom": "II", "d": "2024-06-05"}, got, body, signed, NAMES)
    assert [(v["nr"], v["taj"], v["g"], v["ok"]) for v in out] == [("II/7/2024", True, "TTTTT", True)] and "w głosowaniu tajnym" in out[0]["prot"]
    assert "II/8/2024: no vote found" in caplog.text  # not guessed to be secret
    assert [(v["nr"], v["ok"]) for v in rada.secret({"rom": "II", "d": "2024-06-05"}, got, body, {}, NAMES)] == [("II/7/2024", True)]  # its paper is not in the bulletin
    out = rada.secret({"rom": "II", "d": "2024-06-05"}, got, body.replace("Uchwała Nr II/7/2024 Rady Miejskiej w Tarnowie została podjęta", "Uchwała nie została podjęta"), {}, NAMES)
    assert [(v["nr"], v["ok"]) for v in out] == [(None, False)]  # a ballot that chose nobody has no resolution


def test_misprinted_and_departed_members():
    said = [f"Za przyjęciem głosowało 3 osoby (Anna Nowak, Jan Kowal, {n})." for n in ["Ewa Lsi"] * 2 + ["Olga Zima"] * 12]
    known, alias = protokol.people(said, NAMES)
    assert known == [*NAMES, "Olga Zima"]
    assert protokol.people(["Za przyjęciem głosowało 1 osoba (Maria Wilk-Sova)."], NAMES)[1] == {"Maria Wilk-Sova": "Maria Wilk-Sowa"} and "Ewa Lsi" not in known


def test_a_summary_keeps_only_what_the_document_says():
    text = "Zwiększa się wydatki o 1 813 213,52 zł na remont 23 mieszkań od 1 stycznia 2027 r. Drogi: 5.542.601,02"
    ans = {"tytul": "Remont mieszkań", "o_co_chodzi": "Miasto wyda 1,8 mln zł na remont.", "co_zmienia": ["Remont obejmie 23 mieszkania.", "Pracę dostanie 45 osób.", "Na drogi pójdzie 5,5 mln zł."],
           "za": "remont mieszkań", "przeciw": "brak remontu", "grupy": [{"nazwa": "Więcej", "slupki": True, "pozycje": [{"nazwa": "Mieszkania", "kwota": 1813213.52}, {"nazwa": "Drogi", "kwota": 5542601}, {"nazwa": "Parki", "kwota": 999999}]}]}
    got, gone = opis.checked(ans, text)
    assert got["zm"] == ["Remont obejmie 23 mieszkania.", "Na drogi pójdzie 5,5 mln zł."] and got["gr"] == [{"h": "Więcej", "l": [["Mieszkania", 1813214], ["Drogi", 5542601]], "sl": 1}]
    assert len(gone) == 2 and got["za"] == "remont mieszkań"
    assert opis.checked({**ans, "o_co_chodzi": "Miasto wyda 1,9 mln zł."}, text)[0] is None


@pytest.mark.parametrize("said, kind", [("", "prez"), ("Projekt uchwały jest inicjatywą Klubu Radnych Zielona Lista.", "klub"), ("Projekt uchwały jest inicjatywą grupy radnych.", "grupa"),
                                        ("Projekt uchwały jest inicjatywą Przewodniczącego Rady Miejskiej.", "przew"), ("Projekt uchwały jest inicjatywą Komisji Statutowej.", "kom")])
def test_who_put_it_forward(said, kind):
    who = uchwaly.whose(said, "2024-06-05", [{"n": "Zielona Lista", "typ": "Klub Radnych", "s": "zielona-lista"}], [{"n": "Anna Nowak", "s": "anna-nowak", "f": "Przewodnicząca Rady", "od": "2024-06-06"}])
    assert who["t"] == kind and (kind != "przew" or who["r"] == "anna-nowak")  # the session that chose her


# ── a council that changes ───────────────────────────────────────────────────────────────────────
@pytest.fixture
def city(monkeypatch):
    """The bulletin and the city's site, made up: change `c` and build again."""
    c = SimpleNamespace(minutes={"2024-2029": "m24"}, pages={"2024-2029": "p24"}, president="Adam Mróz", people=NAMES, articles={}, texts={}, notices=[])

    def add(term, ident, title, text):
        c.articles[ident] = {"t": title, "link": f"https://bip.example/{ident}", "pub": "2024-06-20", "files": [[ident, "Protokół", "pdf", 9]], "html": ""}
        c.texts[ident] = text
        c.lists.setdefault(term, []).insert(0, ident)
    c.lists, c.add = {}, add
    add("m24", "a1", "Protokół Nr II/2024 zwyczajnej sesji z 5 czerwca 2024 r.", MINUTES)
    monkeypatch.setattr(rada.bip, "terms", lambda menu: c.minutes if menu == rada.bip.MINUTES else {})
    monkeypatch.setattr(rada.bip, "resolution_folders", lambda: [])
    monkeypatch.setattr(rada.bip, "_nodes", lambda menu: [])
    monkeypatch.setattr(rada.bip, "articles", lambda menu, **_: [{"id": i, "t": c.articles[i]["t"], "d": None} for i in c.lists.get(menu, [])])
    monkeypatch.setattr(rada.bip, "article", lambda i: dict(c.articles[i]))
    monkeypatch.setattr(rada.bip, "download", lambda i: c.texts[i].encode())
    monkeypatch.setattr(uchwaly, "words_of", lambda data, ext: data.decode())
    monkeypatch.setattr(uchwaly, "notices", lambda menu, since: c.notices)
    monkeypatch.setattr(sklad, "term_pages", lambda: c.pages)
    monkeypatch.setattr(sklad, "president", lambda: {"n": c.president, "foto": "x"})
    monkeypatch.setattr(rada.strony, "icon", lambda url: b"icon")
    monkeypatch.setattr(sklad, "photo", lambda url, n, folder, seen: f"{protokol.slug(n)}.webp")
    monkeypatch.setattr(sklad, "council", lambda name, page: {"people": {n: {"foto": "x"} for n in c.people}, "clubs": [{"n": "Zielona Lista", "s": "zielona-lista", "sk": "ZL", "typ": "Klub Radnych", "r": c.people[:3], "sz": c.people[0]}],
                                                             "chair": {c.people[1]: "Przewodniczący Rady"}})
    monkeypatch.setattr(rada, "recordings", lambda store: None)

    def nothing_yet(url, **_):
        raise httpx.HTTPStatusError("404", request=httpx.Request("GET", url), response=httpx.Response(404))
    monkeypatch.setattr(rada.http, "get", nothing_yet)
    return c


def built(tmp_path, day):
    ai = SimpleNamespace(section="", info_daily_limit=1, info_fallback=["big"], info_budget_left=lambda: False)
    got = rada.build(SimpleNamespace(cache_dir=tmp_path, public_base_url="https://x.pl"), ai, datetime.fromisoformat(day + "T12:00"))
    assert not got["failed"] and ai.info_daily_limit == 0 and ai.info_fallback[0] == "big"
    return rada.load(tmp_path)["terms"]


def test_after_elections_a_new_council_comes_by_itself(tmp_path, city):
    t, = built(tmp_path, "2024-07-01")
    assert t["n"] == "2024-2029" and [r["n"] for r in t["R"]] == NAMES and len(t["V"]) == 3 and t["K"][-1]["s"] == "bez-klubu"
    # the city's page of the new council is there before its first session
    city.pages, city.people, city.president = {**city.pages, "2029-2034": "p29"}, ["Olga Zima", "Jan Kowal", "Iwo Mak"], "Ida Brzoza"
    new, old = built(tmp_path, "2029-05-10")
    assert (new["n"], new["S"], [r["n"] for r in new["R"]]) == ("2029-2034", [], city.people) and new["R"][0]["foto"] == "olga-zima.webp"
    assert [r["n"] for r in old["R"]] == NAMES and len(old["V"]) == 3  # the council before stays as it was
    assert site.write_pages(tmp_path / "out", "https://x.pl", tmp_path)
    # its first minutes
    city.minutes = {**city.minutes, "2029-2034": "m29"}
    city.add("m29", "b1", "Protokół Nr I/2029 zwyczajnej sesji z 7 maja 2029 r.", "Ad. 1) Opłata za kota – podjęcie uchwały. Uchwała Nr I/1/2029 Rady Miejskiej w Tarnowie z dnia 7 maja 2029 r. w sprawie opłaty za kota "
             "została podjęta. Za podjęciem uchwały głosowało 3 osoby (Olga Zima, Jan Kowal, Iwo Mak), nikt nie był przeciw.")
    new, old = built(tmp_path, "2029-06-10")
    assert [v["g"] for v in new["V"]] == ["ZZZ"] and len(old["S"]) == 1
    urls = [u[0] for u in site.write_pages(tmp_path / "out", "https://x.pl", tmp_path)]
    assert len(urls) == len(set(urls)) and "https://x.pl/jak-kto-glosowal/sesje/1-7-maja-2029/oplata-za-kota/" in urls
    both = (tmp_path / "out/jak-kto-glosowal/radni/jan-kowal/index.html").read_text()
    assert "Kadencja 2029–2034" in both and "Kadencja 2024–2029" in both


def test_a_new_president_and_a_member_who_left(tmp_path, city):
    # drafts put forward by the president, before and after a change in the middle of a term
    store = rada.Store(tmp_path / "rada")
    store.d["president"] = [{"n": "Adam Mróz", "od": "", "foto": "a.webp"}]
    city.president = "Ida Brzoza"
    rada.president(store, "2026-01-10")
    assert [(p["n"], p["od"]) for p in store.d["president"]] == [("Adam Mróz", ""), ("Ida Brzoza", "2026-01-10")] and store.d["president"][-1]["foto"] == "ida-brzoza.webp"
    votes = [{"s": 0, "in": {"t": "prez", "n": "Prezydent Miasta"}}, {"s": 1, "in": {"t": "prez", "n": "Prezydent Miasta"}}, {"s": 1, "in": {"t": "przew", "n": "Przewodnicząca Rady i Prezydent Miasta", "r": "anna-nowak"}}]
    who = rada.initiators(store, {"S": [{"d": "2025-12-01"}, {"d": "2026-02-01"}]}, votes, [{"n": "Anna Nowak", "s": "anna-nowak", "foto": ""}], [])
    assert [a["n"] for a in who] == ["Adam Mróz", "Ida Brzoza", "Anna Nowak"] and [v["in"]["w"] for v in votes] == [[0], [1], [2, 1]]
    # someone gone from the city's page keeps their votes, with the day of the last one
    built(tmp_path, "2024-07-01")
    city.people = NAMES[:4]
    t, = built(tmp_path, "2024-08-01")
    gone = next(r for r in t["R"] if r["n"] == "Maria Wilk-Sowa")
    assert gone["do"] == "2024-06-05" and [v["g"][t["R"].index(gone)] for v in t["V"]] == ["W", "Z", "T"]


def test_a_day_when_nothing_answers_keeps_the_last_data(tmp_path, city, monkeypatch):
    before = built(tmp_path, "2024-07-01")

    def down(*_, **__):
        raise OSError("down")
    for what in ("terms", "articles", "article", "download", "resolution_folders"):
        monkeypatch.setattr(rada.bip, what, down)
    for what in ("term_pages", "president", "council"):
        monkeypatch.setattr(sklad, what, down)
    ai = SimpleNamespace(section="", info_daily_limit=1, info_fallback=[], info_budget_left=lambda: False)
    assert rada.build(SimpleNamespace(cache_dir=tmp_path, public_base_url="https://x.pl"), ai, datetime(2024, 8, 1))["failed"]
    assert rada.load(tmp_path)["terms"][0]["V"] == before[0]["V"]


# ── the pages ────────────────────────────────────────────────────────────────────────────────────
def test_pages_and_tile(tmp_path, city):
    assert site.tile(tmp_path, "2024-07-01") is None and site.write_pages(tmp_path / "out", "https://x.pl", tmp_path) == []
    soon = (tmp_path / "out/jak-kto-glosowal/index.html").read_text()  # the footers link here before the first reading
    assert "noindex" in soon and "Zbieramy wyniki" in soon and not re.search(r"__[A-Z]+__", soon)
    city.notices = [{"rom": "III", "typ": "zwyczajna", "d": "2024-07-10", "bip": "https://b", "ogl": "2024-07-01", "godz": "10:00", "gdzie": None, "p": []}]
    built(tmp_path, "2024-07-01")
    assert site.tile(tmp_path, "2024-07-01") == {"last": "2024-06-05", "next": "2024-07-10", "godz": "10:00"} and "next" not in site.tile(tmp_path, "2024-07-11")
    urls = site.write_pages(tmp_path / "out", "https://x.pl", tmp_path)
    root = tmp_path / "out/jak-kto-glosowal"
    assert {p.parent.name for p in root.glob("*/index.html")} == {"radni", "kluby", "sesje"}  # too few votes yet for numbers and a radar
    assert len(urls) == len(list(root.rglob("index.html"))) and all(re.fullmatch(r"\d{4}-\d\d-\d\d", u[1]) for u in urls)
    for f in root.rglob("index.html"):
        page = f.read_text()
        assert not re.search(r"__[A-Z]+__|<!--TEXT-->|None|noindex", page) and page.count("<h1>") == 1 and len(re.search(r'name="description" content="([^"]*)"', page)[1]) <= 160
    page = (root / "sesje/2-5-czerwca-2024/oplata-za-psa/index.html").read_text()
    assert "Za: 4" in page and "Nieobecność: 1" in page and '<link rel="canonical" href="https://x.pl/jak-kto-glosowal/sesje/2-5-czerwca-2024/oplata-za-psa/">' in page
    assert json.loads((root / "dane.json").read_text())["terms"][0]["S"][0]["ilu"] == 5


def test_the_script_stands_on_nobodys_name():
    """The page is drawn from the data alone: no councillor, club or president of today in its code."""
    js = (site.WEB / "rada.js").read_text()
    assert not [n for n in ("Tak dla", "Koalicja", "Sprawiedliwość", "Nasze Miasto") if n in js]
    assert not list(Path(rada.__file__).parent.glob("*.json"))  # nothing read by hand is shipped: a build finds all of it
    names = site.icons(js, (site.WEB / "rada.html").read_text()).split(",")
    assert names == sorted(names) and {"auto_awesome", "task_alt", "person_off", "group", "person", "light_mode", "live_tv"} <= set(names)


def test_it_is_a_part_of_the_city():
    assert stages.CITY["rada"] == "Jak kto głosował"
    js = (site.WEB / "informacje.js").read_text()
    assert 'img: "glosowania"' in js and 'href: "jak-kto-glosowal/"' in js
    for f in ("kafle/glosowania.png", "kafle/glosowania-dark.png", "udostepnij/glosowania.png"):
        assert (site.WEB / f).read_bytes()[:4] == b"\x89PNG"
    assert '<a href="/jak-kto-glosowal/">' in (site.WEB / "kalendarz.html").read_text()


def test_naj_only_first():
    """"Najczęściej… 3. miejsce" is wrong Polish: every ranking has a neutral name for the other places."""
    js = (Path(__file__).parents[1] / "src/tarnow_events/web/rada.js").read_text()
    neutral = dict(re.findall(r'(\w+):"([^"]+)"', re.search(r"const NEU=\{(.*?)\};", js)[1]))
    kinds = re.findall(r'\["(\w+)","([^"]+)"', js[js.index("MI=[["):js.index("const NEU=")])
    assert len(kinds) > 10 and {k for k, _ in kinds} == set(neutral)
    assert not [n for n in neutral.values() if n.lower().startswith("naj")]


def test_titles_are_whole():
    """"ul.", "Sp. z o.o." and initials do not end a title; a very long one ends with a whole word."""
    short = protokol.short
    asked = 'o poszerzenie porządku obrad o punkt [V] "{}" - po punkcie [13], wniosek radnego S. Nowaka.'
    for title in ("Zajęcie stanowiska wobec budowy przy ul. Komunalnej w Tarnowie (działka nr 314)", "Uchwalenie planu Tarnowskich Wodociągów Sp. z o.o. w Tarnowie",
                  "Nabycie udziałów od Grupy Azoty S.A.", "Nadanie nazwy – „Braci Mojek”"):
        assert short(asked.format(title + " - podjęcie uchwały.")) == f"Dodanie do porządku obrad: {title}"
    assert short(asked.format("Sytuacja w Aglomeracji").replace("po punkcie", "przed punktem")) == "Dodanie do porządku obrad: Sytuacja w Aglomeracji"
    assert re.split(protokol.STOP, "Statut Szpitala im. E. Szczeklika. Opinia komisji")[0] == "Statut Szpitala im. E. Szczeklika"
    long = protokol.cut("słowo " * 60)
    assert len(long) <= 231 and long.endswith("słowo…") and protokol.cut("krótki") == "krótki"


def test_who_asked_for_a_vote_during_the_session():
    clubs = [{"n": "Zielona Lista", "typ": "Klub Radnych", "s": "zielona-lista"}]
    names = ["Jan Kowalski", "Józef Kowalski", "Ewa Dąbek", "Adam Żuk"]
    chairs = [{"n": "Anna Nowak", "s": "anna-nowak", "f": "Przewodnicząca Rady", "od": "2024-01-01"}]

    def whose(full):
        by = protokol.asker(full)
        return by and uchwaly.moved(by, "2024-06-05", clubs, chairs, names)
    point = 'wniosku o poszerzenie porządku obrad o punkt [V] "Nazwa ronda przy ul. Długiej - podjęcie uchwały." - po punkcie [13], '
    assert whose(point + "inicjatywa grupy radnych Rady Miejskiej.") == {"t": "grupa", "n": "Grupa radnych", "i": True}
    assert whose(point + "inicjatywa Klubu radnych Zielona Lista.")["k"] == 0
    assert whose(point + "wniosek Prezydenta Miasta Tarnowa.") == {"t": "prez", "n": "Prezydent Miasta", "i": False}
    assert whose(point + "wniosek Komisji Ekonomicznej.")["n"] == "Komisja Ekonomiczna"
    assert whose(point + "wniosek radnego Jana Kowalskiego.")["n"] == "Jan Kowalski"
    assert whose("wniosku radnej Ewy Dąbek w sprawie zamknięcia dyskusji - po wypowiedzi radnego Adama Żuka")["n"] == "Ewa Dąbek"
    assert whose(point + "wniosek radnego J. Kowalskiego.") is None  # two fit: nobody is guessed
    assert whose("w sprawie przyjęcia trybu prac nad projektem uchwały") is None


def test_the_citys_icon_is_kept_and_looked_at_once_a_month(tmp_path, monkeypatch):
    store, asked = rada.Store(tmp_path), []
    monkeypatch.setattr(rada.strony, "icon", lambda url: asked.append(url) or (b"new" if len(asked) < 3 else None))
    for day, times in (("2026-12-01", 1), ("2026-12-20", 1), ("2027-01-05", 2), ("2027-03-01", 3)):
        rada.city_icon(store, day)
        assert len(asked) == times
    assert (tmp_path / "foto" / rada.CITY_ICON).read_bytes() == b"new"  # a site that is down leaves the last one


BALLOTS = """Ad. 5) [V] Wybór Przewodniczącego Rady Miejskiej w Tarnowie – podjęcie uchwały. W głosowaniu tajnym wzięło udział 5 radnych, którzy oddali ogółem 5 kart do głosowania.
Wiceprzewodniczący Rady Miejskiej Jan Kowal uzyskał 2 głosy. Radna Ewa Lis uzyskała 2 głosy. Oddano 1 kartę z głosami nieważnymi. Rada nie wybrała Przewodniczącego. Protokół Nr 1 Komisji Skrutacyjnej.
W głosowaniu tajnym wzięło udział 5 radnych, którzy oddali ogółem 5 kart do głosowania. Radny Jan Kowal uzyskał 1 głos. {last} Protokół Nr 2 Komisji Skrutacyjnej.
Ad. 6) Zamknięcie obrad II sesji. Zał. 5 Protokół tajnego głosowania w sprawie wyboru Przewodniczącego."""


def test_the_rounds_of_a_secret_ballot():
    """The votes of each round, who was chosen; the list of papers at the end is no ballot."""
    read = lambda last: rada.secret({"rom": "II", "d": "2024-06-05"}, [], protokol.clean(BALLOTS.format(last=last)), {}, NAMES)  # noqa: E731
    out = read("Radna Ewa Lis uzyskała 4 głosy i została wybrana w głosowaniu tajnym. Uchwała Nr II/9/2024 została podjęta.")
    assert [(v["nr"], v["ok"], v["full"]) for v in out] == [("II/9/2024", True, "Wybór Przewodniczącego Rady Miejskiej w Tarnowie")]
    assert out[0]["taj"] == {"n": 5, "w": "Wybór dokonany: Ewa Lis", "r": [{"Jan Kowal": 2, "Ewa Lis": 2, "Głosy nieważne": 1}, {"Jan Kowal": 1, "Ewa Lis": 4}]}
    out = read("Radna Ewa Lis uzyskała 2 głosy.")
    assert [(v["nr"], v["ok"], v["taj"]["w"]) for v in out] == [(None, False, "Nikogo nie wybrano")]
    one = protokol.tally("oddali ogółem 5 kart. W wyborach Pani Anny Nowak otrzymała 5 głosów „za”, 0 głosów „przeciw”. Rada wybrała na Wiceprzewodniczącą radną Annę Nowak.", lambda s: uchwaly.councillor("radnego " + " ".join(s.split()[-2:]), NAMES))
    assert one == {"n": 5, "w": "Wybór dokonany: Anna Nowak", "r": [{"Za: Anna Nowak": 5}]}


def test_who_presided_and_when():
    """From the minutes, also of the time before the page was first built; a gap stays a gap."""
    says = lambda n, a="a": f"Przewodnicząc{a} Rady Miejskiej {n}: Dobrze. " * 3 + "Wiceprzewodniczący Rady Miejskiej Jan Kowal: Tak. " * 9  # noqa: E731
    t = {"chairs": [], "posts": {"Piotr Dąb": "Przewodniczący Rady", "Jan Kowal": "Wiceprzewodniczący Rady"}}
    texts = [("2026-06-25", says("Piotr Dąb", "y")), ("2026-05-28", "Nic."), ("2024-05-06", says("Anna Nowak")), ("2026-04-23", says("Anna Nowak"))]
    was = [{"n": "Anna Nowak", "od": "2024-05-06", "do": "2026-04-23", "f": "Przewodnicząca Rady"}]
    for _ in range(2):
        rada.chairs(t, texts, NAMES, "2026-12-28")
        assert t["chairs"] == [*was, {"n": "Piotr Dąb", "od": "2026-06-25", "f": "Przewodniczący Rady"}]
    t["posts"] = {"Ewa Lis": "Przewodnicząca Rady"}  # chosen since the last minutes: from the day first seen
    for day in ("2026-12-28", "2026-12-31"):
        rada.chairs(t, texts, NAMES, day)
        assert [(c["n"], c["od"], c.get("do")) for c in t["chairs"]][1:] == [("Piotr Dąb", "2026-06-25", "2026-06-25"), ("Ewa Lis", "2026-12-28", None)]


def test_the_club_of_one_who_left():
    p = {"A": {"klub": "x"}, "B": {"klub": "y"}, "C": {"klub": None}}
    rada.seats(p, ["A", "B"], {"A": "2026-01-01", "B": "2026-01-01", "C": "2024-06-19"}, {"A": "2024-05-06", "B": "2024-07-17", "C": "2024-05-06"})
    assert p["C"]["klub"] == "y"
    p["C"]["klub"] = None
    rada.seats(p, ["A", "B"], {"A": "2026-01-01", "B": "2026-01-01", "C": "2024-06-19"}, {"A": "2024-07-17", "B": "2024-07-17", "C": "2024-05-06"})
    assert p["C"]["klub"] is None  # two came: not guessed


def test_a_spatial_plans_title_says_first_where_it_is():
    plain, address = protokol.plain, rada.address
    title = "Miejscowy plan zagospodarowania przestrzennego obszaru miasta Tarnowa pomiędzy ulicami Lwowską i Skrzyszowską"
    assert plain(title) == "Plan zagospodarowania pomiędzy ulicami Lwowską i Skrzyszowską"
    assert plain("Przystąpienie do sporządzenia zmiany w części tekstowej miejscowego planu zagospodarowania przestrzennego terenu położonego "
                 "w Tarnowie, w rejonie ulicy Komunalnej") == "Rozpoczęcie prac nad zmianą planu zagospodarowania w rejonie ulicy Komunalnej"
    assert plain("Przystąpienie do sporządzenia miejscowego planu zagospodarowania przestrzennego obszaru miasta Tarnowa w rejonie ulicy "
                 "Kalinowej") == "Rozpoczęcie prac nad planem zagospodarowania w rejonie ulicy Kalinowej"
    assert plain("Opłata miejscowa") == "Opłata miejscowa"
    assert address(title) == "miejscowy-plan-zagospodarowania-przestrzennego-obszaru-miasta-tarnowa"  # the address stays


def test_a_title_does_not_end_at_a_street_named_after_a_bishop():
    import re
    assert not re.search(protokol.STOP, "w rejonie ulic: Błonie, Abp. Ablewicza i przedłużeniem Al. Piaskowej")
    assert re.search(protokol.STOP, "przyjęto plan. Opinia komisji")


def test_a_map_the_reader_cannot_take_does_not_cost_the_whole_file(monkeypatch):
    import pypdf

    def page(text):
        def extract_text():
            if text is None:
                raise pypdf.errors.LimitReachedError("too many tokens")
            return text
        return SimpleNamespace(extract_text=extract_text)
    monkeypatch.setattr(pypdf, "PdfReader", lambda data: SimpleNamespace(pages=[page("Plan w rejonie"), page(None), page("ulicy Lwowskiej")]))
    assert uchwaly.words_of(b"", "pdf") == "Plan w rejonie\nulicy Lwowskiej"


def test_files_lost_for_a_map_are_read_again_once(tmp_path, monkeypatch):
    store, opened = rada.Store(tmp_path), []
    (tmp_path / "protokoly").mkdir()
    for n, text in (("1", ""), ("2", ""), ("3", "kept")):
        (tmp_path / "protokoly" / f"{n}.txt").write_text(text)
    store.d["articles"] = {f"a{n}": {"files": [[n, "x", "pdf"]]} for n in "123"}
    store.d["opisy"] = {k: {"src": src, "v": "2", "ai": None} for k, src in (("plan", "a9,a1"), ("scan", "a2"), ("other", "a3"))}
    monkeypatch.setattr(rada.bip, "download", lambda n: opened.append(n) or n)
    monkeypatch.setattr(uchwaly, "words_of", lambda data, ext: "the plan" if data == "1" else "")
    rada.again(store)
    rada.again(store)
    assert opened == ["1", "2"] and set(store.d["opisy"]) == {"scan", "other"} and store.text("1", "pdf") == "the plan"
