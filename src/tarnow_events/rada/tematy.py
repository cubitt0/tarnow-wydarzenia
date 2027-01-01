"""What a resolution is about: its topics, by the words of its title. The filters of the page and the radar's categories."""

from __future__ import annotations

import re

from .protokol import fold

# key, name, icon, words (without Polish letters)
TOPICS = [(k, n, i, re.compile(r)) for k, n, i, r in (
    ("podatki", "Podatki i opłaty", "payments", r"podat|oplat|cennik|taryf"),
    ("budzet", "Budżet i finanse", "savings", r"budzet|prognoz|obligacj|absolutor|wotum|pomocy finans|dotacj"),
    ("drogi", "Drogi i komunikacja", "directions_bus", r"\bdrog|autobus|transport|parkow|parking|komunikacyjn|szprych|obwodnic|przejazd|oswietl"),
    ("plany", "Plany zagospodarowania i budowa", "map", r"zagospodarowania przestrz|planu? ogoln|spopielarn|krematori|reklam|zabytk|rewitaliz"),
    ("nieruch", "Mieszkania i działki miasta", "home_work", r"nieruchomos|lokal(?!iz)|mieszkan|dzialk|najm|dzierzaw|zbyci"),
    ("szkoly", "Szkoły i przedszkola", "school", r"szkol|przedszkol|oswiat|nauczyc|uczni|stypend|liceum"),
    ("pomoc", "Pomoc społeczna i zdrowie", "volunteer_activism", r"spoleczn|zdrow|przemoc|alkohol|uzalezn|senior|rodzin|szpital|opiek|niepelnospr"),
    ("odpady", "Środowisko i odpady", "recycling", r"odpad|srodowisk|przyrod|drzew|zwierz|powietrz|sciek|zielen|klimat"),
    ("kultura", "Kultura, sport i pamięć", "theater_comedy", r"kultur|sport|muze|nazw|imienia|herbu|uczczen|bibliotek|teatr|honorow|rokiem|pomnik|(?<!o)swiet|rocznic"),
    ("skargi", "Skargi i petycje", "mail", r"skarg|petycj"),
    ("rada", "Praca rady i osiedla", "groups", r"komisj|statut|plan\w* pracy|przewodnicz|osiedl"),
    ("apele", "Apele i stanowiska", "campaign", r"apel|stanowisk|sprzeciw|popar"),
)]
NAMES = {k: n for k, n, *_ in TOPICS}


def of(title: str, full: str) -> list[str]:
    text = fold(f"{title} {full}")
    return [k for k, _, _, words in TOPICS if words.search(text)]
