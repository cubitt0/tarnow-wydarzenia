"""/jak-kto-glosowal/: long papers read in parts, the year in a member's votes, the radar's questions. Every name is made up."""

import inspect
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tarnow_events import rada
from tarnow_events.rada import dziedziny, lata, opis, osoba, radar, site, tematy, uchwaly, wtemacie


class Model:
    """Answers as the open model does, and never gets more than it takes."""

    def __init__(self, year=None, said=(None,)):
        self.asked, self.year, self.said = [], year, list(said)

    def info_budget_left(self):
        return True

    def ask_info(self, prompt, schema):
        assert opis.tokens(prompt) <= opis.ROOM * 1.05
        self.asked.append(prompt)
        if "fakty" in schema["properties"]:
            return {"fakty": ["Droga kosztuje 77 zł."], "kwoty": []}
        if "punkty" in schema["properties"]:
            return {"punkty": [{"nazwa": "Nowe drogi", "opis": "Głosy za drogami w mieście.", "glos": "za", "dowody": [1, 2]}]}
        if "zdania" in schema["properties"]:
            return self.said.pop(0) if len(self.said) > 1 else self.said[0]
        if "popiera" in schema["properties"]:
            return self.year
        return {"tytul": "Droga", "o_co_chodzi": "Nowa droga za 77 zł.", "co_zmienia": ["Powstanie droga."], "za": "nowa droga", "przeciw": "brak drogi", "pytanie": "Czy budować drogę?", "grupy": []}


def test_a_long_paper_is_read_whole_in_parts():
    text = "\n".join(f"Wiersz numer {n} o drodze, parkingu i chodniku w mieście." for n in range(3000)) + "\nDroga kosztuje 77 zł."
    got = opis.parts(text, 5000)
    assert "\n".join(got) == text and all(opis.tokens(p) <= 5000 for p in got)
    ai = Model()
    out, gone = opis.write(ai, "Budowa drogi", text)
    assert out["py"] == "Czy budować drogę?" and not gone and len(ai.asked) > 3
    assert all(any(f"Wiersz numer {n} " in p for p in ai.asked) for n in (0, 1500, 2999))
    ai = Model()
    opis.write(ai, "Budowa drogi", "Krótki tekst. Droga kosztuje 77 zł.")
    assert len(ai.asked) == 1
    ans = ai.ask_info("", opis.SCHEMA)
    assert "py" not in opis.checked({**ans, "pytanie": "Czy powinieneś płacić więcej?"}, text)[0]  # a question for everybody, not for a man


def vote(n, g, title, **more):
    ok = g.count("Z") > g.count("P")
    return {"s": n, "nr": f"I/{n}/2030", "u": True, "typ": "Uchwała", "t": title, "full": title, "ok": ok, "g": g, "a": f"g{n}", "te": tematy.of(title, ""), "ai": {"o": "Opis.", "zm": ["Zmiana."], "za": "tak", "pr": "nie", "py": f"Czy: {title}?"}, **more}


def test_the_radar_asks_of_each_matter_once_and_only_of_divided_votes():
    votes = [vote(0, "ZZZZZPPPPP", "Podatek od psów"), vote(1, "ZZZZZZZZZZ", "Opłata targowa"), vote(2, "ZZZZZZPPPP", "Podatek od psów"),
             vote(3, "ZPZPZPZPZP", "Nowa szkoła na Zabłociu"), vote(4, "PPPPPZZZZZ", "Zmiany w wieloletnim planie finansowym miasta"), vote(5, "TTTTTTTTTT", "Wybór komisji", taj=True),
             *(vote(n, "ZZPPZZPPZP"[n % 3:] + "ZZPPZZPPZP"[:n % 3], f"{w} droga i przejazd") for n, w in enumerate(["Spopielarnia", "Oczyszczalnia", "Kładka", "Zatoka", "Rondko"], 6))]
    votes[6]["t"] = votes[6]["full"] = "Spopielarnia przy drodze zachodniej"
    votes[7]["t"] = votes[7]["full"] = "Spopielarnia i przejazd kolejowy"
    votes[8]["t"] = votes[8]["full"] = "Spopielarnia: obwodnica"
    got = [q["v"] for q in radar.questions(votes)]
    assert 0 in got and 3 in got and not {1, 2, 4, 5} & set(got)
    assert len({6, 7, 8} & set(got)) == radar.MATTER
    del votes[0]["ai"]
    assert [q["v"] for q in radar.questions(votes)].count(0) == 0  # nothing to explain it with yet
    assert all(sum(q["t"] == k for q in radar.questions(votes)) <= radar.EACH for k in tematy.NAMES)


ANSWER = {"skrot": "Głosy wskazują na poparcie dróg. Ta osoba popiera większość projektów prezydenta.", "popiera": [{"nazwa": "nowe drogi", "opis": "Zwykle głosy za (#1).", "dowody": [1, 2]}, {"nazwa": "parki", "opis": "Zwykle za.", "dowody": [3]}],
          "odrzuca": [{"nazwa": "podwyżki", "opis": "Głosy przeciw.", "dowody": [3, 4, 99]}, {"nazwa": "opłaty", "opis": "Jeden głos to nie zwyczaj.", "dowody": [4]}, {"nazwa": "stadion", "opis": "Kosztuje 555 mln zł.", "dowody": [3]}],
          "wazne": [{"nazwa": "drogi", "opis": "Ta osoba uważa je za ważne.", "dowody": [1]}], "zmiana": {"opis": "Więcej głosów za drogami.", "dowody": [1, 2]}}


def test_a_years_statement_must_be_borne_out_by_its_votes():
    listed = [vote(0, "ZZZZPPP", "Droga"), vote(1, "ZPPPZZZ", "Droga"), vote(2, "PZZZPPZ", "Podatek"), vote(3, "PZZZZPP", "Podatek")]
    out, gone = lata.checked(ANSWER, listed, 0, True, "Droga. 3 głosy")
    assert out["po"] == [{"t": "Nowe drogi", "d": "Zwykle głosy za.", "v": [1, 2]}]  # "parki": the vote named is against
    assert out["od"] == [{"t": "Podwyżki", "d": "Głosy przeciw.", "v": [3, 4]}] and out["wa"] == [] and "zm" not in out
    assert out["o"] == "Głosy wskazują na poparcie dróg."  # how often one votes with the president is counted, never written
    assert len(gone) == 5
    assert "zm" in lata.checked(ANSWER, listed, 0, False, "")[0]
    assert lata.checked({**ANSWER, "skrot": "Ta osoba unika sesji."}, listed, 0, True, "")[0]["o"] == ""


def test_usually_is_not_said_when_the_other_votes_of_the_topic_say_otherwise():
    """28.12.2026: "backs most of the president's drafts" was written of 7 votes in 16."""
    listed = [vote(n, g, "Droga") for n, g in enumerate(["ZZZZPPP", "ZPPPZZZ", "PZZZPPZ", "PZZZPPZ", "WZZZPPZ"])]
    out, gone = lata.checked({**ANSWER, "odrzuca": [], "wazne": []}, listed, 0, True, "")
    assert out is None and any("2 of 5 on the matter" in g for g in gone)
    same = [vote(n, "ZZZZZZZ", "Droga") for n in range(3)]
    assert lata.checked({**ANSWER, "odrzuca": [], "wazne": []}, same, 0, True, "")[0] is None  # all alike: says nothing of one person


def test_the_unanimous_votes_count_too_and_a_single_vote_is_no_habit():
    """30.12.2026: "always against changes to the budget" was written of somebody who voted for 12 of 18 of them."""
    votes = [vote(n, "PPPPZZZZ", "Zmiany w budżecie") for n in range(4)] + [vote(n, "ZZZZZZZZ", "Zmiana budżetu") for n in range(4, 16)] + [vote(n, "PPPPZZZZ", "Szkoła sportowa") for n in (16, 17)] + [vote(18, "WZZZZZZZ", "Szpital"), vote(19, "ZZZZZZZZ", "Szpital")]
    point = lambda t, *v: {"t": t, "d": "Opis.", "v": list(v)}  # noqa: E731
    year = {"o": "Głosy dotyczyły budżetu.", "zm": point("", 0, 1), "od": [point("Budżet", 0, 1, 2, 3), point("Szkoła", 16, 17)], "po": [point("Szpital", 19)], "wa": [point("Szkoły", 16, 17), point("Budżet", 0)]}
    out, gone = lata.sift(year, votes, votes, 0)
    assert out == {"od": [point("Szkoła", 16, 17)]}  # nor the opening, nor what changed: no votes bear those out
    assert any("4 of 16 on the matter" in g for g in gone) and sum("one vote" in g for g in gone) == 2 and any("said already" in g for g in gone)
    assert "others voted so" in lata.against(votes[4:6], votes[4:16], 0, "Z")  # the whole council did
    assert lata.sift(None, votes, votes, 0) == ({}, [])


@pytest.mark.parametrize(("today", "waits", "ready"), [("2030-12-30", [], False), ("2031-01-02", ["2030-12-18"], False), ("2031-01-02", [], True), ("2031-01-02", ["2031-01-20"], True), ("2031-04-01", ["2030-12-18"], True)])
def test_a_year_is_summed_up_when_its_last_minutes_are_out(today, waits, ready):
    assert lata.ready("2030", today, [{"d": d} for d in waits]) is ready


def council(folder: Path) -> rada.Store:
    store = rada.Store(folder)
    store.d["terms"]["2029-2034"] = {
        "people": {"Anna Nowak": {"klub": "drogi"}, "Jan Kowal": {"klub": "drogi"}, "Ewa Lis": {}, **{f"Gość {k}": {"do": "2030-01-01"} for k in "ABC"}}, "order": ["Anna Nowak", "Jan Kowal", "Ewa Lis", "Gość A", "Gość B", "Gość C"], "chairs": [], "posts": {},
        "clubs": [{"n": "Drogi", "s": "drogi", "sk": "D", "typ": "Klub Radnych", "sz": "Anna Nowak"}],
        "S": [{"rom": f"{y}-{n}", "nr": n, "d": f"{y}-0{n}-10", "pub": f"{y}-0{n}-20", "s": f"{n}-{y}", "typ": "zwyczajna", "bip": "b"} for y in (2031, 2030) for n in (3, 2, 1)],
        "V": [{"rom": f"{y}-{n}", "nr": f"{y}-{n}/{k}", "u": True, "typ": "Uchwała", "t": f"Droga {k}", "full": f"Droga {k}", "ok": True, "g": "ZZZPPP" if n == 3 and k < 3 else "ZZZ---", "ids": {}} for y in (2031, 2030) for n in (3, 2, 1) for k in range(8)],
    }
    store.d["opisy"] = {f"2029-2034 {v['nr']}": {"src": "", "v": opis.VERSION, "ai": {"o": "Opis.", "zm": ["Z."], "za": "tak", "pr": "nie"}} for v in store.d["terms"]["2029-2034"]["V"]}
    return store


def test_every_year_is_written_once_and_gets_those_before(tmp_path):
    ai = Model({**ANSWER, "odrzuca": [], "wazne": [], "popiera": ANSWER["popiera"][:1]})
    store = council(tmp_path)
    assert rada.years(store, ai, ["2029-2034"], "2031-12-31") == 0 and len(ai.asked) == 3
    assert "to pierwszy rok" in ai.asked[0] and "Klub: bez klubu" in ai.asked[2]
    assert rada.years(store, ai, ["2029-2034"], "2032-01-02") == 0 and len(ai.asked) == 6
    assert "2030: Głosy wskazują na poparcie dróg." in ai.asked[3]
    before = json.dumps(store.d["lata"])
    assert rada.years(store, ai, ["2029-2034"], "2032-06-02") == 0 and len(ai.asked) == 6 and json.dumps(store.d["lata"]) == before
    data = rada.payload(store, ["2029-2034"])["terms"][0]
    said = data["R"][0]["lata"]
    assert [y["y"] for y in said] == ["2030", "2031"] and all(data["S"][data["V"][n]["s"]]["d"].startswith("2030") for n in said[0]["po"][0]["v"])
    assert not {"o", "zm"} & {*said[0], *said[1]}  # written, but nothing bears them out: not shown
    said[1].pop("po")  # a year with no point left still has a page
    texts = {path: text for path, _, _, text, *_ in site.pages({"terms": [data]})}
    text = next(x for path, x in texts.items() if "anna-nowak" in path)
    assert "Rok 2030 w głosach" in text and "Zwykle głosy za." in text and "Rok 2031 w głosach" not in text


def test_a_silent_model_leaves_the_years_for_later(tmp_path):
    ai = Model(None)
    store = council(tmp_path)
    assert rada.years(store, ai, ["2029-2034"], "2032-01-02") == 6 and not store.d["lata"] and len(ai.asked) == 3  # the second year waits for the first


def test_a_lost_cache_takes_its_summaries_from_the_live_page(tmp_path, monkeypatch):
    store = council(tmp_path / "a")
    rada.years(store, Model({**ANSWER, "odrzuca": [], "wazne": []}), ["2029-2034"], "2032-01-02")
    live = rada.payload(store, ["2029-2034"])
    monkeypatch.setattr(rada.http, "get", lambda url: type("R", (), {"json": lambda self: live})())
    fresh = council(tmp_path / "b")
    fresh.d["opisy"] = {}
    rada.recover(fresh, "https://example.org/")
    points = lambda st: {k: x["ai"]["po"] for k, x in st.d["lata"].items()}  # noqa: E731
    assert points(fresh) == points(store) and len(points(fresh)) == 6
    assert "2030: \n" in lata.before({"2030": fresh.d["lata"]["2029-2034 jan-kowal 2030"]["ai"]})
    v = {**fresh.d["terms"]["2029-2034"]["V"][0], "ids": {"_u": "7"}}
    assert rada.missing(fresh, "2029-2034", v) is None and rada.missing(rada.Store(tmp_path / "c"), "2029-2034", v)


def test_drafts_are_found_by_another_case_a_later_day_and_their_text():
    draft = lambda i, d, t: {"id": i, "d": d, "t": f"Projekt uchwały {t}"}  # noqa: E731
    v = lambda nr, full: {"nr": nr, "u": True, "full": full}  # noqa: E731
    votes = [v("XXXIX/410/2026", "[8] Podatek od nieruchomości na terenie Gminy Miasta Tarnowa"), v("I/1/2026", "Wybór Przewodniczącego Rady Miejskiej w Tarnowie"),
             v("XI/110/2026", "[17] Zmiana uchwały w sprawie uchwalenia Statutu Gminy Miasta Tarnowa"), v("XI/111/2026", "[I] Zmiana uchwały w sprawie uchwalenia Statutu Gminy Miasta Tarnowa")]
    signed = {x["nr"]: {"id": x["nr"], "t": x["full"]} for x in votes}
    same = "zmieniającej uchwałę w sprawie uchwalenia Statutu Gminy Miasta Tarnowa"
    uchwaly.match(votes, "2026-09-10", signed, [draft("a", "2026-09-15", "w sprawie podatku od nieruchomości na terenie Gminy Miasta Tarnowa"),
                                                draft("b", "2026-09-01", "w sprawie wyboru Przewodniczącego Rady Miejskiej w Tarnowie"), draft("c", "2026-09-01", same), draft("d", "2026-09-08", same)])
    assert votes[0]["_p"]["id"] == "a" and votes[1]["_p"]["id"] == "b"
    assert all("_p" not in x and {a["id"] for a in x["_q"]} == {"c", "d"} for x in votes[2:])
    signed_text, other = "Osiedla mogą łączyć swoje fundusze i razem prowadzić projekty na swoim terenie", "Interpelacje składa się na piśmie do przewodniczącego rady najpóźniej w dniu sesji"
    assert uchwaly.chosen(signed_text + " DOKUMENT PODPISANY ELEKTRONICZNIE podpis", [other, "Projekt. " + signed_text]) == 1
    assert uchwaly.chosen(signed_text, [signed_text, signed_text]) is None and uchwaly.chosen("", ["a b c d"]) is None


def test_a_question_whose_yes_would_mean_no_is_not_asked():
    v = lambda py: {"t": "Hałas przy ul. Chemicznej", "full": "Rozpatrzenie skargi mieszkańców", "ai": {"py": py}}  # noqa: E731
    assert radar.turned(v("Czy mieszkańcy powinni otrzymać natychmiastowy remont ulicy?"))
    assert not radar.turned(v("Czy uznać skargę mieszkańców za bezzasadną?"))
    assert not radar.turned({"t": "Podatek", "full": "Podatek od nieruchomości", "ai": {"py": "Czy podnieść podatek?"}})


def test_good_and_bad_effects_only_together_and_only_as_possible():
    base = {"tytul": "Podatek", "o_co_chodzi": "Rada ustaliła stawki.", "co_zmienia": ["Stawka rośnie."], "za": "a", "przeciw": "b", "pytanie": "Czy podnieść?"}
    got = lambda plus, minus: opis.checked({**base, "plusy": plus, "minusy": minus}, "Stawka 35 zł")[0]  # noqa: E731
    both = got(["Miasto może mieć więcej pieniędzy.", "Miasto zarobi."], ["Firmy mogą płacić więcej.", "Każdy może stracić 700 zł."])
    assert both["plu"] == ["Miasto może mieć więcej pieniędzy."] and both["min"] == ["Firmy mogą płacić więcej."]
    assert "plu" not in got(["Miasto może zyskać."], []) and "min" not in got([], ["Firmy mogą płacić więcej."])


def test_summaries_go_from_the_newest_session_back(tmp_path, monkeypatch):
    store, asked = council(tmp_path), []
    t = store.d["terms"]["2029-2034"]
    t["V"] = [{**v, "ids": {"_u": "7"}} for v in sorted(t["V"], key=lambda v: v["nr"])]  # whatever order they are kept in
    store.d["opisy"] = {}
    monkeypatch.setattr(rada, "document", lambda store, v: asked.append(v["rom"]) or "x" * 300)
    monkeypatch.setattr(opis, "write", lambda ai, title, text, fallen: ({"o": "Opis."}, []) if len(asked) < 30 else None)
    assert rada.summaries(store, Model(ANSWER), ["2029-2034"]) == 19  # the rest wait for the next build
    assert list(dict.fromkeys(asked)) == ["2031-3", "2031-2", "2031-1", "2030-3", "2030-2", "2030-1"]
    assert len(json.loads((tmp_path / "stan.json").read_text())["opisy"]) == 29  # each kept at once: a job cut short loses none


def test_quick_models_write_only_in_a_run_that_gives_them_an_allowance(monkeypatch):
    text = "\n".join(f"Wiersz numer {n} o drodze, parkingu i chodniku w mieście." for n in range(3000)) + "\nDroga kosztuje 77 zł."

    class Quick(Model):
        models, info_fallback, _exhausted, info_daily_limit = ["quick"], ["open"], set(), 500

        def _info_lite_left(self):
            return True

        def ask_info(self, prompt, schema):
            if not self.info_fallback:  # asked alone: the open model would refuse a request this long
                self.whole = getattr(self, "whole", 0) + 1
                return None if self.dead else super().ask_info("short", schema)
            return super().ask_info(prompt, schema)
    ai = Quick()
    ai.dead = False
    assert opis.write(ai, "Budowa drogi", text)[0]["py"] and ai.whole == 1 and len(ai.asked) == 1 and ai.info_fallback == ["open"]
    ai = Quick()
    ai.dead = True  # its day is used up: the open model, in parts
    assert opis.write(ai, "Budowa drogi", text)[0]["py"] and ai.whole == 1 and len(ai.asked) > 3 and ai.info_fallback == ["open"]
    ai = Quick()
    ai.info_daily_limit, ai.dead = 0, False  # every other run
    assert opis.write(ai, "Budowa drogi", text) and not hasattr(ai, "whole")


def test_a_summary_with_a_made_up_number_is_asked_for_again_and_told_so():
    good = {"tytul": "Sprzedaż działek", "o_co_chodzi": "Miasto sprzeda trzy działki.", "co_zmienia": ["Działki trafią na przetarg."], "za": "a", "przeciw": "b", "pytanie": "Czy sprzedać?", "grupy": []}
    asked, answers = [], [{**good, "o_co_chodzi": "Miasto sprzeda 3900 metrów."}, good]
    ai = SimpleNamespace(ask_info=lambda prompt, schema: asked.append(prompt) or answers[len(asked) - 1])
    out, gone = opis.write(ai, "Zbycie nieruchomości", "Działki 1021 m2, 1422 m2 i 1444 m2 przy ul. Strusińskiej.")
    assert out["o"] == "Miasto sprzeda trzy działki." and len(asked) == 2 and "3900" in asked[1] and gone


def test_letters_of_another_alphabet_do_not_reach_the_page():
    assert opis.latin({"t": "Darmowe przejaz\u0434\u044b nową linią", "zm": ["Плац", 5]}) == {"t": "Darmowe przejazdy nową linią", "zm": ["Plac", 5]}
    assert opis.foreign("Skwer Petöfiego i Łokietka – 3 zł") == [] and opis.foreign("nowa 路 w mieście") == ["路"]
    ans = {"tytul": "Droga", "o_co_chodzi": "Nowa dro\u0433a.", "co_zmienia": ["Powstanie 路.", "Powstanie droga."]}
    out, _ = opis.checked(ans, "Droga")
    assert out["o"] == "Nowa droga." and out["zm"] == ["Powstanie droga."]


def test_one_rejected_is_tried_again_in_later_builds_and_then_left(tmp_path, monkeypatch):
    store = council(tmp_path)
    t = store.d["terms"]["2029-2034"]
    t["V"] = [{**t["V"][0], "ids": {"_u": "7"}}]
    store.d["opisy"] = {}
    monkeypatch.setattr(rada, "document", lambda store, v: "x" * 300)
    monkeypatch.setattr(opis, "write", lambda ai, title, text, fallen: (None, ["3900: x"]))
    left = [rada.summaries(store, Model(ANSWER), ["2029-2034"]) for _ in range(4)]
    assert left == [1, 1, 0, 0] and list(store.d["opisy"].values())[0]["n"] == rada.TRIES


def test_a_scan_is_read_from_the_photographs_of_its_pages(tmp_path, monkeypatch):
    store = council(tmp_path)
    t = store.d["terms"]["2029-2034"]
    t["V"] = [{**t["V"][0], "ids": {"_p": "7"}}]
    store.d["opisy"], store.d["articles"]["7"] = {}, {"files": [["70", "x", "pdf"]]}
    (tmp_path / "protokoly").mkdir(exist_ok=True)
    (tmp_path / "protokoly" / "70.txt").write_text("")
    monkeypatch.setattr(rada.bip, "download", lambda n: b"scan")
    monkeypatch.setattr(uchwaly, "pages_of", lambda data: [("", b"1"), ("", b"2")])
    shown, read = [], []
    ai = SimpleNamespace(info_budget_left=lambda: True, ask_info=lambda prompt, schema, pictures, unless: shown.append(pictures[0][1]) or {"tekst": f"Strona {len(shown)}. " + "Rada sprzeciwia się budowie. " * 10})
    monkeypatch.setattr(opis, "write", lambda ai, title, text, fallen: read.append(text) or ({"o": "Opis."}, []))
    assert rada.summaries(store, ai, ["2029-2034"]) == 0
    assert shown == [b"1", b"2"] and "Strona 1." in read[0] and "Strona 2." in read[0] and store.text("70", "pdf").startswith("Strona 1.")


def test_a_year_only_the_title_has_is_not_given_to_the_model():
    ai = Model()
    opis.write(ai, "Prognoza finansowa na lata 2025-2037", "Prognoza na lata 2026-2037. Droga kosztuje 77 zł.")
    assert "na lata …-2037" in ai.asked[0] and "2025" not in ai.asked[0].split("Prognoza finansowa")[1]


def test_a_page_of_a_scan_that_is_always_refused_is_left_out_in_the_end(tmp_path, monkeypatch):
    store = rada.Store(tmp_path)
    store.d["articles"]["7"] = {"files": [["70", "x", "pdf"]]}
    (tmp_path / "protokoly").mkdir()
    (tmp_path / "protokoly" / "70.txt").write_text("")
    monkeypatch.setattr(rada.bip, "download", lambda n: b"scan")
    monkeypatch.setattr(uchwaly, "pages_of", lambda data: [("", b"1"), ("", b"2"), ("", b"3")])
    asked = []
    ai = SimpleNamespace(ask_info=lambda prompt, schema, pictures, unless: asked.append(pictures[0][1]) or (None if pictures[0][1] == b"2" else {"tekst": "Strona " + pictures[0][1].decode()}))
    v = {"ids": {"_p": "7"}}
    assert [rada.scanned(store, ai, v) for _ in range(3)] == [None, None, True]
    assert store.text("70", "pdf") == "Strona 1\n\nStrona 3" and asked.count(b"1") == 1 and asked.count(b"2") == 3


def test_the_photographed_pages_of_a_typed_letter_are_read_too(tmp_path, monkeypatch):
    store = rada.Store(tmp_path)
    (tmp_path / "protokoly").mkdir()
    (tmp_path / "protokoly" / "70.txt").write_text("W załączeniu przekazuję odpowiedź wydziału na pismo.")
    got = []
    monkeypatch.setattr(rada.bip, "download", lambda n: got.append(n) or b"letter")
    monkeypatch.setattr(uchwaly, "pages_of", lambda data: [("W załączeniu przekazuję odpowiedź.", None), ("", b"1"), ("Z poważaniem", None)])
    ai = SimpleNamespace(ask_info=lambda prompt, schema, pictures, unless: None if unless({"akapity": "reka"}) and not got[1:] else {"tekst": "Remont zacznie się w maju."})
    f = ["70", "x", "pdf"]
    assert rada.scan(store, ai, f) is False and not got  # a resolution's maps and plans are not read
    assert rada.scan(store, ai, f, mixed=True) is None and rada.scan(store, ai, f, mixed=True) is True
    assert store.text("70", "pdf") == "W załączeniu przekazuję odpowiedź.\nRemont zacznie się w maju.\nZ poważaniem"
    assert rada.scan(store, ai, f, mixed=True) is False and len(got) == 2  # looked at once


def test_a_rejected_draft_is_described_as_what_would_have_been():
    said = {"tytul": "Droga", "o_co_chodzi": "Miasto buduje drogę.", "co_zmienia": ["Powstaje droga."], "za": "budowa drogi", "przeciw": "brak drogi", "pytanie": "Czy budować drogę?", "plusy": ["Droga mogłaby skrócić dojazd."], "minusy": ["Miasto mógłby obciążyć koszt."], "grupy": []}
    good = {**said, "o_co_chodzi": "Miasto zbudowałoby drogę.", "co_zmienia": ["Powstałaby droga.", "Zmieniają się zasady."]}
    asked, answers = [], [said, good]
    ai = SimpleNamespace(ask_info=lambda prompt, schema: asked.append(prompt) or answers[len(asked) - 1])
    out, _ = opis.write(ai, "Budowa drogi", "Droga", True)
    assert out["nie"] == 1 and out["zm"] == ["Powstałaby droga."] and out["plu"] and out["min"]
    assert all(opis.FALLEN in a for a in asked) and opis.AS_IF not in asked[0] and opis.AS_IF in asked[1] and "podała liczby" not in asked[1]
    ai = Model()
    out, _ = opis.write(ai, "Budowa drogi", "Droga kosztuje 77 zł.")
    assert "nie" not in out and opis.FALLEN not in ai.asked[0]


def test_only_summaries_that_miss_the_rejection_are_written_anew(tmp_path, monkeypatch):
    store = council(tmp_path)
    t, n = store.d["terms"]["2029-2034"], "2029-2034"
    a, b, c = ({**v, "ids": {"_u": "7"}} for v in t["V"][:3])
    b["ok"], c["ok"], c["taj"] = False, False, True  # passed, rejected, nobody chosen in a secret ballot
    a["ok"] = True
    t["V"] = [a, b, c]
    store.d["opisy"] = {f"{n} {rada.key(v)}": {"src": "7", "v": opis.VERSION, "ai": {"o": "Miasto buduje."}} for v in (a, b, c)}
    assert [bool(rada.missing(store, n, v)) for v in (a, b, c)] == [False, True, False]
    assert not rada.fallen({"t": "a draft before its session"})
    told = []
    monkeypatch.setattr(rada, "document", lambda store, v: "x" * 300)
    monkeypatch.setattr(opis, "write", lambda ai, title, text, fallen: told.append(fallen) or ({"o": "Miasto budowałoby.", "nie": 1}, []))
    assert [rada.summaries(store, Model(ANSWER), [n]) for _ in range(2)] == [0, 0] and told == [True]
    assert rada.payload(store, [n])["terms"][0]["V"][1]["ai"]["nie"] == 1  # so a cache lost and taken back from the page keeps it


def away(folder: Path) -> rada.Store:
    """The council above, with Anna Nowak gone from the last four sessions of six and Jan Kowal once against the club."""
    store = council(folder)
    t = store.d["terms"]["2029-2034"]
    for v in t["V"]:
        if v["rom"] in ("2031-3", "2031-2", "2031-1", "2030-3"):
            v["g"] = "N" + v["g"][1:]
    t["people"]["Piotr Sowa"], t["order"] = {"klub": "drogi"}, [*t["order"], "Piotr Sowa"]
    for v in t["V"]:
        v["g"] += v["g"][1]
    next(v for v in t["V"] if v["nr"] == "2030-1/0")["g"] = "ZPZ---Z"
    return store


def test_a_long_absence_reaches_the_model_and_it_decides(tmp_path):
    t = rada.payload(away(tmp_path), ["2029-2034"])["terms"][0]
    assert osoba.attendance(t, 0) == {"was": 16, "of": 48, "missed": 4, "sessions": 6, "row": 4, "since": "2030-03-10"}
    said = {k: x for k, (x, _) in osoba.lines(t, 0).items()}
    assert "nieobecność na 4 ostatnich sesjach z rzędu, od 10 marca 2030" in said["A3"] and "4 z 6; co najmniej połowa rady nie opuściła ani jednej" in said["A2"]
    said = {k: x for k, (x, _) in osoba.lines(t, 1).items()}
    assert "A3" not in said and "głos: PRZECIW, większość klubu: ZA" in said["G1"] and "(głos przeciw oznaczał: nie)" in said["G1"]
    assert "większość rady" in " ".join(x for x, _ in osoba.lines(t, 2).values())  # nobody's club


KNOWN = {"A1": ("nieobecność na 4 ostatnich sesjach z rzędu, od 10 marca 2030", None), "F1": ("głos inny niż większość klubu: 1 z 48", None), "P1": ("zwykle popiera: Drogi", None), "G1": ("2030, głos: PRZECIW | Droga", {"n": 7, "g_me": "P"})}


@pytest.mark.parametrize(("text", "named", "holds"), [
    ("Nieobecność na 4 ostatnich sesjach z rzędu.", ["A1"], True), ("Nieobecność na 5 ostatnich sesjach z rzędu.", ["A1"], False), ("Częsta nieobecność.", ["F1"], False),
    ("Ta osoba unika sesji.", ["A1"], False), ("Głos przeciw drodze [G1].", ["G1"], True), ("Wstrzymanie się w sprawie drogi.", ["G1"], False), ("Zwykle głos przeciw drogom.", ["G1"], False),
    ("Zwykle popiera drogi.", ["P1"], True), ("Głosy koncentrowały się na budżecie.", ["P1"], False), ("Głos przeciw drodze.", ["G9"], False), ("Głos przeciw drodze.", [], False)])
def test_a_sentence_about_a_person_stands_on_its_lines(text, named, holds):
    sure = {"tekst": "Głos inny niż klub", "dowody": ["F1"]}
    out, gone = osoba.checked({"zdania": [sure, sure, {"tekst": text, "dowody": named}]}, KNOWN)
    assert (len(gone) == 0) is holds and out["o"].startswith("Głos inny niż klub.") and "[G1]" not in out["o"]
    assert out["v"] == ([7] if holds and "G1" in named else [])
    assert osoba.checked({"zdania": [sure]}, KNOWN)[0] is None  # one sentence is not a few


def test_a_text_fits_a_woman_and_a_man():
    known = {"F1": ("głosy nad uchwałami: 9", None)}
    for text, holds in (("W tym roku poparła podatek.", False), ("Ta osoba poparła podatek.", True), ("Poparcie dla drogi.", True), ("Poparł podatek.", True)):
        assert any("płeć" in g for g in osoba.checked({"zdania": [{"tekst": text, "dowody": ["F1"]}]}, known)[1]) is not holds, text
    for text, want in (("Poparł dopłatę i głosował przeciw drodze.", "Ta osoba poparła dopłatę i głosowała przeciw drodze."), ("Wstrzymała się przy planie.", "Ta osoba wstrzymała się przy planie."),
                       ("Głos przeciw podatkowi, a poparła szkołę.", "Głos przeciw podatkowi, a ta osoba poparła szkołę."), ("Klub poparł drogę.", "Klub poparł drogę.")):
        assert osoba.nobody(text) == want


def test_a_member_is_told_of_as_the_minutes_title_them():
    known = {"F1": ("głosy nad uchwałami: 9", None)}
    bad = lambda text, title: any("zła forma" in g for g in osoba.checked({"zdania": [{"tekst": text, "dowody": ["F1"]}]}, known, title)[1])  # noqa: E731
    assert not bad("Poparła podatek.", "radna") and bad("Poparł podatek.", "radna") and bad("Poparła podatek.", "radny") and bad("Ta osoba poparła podatek.", "radna")
    assert not bad("Poparł podatek, choć większość klubu głosowała przeciw.", "radny") and not bad("Opłata to 9 od osoby, a klub ją poparł.", "radna") and bad("Radny poparł drogę.", "radna")


def test_the_title_comes_from_the_minutes(tmp_path):
    store = rada.Store(tmp_path)
    store.d["terms"]["2029-2034"] = {"people": {n: {} for n in ("Anna Lis", "Jan Kot", "Ewa Sowa")}, "S": [{"bip": "l", "rom": "I"}]}
    store.d["articles"]["1"] = {"link": "l", "files": [["5", "p", "pdf", 1]]}
    (tmp_path / "protokoly").mkdir(exist_ok=True)
    (tmp_path / "protokoly" / "5.txt").write_text("Radna Anna Lis: tak. Przewodnicząca Rady Miejskiej Anna Lis: nie. Radnej Anna Lis. " + "Radny Jan\nKot pyta. " * 4 + "Radna Ewa Sowa: raz. Anna Lis i Ewa Sowa były.")
    rada.titles(store, "2029-2034")
    assert {n: p.get("ty") for n, p in store.d["terms"]["2029-2034"]["people"].items()} == {"Anna Lis": "radna", "Jan Kot": "radny", "Ewa Sowa": None}


def test_a_text_that_repeats_itself_is_sent_back_but_never_lost():
    good = ["Przy opłacie miejscowej wstrzymała się, choć klub był za.", "Razem z klubem poparła szkołę."]
    assert osoba.style(good) == []
    for text, what in ((["Poparła szkołę.", "Poparła drogę."], "tak samo"), (["Głosowała inaczej niż klub 10 z 370 razy.", good[1]], "pierwsze zdanie"), (["Był przeciw drodze, co oznaczało brak drogi.", good[1]], "puste"), (["Przeciw podatkowi była w maju.", good[1]], "szyk"),
                       (["Od klubu odeszła przy podatku.", good[1]], "odejście"), ([" ".join(["Droga"] * 40), good[1]], "za długie"), (["Radna poparła szkołę.", "Drogi radna nie poparła."], "podmiot")):
        assert any(what in x for x in osoba.style(text)), text
    assert osoba.style(["Nieobecna na 4 z 6 sesji.", good[1]]) == []


def test_the_first_sentence_does_not_go_on_from_one_that_was_left_out():
    known = {"F1": ("fakt", None)}
    out = osoba.checked({"zdania": [{"tekst": "Zgadł 5.", "dowody": ["F1"]}, {"tekst": "Wstrzymał się też od głosu.", "dowody": ["F1"]}, {"tekst": "Poparł też drogę.", "dowody": ["F1"]}]}, known, "radny")[0]
    assert out["o"] == "Wstrzymał się od głosu. Poparł też drogę."


def test_the_verb_stands_before_against_and_for():
    for text, want in (("Przeciw był dopłacie 5 mln zł, a przy opłacie wstrzymał się.", "Był przeciw dopłacie 5 mln zł, a przy opłacie wstrzymał się."), ("Nieobecny był na 3 sesjach.", "Był nieobecny na 3 sesjach."),
                       ("Poparła szkołę, a przeciw była też podwyżce.", "Poparła szkołę, a była też przeciw podwyżce."), ("Wstrzymał się, choć klub był przeciw.", "Wstrzymał się, choć klub był przeciw."),
                       ("Poparł drogę, a za był klub.", "Poparł drogę, a za był klub."), ("Wstrzymuje się przy sieci, a przeciw łączeniu szkół głosuje.", "Wstrzymuje się przy sieci, a głosuje przeciw łączeniu szkół.")):
        assert osoba.ordered(text) == want


def test_to_abstain_is_not_to_support_and_a_sentence_has_a_verb():
    """Live on 1.1.2027: "lokalizację liceum poparł wstrzymaniem się", "Za dopłatą do śmieci, dzięki której opłaty miały pozostać"."""
    gone = lambda text: osoba.checked({"zdania": [{"tekst": text, "dowody": ["F1"]}]}, {"F1": ("fakt", None)}, "radny")[1]  # noqa: E731
    assert "nie poparcie" in gone("Szkołę poparł wstrzymaniem się, gdy klub był przeciw.")[0]
    assert "bez czasownika" in gone("Za dopłatą do śmieci, dzięki której opłaty miały pozostać bez zmian.")[0]
    assert not gone("Poparł dopłatę do śmieci, dzięki której opłaty miały pozostać bez zmian.") and not gone("Poparł szkołę, a przy drodze wstrzymał się.")


def test_the_texts_begin_in_different_ways():
    assert len({osoba.first({}, i) for i in range(9)}) == len(osoba.FIRST) == len(osoba.BEGINS)
    assert osoba.first({"A3": ("nieobecność", None)}, 1) is None
    for n, text in enumerate(("Popiera łączenie szkół.", "Zwykle w sprawach szkół popiera ich łączenie.", "Jest za łączeniem szkół.", "Jest przeciw podwyżkom.", "W sprawach szkół popiera ich łączenie.")):
        assert osoba.style([text], n) == [], text
        assert n == 0 or any("pierwsze zdanie zacznij" in x for x in osoba.style([text], {1: 2, 2: 3, 3: 4, 4: 2}[n])), text
    assert any("po czasowniku" in x for x in osoba.style(["Dotację na remont poparł, a drogę odrzucił."]))


def test_one_who_refused_nothing_is_not_told_to_begin_with_it():
    """"Nie poparł niczego w żadnej dziedzinie, bo wszystkie głosy oddał za" stood on the page (1.1.2027)."""
    assert osoba.first({}, osoba.AGAINST_FIRST, True) == osoba.AGAINST_FIRST and osoba.first({}, osoba.AGAINST_FIRST, False) == 0
    for text in ("Nie poparł niczego w żadnej dziedzinie, bo wszystkie głosy oddał za.", "Wstrzymuje się przy niczym."):
        assert osoba.sound(text, []) == "", text
    assert osoba.sound("Wstrzymuje się przy niczym, a popiera inwestycje drogowe.", []) == "Popiera inwestycje drogowe."


def test_what_the_votes_do_not_bear_out_goes_and_the_rest_stays(tmp_path):
    given = [{"n": n, "t": x, "a": a} for n, (x, a) in enumerate([
        *((f"Połączenie szkoły i przedszkola w Zespół Nr {n}", "P") for n in range(5)), *((f"Nowa sieć przedszkoli i szkół nr {n}", "Z") for n in range(3)),
        ("Podatek od nieruchomości: wyższe stawki od 2025 roku", "Z"), ("Podatek od nieruchomości: wyższe stawki", "P"), ("Podatek od nieruchomości od 1 stycznia 2026 r", "P"),
        ("Dopłata do śmieci: 1,9 mln zł", "Z"), ("Dopłata 5 mln zł do wywozu śmieci", "W"), ("Dopłata 3 mln zł do wywozu śmieci", "P")])]
    assert osoba.sound("Jest przeciw łączeniu szkół i przedszkoli, a przy nowej sieci szkół wstrzymuje się.", given) == "Jest przeciw łączeniu szkół i przedszkoli."
    net = [*given[:5], {"n": 90, "t": "Nowa sieć szkół", "a": "W"}, {"n": 91, "t": "Nowa sieć przedszkoli", "a": "W"}]
    assert osoba.sound("Był przeciw drogom i wstrzymał się przy nowej sieci szkół i przedszkoli.", net) == "Był przeciw drogom i wstrzymał się przy nowej sieci szkół i przedszkoli."
    assert osoba.sound("Popierał podwyżki podatku od nieruchomości, a był przeciw rzadszym kursom.", given) == "Był przeciw rzadszym kursom."
    assert osoba.sound("Poparł dopłaty do śmieci.", given) == "Poparł niektóre dopłaty do śmieci."
    assert osoba.sound("Nie poparł budowy spalarni śmieci.", given) == "Nie poparł budowy spalarni śmieci."
    t = {"V": [{"t": x["t"], "g": x["a"], "u": True} for x in given]}
    assert osoba.honest("Popierał podwyżki podatku od nieruchomości. Jest przeciw łączeniu szkół.", t, 0) == "Jest przeciw łączeniu szkół."
    # a build of the site alone has only the saved file (1.1.2027: the wrong text stood on the page after it)
    (tmp_path / rada.DIR).mkdir()
    (tmp_path / rada.DIR / "dane.json").write_text(json.dumps({"terms": [{**t, "R": [{"n": "A", "o": {"o": "Popierał podwyżki podatku od nieruchomości. Jest przeciw łączeniu szkół.", "v": []}}]}, {**t, "R": [{"n": "B", "o": {"o": "Wstrzymuje się przy niczym.", "v": []}}, {"n": "C"}]}]}))
    one, two = rada.load(tmp_path)["terms"]
    assert one["R"][0]["o"]["o"] == "Jest przeciw łączeniu szkół." and not any("o" in r for r in two["R"])


def test_a_text_tells_of_directions_not_of_single_resolutions():
    """"Głosowała za nad statutem i nad zmianą zasad Raportu": too narrow for anybody (owner, 1.1.2027)."""
    for text in ("Poparła statut Młodzieżowej Rady.", "Poparła zmianę Raportu o stanie miasta.", "Popiera opłatę 35 zł.", "Jest przeciw planom przy ul. Komunalnej."):
        assert osoba.narrow(text), text
    assert not osoba.narrow("Popiera podwyżki podatków i łączenie szkół.") and not osoba.narrow("Opuściła 7 z 40 sesji.")


def test_the_sentence_about_the_club_is_counted():
    R = [{"n": f"Osoba {n}", "k": n // 3} for n in range(6)]
    t = {"R": R, "K": [{"s": "a", "n": "A"}, {"s": "b", "n": "B"}], "V": [{**vote(n, "ZZZPPP", "Szkoła"), "te": ["szkoly"]} for n in range(8)] + [{**vote(9 + n, "ZZPPPP", "Droga"), "te": ["drogi"]} for n in range(2)]}
    assert osoba.beside(t, 0) == "Zawsze głosuje tak jak klub." and osoba.beside(t, 3) == "W każdym głosowaniu jest po tej samej stronie co klub."
    assert osoba.beside(t, 2) == "Dość często głosuje inaczej niż klub, najczęściej w sprawach dróg i autobusów."


def test_a_motive_is_not_read_into_the_middle_of_a_word():
    assert not lata.MOTIVE.search("W sprawach komunikacji popiera nowe linie.") and lata.MOTIVE.search("Unika głosowań.")


def test_a_habit_is_not_told_of_one_vote_or_of_half_of_them():
    fee, rise = {"te": ["podatki"], "ns": [1, 2], "answer": "Z", "votes": []}, {"te": ["podatki"], "ns": [3, 4], "answer": "P", "votes": []}
    once = {"te": ["odpady"], "ns": [9], "answer": "P", "votes": []}
    known = {"T1": ("Podatki, ZA (2 uchwał z 2026): Podwyżki podatku od nieruchomości. Opis", fee), "T2": ("Podatki, PRZECIW (1 uchwał z 2024): Podwyżka podatku od nieruchomości. Opis", rise),
             "G1": ("głos: ZA | Szkoła", {"n": 5, "g_me": "Z", "te": ["szkoly"]})}
    gone = lambda text, *k: osoba.checked({"zdania": [{"tekst": text, "dowody": list(k)}]}, known, "radna")[1]  # noqa: E731
    assert osoba.once("Popiera szkołę i jest przeciw drodze.", "popiera", "radna") == "Poparła szkołę i jest przeciw drodze." and osoba.once("Głosuje za szkołą.", "popiera", "radny") == "Głosował za szkołą."
    assert not any("po jednym" in g for g in gone("Popiera łączenie szkół.", "G1"))  # put in the past instead
    known["T3"] = ("Odpady, PRZECIW: Mniejsza ulga. Opis", once)
    assert osoba.once("Jest przeciw uldze.", "jest przeciw", "radny") == "Był przeciw uldze."
    known["G2"] = ("głos: wstrzymanie się | Spopielarnia", {"n": 6, "g_me": "W", "te": ["plany"]})
    assert "to było wstrzymanie się" in gone("Nie poparła sprzeciwu wobec spopielarni.", "G2")[0]
    topic = {"T9": ("Kultura: 9 głosów", {"te": ["kultura"], "share": {"Z": .8, "P": 0, "W": .2}})}
    assert osoba.rare("Wstrzymuje się przy kulturze.", {"T"}, [topic["T9"][1]]) and not osoba.rare("Popiera kulturę.", {"T"}, [topic["T9"][1]])


def test_a_claim_is_held_against_every_vote_in_the_matter():
    """"Jest przeciw dopłatom do śmieci" of one who refused one of three (1.1.2027)."""
    given = [{"n": n, "t": x, "a": a} for n, (x, a) in enumerate((("Dopłata 5,35 mln zł do wywozu śmieci", "P"), ("Dopłata do śmieci: 1,9 mln zł", "Z"), ("Dopłata 3,5 mln zł do wywozu śmieci", "Z"), ("Podatek od nieruchomości: wyższe stawki", "P")))]
    assert osoba.opposite("Jest przeciw dopłatom do wywozu śmieci.", [{"n": 0}], given) and not osoba.opposite("Popiera dopłaty do wywozu śmieci.", [{"ns": [1, 2]}], given)
    assert not osoba.opposite("Popiera część dopłat do śmieci, a jednej był przeciw.", [{"n": 0}, {"ns": [1, 2]}], given) and not osoba.opposite("Jest przeciw podatkom.", [{"n": 3}], given)


def test_a_vote_on_an_objection_has_its_words_ready():
    t = "Sprzeciw wobec budowy spopielarni przy ul. Komunalnej"
    assert "„nie poparł* sprzeciwu wobec budowy spopielarni”" in osoba.objection(t, "P") and "„wstrzymał* się przy sprzeciwie" in osoba.objection(t, "W")
    assert "„poparł* sprzeciw wobec" in osoba.objection(t, "Z") and osoba.objection("Budowa szkoły", "P") == osoba.objection(t, "N") == ""


def test_a_habit_is_weighed_against_every_vote_on_the_matter():
    """Said to be for merging schools, after abstaining on nearly all of it; said to abstain on plans, after two of many (1.1.2027)."""
    of = lambda titles, a: [{"n": n, "t": x, "a": a} for n, x in enumerate(titles)]  # noqa: E731
    schools = of([f"Zespół Szkolno-Przedszkolny Nr {n}: połączenie szkoły i przedszkola" for n in range(5)], "W") + of(["Zmiany w planie sieci szkół"], "Z")
    assert osoba.outvoted("Jest za łączeniem szkół i przedszkoli w zespoły.", schools) and not osoba.outvoted("Wstrzymuje się przy łączeniu szkół i przedszkoli.", schools)
    plans = of([f"Plan zagospodarowania: rejon {n}" for n in range(6)], "Z") + of(["Zmiana planu zagospodarowania przy ul. Nowej", "Sprzeciw wobec budowy spalarni"], "W")
    assert osoba.outvoted("Wstrzymuje się przy sprzeciwie wobec budowy spalarni i przy zmianach planów zagospodarowania.", plans)
    assert not osoba.outvoted("Wstrzymuje się przy sprzeciwie wobec budowy spalarni, a popiera plany zagospodarowania.", plans)
    assert osoba.outvoted("Wstrzymuje się przy sprzeciwie wobec budowy spalarni oraz zmianach planów zagospodarowania.", plans)
    backed = of(["Sprzeciw wobec budowy spalarni", "Miejska spalarnia"], "Z")
    assert osoba.outvoted("Głosuje za budową spalarni.", backed) and not osoba.outvoted("Jest przeciw budowie spalarni.", backed) and not osoba.outvoted("Poparł sprzeciw wobec budowy spalarni.", backed)
    taxes = of(["Podatek od nieruchomości: wyższe stawki", "Podatek od nieruchomości: wyższe stawki od 2031 roku"], "P") + of(["Podatek od nieruchomości od 1 stycznia"], "W") + of(["Zwolnienia z podatku od nieruchomości"] * 4, "Z")
    assert osoba.outvoted("Dba o drzewa, a przy podatkach wstrzymał się.", taxes) and osoba.outvoted("Popiera podwyżki podatków od nieruchomości.", taxes) and not osoba.outvoted("Jest przeciw podwyżkom podatków od nieruchomości.", taxes)
    assert not osoba.outvoted("Wstrzymał się przy zmianie planu zagospodarowania.", plans)  # one vote, told as one


def test_what_most_votes_were_against_is_not_left_out():
    """Fifteen votes against merging schools, and the text told of one on housing allowances (1.1.2027)."""
    known = {"T1": ("Szkoły, PRZECIW", {"te": ["szkoly"], "ns": list(range(15)), "answer": "P", "votes": []}), "T2": ("Mieszkania, PRZECIW", {"te": ["nieruch"], "ns": [20], "answer": "P", "votes": []}), "T3": ("Pomoc, ZA", {"te": ["pomoc"], "ns": list(range(30, 50)), "answer": "Z", "votes": []})}
    assert osoba.strongest(known) == "T1" and osoba.strongest({k: known[k] for k in ("T2", "T3")}) is None
    told = lambda *of: (say := [], osoba.checked({"zdania": [{"tekst": x, "dowody": [k]} for x, k in of]}, known, "radny", say))[0]  # noqa: E731
    fault = lambda say: [x for x in say if "najważniejszego" in x or "jednej uchwale" in x]  # noqa: E731
    assert len(fault(told(("Był przeciw obniżeniu dodatków.", "T2"), ("Popiera pomoc dla seniorów.", "T3")))) == 3
    assert not fault(told(("Jest przeciw łączeniu szkół.", "T1"), ("Popiera pomoc dla seniorów.", "T3")))


def test_a_few_votes_are_told_as_a_few():
    """"Jest przeciw inwestycjom drogowym" of two votes, while the other road works were backed (1.1.2027)."""
    for said, told in (("Była przeciw inwestycjom drogowym i strefie.", "Była przeciw niektórym inwestycjom drogowym i strefie."), ("Wstrzymał się przy sprzeciwie wobec spalarni oraz przy zmianach planów.", "Wstrzymał się przy sprzeciwie wobec spalarni oraz przy niektórych zmianach planów."),
                       ("Poparł sprzeciw, a przy planach zabudowy wstrzymał się.", "Poparł sprzeciw, a przy niektórych planach zabudowy wstrzymał się."), ("Był przeciw łączeniu szkół.", "Był przeciw łączeniu szkół."), ("Jest przeciw podwyżkom.", "Jest przeciw podwyżkom."), ("Była przeciw niektórym drogom.", "Była przeciw niektórym drogom.")):
        assert osoba.some(said) == told


def test_who_voted_otherwise_once_does_so_usually():
    """"Jest przeciw podwyżkom podatków" of those who had backed the first of them (1.1.2027)."""
    votes = [{"n": n, "t": f"Podatek od nieruchomości: wyższe stawki {y}", "a": a} for n, (y, a) in enumerate(((2031, "Z"), (2032, "P"), (2033, "P"), (2034, "P")))]
    known = {"T1": ("Podatki, PRZECIW: Podwyżki podatku", {"te": ["podatki"], "ns": [1, 2, 3], "answer": "P", "votes": []}), "F1": ("fakt", None), "T2": ("Szkoły, ZA: Szkoła", {"te": ["szkoly"], "ns": [5, 6], "answer": "Z", "votes": []}), "T3": ("Drogi, ZA: Autobusy", {"te": ["drogi"], "ns": [7, 8], "answer": "Z", "votes": []})}
    tell = lambda votes: osoba.checked({"zdania": [{"tekst": "Jest przeciw stawkom podatku.", "dowody": ["T1"]}, {"tekst": "Głosuje za szkołami.", "dowody": ["T2"]}, {"tekst": "Popiera nowe autobusy.", "dowody": ["T3"]}]}, known, "radny", votes_=votes)[0]["o"]  # noqa: E731
    assert tell(votes).startswith("Zwykle jest przeciw stawkom podatku. Głosuje za") and tell(votes[1:]).startswith("Jest przeciw stawkom")


def test_to_abstain_on_an_objection_is_not_to_abstain_on_the_thing():
    v = {"t": "Sprzeciw wobec budowy spopielarni przy ul. Komunalnej"}
    assert osoba.sidestepped("Wstrzymuje się przy budowie spopielarni.", [(v, "W")]) and not osoba.sidestepped("Wstrzymała się przy sprzeciwie wobec budowy spopielarni.", [(v, "W")])
    assert not osoba.sidestepped("Wstrzymuje się przy zmianach planów.", [(v, "W")])


def test_a_long_absence_is_never_left_out():
    known = {"A3": ("nieobecność na 11 ostatnich sesjach z rzędu, od 26 lutego 2030", None), "F1": ("fakt", None)}
    say = []
    osoba.checked({"zdania": [{"tekst": "Popierał szkoły.", "dowody": ["F1"]}]}, known, "radny", say)
    assert any("nieobecności" in x for x in say)
    say, out = [], osoba.checked({"zdania": [{"tekst": "Nieobecny na 11 ostatnich sesjach z rzędu, od 26 lutego 2030 roku.", "dowody": ["A3"]}, {"tekst": "Popierał szkoły.", "dowody": ["F1"]}]}, known, "radny")
    assert out[0]["o"].startswith("Był nieobecny na 11 ostatnich sesjach") and not out[1]


def test_against_the_new_is_not_against_the_old():
    v = {"t": "Zmiany w statutach osiedli", "ai": {"za": "nowe zasady", "pr": "pozostawienie dotychczasowych zasad"}}
    assert osoba.inverted("Głosował przeciw pozostawieniu dotychczasowych zasad.", [(v, "P")]) and not osoba.inverted("Głosował przeciw nowym zasadom.", [(v, "P")])
    assert not osoba.inverted("Był przeciw pozostawieniu pieniędzy.", [({"t": "x", "ai": {"za": "pozostawienie pieniędzy"}}, "P")])


def test_a_groundless_complaint_is_not_called_right_and_votes_are_not_counted_by_the_model():
    v = {"t": "Skarga na hałas", "ai": {"za": "uznanie skargi za bezzasadną", "pr": "uznanie skargi za zasadną"}}
    assert osoba.complaint("Był przeciw, choć klub był za, uznając skargę za zasadną.", [(v, "P")]) and osoba.complaint("Uznał skargę za zasadną.", [(v, "W")])
    assert not osoba.complaint("Uznał skargę za zasadną, choć klub był przeciwnego zdania.", [(v, "P")]) and not osoba.complaint("Był przeciw, choć klub uznał ją za bezzasadną.", [(v, "P")])
    assert "nie licz" in osoba.checked({"zdania": [{"tekst": "Trzykrotnie głosował przeciw.", "dowody": ["F1"]}]}, {"F1": ("przeciw 3", None)}, "radny")[1][0]


def test_how_the_club_voted_is_not_taken_for_the_person_s_own_vote():
    """"Za nowymi zasadami, gdy większość klubu wstrzymała się": the most telling sentences were left out (31.12.2026)."""
    v = {"t": "Zasady", "full": "", "te": ["rada"], "g": "ZWWW"}
    known = {"G1": ("głos: za | Zasady", {"n": 1, "g_me": "Z", "te": ["rada"], "vote": v}), "G2": ("głos: wstrzymanie się | Plan", {"n": 2, "g_me": "W", "te": ["plany"], "vote": {**v, "t": "Plan"}})}
    out = lambda text, k: osoba.checked({"zdania": [{"tekst": text, "dowody": [k]}]}, known)[1]  # noqa: E731
    assert not out("Ta osoba głosowała za zasadami, gdy większość klubu wstrzymała się od głosu.", "G1")
    assert not out("Ta osoba wstrzymała się przy planie, podczas gdy większość klubu głosowała przeciw.", "G2")
    assert not out("Klub był przeciw, a ta osoba wstrzymała się przy planie.", "G2") and out("Klub był za, a ta osoba głosowała przeciw planowi.", "G2")
    assert out("Ta osoba wstrzymała się przy zasadach, gdy większość klubu głosowała za.", "G1") and out("Ta osoba głosowała przeciw planowi, gdy klub był za.", "G2")


def test_what_nearly_everybody_voted_for_is_said_once_and_not_of_everyone():
    """The seniors' free transport, passed with nobody against, stood in 15 of 20 texts (31.12.2026)."""
    all_, split = [{"g": "Z" * 20 + "NN-", "te": ["pomoc"]}], [{"g": "Z" * 11 + "P" * 9, "te": ["drogi"]}]
    assert osoba.agreed(all_, "Z") and not osoba.agreed(split, "Z") and not osoba.agreed([{"g": "NNB-"}], "Z")
    of = lambda votes, n, common: {"te": votes[0]["te"], "ns": [n], "answer": "Z", "votes": [{**votes[0], "t": "", "full": ""}], "all": common}  # noqa: E731
    known = {"T1": ("Pomoc: transport", of(all_, 1, True)), "T2": ("Pomoc: opieka", of(all_, 2, True)), "T3": ("Drogi: obwodnica", of(split, 3, False))}
    out, gone = osoba.checked({"zdania": [{"tekst": "Poparcie dla transportu.", "dowody": ["T1"]}, {"tekst": "Poparcie dla opieki.", "dowody": ["T2"]}, {"tekst": "Poparcie dla obwodnicy.", "dowody": ["T3"]}]}, known)
    assert out["v"] == [1, 3] and len(gone) == 1 and "prawie cała rada" in gone[0]


def test_a_person_is_not_shown_by_charges_alone():
    """30.12.2026: of a club that also stopped a crematorium and joined schools only "backs higher taxes and fees" was written."""
    known = {"F1": ("fakt", None), "S1": ("głos: ZA | Opłata", {"n": 1, "g_me": "Z", "te": ["podatki", "odpady"]}), "S2": ("głos: PRZECIW | Spopielarnia", {"n": 2, "g_me": "P", "te": ["plany"]})}
    fee, other = {"tekst": "Głos za wyższą opłatą za śmieci.", "dowody": ["S1"]}, {"tekst": "Głos przeciw spopielarni.", "dowody": ["S2"]}
    fact = {"tekst": "Głosy takie jak klub.", "dowody": ["F1"]}
    out, gone = osoba.checked({"zdania": [fact, fee]}, known)
    assert out is None and "jednostronny" in gone[-1]
    assert osoba.checked({"zdania": [fact, fee, other]}, known)[0] is None  # charges and one thing more are still charges
    known["S3"] = ("głos: ZA | Szkoły", {"n": 3, "g_me": "Z", "te": ["szkoly"]})
    assert osoba.checked({"zdania": [fact, fee, other, {"tekst": "Głos za połączeniem szkół.", "dowody": ["S3"]}]}, known)[0]["v"] == [1, 2, 3]
    known["T1"] = ("Mieszkania i działki, ZA: Podatek", {"te": ["nieruch"], "ns": [1], "answer": "Z", "votes": [{"t": "Podatek", "te": ["podatki", "nieruch"]}]})
    assert osoba.checked({"zdania": [fact, fee, other, {"tekst": "Głos za podatkiem.", "dowody": ["T1"]}]}, known)[0] is None  # a tax under another heading


def test_the_model_gets_divided_matters_of_every_topic():
    taxes = ["Podatek od psów i kotów domowych", "Opłata targowa przy Burku", "Stawki podatku garażowego", "Opłaty cmentarne w Krzyżu", "Podatek leśny i rolny"]
    votes = [vote(n, "ZZZPPP", w) for n, w in enumerate(taxes)] + [vote(5, "PZZZPP", "Szkoła na Zabłociu"), vote(6, "ZZZZZZ", "Biblioteka")]
    got = [v["t"] for v in osoba.matters(votes, 0)]
    assert "Szkoła na Zabłociu" in got and "Biblioteka" not in got and sum(x in taxes for x in got) == osoba.EACH


def test_every_category_is_read_whole_and_each_member_gets_only_their_own_votes():
    """30.12.2026, the owner: every category, not only the votes that divided the council."""
    votes = [vote(n, "ZZZZZ", f"Szkoła numer {n}") for n in range(4)] + [vote(n, "PPNPP", f"Droga numer {n}") for n in range(4, 7)] + [vote(7, "ZZPZZ", "Szkoła przy lesie")]
    t = {"n": "x", "V": votes, "S": [{"d": f"2030-01-{n + 10}", "rom": str(n)} for n in range(8)], "K": [{"s": "klub", "n": "Klub"}, {"s": "bez-klubu", "n": "Bez klubu"}],
         "R": [{"s": f"r{n}", "k": 0} for n in range(4)] + [{"s": "sam", "k": 1}]}
    assert [(k, who) for k, _, who in dziedziny.groups(t)] == [("klub", [0, 1, 2, 3]), ("sam", [4])]
    given = dziedziny.votes_of(t, "szkoly", [0, 1, 2, 3])
    assert [n for n, _ in given] == [0, 1, 2, 3, 7]  # unanimous ones too
    ok = {"nazwa": "Szkoły", "opis": "Cztery szkoły.", "glos": "za", "dowody": [1, 2, 3, 4]}
    pts, gone = dziedziny.checked({"punkty": [ok, {**ok, "glos": "przeciw"}, {**ok, "opis": "Szkoły za 55 mln zł."}, {**ok, "dowody": [99]}]}, given, t, "Szkoła numer 3")
    assert len(pts) == 1 and len(gone) == 3
    assert dziedziny.checked({"punkty": [{**ok, "opis": "Brak zwrotów za nieobecność dziecka."}]}, given, t, "")[0]  # a child's, not a member's
    notes = {"szkoly": [{"t": "Szkoły", "d": "Nowe.", "a": "Z", "v": [0, 1, 2, 3]}, {"t": "Las", "d": "Szkoła.", "a": "Z", "v": [7]}], "drogi": [{"t": "Drogi", "d": "Trzy.", "a": "P", "v": [4, 5, 6]}]}
    of = {topic: (count, [x["t"] for x in points]) for topic, count, points in dziedziny.of_person(t, 2, notes)}
    assert of["szkoly"] == ("Szkoły i przedszkola: 5 głosów, za 4, przeciw 1, wstrzymanie się 0", ["Szkoły"]) and "drogi" not in of  # away for the roads, against the school by the wood
    assert [x["t"] for x in dict((a, c) for a, _, c in dziedziny.of_person(t, 0, notes))["drogi"]] == ["Drogi"]


@pytest.mark.parametrize(("title", "answer", "text", "wrong"), [
    ("Sprzeciw wobec budowy spopielarni", "P", "Sprzeciw wobec budowy spopielarni.", True), ("Sprzeciw wobec budowy spopielarni", "P", "Głos przeciw spopielarni.", True),
    ("Sprzeciw wobec budowy spopielarni", "P", "Głos przeciw uchwale, która sprzeciwiała się budowie.", False), ("Sprzeciw wobec budowy spopielarni", "Z", "Sprzeciw wobec budowy spopielarni.", False),
    ("Koniec komisji do spraw osiedli", "P", "Głos przeciw likwidacji komisji.", False), ("Budowa spopielarni", "P", "Głos przeciw spopielarni.", False),
    ("Sprzeciw wobec budowy spopielarni", "P", "Głos przeciw uchwale o sprzeciwie, co oznaczało zgodę na budowę.", True),
    ("Strategiczne inwestycje", "P", "Głos przeciw uchwale, która odrzucała plan inwestycji.", True), ("Strategiczne inwestycje", "P", "Głos przeciw planowi inwestycji.", False),
    ("Odrzucenie petycji", "P", "Głos przeciw uchwale, która odrzucała petycję.", False)])
def test_a_vote_against_an_objection_is_not_an_objection(title, answer, text, wrong):
    """30.12.2026: a club that voted down an objection to a crematorium was said to object to the crematorium."""
    v = vote(1, answer * 5, title)
    assert lata.turned(text, [(v, answer)]) is wrong
    t = {"V": [v]}
    assert (not dziedziny.checked({"punkty": [{"nazwa": "Sprawa", "opis": text, "glos": "przeciw" if answer == "P" else "za", "dowody": [1]}]}, [(0, answer)], t, "")[0]) is wrong
    gone = osoba.checked({"zdania": [{"tekst": text, "dowody": ["S1"]}]}, {"S1": (f"głos | {title}", {"n": 0, "g_me": answer, "te": [], "vote": v})})[1]
    assert any("odwrócone" in g for g in gone) is wrong


def test_a_category_left_early_is_read_on_and_a_matter_is_told_once():
    """30.12.2026: of 37 votes on schools the model wrote of the grants for artists alone; the property tax stood in two categories."""
    votes = [vote(n, "ZZZZ", f"Szkoła numer {n}") for n in range(12)]
    t = {"n": "x", "V": votes, "S": [{"d": f"2030-01-{n + 10}", "rom": str(n)} for n in range(12)], "K": [{"s": "klub", "n": "Klub"}], "R": [{"s": f"r{n}", "k": 0} for n in range(4)]}
    asked = []

    class Ai:
        def ask_info(self, prompt, schema):
            asked.append(prompt)
            return {"punkty": [{"nazwa": "stypendia" if len(asked) == 1 else "połączenia szkół", "opis": "dla mieszkańców", "glos": "za", "dowody": [1, 2]}]}
    points, gone = dziedziny.write(Ai(), t, "szkoly", "klubu Klub", [0, 1, 2, 3])
    assert [(p["t"], p["v"]) for p in points] == [("Stypendia", [0, 1]), ("Połączenia szkół", [2, 3])] and len(asked) == 2 and not gone
    assert "Szkoła numer 1." in asked[0] and "Szkoła numer 1." not in asked[1]
    for v in votes:
        v["te"] = ["szkoly", "kultura"]
    of = {topic: len(mine) for topic, _, mine in dziedziny.of_person(t, 0, {"szkoly": points, "kultura": [dict(points[0])]})}
    assert of == {"szkoly": 2, "kultura": 0}
    assert opis.english("enlargement of the hospital") and not opis.english("Dom dla seniorów")


def test_one_who_missed_a_part_of_a_matter_is_told_only_their_own_votes():
    """30.12.2026: free buses in the summer were told of one who was away for them and had voted for free buses on election days."""
    votes = [vote(1, "ZN", "Darmowe autobusy latem"), vote(2, "ZZ", "Darmowe autobusy w dniu wyborów."), vote(3, "ZZ", "Darmowe autobusy w drugiej turze")]
    for v in votes:
        v["te"] = ["drogi"]
    t = {"V": votes}
    notes = {"drogi": [{"t": "Darmowe autobusy", "d": "Bez biletu latem i w dniu wyborów.", "a": "Z", "v": [0, 1, 2]}]}
    of = lambda i: dziedziny.of_person(t, i, notes)[0][2][0]  # noqa: E731
    assert of(0)["d"] == "Bez biletu latem i w dniu wyborów." and of(1)["v"] == [1, 2]
    assert of(1)["d"] == "Głos oddany tu tylko nad: Darmowe autobusy w dniu wyborów; Darmowe autobusy w drugiej turze"
    assert dziedziny.only({"V": [{"t": f"Sprawa {n}"} for n in range(9)]}, list(range(9))).endswith("Sprawa 5; i 3 podobnych")


def test_a_vote_against_an_objection_is_no_permission():
    ai = {"o": "x", "za": "sprzeciw wobec budowy spopielarni", "pr": "zgoda na budowę spopielarni"}
    assert opis.no_consent(ai)["pr"] == "brak sprzeciwu wobec budowy spopielarni"
    fee = {"za": "wprowadzenie opłaty", "pr": "zgoda na brak opłaty"}
    assert opis.no_consent(fee) == fee and opis.no_consent(None) is None


def test_a_vote_against_is_never_a_lack_of_objection_to_the_thing():
    ans = {"tytul": "Budżet", "o_co_chodzi": "Miasto zmienia budżet.", "co_zmienia": ["Więcej na drogi."], "za": "zmiany w budżecie", "przeciw": "brak sprzeciwu wobec zmian", "pytanie": "Czy zmienić budżet?"}
    out, gone = opis.checked(ans, "")
    assert "pr" not in out and any("turned round" in g for g in gone)
    assert opis.checked({**ans, "za": "sprzeciw wobec budowy", "przeciw": "brak sprzeciwu wobec budowy"}, "")[0]["pr"] == "brak sprzeciwu wobec budowy"


def test_a_broken_down_answer_is_not_kept():
    assert opis.babble("Rozbudowa dróg, miasto miasto miasto miasto") and opis.babble("słowo i " * 40) and not opis.babble("Od 1 do 1 zł, krok po kroku, dla mieszkańców.")


def test_faults_of_the_first_texts_by_category():
    """Read beside the votes on 1.1.2027."""
    given = [{"n": 0, "t": "Zmiana planu zagospodarowania przy ulicy Komunalnej", "a": "P"}, {"n": 1, "t": "Niższa ulga na śmieci dla rodzin wielodzietnych", "a": "W"}]
    for said, kept in (
        ("Nie poparła sprzeciwu wobec budowy spopielarni, a przy jej planach wstrzymała się.", "Nie poparła sprzeciwu wobec budowy spopielarni."),  # she was against the plans
        ("Jest przeciw zmianom w szkołach.", ""),
        ("Popiera tańsze przejazdy, a przy inwestycjach drogowych był przeciw.", "Popiera tańsze przejazdy, a przy niektórych inwestycjach drogowych był przeciw."),
        ("Popiera tańsze przejazdy, a przy obwodnicy i drogowych inwestycjach był przeciw.", "Popiera tańsze przejazdy, a przy obwodnicy i niektórych drogowych inwestycjach był przeciw."),
        ("W szkołach jest przeciw łączeniu placówek.", "Jest przeciw łączeniu placówek."),
        ("Głosuje za pomocą dla seniorów, choć prawie cała rada głosowała tak samo.", "Głosuje za wsparciem dla seniorów."),
        ("Popiera dopłaty, a wstrzymuje się przy obniżaniu ulgi śmieciowej.", "Popiera dopłaty, a wstrzymał się przy obniżaniu ulgi śmieciowej."),
    ):
        assert osoba.sound(said, given, "radny") == kept, said


def test_what_a_person_most_often_refused_is_told_whatever_the_model_left_out():
    """Fifteen votes against merging schools were missing from two texts (1.1.2027)."""
    V = [{**vote(n, "P", f"Zespół Szkolno-Przedszkolny Nr {n}: połączenie szkoły i przedszkola"), "te": ["szkoly"], "full": ""} for n in range(6)]
    V += [{**vote(10 + n, "P", f"Zmiany w budżecie miasta {n}"), "te": ["budzet"], "full": ""} for n in range(9)] + [{**vote(30, "Z", "Nowa droga"), "te": ["drogi"], "full": ""}]
    t = {"V": V, "R": [{"n": "A", "ty": "radny"}]}
    much, every = osoba.unlike(t, 0), osoba.votes_of(t, 0)
    assert much["answer"] == "P" and much["ns"] == list(range(6))  # the budget is no matter of its own
    assert osoba.tells("Popiera drogi. Jest przeciw łączeniu szkół i przedszkoli.", much, every) and osoba.tells("Jest przeciw łączeniu szkół i nowym lokalizacjom.", much, every)
    assert not osoba.tells("Jest przeciw nowej lokalizacji liceum. Popiera łączenie szkół i przedszkoli.", much, every)
    assert not osoba.tells("Był przeciw dodatkowej lokalizacji liceum i wstrzymał się przy nowej sieci szkół i przedszkoli.", much, every) and not osoba.tells("Jest przeciw łączeniu szkół sportowych.", much, every)
    say = lambda x: osoba.about_much(Model(said=[{"zdania": [{"tekst": x, "dowody": ["T1"]}]}]), much, "radny", every)  # noqa: E731
    assert say("Jest przeciw łączeniu szkół i przedszkoli w zespoły.") == "Jest przeciw łączeniu szkół i przedszkoli w zespoły."
    assert say("Popiera łączenie szkół i przedszkoli.") == say("Jest przeciw nowym drogom.") == ""
    assert osoba.unlike({**t, "V": V[:4]}, 0) is None


def test_the_sentence_put_in_stands_in_the_text_with_the_one_about_the_club(monkeypatch):
    """It was written and lost, and the club's sentence with it (1.1.2027)."""
    V = [{**vote(n, "PPP", f"Zespół Szkolno-Przedszkolny Nr {n}: połączenie szkoły i przedszkola"), "te": ["szkoly"], "full": ""} for n in range(6)] + [{**vote(9 + n, "ZZZ", f"Nowa droga {n}"), "te": ["drogi"], "full": ""} for n in range(16)]
    t = {"V": V, "R": [{"n": x, "s": x, "k": 0, "ty": "radny", "lata": []} for x in "ABC"], "K": [{"s": "a", "n": "A"}], "S": [{"d": f"2026-01-{n + 1:02}", "rom": str(n)} for n in range(40)]}
    main = {"zdania": [{"tekst": "Popiera nowe drogi.", "dowody": ["F1"]}, {"tekst": "Jest przeciw łączeniu szkół sportowych.", "dowody": ["F1"]}]}
    one = {"zdania": [{"tekst": "Jest przeciw łączeniu szkół i przedszkoli.", "dowody": ["T1"]}]}
    monkeypatch.setattr(osoba, "tells", lambda text, much, every: "przedszkoli" in text)

    class Two:
        def ask_info(self, prompt, schema, *a, **k):
            return one if "Napisz jedno zdanie, najwyżej" in prompt else main
    got, _ = osoba.write(Two(), t, 0, {})
    assert got["o"] == "Jest przeciw łączeniu szkół i przedszkoli. Popiera nowe drogi. Zawsze głosuje tak jak klub." and set(range(6)) <= set(got["v"])


def test_the_texts_about_people_can_be_done_alone_and_go_first(tmp_path, monkeypatch):
    """Owner, 1.1.2027: what is wrongly said of a councillor cannot wait for hours of letters."""
    from tarnow_events.rada import wybrane
    good = {"zdania": [{"tekst": "Wszystkie głosy nad uchwałami są policzone.", "dowody": ["F1"]}, {"tekst": "Policzone są też głosy inne niż większość.", "dowody": ["F2"]}]}
    N = ["2029-2034"]
    monkeypatch.setattr(wtemacie, "write", lambda *a: ("Popiera remonty dróg.", []))  # the topics, written before the whole
    store, ai = away(tmp_path / "a"), Model(said=[good])
    monkeypatch.setattr(wybrane, "letters", lambda *a: pytest.fail("no letter was asked for"))
    assert rada.persons(store, ai, N, early=True) == 0 and not ai.asked  # never written: their votes are read first
    assert wybrane.redo(store, ai, N, "radni", None, "2031-04-01") == {"only": 1, "left": 0}
    asked = len(ai.asked)
    assert len(store.d["osoby"]) == 3 and wybrane.redo(store, ai, N, "radni", None, "2031-04-01")["left"] == 0 and len(ai.asked) == asked  # none waits
    wybrane.redo(store, ai, N, "https://x.pl/jak-kto-glosowal/radni/jan-kowal/", None, "2031-04-01")
    assert len(ai.asked) > asked  # one, though it is fresh
    texts = {k: dict(x) for k, x in store.d["osoby"].items()}
    bad = {"zdania": [{"tekst": "Ta osoba uważa drogi za ważne.", "dowody": ["F1"]}]}
    assert wybrane.redo(store, Model(said=[bad]), N, "jan-kowal", None, "2031-04-01")["left"] == 1 and store.d["osoby"] == texts  # the one it had stays
    assert wybrane.people(store, N, "radni, jan-kowal 611 2031-01-01/droga") == ({"jan-kowal"}, "611 2031-01-01/droga")
    monkeypatch.setattr(osoba, "VERSION", "new")
    assert rada.persons(store, ai, N, early=True) == 0 and all(x["src"].startswith("new ") for x in store.d["osoby"].values())  # a better prompt: before anything else
    source = inspect.getsource(rada.build)
    assert source.index("persons(store, ai, names, early=True)") < source.index("summaries(store, ai, names)")


def test_the_text_is_written_anew_after_each_session_and_else_stays(tmp_path, monkeypatch):
    good = {"zdania": [{"tekst": "Wszystkie głosy nad uchwałami są policzone.", "dowody": ["F1"]}, {"tekst": "Policzone są też głosy inne niż większość.", "dowody": ["F2"]}, {"tekst": "Głos przeciw drodze.", "dowody": ["G1"]}]}
    bad = {"zdania": [{"tekst": "Ta osoba uważa drogi za ważne.", "dowody": ["F1"]}]}
    store, ai = away(tmp_path / "a"), Model(said=[good])
    monkeypatch.setattr(wtemacie, "write", lambda *a: ("Popiera remonty dróg.", []))  # the topics, written before the whole
    assert rada.persons(store, ai, ["2029-2034"]) == 3 and not ai.asked  # not before every category is read
    assert rada.categories(store, ai, ["2029-2034"]) == 0 and rada.persons(store, ai, ["2029-2034"]) == 3 and not store.d["osoby"]  # nor before the topics
    assert rada.in_topics(store, ai, ["2029-2034"]) == 0 and rada.persons(store, ai, ["2029-2034"]) == 0
    r = rada.payload(store, ["2029-2034"])["terms"][0]
    jan = r["R"][1]["o"]
    assert jan["o"].endswith("Głos przeciw drodze.") and [r["V"][n]["nr"] for n in jan["v"]] == ["2030-1/0"] and jan["d"] == "2031-03-10"
    assert "Głos przeciw drodze." in next(x[3] for x in site.pages({"terms": [r]}) if "jan-kowal" in x[0])
    asked = len(ai.asked)
    assert rada.persons(store, ai, ["2029-2034"]) == 0 and len(ai.asked) == asked  # nothing new
    monkeypatch.setattr(rada.http, "get", lambda url: type("R", (), {"json": lambda self: {"terms": [r]}})())
    fresh = away(tmp_path / "b")
    assert rada.categories(fresh, Model(), ["2029-2034"]) == 0 == rada.in_topics(fresh, Model(), ["2029-2034"])
    rada.recover(fresh, "https://example.org/")
    assert rada.persons(fresh, ai, ["2029-2034"]) == 0 and len(ai.asked) == asked and rada.payload(fresh, ["2029-2034"])["terms"][0]["R"][1]["o"] == jan
    t = store.d["terms"]["2029-2034"]
    t["S"].insert(0, {**t["S"][0], "rom": "2031-4", "nr": 4, "d": "2031-04-10", "pub": "2031-04-20", "s": "4-2031"})
    assert rada.categories(store, Model(), ["2029-2034"]) == 0 == rada.in_topics(store, Model(), ["2029-2034"])
    assert rada.persons(store, Model(said=[None]), ["2029-2034"]) > 0  # no answer: asked again the next day
    assert rada.persons(store, Model(said=[bad]), ["2029-2034"]) > 0
    assert rada.payload(store, ["2029-2034"])["terms"][0]["R"][1]["o"] == jan  # the last one stays, with its day
