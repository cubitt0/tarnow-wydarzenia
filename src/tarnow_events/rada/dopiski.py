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
NOTES |= {
    # "hurtownia i torownia": no such word in any of its papers (2.1.2027)
    "481 interpelacja-ws-utrzymania-chodnika-i-montazu-progu-zwalniaj": "Przy Urwanej 3 działa hurtownia łożysk. Innych firm pismo nie nazywa.",
    "508 interpelacja-ws-organizacji-ruchu-na-rondzie-tymczasowym-na-":
        "Radny prosił o zawrotkę na al. Jana Pawła II, tak pisz w pytaniu. Miasto i audytor ocenili co innego: zawrotkę w ciągu ul. Słonecznej, tak pisz w odpowiedzi i w datach. "
        "O zawrotce na al. Jana Pawła II miasto nic nie napisało, więc nie pisz, że ją oceniono. W punkcie 3 radny pytał o możliwe zmiany tymczasowe, termin ich "
        "wprowadzenia i plan konsultacji z mieszkańcami: miasto napisało, że nie planuje zmian, więc ten punkt zostawia bez odpowiedzi. Napisz o tym w odpowiedzi. "
        "Ulica nazywa się Orkana: pisz „z ul. Orkana”, nie „z Orkaną”.",
    "672 wniosek-o-naprawe-nawierzchni-dojazdu-do-marketu-auchan-od-o":
        "Koleiny i zapadnięcia nie powstały po zgłoszeniach: po zgłoszeniach o uszkodzonych samochodach miasto tymczasowo zalało je asfaltem. O pozostałych zapadliskach "
        "miasto nic nie napisało: dodaj to w odpowiedzi. Poprawne formy to „na dojeździe” i „o zapadliskach”.",
}

# The place of a letter whose own words do not lead to it on the map: [[lon, lat, name]]. Only where no other was found.
PLACES = {
    "370 interpelacja-ws-punktu-widokowego-na-osiedlu-westerplatte": [[21.00778, 50.02784, "Punkt widokowy na osiedlu Westerplatte"]],  # OpenStreetMap
}


def note(name: str) -> str:
    """The note of a letter as a part of its papers, "" when it has none."""
    said = NOTES.get(name.split("#")[0])
    return f"=== WSKAZÓWKA DO PISMA NR {name.split()[0]} (nie cytuj jej, ale się do niej zastosuj) ===\n{said}" if said else ""
