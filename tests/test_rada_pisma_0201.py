"""Letters to the city, 2.1.2027: an answer that belongs to another letter, questions nobody is asked in, a slip mended where the page is
made, every file of an answer on its page. Every name is made up."""

import pytest
from test_rada_sprawy_3112 import T, TODAY, Ai, card, run, store  # noqa: F401 - store is a fixture

from tarnow_events.rada import dopiski, kontakt, pytania, sprawy, strony_spraw

def rail(n):
    return f"Odpowiadam w sprawie zamontowania poręczy przy schodach fontanny na placu Krótkim: jest tam pochylnia. Kancelaria Rady (KRM.0003.{n}.2026). " * 3


def letter(s, n, title, got, size=9, sent="Proszę się tym zająć, bo to ważne dla mieszkańców naszego osiedla. "):
    """One more letter with its answer; the same size makes two answers worth comparing."""
    s.texts[n * 10], s.texts[n * 10 + 1] = sent * 4, got
    s.d["articles"][f"a{n}"] = {"t": f"{n}. {title}", "link": f"https://bip.example/{n}", "pub": "2026-05-04", "files": [[n * 10, "pismo", "pdf", n], [n * 10 + 1, "odpowiedź", "pdf", size]]}
    k = pytania.key(str(n), title)
    s.d["pytania"][T][k] = {"a": f"a{n}", "d": "2026-05-04", "kto": ["Jan Kowal"]}
    return f"{T} {k}"


CROSSING, HANDRAIL = "Ponowny wniosek o poprawę widoczności przejścia dla pieszych na Długiej", "Wniosek o zamontowanie poręczy przy schodach na placu Krótkim"


def test_an_answer_of_another_letter_is_not_this_one_s(store):  # noqa: F811
    a, b = letter(store, 51, CROSSING, rail(52)), letter(store, 52, HANDRAIL, rail(52))
    store.d["pisma"][a] = {"src": "1:510,511", "n": 1, "ai": card("Poręcz przy fontannie", a="Poręczy nie będzie.", w="n")}
    store.d["pisma"][b] = {"src": "1:520,521", "n": 1, "ai": card("Poręcz przy fontannie", a="Poręczy nie będzie.", w="n")}
    pytania.strays(store)
    assert store.d["cudze"] == {"511": b}
    q, r = (store.d["pytania"][T][k.partition(" ")[2]] for k in (a, b))
    assert kontakt.letter_due(store, a, q) == "1:510" and kontakt.letter_due(store, b, r) is None  # only the wrong one is summed up anew
    assert "poręczy" not in kontakt.written(store, store.d["articles"]["a51"], {510: False, 511: False})
    rows = {x["n"]: x for x in kontakt.questions(store, T, {"Jan Kowal": "jan-kowal"})["jan-kowal"]}
    assert (rows["51"]["fa"], rows["51"]["a"], rows["51"]["w"]) == ([], "", "") and rows["52"]["fa"] == [521] and rows["52"]["a"]


@pytest.mark.parametrize("title, mine, other", [
    ("Wniosek o poręcz przy schodach fontanny", 52, 52),  # the same matter: one answer for both, though it names one
    (CROSSING, 51, 51),  # the city names this very letter
    ("Wnioski z IV sesji Rady", 52, 52),  # its title tells nothing
    (CROSSING, 99, 99),  # it names neither
])
def test_one_answer_meant_for_two_letters_stays_with_both(store, title, mine, other):  # noqa: F811
    letter(store, 51, title, rail(mine))
    letter(store, 52, HANDRAIL, rail(other))
    pytania.strays(store)
    assert store.d["cudze"] == {}


def test_different_answers_of_one_size_are_nobody_else_s(store):  # noqa: F811
    letter(store, 51, CROSSING, rail(52) + "Inaczej.")
    letter(store, 52, HANDRAIL, rail(52))
    pytania.strays(store)
    assert store.d["cudze"] == {}


def test_a_page_of_a_letter_with_nothing_but_another_s_answer_is_not_made(store):  # noqa: F811
    a, b = letter(store, 51, CROSSING, rail(52)), letter(store, 52, HANDRAIL, rail(52))
    for k, t in ((a, "Przejście na Długiej"), (b, "Poręcz przy fontannie")):
        store.d["pisma"][k] = {"src": "x", "n": 1, "ai": card(t)}
    run(store, Ai())
    assert {o["n"] for x in sprawy.public(store, [T], {T: {}}, TODAY) for o in x["l"]} >= {"51", "52"}
    pytania.strays(store)
    told = {o["n"] for x in sprawy.public(store, [T], {T: {}}, TODAY) for o in x["l"]}
    assert "51" not in told and "52" in told


@pytest.mark.parametrize("question", [
    "Czy zajmie się przejściem na ulicy Długiej, które jest prawie niewidoczne?",
    "Czy zapadliska na dojeździe naprawiać przez przełożenie kostki? Czy pozostałe zostaną naprawione?",
    "Czy przy schodach na placu Krótkim zamontować poręcz dla osób niepełnosprawnych?",
    "Czy wprowadzi się zniżki na karnety?",
    "Czy w budżecie miasta na 2027 rok ująć remont ulicy Długiej?",
    "Czy uporządkować odcinek ulicy?",
])
def test_a_question_that_asks_nobody_is_sent_back(question):
    assert "z osobą" in pytania.bare(question)


@pytest.mark.parametrize("question", [
    "Czy miasto naprawi tor? Czy wymieni ławki?",
    "Czy zmieni się organizacja ruchu na Długiej?",
    "Czy na Długiej powstanie chodnik?",
    "Czy wymieniony zostanie chodnik po zachodniej stronie ulicy?",
    "Czy działki przy Długiej można zagospodarować jako park?",
    "Czy miasto odświeży tablice zamiast wymieniać je na nowe?",
    "Czy miasto sprawdzi stan chodników koło przejść dla pieszych?",
    "Czy baza będzie dostępna, żeby mieszkańcy mogli ją sprawdzić?",
    "Czy naprawi to miasto?",
    "Dlaczego fontanna nie działa i kiedy ją włączyć?",
])
def test_a_full_question_passes(question):
    assert pytania.bare(question) == ""


@pytest.mark.parametrize("said, right", [
    ("Nowy chodnik przy Długiej nie ma w budżecie, miasto go tylko naprawi.", "Nowy chodnik przy Długiej nie jest ujęty w budżecie, miasto go tylko naprawi."),
    ("Ulica ma dziury, a remont nawierzchni nie ma w budżecie miasta.", "Ulica ma dziury, a remont nawierzchni nie jest ujęty w budżecie miasta."),
    ("Przebudowa Długiej nie ma w budżecie miasta na 2026 rok.", "Przebudowa Długiej nie jest ujęta w budżecie miasta na 2026 rok."),
    *[(t, t) for t in ("Nowego chodnika nie ma w budżecie miasta.", "Wydział nie ma w budżecie na 2026 rok wolnych środków.", "Wjazdu nie będzie, bo remontu nie ma w budżecie.",
                       "Remont stoi, bo miasto nie ma w budżecie miasta pieniędzy.")],
])
def test_what_is_not_in_the_budget_is_said_in_polish(said, right):
    assert pytania.mended(said) == right


def test_every_file_of_an_answer_is_on_its_page(store):  # noqa: F811
    k = letter(store, 51, HANDRAIL, "Poręczy nie będzie. " * 20)
    store.d["articles"]["a51"]["files"].append([512, "uzupełnienie odpowiedzi", "pdf", 7])
    store.texts[512] = "Spotkanie odbędzie się wiosną. " * 10
    store.d["pisma"][k] = {"src": "x", "n": 1, "ai": card("Poręcz przy fontannie")}
    run(store, Ai())
    o = next(o for x in sprawy.public(store, [T], {T: {}}, TODAY) for o in x["l"] if o["n"] == "51")
    assert o["fa"] == [511, 512]
    html = strony_spraw.talk(o)
    assert html.count("Przeczytaj odpowiedź") == 2 and "id=512" in html and "Przeczytaj odpowiedź 2" in html


def test_the_notes_stand_under_the_letters_own_names():
    for n in ("481", "508", "672"):
        name = next(k for k in dopiski.NOTES if k.startswith(f"{n} "))
        assert dopiski.note(name).startswith(f"=== WSKAZÓWKA DO PISMA NR {n}")


def test_long_papers_keep_the_letters_apart():
    """Two letters and an answer with pages of tables: only the tables are noted, the numbers, both letters and the note stay (2.1.2027)."""
    from tarnow_events.rada import opis
    table = "\n".join(f"Wlot {i}: {i * 7} 0.{i} {i * 3}" for i in range(2500))
    text = ("=== PISMO nr 62, 1 maja 2026 ===\nProszę o wyjazd w lewo.\n\n=== ODPOWIEDŹ na nr 62 ===\nNie ma takich planów.\n\n=== PISMO nr 88, 2 maja 2026 ===\nProszę o zawrotkę.\n\n"
            f"=== ODPOWIEDŹ na nr 88 ===\nZawrotki nie będzie.\n{'Miasto przekazuje raport. ' * 110}\n{table}\n\n=== WSKAZÓWKA DO PISMA NR 88 (nie cytuj jej) ===\nTo ważne.")

    class Notes:
        def __init__(self, answer):
            self.asked, self.answer = [], answer

        def ask_info(self, prompt, schema):
            self.asked.append(prompt)
            return self.answer

    ai = Notes({"fakty": ["Audytor odradza zawrotkę."], "kwoty": []})
    out = opis.shorter(ai, "Rondo", text, 6000)
    assert opis.tokens(out) <= 6000 and "Audytor odradza zawrotkę." in out and "Wlot 2400" not in out and ai.asked
    assert [ln for ln in out.split("\n") if ln.startswith("===")] == [ln for ln in text.split("\n") if ln.startswith("===")]
    for said in ("Proszę o wyjazd w lewo.", "Nie ma takich planów.", "Proszę o zawrotkę.", "Zawrotki nie będzie.", "To ważne."):
        assert said in out
    assert not any("Proszę o wyjazd" in p or "To ważne" in p for p in ai.asked)
    assert opis.shorter(Notes(None), "Rondo", text, 6000) is None  # no answer: asked again in a later build
    assert opis.shorter(Notes(None), "Rondo", "=== PISMO nr 62 ===\nKrótko.", 6000).strip().endswith("Krótko.")  # short enough: as it was
