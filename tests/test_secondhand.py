"""A secondhand source (option secondhand) retells others' announcements: none of its text on our pages, and next
to another source nothing of it but what the others lack. An event only it lists, with no lead from its list, must
not show the page's raw text, its related-article link and source line included."""

from datetime import datetime, timedelta

from tarnow_events.dedup import merge
from tarnow_events.describe import improve_descriptions
from tarnow_events.models import TZ, Event, SourceRef

T = datetime(2026, 12, 15, tzinfo=TZ)
PORTAL = {"portal"}
PAGE = ("We wtorek, 15 grudnia, w Tarnowie odbędzie się trzeci turniej IX edycji Pucharu Tarnowa w koszykówce o Puchar "
        "Prezydenta Tarnowa. Zawody będą kolejnym etapem rywalizacji szkół.\n\nPowiązany artykuł\n\n"
        "[SP nr 18 ponownie wygrała turniej](https://portal.example/20261119894948/sp-nr-18-ponownie-wygrala)\n\n"
        "Przed trzecim turniejem liderem klasyfikacji generalnej jest Szkoła Podstawowa nr 18, która zgromadziła "
        "28 punktów. Zapisy drużyn przyjmuje sekretariat pod numerem 14 688 22 33.\n\nŹródło: miasto.example")


class FakeAI:
    def __init__(self, tmp_path, answer="Trzeci turniej Pucharu Tarnowa w koszykówce, w którym rywalizują szkoły."):
        self.enabled, self.cache_dir, self.answer, self.calls = True, tmp_path, answer, []

    def describe(self, items, short=False):
        self.calls.append(short)
        return {it["id"]: self.answer for it in items} if self.answer else None


def ev(title, src, desc=None, prio=30, place=None, image=None, images=(), all_day=False, start=T):
    e = Event(title=title, start=start, all_day=all_day, town="Tarnów", location_name=place, image=image,
              images=list(images), description=desc, priority=prio,
              source=SourceRef(src, src.upper(), f"https://{src}.pl/{title.replace(' ', '-')}"))
    return e


def portal_only(desc=PAGE, lead=None):
    """The list gave `lead` (none: the extraction left it out), then images.full_text put in the page's `desc`."""
    e = ev("Trzeci turniej Pucharu Tarnowa w koszykówce", "portal", lead, all_day=True)
    e.source = SourceRef("portal", "Portal", "https://portal.example/wydarzenie/trzeci-turniej")
    e = merge([e], PORTAL)
    e.description = desc
    return e


def test_secondhand_source_is_never_the_main_one_and_lends_only_what_is_missing():
    long_text = "Opis z portalu, dużo dłuższy niż organizatora. " * 10
    retold = ev("Kiermasz świąteczny WTZ w Tarnowie - zaproszenie", "portal", long_text, prio=90,
                place="Plac Kazimierza", image="https://portal.example/a.webp", images=["https://portal.example/b.webp"])
    retold.price = "Wstęp wolny"
    fb = ev("Kiermasz", "fb", "Zapraszamy na kiermasz.", prio=20)
    m = merge([retold, fb], PORTAL)
    assert m.source.source_id == "fb" and m.all_sources()[-1].source_id == "portal"
    assert m.title == "Kiermasz"  # only the kind of event, but not the portal's title in its place
    assert m.description == "Zapraszamy na kiermasz."  # not swapped for the longer retelling
    assert m.images == []
    assert (m.location_name, m.price, m.image) == ("Plac Kazimierza", "Wstęp wolny", "https://portal.example/a.webp")
    assert ("portal", "PORTAL", long_text) in m.source_texts  # for the AI
    # The organiser without any text: the event gets none from the portal.
    m2 = merge([ev("Kiermasz WTZ", "portal", long_text), ev("Kiermasz WTZ", "fb", prio=20)], PORTAL)
    assert m2.source.source_id == "fb" and not m2.description
    # Without the flag (before), priority decides.
    assert merge([ev("Kiermasz", "portal", long_text, prio=90), ev("Kiermasz", "fb", prio=20)]).source.source_id \
        == "portal"


def test_only_source_without_a_lead_shows_nothing_until_rewritten(tmp_path):
    waiting = portal_only()
    assert not waiting.source_texts  # the list's extraction gave no lead; images.full_text put in the page's text
    improve_descriptions([waiting], FakeAI(tmp_path, answer=None), T - timedelta(days=1), always=PORTAL,
                         secondhand=PORTAL)
    assert waiting.description is None
    done, ai = portal_only(), FakeAI(tmp_path)
    improve_descriptions([done], ai, T - timedelta(days=1), always=PORTAL, secondhand=PORTAL)
    assert ai.calls == [False]
    assert done.description.startswith("Trzeci turniej Pucharu Tarnowa w koszykówce, w którym")
    assert "portal.example" not in done.description and "Źródło" not in done.description
    # The phone is put back bare, not as the portal's sentence.
    assert done.description.endswith("Kontakt: 14 688 22 33.")
    assert "sekretariat" not in done.description


def test_short_lead_rewritten_too(tmp_path):
    lead = "We wtorek, 15 grudnia, w Tarnowie odbędzie się trzeci turniej IX edycji Pucharu Tarnowa w koszykówce."
    waiting = portal_only(lead, lead)  # the list's lead, no page yet
    improve_descriptions([waiting], FakeAI(tmp_path, answer=None), T - timedelta(days=1), always=PORTAL,
                         secondhand=PORTAL)
    assert waiting.description is None  # a sentence that reads well is still the portal's
    done, ai = portal_only(lead, lead), FakeAI(tmp_path)
    improve_descriptions([done], ai, T - timedelta(days=1), always=PORTAL, secondhand=PORTAL)
    assert len(ai.calls) == 1 and done.description.startswith("Trzeci turniej")


def test_next_to_another_source_its_own_text_meanwhile(tmp_path):
    own = "Kiermasz rękodzieła uczestników warsztatów terapii zajęciowej."

    def event(own_text):
        return merge([ev("Kiermasz WTZ", "fb", own_text, prio=20), ev("Kiermasz WTZ", "portal", PAGE)], PORTAL)
    waiting = event(own)
    improve_descriptions([waiting], FakeAI(tmp_path, answer=None), T - timedelta(days=1), always=PORTAL,
                         secondhand=PORTAL)
    assert waiting.description == own
    bare = event(None)
    improve_descriptions([bare], FakeAI(tmp_path, answer=None), T - timedelta(days=1), always=PORTAL, secondhand=PORTAL)
    assert not bare.description
    done, ai = event(None), FakeAI(tmp_path)
    improve_descriptions([done], ai, T - timedelta(days=1), always=PORTAL, secondhand=PORTAL)
    assert len(ai.calls) == 1 and done.description.startswith("Trzeci turniej")


def test_on_its_own_day_the_cached_rewrite_stays_and_nothing_is_asked(tmp_path):
    ai = FakeAI(tmp_path)
    improve_descriptions([portal_only()], ai, T - timedelta(days=1), always=PORTAL, secondhand=PORTAL)
    today, ai2 = portal_only(), FakeAI(tmp_path)
    improve_descriptions([today], ai2, T + timedelta(hours=10), always=PORTAL, secondhand=PORTAL)
    assert not ai2.calls and today.description.startswith("Trzeci turniej Pucharu")  # cached: nothing asked
    # Not rewritten before its day: an all-day event is on all day (Event.over_at), so it is asked on its day
    # (20.12.2026; before, it counted as over from midnight), and not the day after, nor shown raw meanwhile.
    fresh, ai3 = portal_only(PAGE + " Wstęp wolny."), FakeAI(tmp_path)
    improve_descriptions([fresh], ai3, T + timedelta(hours=10), always=PORTAL, secondhand=PORTAL)
    assert ai3.calls
    later, ai4 = portal_only(PAGE + " Wstęp wolny, zapraszamy."), FakeAI(tmp_path)
    improve_descriptions([later], ai4, T + timedelta(days=1, hours=10), always=PORTAL, secondhand=PORTAL)
    assert not ai4.calls and later.description is None


def test_priority_is_not_published():
    from tarnow_events import archive
    e = ev("Kiermasz", "portal", prio=30)
    d = archive.dump(e)
    assert "priority" not in d and archive.restore(d).priority == 50
