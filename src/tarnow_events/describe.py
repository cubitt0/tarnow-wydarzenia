"""Better descriptions, written by Gemini from the sources' own texts.

After dedup an event keeps every source's own text (Event.source_texts). Two kinds of event get one:
- several sources say something different: one description from all of them;
- one source's text is longer than the page shows (pipeline.DESC_CHARS): shortened to what matters,
  instead of being cut mid-text. The page still links "Czytaj dalej" to the main source (Event.desc_more).
Polish prose in a little Markdown (paragraphs, ### headings, - lists, **bold**, *italic*: mdtext.py renders it),
emoji only where the organiser used them, at most EMOJI_MAX (the prompt asks; clean() makes sure) and no dashes as punctuation (clean() replaces them). Sources with `ai_description: false` (sources.yaml) are left out: their texts are never
sent, and an event whose main source is one of them keeps its text as it is.
Sources with `ai_description: always` give only a lead and have the whole text on each event's page (images.full_text):
that page's text is always rewritten, short or long, new event or not, and until it is the
event shows the source's lead, never the page's raw text.
A secondhand source (option secondhand) is stricter: none of its text is shown as it is, not
even its lead. An event with any of its text is always rewritten (one text alone, short or long, under the prompt
its length calls for), and until it is, the event shows its other source's own text, or no description. From its
text only bare contacts and links are put back, never its sentences, and never a link to its own site.
Events already under way (an all-day one from midnight) get their cached answer too, but no new request.

A third kind: one source with only a line or two (SHORT_CHARS: "Warsztaty szydełkowania zatytułowane Brzask", a
tournament's "Wpisowe: 20 PLN / Start: 17:30 / Format: Swiss") is rewritten as a short, clear description of what
the event is, under its own prompt (ai.SHORT_PROMPT, 20 to a request), from the event page's text where the page
said more (images.full_text). Links the answer leaves out (sign-up, rules) are put back under it, like contacts.
And a text written in emoji lines (a Facebook post, a trip programme: messy()) is rewritten like several
sources' texts; one that came from the event's page shows the source's lead until it is.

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
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from urllib.parse import urlsplit

from .ai import DESC_VERSION, DESC_VERSIONS_BEFORE, SHORT_VERSION, Gemini
from .mdtext import CONTACT, LINK
from .models import Event

log = logging.getLogger(__name__)

BATCH = 10  # events per request
SHORT_BATCH = 20  # short texts: their answers are short too
SHORT_CHARS = 300  # one source's text shorter than this is rewritten (SHORT_PROMPT)
TEXT_MAX = 6000  # characters of one source's text sent along (a long one is sent whole to be shortened)
MIN_LEN = 40  # shorter answers are not descriptions
KEEP_DAYS = 60  # cache entries not used for this long are dropped
DESC_MINUTES = 30  # no new request after this long: the build has 60 minutes, the rest waits for the next one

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


def clean(text: str, emoji: int = 0) -> str | None:
    """The model's answer as published: no dashes as punctuation, no links; of Markdown only what mdtext.py shows
    (one heading level "### ", "- " lists, **bold**, *italic*); emoji: at most this many (_few_emoji), else none.
    None when nothing usable is left."""
    t = _MD_LINK.sub(r"\1", text or "")  # a link's words stay (with_contacts() puts links back)
    t = _few_emoji(t, emoji) if emoji else _EMOJI.sub("", t)
    t = re.sub(r"\s*[—―]\s*", ", ", t)  # em dash
    t = re.sub(r"[ \t]+–[ \t]+", ", ", t)  # en dash used as a dash; "18:00–20:00" stays
    t = _URL.sub("", t)
    t = t.replace("__", "")
    t = re.sub(r"(?m)^[ \t]*#{1,6}[ \t]*(?=\S)", "### ", t)  # one heading level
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


def _key(e: Event, texts: list[tuple[str, str]], version: str = DESC_VERSION, facts: dict | None = None) -> str:
    raw = json.dumps([version, e.title, texts] + ([facts] if facts else []), ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


_LABEL_LINE = re.compile(r"^[^\w\n]*[\w ]{2,25}:[ \t]*\S", re.M)  # "Wpisowe: 20 PLN", "🎟️ Bilet: 40 zł"
_FULL_SENTENCE = re.compile(r"(?:\S+\s+){5,}\S*[.!?…](?:\s|$)")  # six words or more, ending as a sentence does


def prose(text: str) -> bool:
    """The text reads as sentences, which the short prompt would only reword (most short texts were written by
    the sources' own AI: describe.SHORT_CHARS): not "label: value" lines, not emoji, not a mere fragment."""
    return len(_LABEL_LINE.findall(text)) < 2 and len(_PICTO.findall(text)) < 2 and bool(_FULL_SENTENCE.search(text))


MESSY_EMOJI = 3


def messy(text: str) -> bool:
    """A text written for Facebook ("🚌 PROGRAM WYCIECZKI:", "⏰ Godz. 07:30 – wyjazd", "🎁 Co na Was czeka? 🎄 …"):
    the AI rewrites it under the description prompt, as it does several sources' texts."""
    return len(_PICTO.findall(text)) >= MESSY_EMOJI


def _text_of(e: Event, texts: list[tuple[str, str]]) -> str:
    """The one text with its line breaks (distinct_texts() joins lines): the event page's, or the source's own."""
    return _lined(e, texts)[0][1]


def _lined(e: Event, texts: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """texts as the sources wrote them, with their line breaks, which distinct_texts() joins (the cache key stays
    the same): with_contacts() takes a sentence or a line ("Zapisy: https://melee.gg/…"), not the whole run."""
    raws = [e.description or ""] + [t for _, _, t in e.source_texts if t]
    out = []
    for name, flat in texts:
        out.append((name, next((r for r in raws if " ".join(r.split())[:len(flat)] == flat and flat), flat)))
    return out


def _facts(e: Event) -> dict[str, str]:
    """What the short prompt knows besides the text: where, and who lists it (an organiser, a Facebook page's
    name, or a portal)."""
    place = ", ".join(p for p in (e.location_name, e.town) if p)
    source = e.all_sources()[0].source_name.removeprefix("Facebook - ")
    return {k: v for k, v in (("Miejsce", place), ("Źródło", source)) if v}


def _own_links(e: Event) -> set[str]:
    """The event's source pages and ticket link: shown as buttons, never put back into the text."""
    return {_link_id(u) for u in [r.url for r in e.all_sources()] + [e.tickets] if u}


def improve_descriptions(events: list[Event], ai: Gemini, now: datetime,
                         no_ai: set[str] | frozenset[str] = frozenset(), new: set[str] | None = None,
                         always: set[str] | frozenset[str] = frozenset(),
                         secondhand: set[str] | frozenset[str] = frozenset()) -> dict:
    """Give every upcoming event with 2+ distinct source texts, or with one text too long for the page, the
    AI description, from the cache or a new request. no_ai: ids of sources kept away from the AI.
    new: uids of events first seen in this build. Only those get a long text shortened; events published
    before keep their text (cut on the page, with "Czytaj dalej"). None: every event counts as new.
    A new event that cannot be shortened in its first build (allowance used up) waits in
    cache/ai/shorten_pending.json until it is. always: ids of sources whose event-page text is always rewritten
    (ai_description: always). secondhand: ids of sources none of whose text is ever shown as it is
    (sources.yaml: secondhand). Returns counts for status.json."""
    from .pipeline import DESC_CHARS  # pipeline imports this module

    path, pending_path = ai.cache_dir / "descriptions.json", ai.cache_dir / "shorten_pending.json"
    cache: dict[str, dict] = _load(path)
    pending: dict[str, float] = _load(pending_path)  # uid -> first seen
    stamp = time.time()

    todo: list[tuple[str, Event, list[tuple[str, str]]]] = []
    # Events waiting for a rewrite they must have: what they show meanwhile (an `always` source's lead, the other
    # source's own text next to a secondhand one's, or nothing)
    leads: dict[int, str | None] = {}
    applied = kept_long = 0
    earlier: set[str] = set()  # keys of events shown with an earlier prompt's text meanwhile
    def back(answer: str, e: Event, texts: list[tuple[str, str]]) -> str:
        """with_contacts() for this event: a secondhand source's sentences and its own site never put back."""
        bare = {name for sid, name, _ in e.source_texts if sid in secondhand}
        hosts = {_host(r.url) for r in e.all_sources() if r.source_id in secondhand and r.url}
        return with_contacts(answer, _lined(e, texts), _own_links(e), bare, hosts)

    for e in sorted(events, key=lambda e: e.start):
        if not e.in_main or e.all_sources()[0].source_id in no_ai:
            continue
        # Under way or over: its answer from the cache if there is one (an all-day event's own day), no new request.
        past = (e.end or e.start) < now
        main = e.all_sources()[0].source_id
        if main in secondhand and e.description and not any(s == main and t.strip() for s, _, t in e.source_texts):
            # No lead from the list (the AI's extraction left it out): the text it has now is the page's.
            e.source_texts = [(main, e.all_sources()[0].source_name, e.description)] + e.source_texts
        page = page_text(e, main) if main in always else None
        texts = distinct_texts(e, no_ai, {main: page} if page else None)
        if len(texts) == 1 and not page and (own_page := page_text(e, main)):
            texts = distinct_texts(e, no_ai, {main: own_page})  # the event page's text, which the page shows
            if messy(own_page):  # rewritten whatever its length, like an `always` source's; the source's lead until then
                page = own_page
        retold = {name for sid, name, _ in e.source_texts if sid in secondhand}
        borrowed = any(name in retold for name, _ in texts)  # some of it is a secondhand source's: always rewritten
        must = bool(page) or borrowed
        shorten = len(texts) == 1 and len(texts[0][1]) > DESC_CHARS
        short = len(texts) == 1 and len(texts[0][1]) < SHORT_CHARS and not page \
            and (borrowed or not prose(_text_of(e, texts)))
        raw = len(texts) == 1 and not short and messy(_text_of(e, texts))  # a Facebook post's emoji list
        if not (len(texts) >= 2 or shorten or short or must or raw):
            continue
        if main in secondhand:
            leads[id(e)] = None  # nothing of its own text: no description until the AI's comes
        elif page:
            leads[id(e)] = next(t for s, _, t in e.source_texts if s == main)
        elif borrowed:
            leads[id(e)] = e.description  # the main source's own text (dedup never fills it from a secondhand one)
        if short:  # a prompt of its own, which knows the event's place and organiser too
            key = _key(e, texts, SHORT_VERSION, _facts(e))
            if key in cache:
                e.description = back(cache[key]["d"], e, texts)
                cache[key]["t"] = stamp
                applied += 1
            elif past:
                if id(e) in leads:
                    e.description = leads[id(e)]
            else:
                todo.append((key, e, texts))
            continue
        key = _key(e, texts)
        old = next((k for k in (_key(e, texts, v) for v in DESC_VERSIONS_BEFORE) if k in cache), None)
        if key in cache:
            e.description = back(cache[key]["d"], e, texts)
            cache[key]["t"] = stamp
            applied += 1
        elif old:  # described with an earlier prompt: that text until the current prompt's answer comes
            e.description = back(cache[old]["d"], e, texts)
            cache[old]["t"] = stamp
            if not past:
                earlier.add(key)
                todo.append((key, e, texts))
        elif past:  # no new request for it: what it shows while waiting, if it must not show its own
            if id(e) in leads:
                e.description = leads[id(e)]
        elif shorten and not must and new is not None and e.uid not in new and e.uid not in pending:
            kept_long += 1  # published before: its text stays as it was
        else:
            todo.append((key, e, texts))

    # Requests of one kind each (short texts have their own prompt), soonest events first.
    shorts = {key for key, e, texts in todo if key == _key(e, texts, SHORT_VERSION, _facts(e))}
    batches = [b for kind, size in ((False, BATCH), (True, SHORT_BATCH))
               for group in [[t for t in todo if (t[0] in shorts) == kind]]
               for b in (group[i:i + size] for i in range(0, len(group), size))]
    batches.sort(key=lambda b: b[0][1].start)
    written: set[str] = set()
    deadline = time.monotonic() + DESC_MINUTES * 60
    blocked = threading.Event()  # one request got no answer from any model: the rest are not sent

    def ask(batch) -> dict[str, str] | None:
        if blocked.is_set() or time.monotonic() > deadline:
            return None
        short = batch[0][0] in shorts
        items = [{"id": str(i), "title": e.title, "texts": texts, **({"facts": _facts(e)} if short else {})}
                 for i, (_, e, texts) in enumerate(batch)]
        answer = ai.describe(items, short=True) if short else ai.describe(items)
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
        short = batch[0][0] in shorts
        for i, (key, e, _) in enumerate(batch):
            emoji = 0 if short else EMOJI_MAX * any(_PICTO.search(t) for _, t in sent[key])
            text = clean(answer.get(str(i), ""), emoji)
            if text:
                cache[key] = {"d": text, "t": stamp}  # the answer as it came: with_contacts() is applied on use
                e.description = back(text, e, sent[key])
                written.add(key)
    for key, e, _ in todo:  # not rewritten yet: the lead, not the page's raw text (an earlier prompt's answer stays)
        if key not in written and key not in earlier and id(e) in leads:
            e.description = leads[id(e)]
    if todo:
        log.info("AI descriptions: %d new, %d waiting for the next run", len(written), len(todo) - len(written))

    # Still waiting to be shortened: carried to the next build, however long that takes.
    pending = {e.uid: pending.get(e.uid, stamp) for key, e, texts in todo
               if key not in written and len(texts) == 1 and key not in shorts}
    cache = {k: v for k, v in cache.items() if stamp - v["t"] < KEEP_DAYS * 86400}
    path.write_text(json.dumps(cache, ensure_ascii=False))
    pending_path.write_text(json.dumps(pending))
    return {"descriptions_ai": applied + len(written), "descriptions_new": len(written),
            "descriptions_earlier": len(earlier - written),
            "descriptions_waiting": len(todo) - len(written), "descriptions_long_kept": kept_long}


def _load(path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
