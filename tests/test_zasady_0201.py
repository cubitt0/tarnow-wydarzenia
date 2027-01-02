"""The terms of use and the reservation of rights for programs (zasady.py)."""
import json
import re
from pathlib import Path

from tarnow_events import planer, seo, zasady

B = "https://x.pl"


def groups(text: str) -> dict[str, list[str]]:
    """robots.txt: a robot's name -> its Allow and Disallow lines."""
    out, names, open_ = {}, [], False
    for line in (l.split("#")[0].strip() for l in text.splitlines()):
        key, _, value = line.partition(":")
        if key == "User-agent":
            names = [*names, value.strip()] if open_ else [value.strip()]
            open_ = True
        elif line:
            open_ = False
            if key in ("Allow", "Disallow"):
                for n in names:
                    out.setdefault(n, []).append(line)
    return out


def test_robots_lets_search_in_and_everybody_else_only_to_the_calendars(tmp_path):
    zasady.write_files(tmp_path, B)
    text = (tmp_path / "robots.txt").read_text()
    g = groups(text)
    assert all(g[n] == ["Allow: /"] for n in ("Googlebot", "Bingbot", "OAI-SearchBot", "facebookexternalhit", "archive.org_bot"))
    assert all(g[n] == ["Disallow: /"] for n in ("Google-Extended", "GPTBot", "CCBot", "ClaudeBot"))
    # A calendar app that obeys robots.txt (Google's does) must still get the subscriptions.
    assert g["*"] == ["Allow: /*.ics", "Allow: /zasady/", "Allow: /.well-known/", "Disallow: /"]
    assert f"Sitemap: {B}/sitemap.xml" in text and "__BASE__" not in text and "art. 26(3)" in text
    assert json.loads((tmp_path / ".well-known/tdmrep.json").read_text()) == [
        {"location": "/", "tdm-reservation": 1, "tdm-policy": f"{B}/zasady/"}]


def test_the_page_is_whole_and_in_the_sitemap_and_the_footer(tmp_path):
    (tmp_path / "sitemap.xml").write_text("<urlset></urlset>")
    planer.add_to_sitemap(tmp_path, zasady.write_page(tmp_path, B))
    assert f"<loc>{B}/zasady/</loc><lastmod>{zasady.DAY}</lastmod>" in (tmp_path / "sitemap.xml").read_text()
    page = (tmp_path / "zasady/index.html").read_text()
    assert "art. 26<sup>3</sup> ust. 2" in page and "art. 8a ust. 2" in page and zasady.SINCE in page.replace("\u00a0", " ")
    assert '<a href="/zasady/">Zasady korzystania</a>' in page[page.index('<footer class="foot-page">'):]
    icons = set(re.findall(r'<span class="ms"[^>]*>(\w+)</span>', page[page.index("<main"):page.index("</main>")]))
    assert icons and icons <= set(seo._ICON_NAMES.split(","))


def test_every_page_says_it_once(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a/index.html").write_text('<head><meta charset="utf-8"><title>A</title></head>')
    (tmp_path / "b.html").write_text("google-site-verification")
    assert zasady.mark_pages(tmp_path, B) == 1 and zasady.mark_pages(tmp_path, B) == 0
    page = (tmp_path / "a/index.html").read_text()
    assert page.count('<meta name="tdm-reservation" content="1">') == page.count(f'content="{B}/zasady/"') == 1
    assert (tmp_path / "b.html").read_text() == "google-site-verification"


def test_the_upload_takes_hidden_files():
    """Without it /.well-known/ is left out of the site without a word."""
    f = Path(__file__).parents[1] / ".github/workflows/publish.yml"
    if f.exists():
        assert "include-hidden-files: true" in f.read_text()
