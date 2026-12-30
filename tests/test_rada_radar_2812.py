"""/jak-kto-glosowal/: long papers read in parts, the year in a member's votes, the radar's questions. Every name is made up."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tarnow_events import rada
from tarnow_events.rada import lata, opis, radar, tematy, uchwaly


class Model:
    """Answers as the open model does, and never gets more than it takes."""

    def __init__(self, year=None):
        self.asked, self.year = [], year

    def info_budget_left(self):
        return True

    def ask_info(self, prompt, schema):
        assert opis.tokens(prompt) <= opis.ROOM * 1.05
        self.asked.append(prompt)
        if "fakty" in schema["properties"]:
            return {"fakty": ["Droga kosztuje 77 zł."], "kwoty": []}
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
    assert out is None and any("2 of 5 on drogi" in g for g in gone)
    same = [vote(n, "ZZZZZZZ", "Droga") for n in range(3)]
    assert lata.checked({**ANSWER, "odrzuca": [], "wazne": []}, same, 0, True, "")[0] is None  # all alike: says nothing of one person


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
    assert "zm" in said[1] and "zm" not in said[0]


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
    assert fresh.d["lata"] == store.d["lata"] and fresh.d["lata"]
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
