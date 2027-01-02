"""The last build's results, kept in the build cache (cache/last_run/), so a build can redo only a part of the work.

- sources.json.gz: every source's events as it returned them, with its stats and when it was read. A build that
  fetches only some sources (`run --sources …`) takes the others' events from here.
- final.json.gz: the finished events (merged, described, categorised) before the site is written, the stats and
  the build's summary. `site` writes the site from them: no fetching, no AI.
- read.json.gz, merge.json.gz: what the build's stages hand on (pipeline.py).
- wanted.json: the pages the build asked the proxy for besides the sources' own, so a partial build still asks
  for them (sources read from this file asked for them when they were fetched).

Events are stored whole (priority and source texts too): this is the build's cache, not the published site.
"""

from __future__ import annotations

import gzip
import json
import logging
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .models import Event, SourceRef

log = logging.getLogger(__name__)

DIR = "last_run"
SOURCES, FINAL, WANTED, GONE = "sources.json.gz", "final.json.gz", "wanted.json", "gone.json"


def dump(e: Event) -> dict:
    d = asdict(e)
    d["start"] = e.start.isoformat()
    d["end"] = e.end.isoformat() if e.end else None
    return d


def restore(d: dict) -> Event:
    d = {k: v for k, v in d.items() if k in Event.__dataclass_fields__}  # fields dropped since are ignored
    d["start"] = datetime.fromisoformat(d["start"])
    d["end"] = datetime.fromisoformat(d["end"]) if d.get("end") else None
    if d["end"] and not d.get("all_day") and d["end"] <= d["start"]:
        d["end"] = None  # saved before 2.01.2027 with an all-day copy's end (dedup._end_for)
    d["source"] = SourceRef(**d["source"])
    d["sources"] = [SourceRef(**r) for r in d.get("sources") or []]
    d["source_texts"] = [tuple(t) for t in d.get("source_texts") or []]
    return Event(**d)


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(gzip.compress(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0))
    tmp.replace(path)


def _read(path: Path):
    try:
        return json.loads(gzip.decompress(path.read_bytes()))
    except FileNotFoundError:
        return None
    except (OSError, EOFError, ValueError) as e:
        log.warning("snapshot %s unreadable: %s", path.name, e)
        return None


def source_records(fetched: dict[str, list[Event]], stats: dict[str, dict], reused: dict[str, dict] | None = None,
                   cfgs: dict[str, str] | None = None, sources: dict | None = None) -> dict[str, dict]:
    """fetched: this build's sources and their events (dumped before anything changes them); reused: entries
    taken from the last snapshot, stored again as they were (with their own time). sources: the adapters that read them,
    which alone know the kind of place an event was listed by ("kinds": {its address: Source.venue_kind()})."""
    now = time.time()
    data = dict(reused or {})
    for sid, events in fetched.items():
        src = (sources or {}).get(sid)
        kinds = {e.source.url: list(k) for e in events if any(k := src.venue_kind(e))} if src else {}
        data[sid] = {"t": now, "stats": stats.get(sid, {}), "events": [dump(e) for e in events],
                     **({"cfg": cfgs[sid]} if cfgs and sid in cfgs else {}), **({"kinds": kinds} if kinds else {})}
    return data


def save_records(cache_dir: Path, records: dict[str, dict]) -> None:
    _write(cache_dir / DIR / SOURCES, records)


def save_sources(cache_dir: Path, fetched: dict[str, list[Event]], stats: dict[str, dict],
                 reused: dict[str, dict] | None = None, cfgs: dict[str, str] | None = None) -> None:
    save_records(cache_dir, source_records(fetched, stats, reused, cfgs))


def save_stage(cache_dir: Path, name: str, data: dict) -> None:
    """What a stage of the build (pipeline.py) leaves for the next one, which may be another job."""
    _write(cache_dir / DIR / f"{name}.json.gz", data)


def load_stage(cache_dir: Path, name: str) -> dict | None:
    return _read(cache_dir / DIR / f"{name}.json.gz")


def load_sources(cache_dir: Path) -> dict[str, dict]:
    """source id -> {"t", "stats", "events": [dumped events]}; {} when there is none."""
    return _read(cache_dir / DIR / SOURCES) or {}


def save_final(cache_dir: Path, events: list[Event], stats: dict, summary: dict, uids: dict | None = None,
               mode: str = "full") -> None:
    """uids: those given to the events (dedup.py), for the site's state.json."""
    _write(cache_dir / DIR / FINAL, {"t": time.time(), "events": [dump(e) for e in events], "stats": stats,
                                     "summary": summary, "uids": uids or {}, "mode": mode})


def load_final(cache_dir: Path) -> dict | None:
    data = _read(cache_dir / DIR / FINAL)
    if data:
        data["events"] = [restore(d) for d in data["events"]]
    return data


def save_wanted(cache_dir: Path, wanted: dict[str, dict], lane: str = "", gone=()) -> None:
    """lane: a part of the city's pages keeps a list of its own. gone: the pages the proxy gave up."""
    path = cache_dir / DIR / _lane(WANTED, lane)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(wanted, ensure_ascii=False))
    path.with_name(_lane(GONE, lane)).write_text(json.dumps(sorted(gone), ensure_ascii=False))


def _lane(name: str, lane: str) -> str:
    return name.replace(".", f"-{lane}.") if lane else name


def load_wanted(cache_dir: Path, lane: str = "") -> dict[str, dict]:
    try:
        return json.loads((cache_dir / DIR / _lane(WANTED, lane)).read_text())
    except (FileNotFoundError, ValueError):
        return {}


def load_gone(cache_dir: Path, lane: str = "") -> list[str]:
    try:
        return json.loads((cache_dir / DIR / _lane(GONE, lane)).read_text())
    except (FileNotFoundError, ValueError):
        return []


VIA_PROXY = "via:proxy"


def via_proxy(c) -> bool:
    """A source whose pages the proxy fetches: marked `proxy:`, or a Facebook wall (only ever read by the proxy)."""
    return bool(c.options.get("proxy")) or c.type == "facebook_posts"


def select(configs, wanted: set[str]) -> set[str]:
    """Source ids named by id or by type ("type:facebook_posts") or by group ("group:facebook"); "via:proxy": every
    source the proxy fetches for (a build started by the proxy after it sent new copies)."""
    out: set[str] = set()
    for c in configs:
        if c.id in wanted or f"type:{c.type}" in wanted or f"group:{c.group}" in wanted \
                or (VIA_PROXY in wanted and via_proxy(c)):
            out.add(c.id)
    unknown = {w for w in wanted if not w.startswith(("type:", "group:")) and w != VIA_PROXY
               and w not in {c.id for c in configs}}
    for w in sorted(unknown):
        log.warning("snapshot: no source %r", w)
    return out


def export_public(cache_dir: Path, out_dir: Path) -> str:
    """The snapshots without what is not public: the owner's own events (their form's rows, OWN_PRIORITY) and their
    Drive picture addresses. For the build's artifact, which anyone signed in to GitHub can download (the repository
    is public): the rest is on the site already, or the public pages' own texts."""
    from .dedup import OWN_PRIORITY
    from .mirror import is_private

    def public(d: dict) -> dict | None:
        if (d.get("priority") or 0) >= OWN_PRIORITY:
            return None
        if is_private(d.get("image")):
            d["image"] = None
        d["images"] = [i for i in d.get("images") or [] if not is_private(i)]
        return d

    out_dir.mkdir(parents=True, exist_ok=True)
    kept = 0
    final = _read(cache_dir / DIR / FINAL)
    if final:
        final["events"] = [d for d in (public(x) for x in final["events"]) if d]
        kept = len(final["events"])
        _write(out_dir / FINAL, final)
    sources = _read(cache_dir / DIR / SOURCES)
    if sources:
        for rec in sources.values():
            if isinstance(rec, dict) and isinstance(rec.get("events"), list):
                rec["events"] = [d for d in (public(x) for x in rec["events"]) if d]
        _write(out_dir / SOURCES, sources)
    return f"snapshot exported: {kept} finished events"
