"""What the proxy's copies of Facebook pages hold beyond the page's data, and which pages are asked for (28.12.2026)."""

import pytest

from tarnow_events import fbpages, http
from tarnow_events.sources.facebook import parse_page_listing
from tarnow_events.sources.facebook_posts import parse_wall, wall_key, wall_url
from test_facebook_pages import CARD
from test_facebook_posts import DAY, NOW, story, wall
from test_proxy_bundle import SOURCE, bundle, bundled, day, wanted  # noqa: F401 - bundled is a fixture


def shown(eid, when, title, place="Wałowa 29, 33-100 Tarnów, Poland<span>&nbsp;</span><span> · </span>Tarnów"):
    return (f'<div><a aria-hidden="true" href="https://www.facebook.com/events/{eid}/"><img alt="" src="https://scontent.xx.fbcdn.net/v/{eid}.jpg?a=1&amp;b=2">'
            f'</a><div><span><span>{when}</span></span></div><a href="https://www.facebook.com/events/{eid}/" role="link"><span>{title}</span></a>'
            f'<div>{place}</div>Wydarzenie <a href="https://www.facebook.com/klub" role="link">Klub &amp; Gry</a></div>'
            '<div aria-label="Zainteresowany(a)" role="button">Zainteresowany(a)</div>')


def test_cards_the_page_only_shows_are_read_too():
    notice = '<a href="/events/99999999/?notif_id=1"><span>Nieprzeczytane</span> Ktoś zaprasza na wydarzenie</a>'
    html = (notice + shown("2602444163551539", "Pt, 11 gru o 19:30", "Inaczej zapisany tytuł")
            + shown("30000001", "Czw, 7 sty 2027 o 17:00", "Liga &quot;Constructed&quot;")
            + shown("30000002", "Nie, 7 lut 2027 o 19:00", "Bez miejsca", place="")
            + f"<script>{CARD}</script>")
    cards = parse_page_listing(html)
    assert [c["id"] for c in cards] == ["2602444163551539", "30000001", "30000002"]
    assert cards[0]["title"].startswith("Koncert: Piotr")  # the page's data first
    assert cards[1] == {"id": "30000001", "title": 'Liga "Constructed"', "sentence": "Czw, 7 sty 2027 o 17:00", "host": "Klub & Gry",
                        "cancelled": False, "place": "Wałowa 29, 33-100 Tarnów, Poland", "town": "Tarnów",
                        "image": "https://scontent.xx.fbcdn.net/v/30000001.jpg?a=1&b=2"}
    assert cards[2]["place"] is None and cards[2]["town"] is None and cards[2]["host"] == "Klub & Gry"


def test_a_shared_posts_text_and_photos_from_where_its_data_has_them():
    original = story("500", "Koncert kolęd 18 grudnia o 18:00", NOW - 9 * DAY, photos=["https://scontent/k.jpg"])
    sharing = story("4", "Zapraszamy!", NOW - DAY, shared={"__typename": "Story", "id": "x"})
    sharing["comet_sections"]["content"]["story"]["attached_story"] = original
    [post] = parse_wall(wall(sharing))
    assert post["text"] == "Zapraszamy!\n\nKoncert kolęd 18 grudnia o 18:00"
    assert [u for u, _ in post["photos"]] == ["https://scontent/k.jpg"]


def found(message, description, extra=""):
    return f"""<html><body><div aria-posinset="1"><div data-ad-rendering-role="profile_name"><span>Sklep X</span><span>Obserwuj</span></div>
      <span>wtorek, 24 listopada 2026 o 14:59</span><span>Tarnów</span><span>Grono odbiorców: Publiczne</span>
      <div data-ad-rendering-role="story_message">{message}</div><div data-ad-rendering-role="meta">ZCaTMdWjC.com</div>
      <div data-ad-rendering-role="title">Jan</div><div data-ad-rendering-role="description">{description}</div>{extra}
      <img src="https://scontent.xx.fbcdn.net/v/t39.30808-6/1.jpg" alt="plakat"><span>21</span><span>12</span></div></body></html>"""


def test_a_found_posts_text_without_the_pages_own_words():
    cut = "<div>KONKURS! Wygraj</div><div>voucher…</div><div>Wyświetl więcej</div>"
    [whole] = parse_wall(found(cut, "<div>KONKURS! Wygraj</div><div>voucher na pizzę do 30.11.</div>"))
    assert whole["text"] == "Tarnów\nKONKURS! Wygraj\nvoucher na pizzę do 30.11." and not whole.get("cut")
    # the share box has another text (its letters mixed up): the post waits for its own page, never read as if whole
    [part] = parse_wall(found(cut, "8hi4uVI5nu8tTZ1HkjzTbiXQ", '<div data-ad-rendering-role="cta-">WhatsApp</div>'))
    assert part["cut"] and part["text"] == "Tarnów\nKONKURS! Wygraj\nvoucher"
    [short] = parse_wall(found("<div>KONKURS! Do wygrania bilet</div>", ""))
    assert short["text"] == "Tarnów\nKONKURS! Do wygrania bilet" and not short.get("cut")


def test_the_contest_search_newest_first_is_the_same_search():
    u = "https://www.facebook.com/search/posts?q=konkurs%20tarn%C3%B3w&filters=eyJyZWNlbnQifQ%3D%3D"
    assert wall_url(u) == u and wall_key(u) == "search:konkurs tarnów"  # its posts are known, not asked again


@pytest.mark.parametrize("word", ["search", "groups", "events"])
def test_no_page_is_called_search(word, tmp_path, monkeypatch):
    from types import SimpleNamespace
    asked = []
    monkeypatch.setattr(fbpages, "_download", lambda url: asked.append(url))
    monkeypatch.setattr(http, "from_proxy", lambda url, render=True: asked.append(url))
    fbpages.resolve({word}, SimpleNamespace(cache_dir=tmp_path, public_base_url=""))
    assert not asked


def test_pages_read_once_leave_the_list_and_walls_stay(bundled):  # noqa: F811
    tmp, _ = bundled
    page, post, wall_ = "https://www.facebook.com/profile.php?id=615", "https://www.facebook.com/klub/posts/pfbid1", "https://www.facebook.com/klub"

    def listed():
        http.write_wanted(tmp / "w.json")
        return {w["url"] for w in wanted(tmp)}

    # as the builds before left them (stages.py): "search" was asked for by mistake
    http._wanted.update({u: {"url": u} for u in (page, post, "https://www.facebook.com/search")} | {wall_: {"url": wall_, "wall": 7}})
    assert listed() == {SOURCE, page, post, wall_}
    http._bundle_info = None
    http._proxy_hosts.add("facebook.com")
    bundle(tmp / "bundle" / "b.zip", [(u, "<html>strona</html>", day(1)) for u in (page, post, wall_)])
    assert listed() == {SOURCE, wall_}
