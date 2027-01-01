"""A question about a whole street has the street on its map, and a page tells each thing once (owner, 1.1.2027)."""

from tarnow_events.rada import pytania, strony_spraw


def test_a_street_too_long_for_a_pin_is_found_with_its_line():
    name, lines = pytania.whole("Alei Tarnowskich")
    assert name == ["Aleja Tarnowskich"] and lines and all(len(p) == 2 and 20.8 < p[0] < 21.1 and 49.9 < p[1] < 50.1 for line in lines for p in line)
    assert pytania.whole("Orkana")[0] == ["Władysława Orkana"] == pytania.whole("nawierzchnia", "Remont ulicy Orkana")[0]
    assert pytania.whole("Czarnej Drodze")[0] == ["Czarna Droga"]
    assert pytania.whole("parkomaty", "Parkomaty bez biletu za szybę") is None and pytania.whole("Westerplatte", "Plac zabaw na osiedlu Westerplatte") is None


def test_the_distance_is_to_the_street_not_to_its_ends():
    x = {"m": [], "h": "Orkana", "t": ""}
    a, b = strony_spraw.street(x)[1][0][:2]
    assert strony_spraw._to(x, [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]) < 5
    assert strony_spraw.street({"m": [[21.0, 50.0, "tu"]], "h": "Orkana", "t": ""}) is None


def test_the_same_question_and_the_same_answer_are_told_once():
    one = {"d": "2030-11-28", "q": "Czy miasto sprawdzi nawierzchnię ulicy Długiej od stacji do remizy i sfrezuje ją dla bezpieczeństwa kierowców i rowerzystów?", "o": ["Ulica nie wymaga naprawy."]}
    two = {"d": "2031-11-27", "q": one["q"].replace("sfrezuje", "naprawi"), "o": ["Naprawiono 3 kwietnia."]}
    three = {"d": "2032-01-02", "q": "Ile kosztowałby remont?", "o": ["Ulica nie wymaga naprawy."]}
    a, b, c = strony_spraw.once([one, two, three])
    assert a == one and b["qz"] == "2030-11-28" and b["o"] and "qz" not in c and c["o"] == [] and c["oz"] == "2030-11-28"
    other = {**two, "q": one["q"], "o": ["Naprawiono 4 kwietnia."]}
    assert "oz" not in strony_spraw.once([two, other])[1]  # two repairs on two days
    html = strony_spraw.talk({**b, "od": "2031-12-16", "fq": [], "fa": []})
    assert "Kolejne pismo z tą samą prośbą co 28 listopada 2030." in html and "Naprawiono 3 kwietnia." in html
    assert "Miasto odpowiedziało tak samo jak na pismo z 28 listopada 2030." in strony_spraw.talk({**c, "od": "2032-01-10", "fq": [], "fa": [1]})


def test_a_long_amount_is_written_in_smaller_letters():
    assert strony_spraw.longest("38 492 516,57 zł") == 16  # its spaces do not break
    assert strony_spraw.longest("41") == 2


def test_who_asks_is_called_as_the_city_calls_them():
    person = lambda s, ty: {"n": s, "s": s, **({"ty": ty} if ty else {})}  # noqa: E731
    who = strony_spraw.People({"terms": [{"n": "k", "K": [], "R": [person("a", "radna"), person("b", "radna"), person("c", "radny"), person("d", "")]}]})
    assert [who.title([("k", s) for s in x]) for x in ("a", "c", "ab", "ac", "d")] == ["Radna", "Radny", "Radne", "Radni", "Radny"]
    o = {"d": "2030-01-02", "q": "Czy?", "o": ["Tak."], "od": "2030-01-09", "fq": [], "fa": [], "kad": "k"}
    assert "/radna.svg" in strony_spraw.talk({**o, "kto": ["a"]}, who) and "/radny.svg" in strony_spraw.talk({**o, "kto": ["a", "c"]}, who)


def test_every_street_a_title_lists_is_on_the_map():
    names, lines = pytania.whole("Jana Pawła II", "Koszty al. Jana Pawła II, Słonecznej i Lwowskiej")
    assert names == ["Aleja Jana Pawła II", "Słoneczna", "Lwowska"] and len(lines) == sum(len(pytania.whole(s)[1]) for s in ("Jana Pawła II", "Słoneczna", "Lwowska"))
    assert strony_spraw.named(names) == "Aleja Jana Pawła II, ulice Słoneczna i Lwowska"
    assert pytania.whole("Krzyskiej", "Oczyszczenie chodnika przy Krzyskiej i Komunalnej")[0] == ["Krzyska", "Komunalna"]
    # the other names: a crossing, a district, a place on the street
    for said, title, one in (("Lwowskiej", "Rondo Lwowska, Słoneczna i Orkana", "Lwowska"), ("Komunalnej", "Spopielarnia przy Komunalnej w Krzyżu", "Komunalna"),
                             ("Tuchowskiej", "Wiadukt na Tuchowskiej i uderzające ciężarówki", "Tuchowska"), ("Azotowej", "Dziury na Azotowej od Witosa do Dunajcowej", "Azotowa")):
        assert pytania.whole(said, title)[0] == [one]


def test_a_crossing_has_a_pin_where_its_streets_meet():
    lon, lat, name = pytania.crossroads("Rondo przy Klikowskiej, Romanowicza i Niedojadły", ["Na jakim etapie jest budowa ronda na skrzyżowaniu ulic Romanowicza, Klikowskiej i Niedojadły?"])
    assert name == "Skrzyżowanie Romanowicza, Klikowskiej i Niedojadły" and abs(lon - 20.97085) < .0002 and abs(lat - 50.02418) < .0002
    assert pytania.crossroads("Rondo Lwowska, Słoneczna i Orkana", [])[2] == "Skrzyżowanie: Lwowska, Słoneczna i Orkana"
    # a street up to its crossing with one other, a question that only speaks of a crossing, two streets that meet twice
    assert pytania.crossroads("Remont ulicy Orkana", ["Czy na skrzyżowaniu Lwowskiej i Słonecznej będzie remont?"]) is None
    assert pytania.crossroads("Przejście przy Orkana", ["Czy remont od skrzyżowania z ulicą Lwowską do remizy?"]) is None
    assert pytania.meet(["Klikowska", "Zagumnie"]) is None


def test_an_old_pin_of_a_crossing_goes_to_the_crossing():
    old = [[20.95148, 50.0175, "Skrzyżowanie: Ignacego Mościckiego i Hodowlana"], [20.94242, 50.01788, "Rondo Żołnierzy Wyklętych"]]
    (lon, lat, _), other = pytania.exact(old)
    assert abs(lon - 20.9592) < .0003 and abs(lat - 50.01456) < .0002 and other == old[1]
    assert pytania.exact([], "Remont ulicy Orkana", ["Czy?"]) == []
