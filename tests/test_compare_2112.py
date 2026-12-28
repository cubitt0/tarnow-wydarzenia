"""The build against the live site (compare.py, 21.12.2026): what upcoming events lost, and when it holds the deploy."""

from datetime import datetime

from tarnow_events.compare import compare, over_at, summary
from tarnow_events.models import TZ

NOW = datetime(2026, 12, 21, 12, tzinfo=TZ)


def ev(uid, title, start, url, src="s", desc="Opis wydarzenia.", end=None, all_day=False, image="i.jpg", images=(),
       cats=("koncerty",)):
    return {"uid": uid, "title": title, "start": start, "end": end, "all_day": all_day, "description": desc,
            "sources": [{"source_id": src, "url": url}], "image": image, "images": list(images),
            "categories": list(cats), "in_main": True}


def test_an_all_day_event_is_on_until_the_midnight_after_its_last_day():
    assert over_at(ev("a", "Jarmark", "2026-12-19T00:00:00+01:00", "u", end="2026-12-21T00:00:00+01:00",
                      all_day=True)) == datetime(2026, 12, 22, tzinfo=TZ)


def test_matched_by_uid_link_or_title_and_day():
    old = [ev("1", "Koncert", "2026-12-28T18:00:00+01:00", "https://a.pl/k"),
           ev("2", "Wystawa", "2026-12-22T00:00:00+01:00", "https://b.pl/w", all_day=True),  # re-dated, new uid
           ev("3", "Spektakl", "2026-12-29T19:00:00+01:00", "https://c.pl/s"),  # new uid, other link
           ev("4", "Kurs", "2027-01-09T09:00:00+01:00", "https://d.pl/k", src="osk"),  # gone
           ev("5", "Było", "2026-12-01T18:00:00+01:00", "https://e.pl/b")]  # over: never counted
    new = [ev("1", "Koncert", "2026-12-28T19:00:00+01:00", "https://a.pl/k", desc="Krótko."),
           ev("9", "Wystawa", "2026-11-23T00:00:00+01:00", "https://b.pl/w", all_day=True),
           ev("8", "Spektakl", "2026-12-29T19:00:00+01:00", "https://c.pl/s2", image=None)]
    old[0]["description"] = "Długi opis koncertu. " * 30
    d = compare(old, new, NOW)
    assert d["upcoming_before"] == 4 and [x["title"] for x in d["lost"]] == ["Kurs"]
    assert {x["title"] for x in d["moved"]} == {"Koncert", "Wystawa"}
    assert [x["title"] for x in d["shorter"]] == ["Koncert"] and [x["title"] for x in d["fewer_pictures"]] == ["Spektakl"]
    assert d["held"] == []  # one lost of four: under the minimum


def test_too_many_lost_or_a_source_emptied_holds_the_deploy():
    old = [ev(str(i), f"Wydarzenie {i}", "2026-12-28T18:00:00+01:00", f"https://a.pl/{i}", src="kino") for i in range(40)]
    d = compare(old, old[:15], NOW)
    assert any("25 of 40" in h for h in d["held"]) and any(h.startswith("kino: 40 -> 15") for h in d["held"])
    assert any(line.startswith("HELD:") for line in summary(d))
    assert compare(old, old, NOW)["held"] == []


def test_the_exported_snapshot_has_nothing_private(tmp_path):
    from tarnow_events import snapshot
    from tarnow_events.models import Event, SourceRef
    public = Event(title="Koncert", start=NOW, source=SourceRef("s", "S", "https://a.pl/k"), image="https://a.pl/p.jpg",
                   images=["https://drive.google.com/uc?id=x", "https://a.pl/q.jpg"])
    own = Event(title="Nasze", start=NOW, source=SourceRef("redakcja", "R", "https://x.pl/"), priority=100,
                image="https://drive.google.com/uc?id=y")
    snapshot.save_final(tmp_path, [public, own], {}, {})
    snapshot.save_sources(tmp_path, {"s": [public], "redakcja": [own]}, {}, {})
    snapshot.export_public(tmp_path, tmp_path / "out")
    final = snapshot._read(tmp_path / "out" / snapshot.FINAL)
    assert [e["title"] for e in final["events"]] == ["Koncert"] and final["events"][0]["images"] == ["https://a.pl/q.jpg"]
    sources = snapshot._read(tmp_path / "out" / snapshot.SOURCES)
    assert "drive.google.com" not in str(sources) and "Nasze" not in str(sources)


def test_a_ticket_shop_s_poster_is_not_an_extra_picture():
    """Reported 21.12.2026: ten pictures of one concert, mostly ticket shops' crops of the organiser's poster."""
    from tarnow_events.dedup import merge
    from tarnow_events.models import Event, SourceRef
    start = datetime(2027, 1, 3, 18, tzinfo=TZ)

    def e(sid, img, prio, images=()):
        return Event(title="GOLEC uORKIESTRA Koncert kolęd", start=start, source=SourceRef(sid, sid, f"https://{sid}.pl/x"),
                     image=img, images=list(images), priority=prio)
    arena = e("arena", "https://arena.pl/plakat.jpg", 70)
    city = e("miasto", "https://miasto.pl/golec.jpg", 60, images=["https://miasto.pl/program.jpg"])
    shop = e("kupbilecik", "https://kupbilecik.pl/golec-1200x630.jpg", 40)
    portal = e("portal", "https://portal.pl/golec-cover.jpg", 30, images=["https://portal.pl/sklad.jpg"])
    out = merge([arena, city, shop, portal], resellers={"kupbilecik", "portal"})
    assert out.image == "https://arena.pl/plakat.jpg"
    assert out.images == ["https://miasto.pl/golec.jpg", "https://miasto.pl/program.jpg", "https://portal.pl/sklad.jpg"]
    alone = merge([e("kupbilecik", "https://kupbilecik.pl/a.jpg", 40), e("portal", None, 30)], resellers={"kupbilecik", "portal"})
    assert alone.image == "https://kupbilecik.pl/a.jpg"  # with nothing else, a shop's poster is the event's


def test_a_multi_day_fair_given_an_hour_keeps_its_last_day():
    """Review 21.12.2026: 18-20.12 all day + a timed 18.12 15:00 became 18.12 15:00 -> 20.12 00:00."""
    from tarnow_events.dedup import merge
    from tarnow_events.models import Event, SourceRef
    fair = Event(title="Kiermasz świąteczny na rynku", start=datetime(2026, 12, 18, tzinfo=TZ),
                 end=datetime(2026, 12, 20, tzinfo=TZ), all_day=True, source=SourceRef("a", "A", "https://a.pl/k"), priority=60)
    timed = Event(title="Kiermasz świąteczny na rynku", start=datetime(2026, 12, 18, 15, tzinfo=TZ),
                  source=SourceRef("b", "B", "https://b.pl/k"), priority=40)
    out = merge([fair, timed])
    assert (out.start.hour, out.all_day, out.end) == (15, False, datetime(2026, 12, 21, tzinfo=TZ))
    one = Event(title="Opłatek", start=datetime(2026, 12, 20, tzinfo=TZ), all_day=True,
                source=SourceRef("a", "A", "https://a.pl/o"), priority=60)
    hours = Event(title="Opłatek", start=datetime(2026, 12, 20, 11, 30, tzinfo=TZ), end=datetime(2026, 12, 20, 14, tzinfo=TZ),
                  source=SourceRef("b", "B", "https://b.pl/o"), priority=40)
    out = merge([one, hours])
    assert (out.start.hour, out.end) == (11, datetime(2026, 12, 20, 14, tzinfo=TZ))  # the timed source's own end


def test_an_answer_under_an_earlier_prompt_keyed_with_the_facts_is_found(tmp_path):
    """Review 21.12.2026: keys have carried the event's facts since 17.12, the lookup of earlier prompts' did not."""
    import json as _json
    from tarnow_events import describe
    from tarnow_events.models import Event, SourceRef
    e = Event(title="Koncert kolęd", start=datetime(2027, 1, 3, 18, tzinfo=TZ), location_name="Bazylika", town="Tarnów",
              source=SourceRef("s", "Parafia", "https://p.pl/k"))
    text = "Zapraszamy na koncert kolęd w wykonaniu chóru parafialnego. " * 12
    e.description, e.source_texts = text, [("s", "Parafia", text)]
    texts = describe.distinct_texts(e)
    old = describe._key(e, texts, describe.DESC_VERSIONS_BEFORE[0], describe._facts(e))
    (tmp_path / "descriptions.json").write_text(_json.dumps({old: {"d": "Opis z wcześniejszego promptu, dość długi. " * 5,
                                                                    "t": 9e12, "m": "w"}}))

    class AI:
        enabled, cache_dir, desc_models = False, tmp_path, ["w"]

    describe.improve_descriptions([e], AI(), datetime(2026, 12, 21, tzinfo=TZ))
    assert e.description.startswith("Opis z wcześniejszego promptu")


def test_a_page_that_cannot_be_read_keeps_its_own_picture(tmp_path, monkeypatch):
    """21.12.2026: honorata.pl timed out and its five courses lost their photos (kept in "i2", the site's logo in "i")."""
    import json as _json
    import time as _time
    from tarnow_events import images
    from tarnow_events.models import Event, SourceRef
    page = "https://honorata.pl/grupowe-kursy-tanca-tarnow.html"
    (tmp_path / "images.json").write_text(_json.dumps({page: {"i": "https://honorata.pl/og-honorata.jpg",
        "i2": "https://honorata.pl/kurs.jpg", "t": 0, "k": [], "pv": 99, "pl": 99, "hv": 99, "h": [], "x": []}}))

    def fail(url, **kw):
        raise ConnectionError("timed out")
    monkeypatch.setattr(images.http, "get", fail)
    monkeypatch.setattr(images.http, "gone", lambda url: False)
    ev = Event(title="Kurs tańca", start=datetime(2027, 1, 7, 19, tzinfo=TZ), source=SourceRef("honorata", "H", page))
    ev.tickets = "https://x.pl/t"
    images.enrich_images([ev], tmp_path, set())
    assert "i2" in _json.loads((tmp_path / "images.json").read_text())[page]


def test_a_link_to_a_script_filled_list_item_becomes_the_item_s_page():
    from types import SimpleNamespace
    from tarnow_events.config import SourceConfig
    from tarnow_events.sources.base import Source
    cfg = SourceConfig(id="p", name="P", type="html_ai", url="https://penderecki-center.pl/bilety",
                       options={"link_rewrite": [[r"/news#(\d+)$", r"/news/\1"]]})
    ev = Source(cfg, SimpleNamespace()).make_event(title="Obietnica ogrodu", start="2026-11-22T16:00",
                                                   url="https://penderecki-center.pl/news#119860")
    assert ev.source.url == "https://penderecki-center.pl/news/119860"


def test_a_popup_fragment_s_pictures_and_heading():
    """21.12.2026: penderecki-center.pl/news/ID is the bare content of a popup: no <html>, <title> or <article>."""
    from tarnow_events.images import article_pictures, page_hints, page_image
    html = ("<div id=\"szablon\" class=\"news\"><div class=\"main-news-img\"><img alt=\"grafika ozdobna\" "
            "src='https://penderecki-center.pl/uploads/ogrody-sociale-TV.jpg'/></div><h2>KOSMOGONIA 2026: OBIETNICA OGRODU</h2>"
            "<p>Wernisaż wystawy czasowej malarstwa Doroty Berger w niedzielę 22 listopada o 16:00.</p>"
            "<h2>DOROTA BERGER</h2><img src=\"https://penderecki-center.pl/uploads/DB.jpg\" alt=\"Zdjęcie\"/></div>")
    url = "https://penderecki-center.pl/news/119860"
    assert page_image(html, url) == "https://penderecki-center.pl/uploads/ogrody-sociale-TV.jpg"
    assert article_pictures(html, url)[1] == "https://penderecki-center.pl/uploads/DB.jpg"
    assert page_hints(html)["n"] == "KOSMOGONIA 2026: OBIETNICA OGRODU"
