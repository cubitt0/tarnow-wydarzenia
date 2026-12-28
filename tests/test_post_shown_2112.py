"""Pupil Osiedlowy's Christmas contest (21.12.2026): the post had paragraphs, four numbered steps, a prize list and
emoji, the page showed the reading AI's summary of it in one flat paragraph while the description waited (the day's
allowance was used up). The event now waits with the post itself, tidied; a post several events come from does not."""
from datetime import datetime

from tarnow_events.describe import clean, improve_descriptions
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.sources.facebook_posts import post_texts

NOW = datetime(2026, 12, 21, 12, tzinfo=TZ)
POST = ("Świąteczny konkurs w Pupilu🎄🎁🐶🐱\n\nKochani, czas na odrobinę świątecznej zabawy ❤️\n\n"
        "Do wygrania aż DWA BOXY NIESPODZIANKI - jeden dla psiaka 🐶 i jeden dla kociaka 🐱\n\n"
        "Co trzeba zrobić, żeby wziąć udział?\n\n🎄 1. Udostępnij publicznie ten post na Facebooku\n\n"
        "🎄 2. Oznacz w komentarzu 3 znajomych\n\n📅 Konkurs trwa od 30.11.2026 do 21.12.2026\n\n🎁 Do wygrania:\n\n"
        "* 1 box niespodzianka dla psiaka 🐶\n\n* 1 box niespodzianka dla kociaka 🐱\n\n"
        "Do dzieła i powodzenia! 🍀🎄\n\n#PupilOsiedlowy #Konkurs #Tarnów #ŚwiętaZPupilem")
SUMMARY = ("Świąteczny konkurs w Pupilu! Do wygrania dwa boxy niespodzianki. Co trzeba zrobić: 1. Udostępnić "
           "publicznie post na Facebooku. 2. Oznaczyć w komentarzu 3 znajomych.")


class NoAnswer:  # the day's description allowance used up
    enabled = True

    def __init__(self, tmp_path):
        self.cache_dir = tmp_path

    def describe(self, items, short=False):
        return None


def _event(title="Konkurs: Box niespodzianka", summary=SUMMARY, post=POST):
    e = Event(title=title, start=datetime(2026, 11, 30, tzinfo=TZ), end=datetime(2026, 12, 21, tzinfo=TZ),
              all_day=True, town="Tarnów", description=summary,
              source=SourceRef("fb-konkursy", "Facebook - konkursy", "https://www.facebook.com/permalink.php?id=1"))
    e.source_texts = post_texts(post, summary, "fb-konkursy", "Facebook - konkursy")
    return e


def test_a_post_waits_tidied_not_as_its_summary(tmp_path):
    e = _event()
    improve_descriptions([e], NoAnswer(tmp_path), NOW)
    assert e.description == clean(POST, 3)
    assert "\n\n1. Udostępnij publicznie ten post" in e.description  # its steps, each its own paragraph
    assert "- 1 box niespodzianka dla psiaka" in e.description  # its prize list
    assert e.description.startswith("Świąteczny konkurs w Pupilu🎄🎁🐶\n\n")  # a few of its emoji, no more
    assert e.description.endswith("\n\n#PupilOsiedlowy #Konkurs #Tarnów #ŚwiętaZPupilem")  # a row of tags, no heading


def test_a_post_of_several_events_keeps_each_ones_summary(tmp_path):
    first = _event("Zajęcia A", "Zajęcia A dla dzieci w poniedziałki, zapisy w komentarzu pod postem.")
    second = _event("Zajęcia B", "Zajęcia B dla dorosłych we wtorki, zapisy w komentarzu pod postem.")
    improve_descriptions([first, second], NoAnswer(tmp_path), NOW)
    assert first.description.startswith("Zajęcia A") and second.description.startswith("Zajęcia B")


def test_a_post_about_other_things_or_saying_less_keeps_the_summary(tmp_path):
    roundup = ("🎄 Choinka w Tarnowie – gdzie kupić i za ile?\n\n🌲 Najtaniej u leśników – świerk kosztuje "
               "orientacyjnie 40–60 zł, jodła 90–100 zł. Choinki sprzedają nadleśnictwa Dąbrowa Tarnowska (szkółka w "
               "Wierzchosławicach) i Brzesko, zwykle przez kilka dni przed świętami. Przed wyjazdem lepiej zadzwonić "
               "i zapytać o dni i godziny.\n\n"
               "🩸 16 grudnia, 7:15–12:30 – akcja „Choinka dla Życia”. Kto odda krew w RCKiK w Tarnowie, dostanie od "
               "Nadleśnictwa Gromnik choinkę, stroik albo jemiołę.\n\n🧺 Na Kapłanówce przy ul. Giełdowej w grudniu są "
               "choinki, stroiki i ozdoby.\n\n#Tarnów #choinka #święta")
    drive = "Akcja krwiodawstwa w RCKiK w Tarnowie. Każdy, kto odda krew, otrzyma od Nadleśnictwa Gromnik choinkę."
    blood = _event("Akcja Choinka dla Życia", drive, roundup)
    short = ("Rodzinne warsztaty tworzenia wieńca świątecznego. W cenie warsztatów uczestnicy zyskują także godzinę w "
             "bawialni gratis. Prowadzenie: Czubki na Naturę. Obowiązują zapisy.")
    wreath = _event("Rodzinne warsztaty Wieniec świąteczny", short, "Piękna, pachnąca i własnoręcznie wykonana ozdoba "
                    "na święta - w LOLO załatwicie to już w sobotę. A do tego godzina w bawialni gratis! Zapisy trwają <3")
    improve_descriptions([blood, wreath], NoAnswer(tmp_path), NOW)
    assert blood.description == drive  # the post is about Christmas trees: one line of it is the blood drive
    assert wreath.description == short  # the summary read the poster too: more than the post's two lines


def test_a_hashtag_line_is_no_heading_a_heading_stays():
    assert clean("Zapraszamy na koncert kolęd w sobotę wieczorem.\n\n#Kolędy #Tarnów") == \
        "Zapraszamy na koncert kolęd w sobotę wieczorem.\n\n#Kolędy #Tarnów"
    assert clean("# Program\n\nKoncert kolęd w sobotę wieczorem, wstęp wolny dla wszystkich.").startswith(
        "### Program\n\n")
