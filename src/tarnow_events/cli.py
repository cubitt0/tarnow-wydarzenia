from __future__ import annotations

import argparse
import json
import logging
import time

from .config import Settings, load_sources
from .mirror import is_private, shown
from . import stages
from .pipeline import FORGET, city, merge, read, run, site, texts
from .sources import REGISTRY

LIVE_SITE = "https://tarnow-wydarzenia.pl"


def promo_check(settings: Settings, site: str) -> None:
    """What the next build will do with each of the owner's promotion rows:
    the event found, the banner's days, the corrections, the pictures, anything that would look wrong. Reads
    the site's published page archive (no scraping); copies pictures into a temporary folder only. Never
    prints a Sheet or Drive address."""
    import tempfile
    from datetime import datetime, timedelta
    from pathlib import Path

    from . import archive, http, promo
    from .geo import Geocoder
    from .mirror import mirror_pictures
    from .models import TZ
    from .pipeline import locate
    from .venues import assign_venues

    logging.getLogger("tarnow_events.mirror").setLevel(logging.WARNING)  # the report below says it per picture
    if not settings.promo_csv:
        print("Brak TE_PROMO_CSV (w .env lub w sekretach): nie ma czego sprawdzać.")
        return
    now = datetime.now(TZ)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        try:
            (tmp / archive.FILE).write_bytes(http.get(f"{site}/{archive.FILE}", bare=True).content)
        except Exception as e:  # noqa: BLE001
            print(f"Nie udało się pobrać archiwum stron z {site} ({type(e).__name__}).")
            return
        arch = archive.load(tmp / archive.FILE)
        events = []
        for rec in arch.values():
            e = archive.restore(rec["event"])
            if not rec.get("gone") and e.over_at >= now - timedelta(days=1):
                events.append(e)
        promos, problems = promo.read(settings, arch, events)
        cfgs = {c.id: c for c in load_sources(settings.sources_file)}
        geo = Geocoder(settings.cache_dir, online=False)  # the geocoder's cache only: a check makes no lookups

        def relocate(e):
            cfg = cfgs.get(e.source.source_id)
            dist = locate(e, cfg, geo, settings.radius_km) if cfg else None
            assign_venues([e])
            return dist

        promo.apply_fixes(promos, events, relocate, settings.radius_km)
        extra = {u: None for p in promos for u in p.fix.pictures}
        index: dict = {}  # original address -> {"size": [w, h], …}, as mirror.py measured it
        if extra:
            mirror_pictures([], {}, tmp / "out", tmp / "cache", settings.public_base_url, extra=extra)
            index = json.loads((tmp / "cache" / "img" / "index.json").read_text())["urls"]
        promo.apply_pictures(promos, events, extra)

    by_uid = {e.uid: e for e in events}
    today = now.date()
    live = {p.uid for p in promo.live(promos, today)}
    print(f"Promocje: {len(promos)} wierszy właściciela z wydarzeniem w kalendarzu ({site}).")
    for line in problems:
        print(f"  ! {line}")
    for p in promos:
        e = by_uid[p.uid]
        state = ("wyłączona" if p.off else "baner widoczny dziś" if p.uid in live and p.start <= today
                 else "baner od jutra" if p.uid in live else "zakończona" if p.end < today
                 else f"baner od {p.start:%d.%m.%Y}")
        title = p.title or e.title
        print(f"\nWiersz {p.row} · {e.title} · /{p.path}")
        print(f"  promocja: {p.start:%d.%m.%Y} – {p.end:%d.%m.%Y} · {state}")
        print(f"  baner: tytuł „{title}” ({len(title)} znaków) · tekst: {len(p.banner or '')} znaków")
        for line in p.changes:
            print(f"  zmiana: {line}")
        for i, url in enumerate(p.fix.pictures, 1):
            size = (index.get(url) or {}).get("size")
            verdict = "użyte" if extra.get(url) else "za małe" if size else "nie do pobrania"
            print(f"  zdjęcie {i}: {'×'.join(map(str, size)) if size else '?'} – {verdict}")
        for line in p.warnings:
            print(f"  uwaga: {line}")


def main() -> None:
    ap = argparse.ArgumentParser(prog="tarnow-events")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="fetch all sources and write the .ics feeds")
    r.add_argument("--only", help="comma-separated source ids")
    r.add_argument("--no-ai", action="store_true", help="skip Gemini-based sources")
    r.add_argument("--every", type=int, default=0, help="repeat every N seconds (docker mode)")
    r.add_argument("--sources", help="fetch only these (comma-separated ids, type:<type>, group:<group>, via:proxy: "
                                     "the sources the proxy fetches for); the other sources' events come from the "
                                     "last build's snapshot in the cache")
    r.add_argument("--forget", help="read again, for the --sources ones (all sources without --sources): "
                                    "pages (the events' own pages: pictures, hours, texts), ai (the AI's answers)")

    # The build's stages one by one, as the workflow's jobs run them (pipeline.py); each starts from what the one before left.
    rd = sub.add_parser("read", help="stage 1: read the sources (--sources, --event: only these), nothing else")
    rd.add_argument("--sources", help="as in run")
    rd.add_argument("--event", help="one event, by the address of its page on the site: only its sources are read, and in the "
                                    "next stages only it is worked on")
    rd.add_argument("--forget", help="as in run")
    sub.add_parser("merge", help="stage 2: join the sources' events and complete them from their own pages")
    sub.add_parser("texts", help="stage 3: the AI's descriptions, audiences, posters")
    ct = sub.add_parser("city", help="one part of the city's pages, read apart from the events; exit 1 when it failed")
    ct.add_argument("part", choices=list(stages.CITY))
    sub.add_parser("site", help="the last stage of every build: write the site from the finished events and the city's data "
                                "as they are (no fetching, no AI)")

    c = sub.add_parser("check", help="run one source and print what it returns (no output files)")
    c.add_argument("source_id")

    sub.add_parser("list", help="list configured sources")
    pc = sub.add_parser("promo-check", help="check the owner's promotion rows against the published site "
                                           "(nothing is written to public/)")
    pc.add_argument("--site", default=LIVE_SITE, help=f"the site whose archive the links are checked against ({LIVE_SITE})")
    cmp = sub.add_parser("compare", help="the new events.json against the live one: what upcoming events lost; exit 1 "
                                         "when too much (TE_ACCEPT_CHANGES=1 lets it through)")
    cmp.add_argument("old")
    cmp.add_argument("new")
    cmp.add_argument("--out", help="write the full comparison here (JSON)")
    q = sub.add_parser("quality", help="the owner's quality report on the built events: scores per source, the worst "
                                       "events, what was dropped and what changed (write it outside public/)")
    q.add_argument("events", help="the built events.json (its pictures are read from img/ beside it)")
    q.add_argument("out_dir")
    q.add_argument("--previous", help="the last report: its folder (quality.json, first_seen.json.gz) or quality.json")
    q.add_argument("--live", help="the live site's events.json, to say whether the build may replace it")
    q.add_argument("--img-dir", help="our copies of the pictures (default: img/ beside events.json)")
    ex = sub.add_parser("export-snapshot", help="the last build's snapshot without the owner's private events, "
                                                "for the build's artifact")
    ex.add_argument("out_dir")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = Settings.from_env()

    if args.cmd == "compare":
        import os
        import sys
        from pathlib import Path

        from . import compare
        diff = compare.run(Path(args.old), Path(args.new), Path(args.out) if args.out else None)
        for line in compare.summary(diff):
            print(line)
        if diff["held"] and os.environ.get("TE_ACCEPT_CHANGES") not in ("1", "true"):
            print("::error::the build lost too much against the live site; deploy held (accept_changes lets it through)")
            sys.exit(1)
        return
    if args.cmd == "quality":
        from datetime import datetime
        from pathlib import Path

        from . import mirror, quality, run_report
        from .models import TZ
        report = quality.run(Path(args.events), Path(args.out_dir), datetime.now(TZ),
                             Path(args.previous) if args.previous else None,
                             Path(args.img_dir) if args.img_dir else None,
                             settings.cache_dir / mirror.FOLDER / "index.json",
                             settings.cache_dir / quality.DROPPED_FILE, settings.public_base_url,
                             run_report.collect(Path(args.events), Path(args.live) if args.live else None))
        print(quality.counts(report))  # numbers only: the build's log is public
        return
    if args.cmd == "export-snapshot":
        from pathlib import Path

        from . import snapshot
        print(snapshot.export_public(settings.cache_dir, Path(args.out_dir)))
        return
    if args.cmd == "list":
        for s in load_sources(settings.sources_file):
            print(f"{'+' if s.enabled else '-'} {s.id:34} {s.type:8} {s.group:12} {s.url}")
    elif args.cmd == "check":
        cfg = next(s for s in load_sources(settings.sources_file) if s.id == args.source_id)
        for ev in REGISTRY[cfg.type](cfg, settings).fetch():
            print(json.dumps({
                "title": ev.title, "start": ev.start.isoformat(), "all_day": ev.all_day,
                "end": ev.end.isoformat() if ev.end else None, "where": ev.location_line(),
                # A Drive address from the owner's forms is private: shown by its short hash only (mirror.shown).
                "url": ev.source.url, "cat": ev.categories, "image": shown(ev.image) if is_private(ev.image)
                else ev.image or ev.listing_image,
            }, ensure_ascii=False))
    elif args.cmd == "site":
        site(settings)
    elif args.cmd == "merge":
        merge(settings)
    elif args.cmd == "texts":
        texts(settings)
    elif args.cmd == "city":
        if city(settings, args.part).get("error"):
            raise SystemExit(f"{args.part}: failed, its last data stays")
    elif args.cmd == "promo-check":
        promo_check(settings, args.site.rstrip("/"))
    elif args.cmd in ("run", "read"):
        refetch = {x.strip() for x in args.sources.split(",") if x.strip()} if args.sources else None
        forget = {x.strip() for x in (args.forget or "").split(",") if x.strip()}
        if forget - FORGET:
            ap.error(f"--forget: one of {', '.join(sorted(FORGET))}")
        if "ai" in forget and refetch is None and not getattr(args, "event", None):
            ap.error("--forget ai needs --sources: forgetting every source's answers would spend days of AI budget")
        if args.cmd == "read":
            read(settings, refetch=refetch, forget=forget, event=args.event)
            return
        only = set(args.only.split(",")) if args.only else None
        while True:
            run(settings, only=only, use_ai=not args.no_ai, refetch=refetch, forget=forget)
            if not args.every:
                break
            time.sleep(args.every)


if __name__ == "__main__":
    main()
