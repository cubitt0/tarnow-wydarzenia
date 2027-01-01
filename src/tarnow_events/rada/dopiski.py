"""What the model is told beside a letter's papers, for the few letters it got wrong: what the city did and did not say. Kept under the
letter's own name (pytania.key) and read every time a text about it is written, so a later rewriting does not bring the mistake back.
Not shown to anybody; the notes the pages show are in uwagi.py."""

from __future__ import annotations

NOTES = {
    # "Park na obu działkach nie powstanie": the city said how much fits there and who would pay, neither yes nor no (1.1.2027)
    "564 interpelacja-ws-utworzenia-parku-grabowka":
        "Miasto nie napisało, że park powstanie, ani że nie powstanie, więc nie pisz ani jednego, ani drugiego. Odpowiedź miasta to: teren "
        "jest mały, zmieści się najwyżej 10-15 drzew i kilka grup krzewów; na działce nr 2/8 można tylko dosadzić drzewa wzdłuż zachodniego "
        "ogrodzenia placu zabaw; miasto nie ma teraz pieniędzy na nasadzenia, ale pomoże je zaplanować, jeśli zapłaci za nie Rada Osiedla; "
        "drzewa mogą też trafić tu w ramach nasadzeń zastępczych.",
}
_BOARDS = ("Nie pisz, że gabloty są własnością Rady Osiedla Mościce: miasto napisało tylko, że rada jest ich użytkownikiem i ma do nich klucze, "
           "a wymieniono je zgodnie z jej uchwałą i z jej środków. W sprawie dostępu do gabloty trzeba zwracać się do rady.")
NOTES |= {"566 wniosek-ws-tablicy-ogloszen-przy-ul-zbylitowskiej": _BOARDS, "586 poparcie-wniosku-ws-tablicy-ogloszeniowej-przy-ul-zbylitowsk": _BOARDS}

# The place of a letter whose own words do not lead to it on the map: [[lon, lat, name]]. Only where no other was found.
PLACES = {
    "370 interpelacja-ws-punktu-widokowego-na-osiedlu-westerplatte": [[21.00778, 50.02784, "Punkt widokowy na osiedlu Westerplatte"]],  # OpenStreetMap
}


def note(name: str) -> str:
    """The note of a letter as a part of its papers, "" when it has none."""
    said = NOTES.get(name.split("#")[0])
    return f"=== WSKAZÓWKA DO PISMA NR {name.split()[0]} (nie cytuj jej, ale się do niej zastosuj) ===\n{said}" if said else ""
