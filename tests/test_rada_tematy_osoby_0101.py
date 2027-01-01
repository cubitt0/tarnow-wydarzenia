"""How a councillor votes in each topic (rada/wtemacie.py): the texts, where they are kept and how they reach the page (1.1.2027)."""

import json
from pathlib import Path

from test_rada_radar_2812 import council

from tarnow_events import rada
from tarnow_events.rada import kontakt, osoba, site, tematy, wtemacie

TERM = "2029-2034"


class Says:
    """A model that answers every question with the same sentences."""

    def __init__(self, *answers):
        self.answers, self.asked, self.at_once = list(answers), [], 1

    def ask_info(self, prompt, schema):
        self.asked.append(prompt)
        return self.answers[min(len(self.asked), len(self.answers)) - 1]

    def info_budget_left(self):
        return True


def term(store):
    return rada.payload(store, [TERM])["terms"][0]


def topic_of(t, i):
    return max(tematy.NAMES, key=lambda k: len(wtemacie.votes_of(t, i, k)))


def test_a_topic_is_due_by_its_own_votes_and_counts_what_the_page_counts(tmp_path):
    t = term(council(tmp_path))
    k = topic_of(t, 0)
    ns = wtemacie.votes_of(t, 0, k)
    assert len(ns) >= wtemacie.LEAST and all(k in t["V"][n]["te"] and t["V"][n]["g"][0] in "ZPW" for n in ns)
    src = wtemacie.due(t, 0, k)
    assert src.startswith(f"{wtemacie.VERSION} {len(ns)} ")
    t["V"][ns[0]]["g"] = "N" + t["V"][ns[0]]["g"][1:]
    assert wtemacie.due(t, 0, k) != src
    for n in ns:
        t["V"][n]["g"] = "N" + t["V"][n]["g"][1:]
    assert wtemacie.due(t, 0, k) is None


def test_every_vote_not_given_for_reaches_the_model_first(tmp_path):
    t = term(council(tmp_path))
    k = topic_of(t, 0)
    ns = wtemacie.votes_of(t, 0, k)
    t["V"][ns[-1]]["g"] = "P" + t["V"][ns[-1]]["g"][1:]
    of = wtemacie.lines(t, 0, k, {})
    assert "przeciw" in of["T1"][0] and "PRZECIW" in of["S1"][0] and of["S1"][1]["n"] == ns[-1]
    assert sum(x[0] == "S" for x in of) <= wtemacie.SINGLE


def test_half_of_the_picture_is_not_enough():
    from collections import Counter
    assert wtemacie.lacks("Popiera remonty dróg.", Counter(Z=5, P=3)) and wtemacie.lacks("Jest przeciw podwyżkom.", Counter(Z=5, P=3))
    assert wtemacie.lacks("Popiera remonty dróg, a był przeciw podwyżkom.", Counter(Z=5, P=3)) == [] == wtemacie.lacks("Popiera remonty dróg.", Counter(Z=5, P=1))
    assert wtemacie.lacks("Nie poparł podwyżek.", Counter(Z=5, P=3))  # "nie poparł" backs nothing


def test_the_page_gets_the_topics_only_when_all_are_written(tmp_path):
    store = council(tmp_path)
    t = term(store)
    who = t["R"][0]["s"]
    due = {k: src for k in tematy.NAMES if (src := wtemacie.due(t, 0, k))}
    assert due and rada.told_of(store, t, 0) is None
    first, *others = due
    store.d["tematy"][f"{TERM} {who} {first}"] = {"src": due[first], "n": 1, "ok": True, "o": "Popiera remonty."}
    assert ("ot" in term(store)["R"][0]) is (not others)
    for k in others:
        store.d["tematy"][f"{TERM} {who} {k}"] = {"src": due[k], "n": rada.TRIES, "ok": False}
    r = term(store)["R"][0]
    assert r["ot"] == {first: "Popiera remonty."} and set(rada.told_of(store, t, 0)) <= {first}


def test_the_texts_are_written_once_and_the_one_about_the_person_waits_for_them(tmp_path, monkeypatch):
    store = council(tmp_path)
    monkeypatch.setattr(rada, "titles", lambda *a: None)
    monkeypatch.setattr(rada, "notes_of", lambda *a, **k: {})
    asked, whole = [], []
    monkeypatch.setattr(wtemacie, "write", lambda ai, t, i, topic, notes: asked.append((t["R"][i]["s"], topic)) or ("Popiera remonty.", []))
    monkeypatch.setattr(osoba, "write", lambda ai, t, i, notes, told: whole.append(told) or None)
    rada.persons(store, Says(None), [TERM])
    assert not whole  # the topics come first
    assert rada.in_topics(store, Says(None), [TERM]) == 0 and len(asked) == len(set(asked)) > 0
    n = len(asked)
    assert rada.in_topics(store, Says(None), [TERM]) == 0 and len(asked) == n
    rada.persons(store, Says(None), [TERM])
    assert whole and all(isinstance(x, dict) for x in whole)
    who = asked[0][0]
    rada.in_topics(store, Says(None), [TERM], anew={who})
    assert {s for s, _ in asked[n:]} == {who}


def test_a_refused_text_keeps_the_good_one_when_written_anew(tmp_path, monkeypatch):
    store = council(tmp_path)
    monkeypatch.setattr(rada, "titles", lambda *a: None)
    monkeypatch.setattr(rada, "notes_of", lambda *a, **k: {})
    monkeypatch.setattr(wtemacie, "write", lambda *a: ("Popiera remonty.", []))
    rada.in_topics(store, Says(None), [TERM])
    was = json.dumps(store.d["tematy"], sort_keys=True)
    monkeypatch.setattr(wtemacie, "write", lambda *a: ("", ["złe"]))
    assert rada.in_topics(store, Says(None), [TERM], anew={r["s"] for r in term(store)["R"]}) > 0
    assert json.dumps(store.d["tematy"], sort_keys=True) == was


def test_what_a_councillor_asks_about_is_counted():
    rows = lambda **of: [{"k": k} for k, n in of.items() for _ in range(n)]  # noqa: E731
    assert kontakt.asks(rows(drogi=9, odpady=2)) == (["drogi", "odpady"], "Miasto najczęściej pyta o drogi, chodniki i autobusy.")
    assert kontakt.asks(rows(drogi=5, odpady=5))[1] == "" == kontakt.asks(rows(drogi=4))[1] and kontakt.asks([{"k": ""}]) == ([], "")
    assert set(kontakt.ASKS) <= set(tematy.NAMES)


def test_street_lights_are_a_matter_of_roads_not_of_culture():
    assert tematy.of("Oświetlenie ulicy Lwowskiej", "")[0] == "drogi" and "kultura" not in tematy.of("Oświetlenie ulicy Lwowskiej", "")


def test_the_page_has_the_topics_in_a_file_of_their_own(tmp_path):
    store = council(tmp_path / "rada")
    t = term(store)
    for k in tematy.NAMES:
        if src := wtemacie.due(t, 0, k):
            store.d["tematy"][f"{TERM} {t['R'][0]['s']} {k}"] = {"src": src, "n": 1, "ok": True, "o": "Popiera remonty."}
    (tmp_path / "rada").mkdir(exist_ok=True)
    (tmp_path / "rada" / "dane.json").write_text(json.dumps(rada.payload(store, [TERM]), ensure_ascii=False))
    site.write_pages(tmp_path / "out", "https://x.pl", tmp_path)
    root = tmp_path / "out" / site.ROOT
    data = json.loads((root / "dane.json").read_text())["terms"][0]["R"]
    assert "ot" not in data[0] and data[0]["tv"] and "tv" not in data[1]
    texts = json.loads((root / "tematy" / f"{data[0]['s']}.json").read_text())[TERM]
    assert texts and set(texts.values()) == {"Popiera remonty."}
    page = next(p for p in Path(root).rglob("index.html") if data[0]["s"] in str(p)).read_text()
    assert "Jak głosuje w każdym temacie" in page and "Popiera remonty." in page
    js = (root / "strona.js").read_text()
    assert "Zobacz według tematu" in js and "Najwięcej pytań do miasta" in js and ".skr-k" in (root / "strona.css").read_text()


def test_what_is_voted_every_year_is_told_by_the_votes_and_always_shown():
    """One backed the rates of 2025 and refused the next two: no text of the model's said both (1.1.2027)."""
    vote = lambda s, a: {"s": s, "u": True, "ok": True, "g": a, "te": ["podatki"], "t": "Podatek od nieruchomości", "full": "[8] Podatek od nieruchomości na terenie Gminy Miasta"}  # noqa: E731
    t = {"S": [{"d": "2031-09-10"}, {"d": "2030-09-17"}, {"d": "2029-09-12"}], "R": [{"ty": "radny"}, {"ty": "radna"}, {}], "V": [vote(0, "PWN"), vote(1, "PZN"), vote(2, "ZZN")]}
    said, ns = wtemacie.yearly(t, 0, "podatki")
    assert said == "Poparł nowe stawki podatku od nieruchomości na 2030 rok, ale był przeciw stawkom na 2031 i 2032 rok." and sorted(ns) == [0, 1, 2]
    assert wtemacie.yearly(t, 1, "podatki")[0] == "Poparła nowe stawki podatku od nieruchomości na 2030 i 2031 rok, ale wstrzymała się przy stawkach na 2032 rok."
    assert wtemacie.yearly(t, 2, "podatki")[0] == "" == wtemacie.yearly(t, 0, "drogi")[0]
    once = wtemacie.whole("Popiera remonty ulic.", t, 0, "podatki")
    assert once == f"{said} Popiera remonty ulic." == wtemacie.whole(once, t, 0, "podatki") and wtemacie.whole("", t, 0, "podatki") == said


def test_days_go_and_so_does_what_has_been_told():
    assert wtemacie.plainer("Jest przeciw łączeniu szkół od 1 września 2026 roku. Popiera dopłaty.", "szkoly", "") == "Jest przeciw łączeniu szkół. Popiera dopłaty."
    assert wtemacie.plainer("Popiera podatek od nieruchomości. Jest przeciw nowym opłatom.", "podatki", "Poparł…") == "Jest przeciw nowym opłatom."


def test_nothing_on_a_councillors_page_stands_outside_a_card():
    """Owner, 1.1.2027: "everything should always be in container"."""
    web = Path(rada.__file__).parents[1] / "web"
    js = (web / "rada.js").read_text()
    page = js[js.index("\nfunction radny(r)"):js.index("\n// ── the radar")]
    tabs = (web / "radny.js").read_text()
    assert 'class="sek"' not in page and 'class="sek"' not in tabs and page.count("kar(ms(") == 4 and tabs.count("kar(ms(") == 4


def test_the_discharge_of_the_president_is_told_year_by_year():
    """"Nie poparł absolutorium" of one who backed the one before it (1.1.2027)."""
    vote = lambda s, a, y: {"s": s, "u": True, "ok": True, "g": a, "te": ["budzet"], "t": "Absolutorium", "full": f"[7] Udzielenie Prezydentowi Miasta absolutorium z tytułu wykonania budżetu za rok {y}"}  # noqa: E731
    t = {"S": [{"d": "2031-05-10"}, {"d": "2030-06-17"}], "R": [{"ty": "radny"}], "V": [vote(0, "P", 2030), vote(1, "Z", 2029)]}
    assert wtemacie.yearly(t, 0, "budzet")[0] == "Poparł absolutorium dla prezydenta za 2029 rok, ale był przeciw absolutorium za 2030 rok."
    assert wtemacie.plainer("Nie poparł wotum zaufania. Popiera dotacje.", "budzet", "x") == "Popiera dotacje."


def test_a_member_votes_and_does_not_decide():
    assert wtemacie.DOES.search("Przyznał także stypendia.") and wtemacie.DOES.search("Ustaliła opłaty.") and not wtemacie.DOES.search("Poparł zmiany i ustalenie opłat.")


def test_to_abstain_on_refusing_a_petition_is_not_to_abstain_on_what_it_asks():
    v = {"t": "Odrzucenie petycji o darmową pierwszą godzinę parkowania"}
    assert osoba.sidestepped("Wstrzymał się przy darmowej pierwszej godzinie parkowania.", [(v, "W")]) and not osoba.sidestepped("Wstrzymał się przy petycji o darmową godzinę parkowania.", [(v, "W")])
    assert not osoba.sidestepped("Wstrzymał się przy niektórych zmianach strefy parkowania.", [(v, "W")])  # another matter with one word the same
