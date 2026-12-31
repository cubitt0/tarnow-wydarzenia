"""Better descriptions, written by Gemini from the sources' own texts.

After dedup an event keeps every source's own text (Event.source_texts), and every event with a text gets one
description from all of them (since 17.12.2026 one source's text too, prose or not: those left as they came were
the shortest and flattest on the site). A text longer than the page shows (pipeline.DESC_CHARS) is shortened to
what matters instead of being cut mid-text; the page still links "Czytaj dalej" to the main source
(Event.desc_more). The answer also gives the price and the start time the texts state: they fill the event's own
fields when those are empty (a price only in prose, an all-day event whose text says the hour).
Polish prose in a little Markdown (paragraphs, ### headings, - lists, **bold**, *italic*: mdtext.py renders it),
emoji only where the organiser used them, at most EMOJI_MAX (the prompt asks; clean() makes sure) and no dashes as punctuation (clean() replaces them). Sources with `ai_description: false` (sources.yaml) are left out: their texts are never
sent, and an event whose main source is one of them keeps its text as it is.
Sources with `ai_description: always` give only a lead and have the whole text on each event's page (images.full_text):
that page's text is always rewritten, short or long, new event or not, and until it is the
event shows the source's lead, never the page's raw text.
A secondhand source (option secondhand) is stricter: none of its text is shown as it is, not
even its lead. An event with any of its text is always rewritten, and until it is, the event shows its other source's own text, or no description. From its
text only bare contacts and links are put back, never its sentences, and never a link to its own site.
Events that are over (Event.over_at: an all-day one after the midnight after its last day) get their cached answer
too, but no new request.

Short texts and long ones have one prompt (ai.DESC_PROMPT, which also knows the event's place and who lists it): a
short text (SHORT_CHARS: "Warsztaty szydełkowania zatytułowane Brzask", a tournament's "Wpisowe: 20 PLN / Start:
17:30 / Format: Swiss", a club's "Hej! Zapraszamy na piątkowy wieczór KARAOKE!") gets a short description in the
organiser's tone, 10 to a request. Links the answer leaves out (sign-up, rules) are put back under it, like
contacts. Text read from the event's own page (images.full_text), or a Facebook post's whole text
(facebook_posts.post_texts), is always rewritten; until it is, the page's text is shown as it came (the source's
lead instead for an `always` source's and for a text in emoji lines, messy(): 17.12.2026, waiting with the lead
for every page cut 142 events' texts to a line for a day). A Facebook post's event waits with the post tidied by
clean() (paragraphs, lists, a few emoji), not the reading AI's one-paragraph summary of it, when the post is
about this event alone and says more than the summary (summarised_post; 21.12.2026). Its hashtags stay: the page shows them as a row of tags.

Events go ~10 to a request, soonest first, within their own daily allowance (TE_AI_DESC_DAILY_LIMIT), so
the sources' calls are never spent on this. The writer models (GEMINI_DESC_MODELS, each with its own free quota)
take requests side by side, one each at a time, for at most DESC_MINUTES a build. Answers are cached by the texts they were written from
(cache/ai/descriptions.json): an event is described once and again only when a source changes its text or the
prompt changes. Until then an answer to an earlier prompt (ai.DESC_VERSIONS_BEFORE) stays.
When there is no answer (no key, allowance used up, quota or network error) the event keeps the
description it already has, which is the main source's, cut as before.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from urllib.parse import urlsplit

from .ai import DESC_MINUTES, DESC_VERSION, DESC_VERSIONS_BEFORE, SHORT_VERSIONS_BEFORE, Gemini
from .geo import norm_town
from .images import ARTICLE
from .mdtext import CONTACT, LINK, tags_only
from .models import POST_SUMMARY, Event
from .timeinfer import apply_time, eligible
from .venues import addresses, norm as norm_place

log = logging.getLogger(__name__)

# Events per request. Answers are up to 1500 characters since 17.12.2026: ten of them took a busy model past
# DESC_TIMEOUT, every request of that build timed out and nothing was written.
BATCH = 4
SHORT_BATCH = 10  # short texts: their answers are short too, more of them to a request
SHORT_CHARS = 300  # one source's text shorter than this is a short one
TEXT_MAX = 6000  # characters of one source's text sent along (a long one is sent whole to be shortened)
MIN_LEN = 40  # shorter answers are not descriptions
WEAK_SHARE = 0.5  # a fallback model's answer shorter than this share of the text is not shown
KEEP_DAYS = 60  # cache entries not used for this long are dropped

# Pictographs, dingbats, flags, keycaps and the joiners that glue them into one emoji.
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U00002B00-\U00002BFF\U00002300-\U000023FF"
                    "\U0001F1E6-\U0001F1FF\U000020E3\U0000FE0E\U0000FE0F\U0000200D]")
# The pictographs alone, to count them: "🎟️" is one.
_PICTO = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U00002B00-\U00002BFF\U00002300-\U000023FF]")
_PIC = "\U0001F000-\U0001FAFF\U00002600-\U000027BF\U00002B00-\U00002BFF\U00002300-\U000023FF"
# One emoji as it is seen: a flag, a keycap, or a pictograph with its skin tone, variation selector and joined parts.
_EMOJI_ONE = re.compile(f"[\U0001F1E6-\U0001F1FF]{{2}}|[0-9#*]\uFE0F?\u20E3"
                        f"|[{_PIC}](?:[\uFE0E\uFE0F]|\u200D[{_PIC}])*")
EMOJI_MAX = 3  # in one description, and only when the organiser's own text has emoji
_URL = re.compile(r"\(?https?://\S+\)?|\bwww\.\S+")
_MD_LINK = re.compile(r"\[([^\[\]\n]{1,200})\]\(https?://[^\s()]+\)")


_HHMM = re.compile(r"^\s*([01]?\d|2[0-3]):[0-5]\d\s*$")
_PRICE_OK = re.compile(r"\d\s*(zł|pln)\b|bezpłat|wstęp wolny|wolny|darmow", re.I)


def _price(value) -> str | None:
    """The AI's price, when it is one: an amount in zł or free entry, short ("Wstęp wolny", "65 zł")."""
    v = " ".join(str(value or "").split()).strip(" .;")
    return v if v and len(v) <= 120 and _PRICE_OK.search(v) else None


def _norm(text: str) -> str:
    return " ".join(text.lower().split()).rstrip(".…! ")


def distinct_texts(e: Event, skip: set[str] | frozenset[str] = frozenset(),
                   page: dict[str, str] | None = None) -> list[tuple[str, str]]:
    """(source name, text) of the sources' texts, without repeats: a text that only repeats (the start of)
    another is dropped, so a portal's lead next to the organiser's full article does not count as a second
    view. skip: ids of sources whose texts must not go to the AI. page: {source id: the text of the event's
    page}, sent instead of that source's own."""
    page = page or {}
    texts = [(name, " ".join(page.get(sid, text).split())[:TEXT_MAX]) for sid, name, text in e.source_texts
             if text and text.strip() and sid not in skip]
    keep: list[int] = []
    for i, (_, t) in sorted(enumerate(texts), key=lambda x: -len(x[1][1])):
        if not any(_norm(t) in _norm(texts[j][1]) for j in keep):
            keep.append(i)
    return [texts[i] for i in sorted(keep)]


_STRUCT = re.compile(r"^(### |- )")


def _lines(block: str) -> str:
    """A block's lines: each heading and list item on its own line; a wrapped line joins the one before it
    (a list item's too), but never a heading."""
    out: list[str] = []
    for line in block.split("\n"):
        line = " ".join(line.split())
        if not line:
            continue
        if out and not _STRUCT.match(line) and not out[-1].startswith("### "):
            out[-1] += " " + line
        else:
            out.append(line)
    return "\n".join(out)


def _few_emoji(text: str, keep: int) -> str:
    """At most `keep` emoji, the first ones; none on a line with a phone number or an address of e-mail (the page
    gives those buttons) and none before the first word (the drop cap wants a letter)."""
    out = []
    text = re.sub(f"^(?:\\s|{_EMOJI_ONE.pattern})+", "", text)
    for line in text.split("\n"):
        allowed = not CONTACT.search(line)
        parts, last = [], 0
        for m in _EMOJI_ONE.finditer(line):
            parts.append(_EMOJI.sub("", line[last:m.start()]))  # stray selectors and joiners between them go
            if allowed and keep:
                parts.append(m.group(0))
                keep -= 1
            last = m.end()
        parts.append(_EMOJI.sub("", line[last:]))
        out.append("".join(parts))
    return "\n".join(out)


def _unescape(text: str) -> str:
    """A line break the model escaped twice comes as a backslash and an "n": "…mieszkańcach.\\n\\nAtrakcja…" was
    shown as it came (18.12.2026, two short texts' answers)."""
    return re.sub(r"(?:\\r)?\\n", "\n", text).replace("\\t", " ")


_INLINE_HEADING = re.compile(r"(?<=\S)[ \t]+(?=#{2,6}[ \t]+\S)")
_INLINE_ITEM = re.compile(r"[ \t]+-[ \t]+(?=[A-ZĄĆĘŁŃÓŚŹŻ0-9])")
_ITEMS_AFTER_COLON = re.compile(r":[ \t]+-[ \t]+\S.*[ \t]-[ \t]+\S")


def _unflatten(text: str) -> str:
    """An answer the model wrote on one line: "…do 31 stycznia. ### Warto wiedzieć - Wstęp wolny" (38 events showed
    "###" inside their text, 21.12.2026). A heading goes on a line of its own, and the " - " items after it, or after
    a colon ("W programie: - Powitanie - Kolędy"), each on theirs."""
    text = _INLINE_HEADING.sub("\n\n", text)
    lines = []
    for line in text.split("\n"):
        if re.match(r"^[ \t]*#{1,6}[ \t]", line):
            line = _INLINE_ITEM.sub("\n- ", line)
        elif m := _ITEMS_AFTER_COLON.search(line):
            line = line[:m.start() + 1] + _INLINE_ITEM.sub("\n- ", line[m.start() + 1:])
        lines.append(line)
    return "\n".join(lines)


def clean(text: str, emoji: int = 0) -> str | None:
    """The model's answer as published: no dashes as punctuation, no links; of Markdown only what mdtext.py shows
    (one heading level "### ", "- " lists, **bold**, *italic*); emoji: at most this many (_few_emoji), else none.
    None when nothing usable is left."""
    t = _unflatten(_unescape(text or ""))
    t = _MD_LINK.sub(r"\1", t)  # a link's words stay (with_contacts() puts links back)
    t = _few_emoji(t, emoji) if emoji else _EMOJI.sub("", t)
    t = re.sub(r"\s*[—―]\s*", ", ", t)  # em dash
    t = re.sub(r"[ \t]+–[ \t]+", ", ", t)  # en dash used as a dash; "18:00–20:00" stays
    t = _URL.sub("", t)
    t = t.replace("__", "")
    # One heading level. A line of hashtags is no heading: mdtext shows it as a row of tags ("#PupilOsiedlowy
    # #Konkurs #Tarnów" under a post came out as a heading, 21.12.2026).
    t = re.sub(r"(?m)^[ \t]*#{1,6}[ \t]*(?=\S).*$",
               lambda m: m[0].strip() if tags_only(m[0].strip()) else re.sub(r"^[ \t]*#{1,6}[ \t]*", "### ", m[0]), t)
    t = re.sub(r"(?m)^[ \t]*[-*•][ \t]+", "- ", t)  # one kind of list item
    t = re.sub(r"(?m)^- [^:\n]{1,30}:[ \t]*(?:\n|$)", "", t)  # "- Zapisy:" whose link the answer left out (put back below)
    t = "\n\n".join(b for b in (_lines(b) for b in re.split(r"\n\s*\n", t)) if b)
    t = re.sub(r"[ \t]+([,.;:!?])", r"\1", t)
    t = re.sub(r",([ \t]*[,.;:])+", lambda m: m.group(0)[-1], t)  # ", ," and ", ." left by removed dashes
    t = re.sub(r"(?m)^[ ,;]+|[ ,;]+$", "", t).strip(" ,;:\n")  # a line may end with ":" before its list
    return t if len(t) >= MIN_LEN else None


CONTACTS_MAX = 3  # phone numbers and e-mails put back under one description
SENTENCE_MAX = 220  # a longer sentence around a contact is not copied: "Kontakt: …" instead
# Where a sentence does not end: "ul. Wałowa", "godz. 18", "św. Kingi", "tel. 602…".
_ABBREV = re.compile(r"(?:^|\s)(?:ul|al|pl|os|tel|godz|nr|św|im|ok|np|dr|prof|ks|o|ur|r|ds|m\.in|tzw|wg|kom)\.$", re.I)


def _contact_id(m: re.Match) -> str:
    return m[1].lower() if m[1] else re.sub(r"\D", "", m[3])


def _sentences(text: str) -> list[str]:
    out: list[str] = []
    for line in text.split("\n"):
        here: list[str] = []
        for part in re.split(r"(?<=[.!?])\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ„\"(])", line.strip()):
            if here and _ABBREV.search(here[-1]):
                here[-1] += " " + part
            elif part:
                here.append(part)
        out += here
    return out


LINKS_MAX = 2  # links put back under one description
# Profiles, not pages about the event; the event's own source and ticket links are buttons already.
_SOCIAL = re.compile(r"(^|\.)(facebook\.com|fb\.me|fb\.com|instagram\.com|tiktok\.com|x\.com|twitter\.com|linktr\.ee)$")


def _link_id(url: str) -> str:
    return url.rstrip(".,;:!?)»”'/").split("#")[0].removeprefix("https://").removeprefix("http://").removeprefix("www.")


def _links(text: str, skip: set[str]) -> list[tuple[re.Match, str]]:
    """The links of a text worth showing: (match, its address)."""
    out = []
    for m in LINK.finditer(text):
        url = m[2] or m[0].rstrip(".,;:!?)»”'")
        if not _SOCIAL.search((urlsplit(url).hostname or "").lower()) and _link_id(url) not in skip:
            out.append((m, url))
    return out


def with_contacts(answer: str, texts: list[tuple[str, str]], skip: set[str] | frozenset[str] = frozenset(),
                  bare: set[str] | frozenset[str] = frozenset(), hosts: set[str] | frozenset[str] = frozenset()) -> str:
    """The AI's description with the phone numbers and e-mails of the sources' texts it left out ("Zapisy i
    informacje: strefaoddechu5@gmail.com, 602 702 899"): the source's sentence that gives them, as a last paragraph
    (at most CONTACTS_MAX contacts). The calendar shows them with "Zadzwoń" and "Napisz" buttons (mdtext.py).
    Links too, which the answer never has (clean()): the sentence with a sign-up page or the rules ("Zapisy:
    https://melee.gg/…", "Prosimy o zapoznanie się z [Regulaminem imprez MBP](…)"), at most LINKS_MAX, none to a
    profile or to the addresses in skip (the event's own links). bare: names of the texts whose sentences are never
    copied (a secondhand source's): only "Kontakt: …" and "Więcej: …". hosts: sites never linked (a secondhand
    source's own pages)."""
    have = {_contact_id(m) for m in CONTACT.finditer(answer)}
    seen = {_link_id(url) for _, url in _links(answer, set())} | {_link_id(u) for u in skip}
    added: list[str] = []
    count = links = 0
    for name, text in texts:
        for sentence in _sentences(text):
            missing = [m for m in CONTACT.finditer(sentence) if _contact_id(m) not in have] if count < CONTACTS_MAX else []
            new_links = [(m, url) for m, url in _links(sentence, seen)
                         if _host(url) not in hosts] if links < LINKS_MAX else []
            if not missing and not new_links:
                continue
            if len(sentence) > SENTENCE_MAX or name in bare:
                parts = [m[0] for m in missing[:CONTACTS_MAX - count]]
                parts += [m[0] if m[1] else url for m, url in new_links[:LINKS_MAX - links]]
                sentence = ("Kontakt: " if missing else "Więcej: ") + ", ".join(parts) + "."
            sentence = " ".join(_EMOJI.sub("", sentence).split()).lstrip(" -•*")  # "🎟️ Bilety: …"
            if not sentence.rstrip().endswith((".", "!", "?")):
                sentence = sentence.rstrip(" ,;:") + "."
            added.append(sentence)
            have |= {_contact_id(m) for m in CONTACT.finditer(sentence)}
            seen |= {_link_id(url) for _, url in _links(sentence, set())}
            count += len(missing)
            links += len(new_links)
    return answer + "\n\n" + " ".join(added) if added else answer


def _host(url: str) -> str:
    return (urlsplit(url if "://" in url else "https://" + url).hostname or "").lower().removeprefix("www.")


def page_text(e: Event, sid: str) -> str | None:
    """The text images.full_text took from the event's page in place of this source's own lead, if any. None
    without a lead: then there is nothing to show instead while the rewrite waits."""
    own = next((t for s, _, t in e.source_texts if s == sid and t and t.strip()), None)
    d = (e.description or "").strip()
    return d if own and len(d) > len(own.strip()) + 40 else None


POST_OPENING = 200  # characters of a post that say what it is about (300 scored the same on 32 posts, 21.12.2026)


def _stems(text: str) -> set[str]:
    return {w[:5] for w in re.findall(r"[^\W\d_]{4,}", text.lower())}


def summarised_post(e: Event) -> str | None:
    """The Facebook post whose reading AI's summary the event shows (facebook_posts.post_texts), when the post is
    about this event and says more than the summary: the post's own text, else None.
    About it: at least half the words of the summary's first sentence are in the post's opening. A local portal's
    post "Choinka w Tarnowie, gdzie kupić i za ile?" (tree prices, a market and, in one line, a blood drive) is not the
    blood drive's ("Akcja krwiodawstwa w RCKiK w Tarnowie.": 1 of 4). Says more: LOLO's two lines ("Piękna, pachnąca
    i własnoręcznie wykonana ozdoba…") had less than the summary, which read the poster (21.12.2026)."""
    sid, shown = e.all_sources()[0].source_id, (e.description or "").strip()
    own = [(name, t) for s, name, t in e.source_texts if s == sid and t and t.strip()]
    if not shown or not any(name.endswith(POST_SUMMARY) and t.strip() == shown for name, t in own):
        return None
    post = next((t for name, t in own if not name.endswith(POST_SUMMARY)), None)
    if not post or len(clean(post, EMOJI_MAX) or "") <= len(shown):
        return None
    head = _stems(re.split(r"(?<=[.!?])\s", shown, maxsplit=1)[0])
    return post if head and 2 * len(head & _stems(post[:POST_OPENING])) >= len(head) else None


def _key(e: Event, texts: list[tuple[str, str]], version: str = DESC_VERSION, facts: dict | None = None) -> str:
    raw = json.dumps([version, e.title, texts] + ([facts] if facts else []), ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


MESSY_EMOJI = 3


def messy(text: str) -> bool:
    """A text written in emoji lines ("🚌 PROGRAM WYCIECZKI:", "⏰ Godz. 07:30 – wyjazd"): while it waits for the
    rewrite, the source's lead is shown instead of it."""
    return len(_PICTO.findall(text)) >= MESSY_EMOJI


def _lined(e: Event, texts: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """texts as the sources wrote them, with their line breaks, which distinct_texts() joins (the cache key stays
    the same): with_contacts() takes a sentence or a line ("Zapisy: https://melee.gg/…"), not the whole run."""
    raws = [e.description or ""] + [t for _, _, t in e.source_texts if t]
    out = []
    for name, flat in texts:
        out.append((name, next((r for r in raws if " ".join(r.split())[:len(flat)] == flat and flat), flat)))
    return out


def _own_branch(text: str, e: Event) -> str:
    """A text without what it says of the organiser's other places. Indie Curry House's post has a paragraph for each
    restaurant ("📍 KROSNO, ul. Jagiellońska 1 … Rezerwacje: 885 577 303", "📍 TARNÓW, ul. Nowy Świat 3 … Rezerwacje:
    880 076 762"), and Krosno's number was put back under the Tarnów party (31.12.2026). Only when the event's own
    paragraph, too, starts with its address and gives a contact; else the other address may be where one signs up."""
    here = addresses(norm_place(e.address)) | addresses(norm_place(e.location_name))
    parts = [(p, addresses(norm_place(p.strip().split("\n")[0]))) for p in re.split(r"\n\s*\n", text)]
    if not here or not any(at & here and CONTACT.search(p) for p, at in parts):
        return text
    return "\n\n".join(p for p, at in parts if not at or at & here)


def _facts(e: Event) -> dict[str, str]:
    """What the prompt knows besides the texts: where, and who lists it (an organiser, a Facebook page's name, or a
    portal). A one-line text says little without them."""
    place = ", ".join(p for p in (e.location_name, e.town) if p)
    source = e.all_sources()[0].source_name.removeprefix("Facebook - ")
    return {k: v for k, v in (("Miejsce", place), ("Źródło", source)) if v}


def vague_place(e: Event) -> bool:
    """The event's place is its town at most: no venue, no address, no name but the town's. The description's answer
    may name the hall (GCKiB Skrzyszów's concert "w hali sportowej przy Szkole Podstawowej nr 1", 21.12.2026)."""
    return not e.venue and not e.address and (not e.location_name or norm_town(e.location_name) == norm_town(e.town))


PLACE_MAX = 120


def _place(value, e: Event) -> str | None:
    """A place or address from the answer: a short line, not the town again."""
    if not isinstance(value, str):
        return None
    value = " ".join(value.split()).strip(" .,;")
    return value if 3 <= len(value) <= PLACE_MAX and norm_town(value) != norm_town(e.town) else None


def _own_links(e: Event) -> set[str]:
    """The event's source pages and ticket link: shown as buttons, never put back into the text."""
    return {_link_id(u) for u in [r.url for r in e.all_sources()] + [e.tickets] if u}


def improve_descriptions(events: list[Event], ai: Gemini, now: datetime,
                         no_ai: set[str] | frozenset[str] = frozenset(), new: set[str] | None = None,
                         always: set[str] | frozenset[str] = frozenset(),
                         secondhand: set[str] | frozenset[str] = frozenset()) -> dict:
    """Give every upcoming event with 2+ distinct source texts, or with one text too long for the page, the
    AI description, from the cache or a new request. no_ai: ids of sources kept away from the AI.
    new: uids of events first seen in this build (no longer used: since 17.12.2026 every event's text is rewritten,
    published before or not). An event that cannot be shortened in its build (allowance used up) waits in
    cache/ai/shorten_pending.json until it is. always: ids of sources whose event-page text is always rewritten
    (ai_description: always). secondhand: ids of sources none of whose text is ever shown as it is
    (sources.yaml: secondhand). Returns counts for status.json."""
    from .pipeline import DESC_CHARS  # pipeline imports this module

    path, pending_path = ai.cache_dir / "descriptions.json", ai.cache_dir / "shorten_pending.json"
    last_path = ai.cache_dir / "descriptions_last.json"
    cache: dict[str, dict] = _load(path)
    last: dict[str, str] = _load(last_path)  # event uid -> the key of its last description
    pending: dict[str, float] = _load(pending_path)  # uid -> first seen
    stamp = time.time()

    todo: list[tuple[str, Event, list[tuple[str, str]]]] = []
    redo: list[tuple[str, Event, list[tuple[str, str]]]] = []  # a fallback model's answers, for a writer to redo
    # Events waiting for a rewrite they must have: what they show meanwhile (an `always` source's lead, the other
    # source's own text next to a secondhand one's, or nothing)
    leads: dict[int, str | None] = {}
    applied = kept_long = 0
    earlier: set[str] = set()  # keys of events shown with an earlier prompt's text meanwhile
    def back(answer: str, e: Event, texts: list[tuple[str, str]]) -> str:
        """with_contacts() for this event: a secondhand source's sentences and its own site never put back."""
        bare = {name for sid, name, _ in e.source_texts if sid in secondhand}
        hosts = {_host(r.url) for r in e.all_sources() if r.source_id in secondhand and r.url}
        # Not from a whole article (images.ARTICLE): its phone numbers and links are the bigger event's.
        own = [(name, t) for name, t in texts if not name.endswith(ARTICLE)]
        return with_contacts(answer, [(name, _own_branch(t, e)) for name, t in _lined(e, own)], _own_links(e), bare, hosts)

    writers = set(getattr(ai, "desc_models", None) or [])

    def provisional(entry: dict) -> bool:
        """Written by a fallback model (or before the model was noted, 17.12.2026), while the writers were used up:
        the lite models shorten every text, so a writer redoes it when one has quota."""
        return bool(writers) and entry.get("m") not in writers

    def use(entry: dict, e: Event, texts: list[tuple[str, str]]) -> None:
        """A cached answer on its event: the description, and the price and start time the texts stated where the
        event's own fields have none (a price only in prose: "Koszt udziału wynosi 65 zł od osoby", 17.12.2026).
        A fallback model's answer shorter than half the longest text is not shown: the text says more (an artist's
        biography cut to "Wernisaż wystawy rzeźby" in one line, 17.12.2026)."""
        # Measured against what the page can show (DESC_CHARS): a long article's half was more than any answer may be,
        # and an event of several long texts kept a source's raw text (20.12.2026).
        if not (provisional(entry) and len(entry["d"]) < WEAK_SHARE * min(DESC_CHARS, max(len(t) for _, t in texts))):
            e.description = back(entry["d"], e, texts)
        if not e.price and (p := _price(entry.get("p"))):
            e.price = p
        if eligible(e) and isinstance(entry.get("h"), str) and _HHMM.match(entry["h"]):
            apply_time(e, entry["h"].strip())
        if vague_place(e) and (place := _place(entry.get("pl"), e)):
            e.location_name, e.address = place, _place(entry.get("ad"), e) or e.address

    # While its rewrite waits, an event read from a Facebook post shows the post tidied (clean()), not the reading
    # AI's summary of it: the summary is one flat paragraph (Pupil Osiedlowy's contest, its numbered steps, prize
    # list and emoji run together, 21.12.2026). Not a post several events come from: each keeps its own summary.
    posts = {id(e): p for e in events if (p := summarised_post(e))}
    events_of = Counter(posts.values())

    for e in sorted(events, key=lambda e: e.start):
        if not e.in_main or e.all_sources()[0].source_id in no_ai:
            continue
        # Over: its answer from the cache if there is one, no new request. An all-day event is on till the midnight
        # after its last day (Event.over_at): a fair's description and programme matter most on its days (20.12.2026).
        past = e.over_at < now
        main = e.all_sources()[0].source_id
        if main in secondhand and e.description and not any(s == main and t.strip() for s, _, t in e.source_texts):
            # No lead from the list (the AI's extraction left it out): the text it has now is the page's.
            e.source_texts = [(main, e.all_sources()[0].source_name, e.description)] + e.source_texts
        page = page_text(e, main) if main in always else None
        texts = distinct_texts(e, no_ai, {main: page} if page else None)
        if not page and (own_page := page_text(e, main)):
            # Several sources too: the main source's text read from its page, not its lead (an exhibition's article
            # of 849 characters next to a portal's note gave a description of 174, 17.12.2026).
            # The event page's text: rewritten whatever its length (17.12.2026: texts left as the page had them lacked
            # the afisz's paragraphs, bold names and lists); shown as it came until then
            texts = distinct_texts(e, no_ai, {main: own_page})
            page = own_page
        retold = {name for sid, name, _ in e.source_texts if sid in secondhand}
        borrowed = any(name in retold for name, _ in texts)  # some of it is a secondhand source's: always rewritten
        must = bool(page) or borrowed
        if main in always and not page and not borrowed:
            continue  # only the lead: its page's text has not come yet, and is rewritten when it does (not twice)
        shorten = len(texts) == 1 and len(texts[0][1]) > DESC_CHARS
        # Every text is rewritten, a sentence of prose too (17.12.2026: one source's text was left as it came when it
        # read as prose, and those were the shortest, flattest descriptions). One prompt for all, short or long.
        short = len(texts) == 1 and len(texts[0][1]) < SHORT_CHARS and not page
        if not texts:
            continue
        if (post := posts.get(id(e))) and events_of[post] == 1 and main not in secondhand \
                and (tidy := clean(post, EMOJI_MAX)):
            e.description = tidy  # an answer below takes its place
        if main in secondhand:
            leads[id(e)] = None  # nothing of its own text: no description until the AI's comes
        elif page and (main in always or messy(page)):  # not shown raw: the source's lead until the rewrite comes
            leads[id(e)] = next(t for s, _, t in e.source_texts if s == main)
        elif borrowed:
            leads[id(e)] = e.description  # the main source's own text (dedup never fills it from a secondhand one)
        key = _key(e, texts, DESC_VERSION, _facts(e))
        # An earlier prompt's answer meanwhile: short texts had their own prompt, keyed with the place and source too
        # Each earlier prompt's answer under both forms of its key: with the event's facts (place, source: keys since
        # 17.12.2026) and without them (before). Without the first form, every prompt change since 17.12 lost all
        # earlier answers and the queue started from nothing (676 waiting on 18.12; review 21.12.2026).
        befores = [_key(e, texts, v, _facts(e)) for v in SHORT_VERSIONS_BEFORE] if short else \
            [k for v in DESC_VERSIONS_BEFORE for k in (_key(e, texts, v, _facts(e)), _key(e, texts, v))]
        old = next((k for k in befores if k in cache), None)
        # Else the event's last description, written from its texts as they were before one of them changed: a
        # fair reported by five sources went back to a source's raw text whenever any of them changed (20.12.2026).
        old = old or (k if (k := last.get(e.uid)) in cache else None)
        if key in cache:
            use(cache[key], e, texts)
            cache[key]["t"] = stamp
            last[e.uid] = key
            applied += 1
            if provisional(cache[key]) and not past:
                redo.append((key, e, texts))
        elif old:  # described with an earlier prompt or texts: that text until the current answer comes
            use(cache[old], e, texts)
            cache[old]["t"] = stamp
            if not past:
                earlier.add(key)
                todo.append((key, e, texts))
        elif past:  # no new request for it: what it shows while waiting, if it must not show its own
            if id(e) in leads:
                e.description = leads[id(e)]
        else:
            todo.append((key, e, texts))

    # Short texts 10 to a request, the rest 4, soonest events first; then a fallback model's answers to redo, by the
    # writers only (once they are used up, a fallback would only write another of the same).
    shorts = {key for key, e, texts in todo + redo
              if len(texts) == 1 and len(texts[0][1]) < SHORT_CHARS and id(e) not in leads}

    def batched(group):
        out = [b for kind, size in ((False, BATCH), (True, SHORT_BATCH))
               for part in [[t for t in group if (t[0] in shorts) == kind]]
               for b in (part[i:i + size] for i in range(0, len(part), size))]
        return sorted(out, key=lambda b: b[0][1].start)

    # The writers' requests where they add most (user, 21.12.2026: ~60 a day on the free tier): events with no text of
    # their own first, then a fallback model's texts to redo, and last a good text that only an earlier prompt wrote.
    fresh = [t for t in todo if t[0] not in earlier]
    rewrite = [t for t in todo if t[0] in earlier]
    batches, again, later = batched(fresh), batched(redo), batched(rewrite)
    redoing = {id(b) for b in again}
    # Those that show a description already take only what the reserve leaves of the day (ai.desc_rewrite_left): a
    # prompt change sent ~500 back and the day's allowance went on them, the day's new events waiting for the next.
    shown = redoing | {id(b) for b in later}
    held: set[str] = set()
    batches += again + later
    written: set[str] = set()
    deadline = time.monotonic() + DESC_MINUTES * 60
    blocked = threading.Event()  # one request got no answer from any model: the rest are not sent

    def ask(batch) -> dict[str, str] | None:
        if blocked.is_set() or time.monotonic() > deadline:
            return None
        if id(batch) in shown and not getattr(ai, "desc_rewrite_left", lambda: True)():
            held.update(key for key, _, _ in batch)
            return None
        items = [{"id": str(i), "title": e.title, "texts": texts, "facts": _facts(e)} for i, (_, e, texts) in enumerate(batch)]
        if id(batch) in redoing:
            return ai.describe(items, writers_only=True)  # None: the writers are used up, the others may go on
        answer = ai.describe(items)
        if answer is None:
            blocked.set()
        return answer

    # The writer models side by side (ai.desc_parallel, each its own quota), soonest events first.
    with ThreadPoolExecutor(max_workers=getattr(ai, "desc_parallel", 1)) as pool:
        answers = list(zip(batches, pool.map(ask, batches if ai.enabled else [])))
    for batch, answer in answers:
        if answer is None:  # blocked (allowance, quota, time): these keep the main source's description
            continue
        sent = {key: texts for key, _, texts in batch}
        for i, (key, e, _) in enumerate(batch):
            emoji = EMOJI_MAX * any(_PICTO.search(t) for _, t in sent[key])
            got = answer.get(str(i)) or ""
            got = got if isinstance(got, dict) else {"d": got}
            text = clean(got.get("d") or "", emoji)
            if text:
                # the answer as it came: with_contacts() is applied on use
                cache[key] = {"d": text, "t": stamp, **{k: got[k] for k in ("p", "h", "pl", "ad", "m") if got.get(k)}}
                use(cache[key], e, sent[key])
                last[e.uid] = key
                written.add(key)
    for key, e, _ in todo:  # not rewritten yet: the lead, not the page's raw text (an earlier prompt's answer stays)
        if key not in written and key not in earlier and id(e) in leads:
            e.description = leads[id(e)]
    waiting = sum(key not in written for key, _, _ in todo)  # written holds the fallback models' texts done again too
    if todo:
        log.info("AI descriptions: %d new, %d waiting for the next run", len(written), waiting)

    # Still waiting to be shortened: carried to the next build, however long that takes.
    pending = {e.uid: pending.get(e.uid, stamp) for key, e, texts in todo
               if key not in written and len(texts) == 1 and key not in shorts}
    cache = {k: v for k, v in cache.items() if stamp - v["t"] < KEEP_DAYS * 86400}
    path.write_text(json.dumps(cache, ensure_ascii=False))
    last_path.write_text(json.dumps({u: k for u, k in last.items() if k in cache}))
    pending_path.write_text(json.dumps(pending))
    return {"descriptions_ai": applied + len(written), "descriptions_new": len(written),
            "descriptions_earlier": len(earlier - written),
            "descriptions_waiting": waiting,
            # waiting with no description at all, and with an earlier one shown meanwhile
            "descriptions_waiting_new": len({k for k, _, _ in todo if k not in earlier} - written),
            "descriptions_waiting_earlier": len(earlier - written),
            "descriptions_reserve_held": len(held - written),
            "descriptions_to_redo": len({k for k, _, _ in redo} - written), "descriptions_long_kept": kept_long}


def _load(path) -> dict:
    """The cached answers; one written before clean() undid escaped line breaks or split a one-line answer's heading
    and items is repaired, not asked for again."""
    try:
        cache = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    for entry in cache.values():
        if isinstance(entry, dict) and isinstance(entry.get("d"), str):
            entry["d"] = _unflatten(_unescape(entry["d"]))  # and one on a single line (21.12.2026)
    return cache
