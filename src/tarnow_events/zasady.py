"""The terms of use: the page /zasady/, and the same reservation of rights for programs: robots.txt, /.well-known/tdmrep.json (the TDM Reservation
Protocol) and two lines in the head of every page. Polish law lets anybody copy published works and databases for text and data mining unless that is
refused in a machine-readable form (art. 26(3) of the copyright act, art. 8a of the act on databases)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import nawigacja

SINCE = "2 stycznia 2027"  # the day these terms are in force from; a change of their text changes it and DAY
DAY = "2027-01-02"
PATH = "zasady/"

# .ics stays open to every robot: calendar apps that obey robots.txt would otherwise stop the subscriptions.
ROBOTS = """# Zasady korzystania: __BASE__/zasady/
#
# ZASTRZEŻENIE PRAW. Nie zgadzamy się na eksplorację tekstów i danych (TDM) z tej strony, w tym na trenowanie
# modeli AI i na automatyczne zasilanie innych serwisów. Podstawa: art. 26(3) ust. 2 ustawy o prawie autorskim
# i prawach pokrewnych oraz art. 8a ust. 2 ustawy o ochronie baz danych. Masowe pobieranie wymaga naszej pisemnej zgody.
#
# RIGHTS RESERVED. Text and data mining of this site is not permitted, including AI training and automated reuse in
# other services (Article 4(3) of Directive (EU) 2019/790). Bulk copying needs our prior written consent.
#
# Roboty wymienione poniżej mogą czytać stronę tylko po to, by pokazywać ją w wynikach wyszukiwania i w podglądach
# linków, zawsze z linkiem do niej. / The crawlers named below may read it only for search results and link previews.

# Wyszukiwarki / search
User-agent: Googlebot
User-agent: Bingbot
User-agent: DuckDuckBot
User-agent: Applebot
User-agent: Qwantbot
User-agent: SeznamBot
# Wyszukiwarki AI, które podają link / AI search that links to its source
User-agent: OAI-SearchBot
User-agent: ChatGPT-User
User-agent: PerplexityBot
User-agent: Claude-SearchBot
User-agent: Claude-User
# Podgląd linków / link previews
User-agent: facebookexternalhit
User-agent: Twitterbot
User-agent: LinkedInBot
User-agent: Slackbot
User-agent: Slackbot-LinkExpanding
User-agent: TelegramBot
User-agent: WhatsApp
User-agent: Discordbot
User-agent: Pinterestbot
# Archiwum internetu / web archive
User-agent: archive.org_bot
Content-Signal: search=yes, ai-train=no
Allow: /

# Trenowanie AI / AI training
User-agent: Google-Extended
User-agent: Applebot-Extended
User-agent: GPTBot
User-agent: ClaudeBot
User-agent: CCBot
User-agent: meta-externalagent
User-agent: Bytespider
User-agent: Amazonbot
Disallow: /

# Wszystkie pozostałe roboty: tylko kalendarze iCal do subskrypcji i te zasady
# Every other crawler: only the iCal subscriptions and these terms
User-agent: *
Content-Signal: search=no, ai-train=no
Allow: /*.ics
Allow: /zasady/
Allow: /.well-known/
Disallow: /

Sitemap: __BASE__/sitemap.xml
"""

CSS = """
.zs{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:0 0 40px}
.zs-k{padding:22px 24px;border-radius:24px;background:var(--surface-c-lowest);box-shadow:inset 0 0 0 1px var(--outline-var);min-width:0}
.zs-h,.zs-k.cale{grid-column:1/-1}
.zs .zs-h p{margin:14px 0 10px;font-size:18px;line-height:1.45;max-width:62ch}.zs-h small{color:var(--on-surface-var);font-size:13.5px}
.zs-k h2{display:flex;align-items:center;gap:10px;margin:0 0 12px;font:800 20px/1.15 var(--font);font-stretch:88%}
.zs-k h2 .ms{font-size:24px;color:var(--zc,var(--on-surface-var))}
.zs-k p{margin:0 0 12px;line-height:1.55;max-width:75ch}.zs-k p:last-child{margin-bottom:0}
.zs-k:not(.zs-h) a:not(.btn){color:inherit;text-decoration:underline;text-underline-offset:3px}
.zs-2{display:grid;grid-template-columns:1fr 1fr;gap:0 32px}.zs-k .zs-2 p{margin-bottom:12px}
.zs-k ul{margin:0;padding:0;list-style:none;display:grid;gap:10px}
.zs-k li{position:relative;padding-left:20px;line-height:1.45}
.zs-k li::before{content:"";position:absolute;left:2px;top:.52em;width:8px;height:8px;border-radius:50%;background:var(--zc)}
.zs-k.ok{--zc:#057836}.zs-k.nie{--zc:#b3261e}
.zs-k.ok,.zs-k.nie{background:color-mix(in srgb,var(--zc) 7%,var(--surface-c-lowest));box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--zc) 30%,transparent)}
:root[data-theme="dark"] .zs-k.ok{--zc:#7cd591}:root[data-theme="dark"] .zs-k.nie{--zc:#ffb4ab}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]) .zs-k.ok{--zc:#7cd591}:root:not([data-theme="light"]) .zs-k.nie{--zc:#ffb4ab}}
@media (max-width:760px){.zs{grid-template-columns:1fr;gap:12px}.zs-2{display:block}.zs-k{padding:18px;border-radius:20px}.zs-h p{font-size:17px}}
"""


def _list(*items: str) -> str:
    return "<ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>"


def _card(icon: str, title: str, body: str, cls: str = "") -> str:
    return f'<section class="zs-k {cls}"><h2><span class="ms">{icon}</span>{title}</h2>{body}</section>'


def body() -> str:
    form = re.search(r'https://forms\.gle/\w+', nawigacja.footer())[0]
    return f"""<nav class="crumbs" aria-label="Okruszki"><a href="/">Kalendarz</a><span class="ms" aria-hidden="true">chevron_right</span>Zasady korzystania</nav>
<div class="zs">
<section class="zs-k zs-h"><h1>Zasady korzystania</h1>
<p>Czytaj, udostępniaj i subskrybuj bez pytania. Kopiowanie naszych danych do innego serwisu wymaga pisemnej zgody.</p><small>Obowiązują od {SINCE} r.</small></section>
{_card("check_circle", "Możesz bez pytania", _list(
  "Czytać stronę i planować z nią wyjścia.",
  "Udostępniać linki do wydarzeń i do każdej innej podstrony.",
  "Subskrybować nasze kalendarze iCal i dodawać wydarzenia do swojego kalendarza.",
  "Korzystać ze strony przy pracy nad artykułem lub audycją.",
  "Cytować krótkie fragmenty, jeśli podasz źródło i link."), "ok")}
{_card("block", "Potrzebna jest nasza pisemna zgoda", _list(
  "Na pobieranie całości lub istotnej części naszych danych, ręcznie albo programem.",
  "Na systematyczne pobieranie mniejszych części, które wykracza poza normalne korzystanie ze strony i narusza nasze słuszne interesy.",
  "Na publikowanie naszych zestawień, opisów i skrótów w innym serwisie, aplikacji lub kalendarzu. Dotyczy to także danych z plików iCal.",
  "Na trenowanie modeli AI i automatyczne tworzenie z naszych danych treści dla innych serwisów."), "nie")}
{_card("gavel", "Zastrzeżenie praw", f'''<div class="zs-2"><p>Zestawienie wydarzeń i innych informacji na tej stronie jest bazą danych. Jej zebranie, sprawdzanie i aktualizowanie wymaga istotnego nakładu pracy i środków. Zastrzegamy prawa producenta bazy danych oraz prawa autorskie do treści przygotowanych dla tej strony, w zakresie, w jakim przysługują nam na podstawie ustaw.</p>
<p><b>Nie zgadzamy się na eksplorację tekstów i danych (TDM).</b> Zastrzegamy to na podstawie art. 26<sup>3</sup> ust. 2 ustawy o prawie autorskim i prawach pokrewnych oraz art. 8a ust. 2 ustawy o ochronie baz danych. To samo zastrzeżenie jest zapisane dla programów w plikach <a href="/robots.txt">robots.txt</a> i <a href="/.well-known/tdmrep.json">tdmrep.json</a> oraz w kodzie naszych stron.</p></div>
<p>Te zasady nie ograniczają tego, na co ustawy pozwalają każdemu, na przykład prawa cytatu.</p>''', "cale")}
{_card("travel_explore", "Wyszukiwarki i roboty", '<p>Wyszukiwarki mogą czytać stronę, żeby pokazywać ją w wynikach z linkiem. Dotyczy to też wyszukiwarek AI, które podają link do źródła, oraz podglądu linków w komunikatorach.</p><p>Dopuszczone roboty wymienia <a href="/robots.txt">robots.txt</a>. Pozostałe mogą pobierać tylko kalendarze iCal do subskrypcji.</p>')}
{_card("groups", "Co nie należy do nas", '<p>Prawa do plakatów, zdjęć i tekstów organizatorów mają ich autorzy. Dane publiczne i materiały na wolnych licencjach zachowują własne warunki.</p><p>Nie zastrzegamy pojedynczych faktów, takich jak data czy miejsce wydarzenia. Zachęcamy do czytania informacji w oryginale, w podanych źródłach.</p>')}
{_card("mail", "Chcesz wykorzystać nasze dane?", f'<p>Napisz, jakich danych potrzebujesz i do czego. Zgoda jest ważna dopiero wtedy, gdy potwierdzimy ją na piśmie, także e-mailem.</p><a class="btn filled" href="{form}" target="_blank" rel="noopener">Napisz do nas</a>', "cale")}
</div>"""


def write_files(out: Path, base: str) -> None:
    """robots.txt and tdmrep.json. The upload of the site must take hidden files for the second (publish.yml)."""
    (out / "robots.txt").write_text(ROBOTS.replace("__BASE__", base), encoding="utf-8")
    (out / ".well-known").mkdir(parents=True, exist_ok=True)
    (out / ".well-known" / "tdmrep.json").write_text(
        json.dumps([{"location": "/", "tdm-reservation": 1, "tdm-policy": f"{base}/{PATH}"}], indent=2) + "\n", encoding="utf-8")


def write_page(out: Path, base: str) -> list[tuple[str, str, str, str]]:
    """Returns its line of the sitemap."""
    from . import seo

    text = re.sub(r"(?<=[\s>(])([aiouwzAIOUWZ]) (?=\w)", "\\1\u00a0", body())  # no single letter at a line's end
    page = seo._page(base, PATH, f"Zasady korzystania | {seo.SITE}", "Co wolno bez pytania, a kiedy potrzebna jest nasza pisemna zgoda.", text)
    (out / PATH).mkdir(parents=True, exist_ok=True)
    (out / PATH / "index.html").write_text(page.replace("</head>", f"<style>{CSS}</style>\n</head>", 1), encoding="utf-8")
    return [(f"{base}/{PATH}", DAY, "yearly", "0.2")]


def mark_pages(out: Path, base: str) -> int:
    """The reservation in the head of every page; run when all of them are written. Returns how many pages got it."""
    first, n = '<meta charset="utf-8">', 0
    lines = f'{first}\n<meta name="tdm-reservation" content="1">\n<meta name="tdm-policy" content="{base}/{PATH}">'
    for f in out.rglob("*.html"):
        text = f.read_text(encoding="utf-8")
        if first in text and 'name="tdm-reservation"' not in text:
            f.write_text(text.replace(first, lines, 1), encoding="utf-8")
            n += 1
    return n
