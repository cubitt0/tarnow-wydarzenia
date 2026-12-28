"""Public tenders and investors' websites on /co-tu-powstaje/ (27.12.2026)."""
from datetime import date

import pytest

from tarnow_events import powstaje as P
from tarnow_events import przetargi as T
from tarnow_events import strony as W

TODAY = date(2026, 12, 27)


def notice(kind, day, tid="t1", obj="Budowa hali sportowej przy ul. Lipowej", body="", **kw):
    return {"noticeType": kind, "publicationDate": day + "T10:00:00Z", "tenderId": tid, "objectId": f"{kind}-{day}", "organizationName": "Szkoła Jazdy Miejska w Tarnowie",
            "orderObject": obj, "cpvCode": "45000000-7 (Roboty budowlane)", "htmlBody": f"<style>p{{}}</style><p>{body}</p>", **kw}


RESULT = ("6.1.) Liczba otrzymanych ofert lub wniosków: 10 1.5.10.) Adres strony internetowej zamawiającego: www.szkola.pl 1.6.) x 8.1.) Data zawarcia umowy: 2025-03-24 8.2.) Wartość umowy/umowy ramowej: 9772669,14 PLN 8.3.) Okres realizacji zamówienia albo umowy ramowej: 9 miesiące")
DONE = ("4.1.) Data zawarcia umowy: 2025-03-24 4.3.1.) Nazwa (firma) wykonawcy: BUDEX Sp. z o.o. 4.3.2.) NIP 4.4.) Wartość umowy: 100,00 PLN 5.1.) Czy umowa została wykonana: Tak "
        "5.2.) Termin wykonania umowy: 2025-12-22 5.5.) Łączna wartość wynagrodzenia: 120,50 PLN")


def tenders(*notices):
    out = {}
    for n in notices:
        c = T.compact(n)
        out.setdefault(c["t"], []).append(c)
    return out


def test_a_notice_is_read_by_its_numbered_fields():
    c = T.compact(notice("TenderResultNotice", "2025-03-31", body=RESULT, procedureResult="zawarcieUmowy", contractors=[{"contractorName": 'Zakład "EKO-REM-BUD" Jan Kowal'}]))
    assert (c["sign"], c["val"], c["term"], c["offers"], c["who"], c["web"]) == ("2025-03-24", 9772669.14, "9 miesiące", 10, "EKO-REM-BUD", "www.szkola.pl")
    c = T.compact(notice("ContractPerformingNotice", "2026-01-19", body=DONE))
    assert (c["done"], c["paid"], c["who"]) == ("2025-12-22", 120.5, "BUDEX Sp. z o.o.")
    assert T.compact(notice("AgreementUpdateNotice", "2026-01-19")) is None
    assert T.compact({**notice("ContractNotice", "2026-01-19"), "cpvCode": "33100000-1 (Urządzenia medyczne)"}) is None


@pytest.mark.parametrize("name,shown", [
    ("GRUPA GRAND Sp. z o.o.", "GRUPA GRAND Sp. z o.o."), ("Firma Budowlana Jan Nowak", "firma prywatna"), ("VIATAR Adam Nowak, Jan Kowal Spółka Cywilna", "VIATAR"),
    ("Usługi Budowlane NOWICKI", "firma prywatna"), ("VANGA ARTUR NOWAK", "firma prywatna"), ("P.H.U. ANDRZEJ NOWAK Usługi", "firma prywatna"), ("PPHU Jan Kowal", "firma prywatna")])
def test_a_persons_name_is_never_shown(name, shown):
    assert T.maker(name) == shown


@pytest.mark.parametrize("a,b,same", [("SPECJALISTYCZNY SZPITAL IM.EDWARDA SZCZEKLIKA", "Specjalistyczny Szpital im. E. Szczeklika w Tarnowie", True),
                                     ("GMINA MIASTA TARNOWA", "Gmina Tarnów", False), ("MUZEUM ZIEMI TARNOWSKIEJ", "Muzeum Ziemi Tarnowskiej", True), ("ELPLC S.A.", "Muzeum Ziemi Tarnowskiej", False)])
def test_the_same_body(a, b, same):
    assert T.same_body(a, b) is same


def test_three_tenders_and_no_contractor():
    """The museum: the works were announced three times, nobody signed, and an old article spoke of a building site."""
    t = tenders(notice("ContractNotice", "2026-05-29", "a"), notice("ContractNotice", "2026-10-02", "b"), notice("ContractNotice", "2026-10-30", "c"))
    s = T.summary(t, dict.fromkeys("abc", "budowa"), TODAY, "2025-06-13")
    assert s["b"]["s"] == "przetarg" and s["b"]["d"] == "2026-10-30" and s["off"] == 2
    old = {"s": "budowa", "d": "2025-02-04", "u": "https://rdn.pl/1", "n": "RDN"}
    assert P.with_tender(old, s)["s"] == "przetarg"
    assert P.with_tender({**old, "d": "2027-03-01"}, s)["s"] == "budowa"  # an article after the tender knows more
    assert T.summary(t, dict.fromkeys("abc", "budowa"), date(2027, 6, 1))["b"]["s"] == "cisza"


def test_a_contract_carried_out_is_a_finished_building():
    t = tenders(notice("TenderResultNotice", "2025-03-31", body=RESULT, procedureResult="zawarcieUmowy", contractors=[{"contractorName": "BUDEX Sp. z o.o."}]))
    s = T.summary(t, {"t1": "budowa"}, TODAY)
    assert (s["b"]["s"], s["b"]["due"]) == ("umowa", "2025-12-24")
    assert P.with_tender({}, s) == {"s": "umowa", "d": "2025-03-24", "u": T.PAGE.format(s["b"]["id"]), "n": "Biuletyn Zamówień Publicznych"}
    t["t1"].append(T.compact(notice("ContractPerformingNotice", "2026-01-19", body=DONE)))
    s = T.summary(t, {"t1": "budowa"}, TODAY, "2025-01-01")
    assert P.with_tender({"s": "budowa", "d": "2026-02-01"}, s)["s"] == "gotowe"
    assert T.summary(t, {"t1": "budowa"}, TODAY, "2026-06-01") == {}  # done before the permit: another building's
    assert T.summary(t, {"t1": ""}, TODAY) == {}


def test_the_ai_judges_a_tender_once_and_only_the_likely_ones():
    t = tenders(notice("ContractNotice", "2026-05-29", "a"), notice("ContractNotice", "2026-05-30", "b", obj="Remont dachu"), notice("ContractNotice", "2026-05-31", "c"))
    asked = []

    class Ai:
        def info_budget_left(self):
            return True

        def ask_info(self, prompt, schema):
            asked.append(prompt)
            return {"items": [{"nr": 0, "o_tym": True, "rola": "budowa"}, {"nr": 9, "o_tym": True, "rola": "budowa"}]}
    place = {"title": "Hala sportowa przy Lipowej", "of": "BUDOWA HALI SPORTOWEJ", "inw": "Szkoła", "ul": "Lipowa", "d": "2026-01-01"}
    assert T.chosen(place, t, Ai(), {"a": ""}) == {"a": "", "c": "budowa"}
    assert len(asked) == 1 and "Remont dachu" not in asked[0]
    T.chosen(place, t, Ai(), {"a": "", "c": "budowa"})
    assert len(asked) == 1


def test_closed_windows_are_read_once(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(T, "PAUSE", 0)
    monkeypatch.setattr(T.Bulletin, "_ask", lambda self, k, a, b: calls.append((k, a)) or [])
    b = T.Bulletin(tmp_path / "p.json", TODAY)
    assert b.read() and len(calls) == sum(len(T.windows(k, TODAY)) for k in T.MONTHS)
    calls.clear()
    assert T.Bulletin(tmp_path / "p.json", TODAY).read() and not calls
    T.Bulletin(tmp_path / "p.json", date(2026, 12, 28)).read()
    assert {a for _, a in calls} == {"2026-10-01", "2026-12-01"}  # the current ones


def test_the_service_down_keeps_what_was_read(tmp_path, monkeypatch):
    monkeypatch.setattr(T, "PAUSE", 0)
    monkeypatch.setattr(T.Bulletin, "_ask", lambda self, k, a, b: 1 / 0)
    b = T.Bulletin(tmp_path / "p.json", TODAY)
    b.state["notices"] = [T.compact(notice("ContractNotice", "2026-05-29"))]
    assert not b.read() and len(T.Bulletin(tmp_path / "p.json", TODAY).state["notices"]) == 1


@pytest.mark.parametrize("quote,body,state,want", [
    ("Trwają przygotowania do remontu muzeum", "Zamek w Dębnie. Trwają przygotowania do remontu muzeum.", "budowa", ""),
    ("Ekipy wylewają fundamenty nowej hali", "Ekipy wylewają fundamenty nowej hali przy Lipowej.", "budowa", "budowa"),
    ("Ekipy wylewają fundamenty nowego skrzydła", "Zamek w Dębnie. Ekipy wylewają fundamenty nowego skrzydła.", "budowa", ""),
    ("Prace jeszcze nie ruszyły, trwa przetarg", "Lipowa. Prace jeszcze nie ruszyły, trwa przetarg.", "przed", "przed")])
def test_under_construction_only_when_the_sentence_says_so_about_this_building(quote, body, state, want):
    assert P.proven(state, quote, "Tytuł", body, T.stems("hala przy Lipowej, muzeum") - T.GENERIC) == want


@pytest.mark.parametrize("name,text,sure", [
    ("ARLEN S.A.", "Kontakt: Arlen S.A., Warszawa", 2), ("DINO POLSKA S.A.", "Kochamy zwierzęta. Smycze i obroże Dino", 0), ("MC DONALD'S POLSKA SPÓŁKA Z O.O.", "Administratorem jest McDonald's Polska Sp. z o.o.", 2),
    ("F.P.U.H. TAR-STAL J.J. KAWA SP. J.", "Tar-Stal, konstrukcje stalowe, 33-100 Tarnów", 1), ("F.P.U.H. TAR-STAL J.J. KAWA SP. J.", 'F.P.U.H "TAR-STAL" J. i J. KAWA Spółka Jawna, Sieradza', 2), ("GEMINI PARK TARNÓW SP. Z O.O.", "Gemini, apteka internetowa", 0),
    ("Rozkwit Sp. z o.o.", "Rozkwit, kwiaciarnia w Opolu", 0), ("AKADEMIA TARNOWSKA", "Akademia sportu Tarnów", 0)])
def test_whose_site_it_is(name, text, sure):
    assert W.is_theirs(name, text) == sure


def test_guesses_never_try_a_common_word_alone():
    assert "tarnowskie.pl" not in W.guesses("TARNOWSKIE PRZEDSZKOLE MONTESSORI SPÓŁKA Z O.O.") and "mrozna.pl" not in W.guesses("Mroźna Sp. z o.o.")
    assert "tarstal.pl" in W.guesses("F.P.U.H. TAR-STAL J.J. KAWA SP. J.") and "geminipark.pl" in W.guesses("GEMINI PARK TARNÓW SP. Z O.O.")


def test_facts_stand_only_in_the_sites_own_words():
    page = "Arche Młyn Szancera w Tarnowie. W hotelu powstanie 170 pokoi i restauracja. Otwarcie planowane jest w 2027 roku. Budynek ma 12 500 m² powierzchni. Basen miejski jest w pobliżu."
    ans = {"nazwa": "Arche Młyn Szancera", "powierzchnia_cytat": "Budynek ma 12 500 m² powierzchni.", "otwarcie_cytat": "Otwarcie planowane jest w 2027 roku.", "gotowe_cytat": "",
           "liczby": [{"co": "pokoje", "ile": 170, "cytat": "W hotelu powstanie 170 pokoi i restauracja"}, {"co": "parking", "ile": 300, "cytat": "300 miejsc parkingowych"}],
           "cechy": [{"co": "restauracja", "cytat": "W hotelu powstanie 170 pokoi i restauracja"}, {"co": "basen", "cytat": "Basen miejski jest w pobliżu."}]}
    assert W.check(ans, [("https://arche.pl/x", page)], TODAY) == {"f": [["powierzchnia", "12 500 m²"], ["pokoje", "170"]], "n": "Arche Młyn Szancera", "plan": "2027", "h": ["restauracja"]}


@pytest.mark.parametrize("quote,html,day", [
    ("26 października 2026 r. odbyło się uroczyste otwarcie zakładu", "", "2026-10-26"), ("Uroczyste otwarcie zakładu", '"datePublished":"2026-11-04T10:00"', "2026-11-04"),
    ("12 maja 2019 r. otwarto zakład", '"datePublished":"2026-11-04"', ""), ("Zakład działa", "", "")])
def test_finished_needs_a_day_after_the_permit(quote, html, day):
    assert W.opened(quote, html, "2026-01-19") == day


def test_an_opening_of_another_kind_of_building_is_not_this_ones():
    rec = {"title": "Biura Arlen przy Kochanowskiego", "of": "PRZEBUDOWA BUDYNKU NA CELE USŁUGOWE - BIURA", "inw": "ARLEN S.A.", "ul": "Kochanowskiego"}
    assert not W.same_kind(rec, "Odbyło się otwarcie rozbudowanego zakładu Arlen-Tec przy ul. Kochanowskiego w Tarnowie")
    assert W.same_kind(rec, "Otwarto nowe biura Arlen przy ul. Kochanowskiego")


def test_a_sites_own_icon_is_fetched_kept_and_served(tmp_path, monkeypatch):
    import io
    import json

    from PIL import Image
    im = Image.new("RGBA", (180, 180), "red")
    im.paste("white", (40, 40, 90, 90))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    asked = []
    monkeypatch.setattr(W, "_open", lambda u: ("https://www.budex.pl/", "", "<link rel='shortcut icon' href='/f.svg'><link rel=\"apple-touch-icon\" sizes=\"180x180\" href=\"/a.png\">"))
    monkeypatch.setattr(W.inwestor, "read", lambda u: asked.append(u) or (u, buf.getvalue(), ""))
    png = W.icon("https://www.budex.pl/tarnow/")
    assert asked == ["https://www.budex.pl/a.png"] and Image.open(io.BytesIO(png)).size == (96, 96)
    assert W.small_png(b"<html>") is None and W.small_png(b"") is None
    kept = tmp_path / "kept"
    kept.mkdir()
    (kept / "budex.pl.png").write_bytes(png)
    from datetime import datetime
    data = P.load(tmp_path / "cache", datetime(2026, 12, 27))
    data["items"][0]["site"], data["items"][1]["site"] = "https://www.budex.pl/", "https://bez-ikony.pl/"
    P.write_pages(tmp_path / "out", "https://x.pl", data, kept)
    assert (tmp_path / "out/ikony/budex.pl.png").exists()
    assert json.loads((tmp_path / "out/co-tu-powstaje/dane.json").read_text())["icons"] == ["budex.pl"]
