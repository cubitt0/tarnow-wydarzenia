"""Chosen letters of the councillors done anew, a long run that makes way for them, street names misread on a scan (1.1.2027)."""

import io
import json
from datetime import datetime, timezone

import httpx
import pytest
from PIL import Image
from test_plan import planned, push
from test_rada_sprawy_3112 import T, TODAY, TYPED, Ai, card, run, store  # noqa: F401 - store is a fixture

from tarnow_events import rada, stages
from tarnow_events.ai import Gemini
from tarnow_events.kolejka import JOB, Waiting
from tarnow_events.rada import dopiski, kontakt, pytania, sprawy, uchwaly, wybrane

K7, K9, K3, K5 = (f"{T} {k}" for k in ("7 wniosek-o-remont-toru-na-dlugiej", "9 zapytanie-dot-toru-saneczkowego", "3 wniosek-o-lawki-w-parku", "5 wnioski-z-iv-sesji-rm-19-czerwca-2024-r"))


# ── street names ─────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("said, street", [
    ("Krzyskiej", "Krzyska"), ("Krzyckiej", None), ("Polnej", "Polna"), ("Północnej", None), ("Żurawiej", "Żurawia"), ("Hodowlanej", "Hodowlana"), ("Tuwima", "Juliana Tuwima"), ("Mostowską", None),
])
def test_only_the_ending_of_a_street_s_name_may_differ(said, street):
    assert pytania.street(said) == street


def page():
    f = io.BytesIO()
    Image.new("RGB", (200, 300), "white").save(f, "JPEG")
    return f.getvalue()


class Map:
    """What the map knows: nothing, a street of that name, or it does not answer."""

    def __init__(self, hits=()):
        self.hits, self.asked = hits, []

    def named(self, name):
        self.asked.append(name)
        return None if self.hits is None else [{"n": n, "k": k, "at": [50, 21]} for n, k in self.hits]


class Eye:
    def __init__(self, name):
        self.name, self.asked = name, []

    def ask_info(self, prompt, schema, pictures, unless=None):
        self.asked.append((prompt, len(pictures)))
        return self.name and {"nazwa": self.name}


READ = "Parking przy ul. Krzyckiej i przy ulicy Mostowej, za ul. Zupełnieinną. Kosze na ul. Krzyckiej."


def test_a_street_the_city_has_not_is_looked_at_again_on_the_scan():
    (said, like, sure), = pytania.misread(READ)
    assert said == "Krzyckiej" and like[0] == sure == "Krzyska"
    right = READ.replace("Krzyckiej", "Krzyskiej")
    eye, town = Eye("ul. Krzyskiej"), Map()
    assert pytania.respelt(eye, page(), READ, town) == right and town.asked == ["Krzycka", "Zupełnieinną"]
    assert "Krzyska" in eye.asked[0][0] and eye.asked[0][1] == 2 and len(eye.asked) == 1
    for again in ("Krzyckiej", None):  # the same once more, no answer: a single letter from one street only
        assert pytania.respelt(Eye(again), page(), READ, town) == right
    assert pytania.respelt(Eye("Mostowej"), page(), READ, town) == READ  # another street that is there
    assert pytania.misread("Przy ul. Krzyskiej, na ulicy Wałowej i ul. Juliana Tuwima.") == []


@pytest.mark.parametrize("hits", [None, [("Krzycka", "highway")]])
def test_a_street_without_houses_or_an_unsure_map_changes_nothing(hits):
    eye = Eye("Krzyskiej")
    assert pytania.respelt(eye, page(), READ, Map(hits)) == READ and not eye.asked


def test_a_name_of_another_kind_is_never_put_in_without_the_scan():
    (_, like, sure), = pytania.misread("na ul. Kmicickiej")
    assert "Andrzeja Kmicica" in like and not sure


def test_two_streets_as_near_are_not_chosen_between(monkeypatch):
    monkeypatch.setattr(pytania, "_streets", lambda: {"Krzyska": {}, "Krzywka": {}})
    (_, like, sure), = pytania.misread("przy ul. Krzyckiej")
    assert len(like) == 2 and not sure and pytania.respelt(Eye("Krzyckiej"), page(), "przy ul. Krzyckiej", Map()) == "przy ul. Krzyckiej"


@pytest.mark.parametrize("said, other, right", [
    ("Kmicickiej", "Interpelacja w sprawie nawierzchni ulicy Kmiecika\nul. Mickiewicza 2, Tarnów", "Kmiecika"),
    ("Mostowskiej", "ścieżka na ul. Ignacego Mościckiego do ul. Hodowlaną", "Mościckiego"),
    ("Żuławskiej", "uzupełnienia ubytków na ul. Przyjaznej i Żurawiej", "Żurawiej"),
    ("Żuławskiej", "ulica Żurawia", "Żurawiej"),
    ("Krzyckiej", "ulica Krzycka", None),  # the title says the same: no scan was misread
    ("Mostowskiej", "ul. Wałowa i ul. Krakowska", None),
])
def test_the_letter_s_title_or_answer_names_the_street_a_scan_was_misread_as(said, other, right):
    text = f"dziury na ul. {said}, przy ul. {said}."
    eye = Eye(None)
    got = pytania.respelt(eye, page(), text, Map(), lambda: other)
    if right:
        assert got == text.replace(said, right) and not eye.asked
    elif said == "Mostowskiej":
        assert got == text
    else:
        assert pytania.told_elsewhere(said, text, other) == ""


def test_the_second_street_of_two_is_looked_at_and_a_far_one_is_read_again():
    assert pytania.respelt(Eye(None), page(), "ulic Przyjaznej i Żuławskiej.", Map(), lambda: "Przyjaznej i Żurawiej") == "ulic Przyjaznej i Żurawiej."
    text = "w rejonie ul. Warywskiej, w kierunku potoku"
    eye = Eye("Warzywnej")
    assert pytania.respelt(eye, page(), text, Map(), lambda: "utworzenia parku Grabówka") == text.replace("Warywskiej", "Warzywnej")
    assert "Warzywna" in eye.asked[0][0]
    assert pytania.respelt(Eye(None), page(), text, Map()) == text  # no answer: nobody guesses
    # A street the scan names beside it is another one: "Mościckiego do Mostowskiej" keeps both.
    assert pytania.told_elsewhere("Mostowskiej", "ul. Mościckiego do ul. Mostowskiej", "ul. Mościckiego") == ""


PARK = "564. Interpelacja ws. utworzenia parku Grabówka\nRada Osiedla Zielone, mieszkańcy Krakowa i Nowodabrowskiej, sosnina, Piaskówka"


@pytest.mark.parametrize("read, right", [
    ("Park Grąbówka i mieszkańcy Grąbówki", "Park Grabówka i mieszkańcy Grabówki"),  # the owner's page, 1.1.2027
    ("Nowodąbrowskiej w Krakowie, Piaskową, Kraków", None),  # typed without Polish letters; ó that changes with the case; other words
    ("SZKOŁA Grabówka", None),
])
def test_a_name_gets_the_polish_marks_it_is_typed_with(read, right):
    assert pytania.as_typed(read, PARK) == (right or read)


@pytest.mark.parametrize("said, right", [
    ("od Ronda Żołnierzy Wyklętych do zbiegu z Hodowlana zalegał piasek", "od Ronda Żołnierzy Wyklętych do zbiegu z Hodowlaną zalegał piasek"),
    ("Czy do zbiegu z ul. Hodowlana?", "Czy do zbiegu z ul. Hodowlaną?"),
    ("skrzyżowanie Mościckiego z Hodowlana", "skrzyżowanie Mościckiego z Hodowlaną"),
    ("skrzyżowanie z Wilsona", None), ("zbieg z Krzyska", None), ("skrzyżowanie z Czarna Droga", None), ("ulica Hodowlana", None), ("Przy Mościckiego jest Hodowlana", None),
])
def test_the_case_of_a_street_at_a_crossing(said, right):
    assert pytania.crossing(said, "do zbiegu z ul. Hodowlaną, ul. Wilsona, Czarną Drogą") == (right or said)


def test_an_estate_the_city_has_not_is_the_one_the_letter_s_title_names():
    for said in ("na osiedlu Zielune", "os. Zielune"):
        assert pytania.as_typed(said, PARK, Map()) == said.replace("Zielune", "Zielone")
        assert pytania.as_typed(said, PARK, Map(None)) == said  # the map does not answer
    assert pytania.as_typed("na osiedlu Koszyckim", PARK, Map()) == "na osiedlu Koszyckim"


def test_a_scan_and_a_summary_get_the_names_as_typed(store, monkeypatch):  # noqa: F811
    monkeypatch.setattr(rada, "beside", lambda *_: PARK)
    monkeypatch.setattr(rada, "Geocoder", lambda _: Map())
    assert rada._as_meant(store, Eye(None), [1, "pismo", "pdf", 1], page(), "Park Grąbówka przy ul. Polnej") == "Park Grabówka przy ul. Polnej"
    ans = {"tytul": "Park Grąbówka", "pytanie": "Czy powstanie Park Grąbówka?", "odpowiedz": "Tak.", "temat": "zielen", "wynik": "z", "miejsca": []}
    assert pytania.checked(ans, PARK, True)[0]["t"] == "Park Grabówka"


@pytest.mark.parametrize("question, is_bare", [
    ("Czy uporządkować odcinek ulicy?", True), ("Chodnik jest zniszczony. Czy nie naprawić go?", True), ("Czy pomóc mieszkańcom?", True),
    ("Czy miasto uporządkuje odcinek ulicy?", False), ("Czy można wyznaczyć miejsca?", False), ("Czy część drzew zostanie?", False),
    ("Kiedy i czy ilość miejsc wzrośnie?", False), ("Czy będzie można wejść?", False),
])
def test_a_question_with_nobody_who_would_do_it(question, is_bare):
    assert bool(pytania.bare(question)) is is_bare


def test_such_a_question_is_sent_back_and_never_costs_the_page():
    ans = {"tytul": "Piasek na Długiej", "pytanie": "Czy uporządkować ulicę?", "odpowiedz": "Tak.", "temat": "drogi", "wynik": "z", "miejsca": []}
    asked = []

    class Twice:
        def __init__(self, second):
            self.second = second

        def ask_info(self, prompt, *a, **k):
            asked.append(prompt)
            return ans if len(asked) % 2 else {**ans, "pytanie": self.second}

    assert pytania.write(Twice("Czy miasto uporządkuje ulicę?"), "1. Wniosek", "Proszę o uporządkowanie ulicy.", True)[0]["q"] == "Czy miasto uporządkuje ulicę?"
    assert "Czy miasto naprawi" in asked[1] and len(asked) == 2
    assert pytania.write(Twice("Czy uporządkować ulicę?"), "1. Wniosek", "Proszę o uporządkowanie ulicy.", True)[0]["q"] == "Czy uporządkować ulicę?"


def test_an_awkward_question_gets_its_turn_after_another_fault():
    """Letter 508: the first answer had another fault, and the awkward second one was the last."""
    good = {"tytul": "Piasek na Długiej", "pytanie": "Czy miasto uporządkuje ulicę?", "odpowiedz": "Tak.", "temat": "drogi", "wynik": "z", "miejsca": []}
    awkward, wrong = {**good, "pytanie": "Czy uporządkować ulicę?"}, {**good, "odpowiedz": "Za 777 zł."}

    def write(*answers):
        left = list(answers)
        ai = type("AI", (), {"ask_info": lambda self, prompt, *a, **k: left.pop(0)})()
        got = pytania.write(ai, "1. Wniosek", "Proszę o uporządkowanie ulicy.", True)
        return got and got[0] and got[0]["q"], len(left)

    assert write(wrong, awkward, good) == (good["pytanie"], 0)
    assert write(wrong, awkward, wrong) == (awkward["pytanie"], 0)  # the best there was
    assert write(wrong, awkward, None) == (awkward["pytanie"], 0)
    assert write(good, wrong, wrong) == (good["pytanie"], 2)
    assert write(wrong, wrong, wrong) == (None, 0) and write(wrong, None, good) == (None, 1)


def test_a_place_found_before_stays_when_none_is_found_now(store, monkeypatch):  # noqa: F811
    k = next(k for k in store.d["pytania"][T] if k.startswith("7 "))
    monkeypatch.setattr(pytania, "places", lambda store, geo, ai: ai.update(m=[]))
    monkeypatch.setattr(pytania, "settled", lambda at, name, geo: [1, 1] if "Zielone" in name else at)
    store.texts[70] = "Tablica stoi przy ulicy Hodowlanej, na osiedlu Zielonym." + " Prosimy o pomoc." * 20
    keep = [20.96, 50.01, "Tablica przy ulicy Hodowlanej"]
    for had, now in (([keep], [keep]), ([[20.9, 50.0, "ul. Mostowska"]], []), ([[20.9, 50.0, "Osiedle Zielone"], keep], [keep]), ([], [])):  # not in the letter; elsewhere on the map
        store.d["pisma"][f"{T} {k}"]["ai"]["m"] = had
        kontakt.keep_letter(store, Map(), f"{T} {k}", {"a": "a7"}, "s", ({"m": [["x", "y"]]}, []))
        assert store.d["pisma"][f"{T} {k}"]["ai"]["m"] == now


def test_a_place_given_by_hand_only_where_none_was_found(store, monkeypatch):  # noqa: F811
    k = next(k for k in store.d["pytania"][T] if k.startswith("7 "))
    monkeypatch.setitem(dopiski.PLACES, k, [[21.0, 50.02, "Punkt widokowy"]])
    monkeypatch.setattr(pytania, "settled", lambda at, name, geo: at)
    for had, now in (([], [[21.0, 50.02, "Punkt widokowy"]]), ([[20.9, 50.0, "Tor"]], [[20.9, 50.0, "Tor"]])):
        store.d["pisma"][f"{T} {k}"]["ai"]["m"] = had
        kontakt.settle(store, Map())
        assert store.d["pisma"][f"{T} {k}"]["ai"]["m"] == now
    assert all(20.9 < x < 21.1 and 49.95 < y < 50.1 for at in dopiski.PLACES.values() for x, y, _ in at)


def test_the_days_of_a_letter_and_its_answer_stand_by_them(store):  # noqa: F811
    """"Końcem drugiego kwartału br." was told as 2025, rightly, and thrown away (letter 194)."""
    store.d["odp_dni"] = {"71": "2025-01-09", "p70": "2024-12-23"}
    text = kontakt.written(store, store.d["articles"]["a7"], {70: False, 71: False})
    assert "PISMO DO MIASTA, 23 grudnia 2024: " in text and "ODPOWIEDŹ MIASTA, 9 stycznia 2025: " in text
    store.d["odp_dni"] = {}
    assert "ODPOWIEDŹ MIASTA: " in kontakt.written(store, store.d["articles"]["a7"], {70: False, 71: False})


class Rondo(Map):
    def named(self, name):
        return [{"n": "Rondo Żołnierzy Wyklętych", "k": "highway", "at": [50.01788, 20.94242]}] if name == "Rondo Żołnierzy Wyklętych" else []


@pytest.mark.parametrize("text, ends", [
    ("chodnika na ul. Mościckiego w Tarnowie od Ronda\nŻołnierzy Wyklętych do zbiegu z ul. Hodowlaną.", ["Rondo Żołnierzy Wyklętych", "Skrzyżowanie: Ignacego Mościckiego i Hodowlana"]),
    ("Na ulicy Azotowej, między ulicami Witosa a Dunajcową, są dziury.", ["Skrzyżowanie: Azotowa i Wincentego Witosa", "Skrzyżowanie: Azotowa i Dunajcowa"]),
    ("na ul. Mościckiego od Ronda Nieznanego do ul. Hodowlanej", []),  # one end is not found
    ("na ul. Azotowej od ul. Witosa do ul. Hodowlanej", []),  # the streets do not meet
    ("na ul. Azotowej między ul. Witosa a ul. Dunajcową i na ul. Mościckiego od ul. Wiejskiej do ul. Reymonta", []),  # two stretches
    ("dziury na ul. Mościckiego", []),
])
def test_a_stretch_of_a_street_has_both_its_ends(text, ends):
    got = pytania.stretch(text, Rondo())
    assert [x[2] for x in got] == ends and all(20.9 < x[0] < 21.1 and 49.9 < x[1] < 50.1 for x in got)


def test_the_ends_are_put_in_only_where_no_place_was_found(store, monkeypatch):  # noqa: F811
    store.texts[70] = "Dziury na ul. Azotowej między ul. Witosa a ul. Dunajcową."
    k = next(k for k in store.d["pytania"][T] if k.startswith("7 "))
    for places, n in (([], 2), ([["Tor", "Długa"]], 1)):
        kontakt.keep_letter(store, Map(), f"{T} {k}", {"a": "a7"}, "s", ({"m": places}, []))
        assert len(store.d["pisma"][f"{T} {k}"]["ai"]["m"]) == n


def test_what_lies_beside_a_scan(store, monkeypatch):  # noqa: F811
    store.d["articles"]["x1"] = {"t": "616. Ubytki na Żurawiej", "files": [[900, "pismo", "pdf", 1], [901, "odpowiedź", "pdf", 1]]}
    monkeypatch.setattr(store, "text", lambda n, e: {901: "ulicy Żurawiej"}[n])
    assert rada.beside(store, [900, "pismo", "pdf", 1]) == "616. Ubytki na Żurawiej\nulicy Żurawiej"


# ── what a run is asked for ──────────────────────────────────────────────────────────────────────
def test_a_run_for_chosen_letters_reads_nothing_else(tmp_path):
    _, on, got = push(tmp_path, "x [build: rada=611, rada=https://example.pl/sprawy/2026-03-24/dzikie-wysypiska/]")
    assert on == {"city", "rada"} and got["rada_only"] == "611 https://example.pl/sprawy/2026-03-24/dzikie-wysypiska/"
    _, on, got = push(tmp_path, "x [build: rada]")
    assert on == {"city", "rada"} and got["rada_only"] == ""
    for what in ("rada, rada=611", "rada=", "rada=6 11", "rada=$(id)", "ceny=1"):
        assert planned(tmp_path, GITHUB_EVENT_NAME="workflow_dispatch", WHAT=what)[0] == 1


def test_a_run_for_the_councillors_texts_alone(tmp_path):
    assert push(tmp_path, "x [build: rada=radni]")[2]["rada_only"] == "radni" and push(tmp_path, "x [build: rada=jan-kowal, rada=611]")[2]["rada_only"] == "jan-kowal 611"


def test_what_the_last_whole_reading_left_still_waits_after_a_short_run(tmp_path):
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    whole = stages.save_turn(tmp_path, "rada", {"ai_waiting": 1017, "votes": 5}, now)
    for got in ({"only": 2, "left": 0}, {"only": 0, "error": True}):
        after = stages.save_turn(tmp_path, "rada", got, now.replace(day=2))
        assert {k: after[k] for k in ("done", "waiting", "stats")} == {k: whole[k] for k in ("done", "waiting", "stats")} and "error" not in after


# ── a long run makes way ─────────────────────────────────────────────────────────────────────────
ENV = {"GITHUB_REPOSITORY": "a/b", "GITHUB_RUN_ID": "1", "GITHUB_TOKEN": "t"}


def github(runs, jobs, asked):
    def get(url, **_):
        asked.append(url)
        body = {"jobs": [{"name": f"city / {JOB}", "status": jobs}]} if "/jobs" in url else {"workflow_runs": runs}
        return httpx.Response(200, json=body, request=httpx.Request("GET", url))
    return get


HAND = {"id": 2, "status": "pending", "event": "workflow_dispatch", "display_title": "rada=611", "head_commit": {"message": "x"}}


@pytest.mark.parametrize("run_, jobs, waits", [
    (HAND, "pending", True), (HAND, "queued", True), (HAND, "in_progress", False), (HAND, "completed", False),
    ({**HAND, "id": 1}, "pending", False),  # itself
    ({**HAND, "status": "completed"}, "pending", False),
    ({**HAND, "display_title": "rada, ceny"}, "pending", False),
    ({**HAND, "display_title": "site", "head_commit": {"message": "x [build: rada=611]"}}, "pending", False),  # by hand: the commit's tag says nothing
    ({**HAND, "event": "push", "display_title": "x", "head_commit": {"message": "x\n\n[build: rada=611]"}}, "pending", True),
    ({**HAND, "event": "push", "head_commit": {"message": "explains rada=611"}}, "pending", False),
    ({**HAND, "event": "schedule"}, "pending", False),
])
def test_only_a_short_run_that_waits_for_the_council_s_turn_stops_a_long_one(run_, jobs, waits):
    assert Waiting(ENV, github([run_], jobs, []))() is waits


def test_github_is_asked_now_and_then_and_its_silence_stops_nobody():
    asked, now = [], [1000.0]
    w = Waiting(ENV, github([], "", asked), lambda: now[0])
    assert not any(w() for _ in range(50)) and len(asked) == 1
    now[0] += 91
    assert not w() and len(asked) == 2

    def broken(url, **_):
        raise httpx.ConnectError("x")
    assert not Waiting(ENV, broken)() and not Waiting({}, broken)()


def test_a_part_that_makes_way_asks_nothing_more(tmp_path):
    g = Gemini.__new__(Gemini)
    g._info_until, g.info_out_of_time, g.info_stop = None, False, lambda: True
    assert not g.info_budget_left() and g.info_out_of_time


# ── the letters ──────────────────────────────────────────────────────────────────────────────────
class Writer(Ai):
    """Our own model, and the one that sums a letter up."""
    title = "Ławki nad rzeką"

    def ask_info(self, prompt, schema, pictures=None, unless=None):
        self.asked.append("SUMMARY" if not pictures else "SCAN")
        return {"tekst": "Proszę o ławki nad rzeką. " * 12, "akapity": "druk"} if pictures else self.title and {"tytul": self.title, "temat": "drogi", "pytanie": "Czy będą ławki?", "odpowiedz": "Tak.", "wynik": "p", "miejsca": []}


@pytest.fixture
def done(store, monkeypatch):  # noqa: F811
    run(store, Ai())
    monkeypatch.setattr(store, "article", lambda i, again=False: store.d["articles"][i])
    monkeypatch.setattr(wybrane.bip, "download", lambda n: str(n).encode())
    monkeypatch.setattr(uchwaly, "pages_of", lambda data: [("typed", None)])
    return store


def test_letters_are_found_by_number_and_by_their_page(done):
    done.d["sprawy_do"][K9] = {"v": "1", "do": K7}
    page = done.d["sprawy"][K7]["adr"]
    assert wybrane.chosen(done, [T], "3") == [K3] and wybrane.chosen(done, [T], f"https://x.pl/sprawy/{page}/ 3, 7") == [K7, K9, K3]
    for nothing in ("12345", "2026-01-01/nie-ma"):
        with pytest.raises(ValueError):
            wybrane.chosen(done, [T], nothing)


def test_only_the_chosen_letter_and_its_page_are_written_anew(done):
    before, pages = json.loads(json.dumps(done.d["pisma"])), json.loads(json.dumps(done.d["sprawy"]))
    ai = Writer()
    got = wybrane.redo(done, ai, [T], "3", TYPED, TODAY)
    assert got == {"only": 1, "left": 0} and done.d["pisma"][K3]["ai"]["t"] == "Ławki nad rzeką"
    assert {k: x for k, x in done.d["pisma"].items() if k != K3} == {k: x for k, x in before.items() if k != K3}
    assert done.d["sprawy"][K7] == pages[K7] and done.d["sprawy"][K3]["adr"] == pages[K3]["adr"] and done.d["sprawy"][K3]["src"] == pages[K3]["src"]
    assert ai.asked.count("SUMMARY") == 1 and sum("=== PISMO nr" in p for p in ai.asked) == 1
    ai.asked.clear()
    assert sprawy.texts(done, ai, sprawy.letters(done, [T]), 1, TODAY, TYPED) == 0 and not ai.asked  # the next whole run has nothing to do with it


def test_what_does_not_come_out_stays_as_it_was(done):
    before, pages = json.loads(json.dumps(done.d["pisma"])), json.loads(json.dumps(done.d["sprawy"]))
    ai = Writer()
    ai.title = ""
    with pytest.raises(ValueError):
        wybrane.redo(done, ai, [T], "3", TYPED, TODAY)
    assert done.d["pisma"] == before and done.d["sprawy"] == pages


def test_a_scan_is_read_again_and_its_old_text_stays_when_it_cannot_be(done, monkeypatch):
    f = done.d["articles"]["a3"]["files"][0]
    path = done.dir / "protokoly" / f"{f[0]}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("stary tekst")
    monkeypatch.setattr(done, "text", lambda n, ext: path.read_text() if n == f[0] else done.texts[n])
    monkeypatch.setattr(uchwaly, "pages_of", lambda data: [("", b"photo")] if data == str(f[0]).encode() else [("typed", None)])
    done.d["seen_whole"] = [str(f[0])]
    seen = []
    assert not wybrane._read_again(done, None, lambda s, ai, f, mixed: seen.append(s.text(f[0], "pdf")), f)
    assert seen == [""] and path.read_text() == "stary tekst" and done.d["seen_whole"] == [str(f[0])]
    assert wybrane._read_again(done, None, lambda s, ai, f, mixed: path.write_text("nowy tekst") and True, f) and path.read_text() == "nowy tekst"


def test_a_letter_with_several_matters_is_cut_anew(done):
    was = done.d["czesci"][K5]["ai"]
    assert was
    ai = Writer()
    got = wybrane.redo(done, ai, [T], "5", TYPED, TODAY)
    assert got == {"only": 1, "left": 0} and done.d["czesci"][K5]["src"] != wybrane.AGAIN and len(done.d["czesci"][K5]["ai"]) == len(was)


def test_a_rejected_summary_does_not_take_the_old_one_away(done):
    assert kontakt.keep_letter(done, None, K3, {"a": "a3"}, "new", (None, ["x"])) is False
    done.d["pisma"][K3] = {"src": "x", "n": 1, "ai": card("Ławki")}
