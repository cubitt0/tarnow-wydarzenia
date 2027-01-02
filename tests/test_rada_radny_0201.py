"""What stood wrongly in the councillors' texts of 2.1.2027, and how it is put right where the page is written."""

import pytest

from tarnow_events.rada import osoba


def term(answers: str, votes: list[tuple[str, str, str]], **who) -> dict:
    """answers: of the one member, a letter for each vote (title, full name, day)."""
    return {"R": [{"k": 0, "ty": "radny", **who}], "S": [{"d": d} for _, _, d in votes],
            "V": [{"t": t, "full": f, "s": n, "g": [a], "u": True, "ok": True, "te": ["podatki"], **({"ai": {"za": "uznanie skargi za bezzasadną"}} if "Skarga" in t else {})} for n, ((t, f, _), a) in enumerate(zip(votes, answers))]}


NOBODY = term("Z", [("Kino", "[1] Kino", "2026-01-29")])
TAX = [("Podatek od nieruchomości: wyższe stawki", "[3] Podatek od nieruchomości na terenie Gminy Miasta Tarnowa", d) for d in ("2024-09-12", "2025-09-17", "2026-09-10")]


@pytest.mark.parametrize(("was", "now"), [
    ("Popiera apelu o rozwój miasta.", "Popiera apel o rozwój miasta."),
    ("Był przeciw rzadszych odbiorów śmieci.", "Był przeciw rzadszym odbiorom śmieci."),
    ("Popiera pomoc dla seniorów oraz osób niesprawnych.", "Popiera pomoc dla seniorów oraz osób niepełnosprawnych."),
    ("Wspiera usługi dla niesprawnych.", "Wspiera usługi dla osób niepełnosprawnych."),
    ("Był przeciw podwyżce opłaty za śmieci, która utrzymywałaby opłatę na poziomie 35 zł miesięcznie od osoby.", "Był przeciw podwyżce opłaty za śmieci."),
    ("Był przeciw kończeniu prac nad planem, więc prace nad nim trwały dalej.", "Był przeciw kończeniu prac nad planem."),
    ("Odrzuca darmowe przejazdy i darmową pierwszą godzinę parkowania.", "Odrzuca petycje o darmowe przejazdy i darmową pierwszą godzinę parkowania."),
    ("Utrzymuje diety radnych i odrzuca skargi mieszkańców.", "Popiera utrzymanie diet radnych i odrzuca skargi mieszkańców."),
])
def test_slips_of_the_model_are_mended(was, now):
    assert osoba.honest(was, NOBODY, 0) == now


def test_a_name_with_an_initial_does_not_end_a_sentence():
    assert osoba.SENTENCE.split("Poparł statut Szpitala im. E. Szczeklika. Był za planem.") == ["Poparł statut Szpitala im. E. Szczeklika.", "Był za planem."]


def test_the_same_vote_is_told_once_and_the_other_half_stays():
    text = ["Jest za nowymi planami, a przy sprzeciwie wobec budowy spopielarni wstrzymał się.", "Wstrzymał się przy sprzeciwie wobec budowy spopielarni, a popierał miejskie mieszkania i wyższe podatki."]
    assert osoba.twice(text) == text[1:]
    assert osoba.told_once(text) == [text[0], "Popierał miejskie mieszkania i wyższe podatki."]
    other = ["Jest przeciw łączeniu szkół.", "Wstrzymał się przy łączeniu szkół sportowych.", "Popiera łączenie szkół."]
    assert osoba.told_once(other) == other  # another answer, or another matter


def test_the_rates_refused_have_their_years():
    assert osoba.placed("Był przeciw wyższym stawkom podatku od nieruchomości.", term("PZZ", TAX), 0) == "Był przeciw wyższym stawkom podatku od nieruchomości na 2025 rok."
    assert osoba.placed("Był przeciw nowym stawkom podatku od nieruchomości na 2026 i 2027 rok.", term("ZPP", TAX), 0).count("rok") == 1


def test_a_vote_against_calling_a_complaint_unfounded():
    t = term("P", [("Skarga na hałas przy ulicy Chemicznej", "[12] Rozpatrzenie skargi", "2026-10-29")])
    assert osoba.placed("Był przeciw uznaniu skargi na hałas za zasadną.", t, 0) == "Był przeciw uznaniu skargi na hałas za bezzasadną."


def test_who_has_left_the_council_is_told_of_in_the_past():
    t = term("Z", [("Kino", "[1] Kino", "2024-05-23")], do="2024-06-19")
    assert osoba.placed("Popiera sprzedaż działek. Jest za nową szkołą. W każdym głosowaniu jest po tej samej stronie co klub.", t, 0) == "Poparł sprzedaż działek. Był za nową szkołą. W każdym głosowaniu był po tej samej stronie co klub."
