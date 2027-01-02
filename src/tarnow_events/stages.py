"""What the build's stages (pipeline.py) share: each may be a job of its own in the workflow (.github/workflows/), so what
one leaves for the next, and for the report, goes through the cache.

- Stage: one stage's time, its AI requests and its calls to the proxy, kept as last_run/report-<name>.json under the run's
  number. The site's stage puts those of its run together in status.json, which the owner's report reads (run_report.py).
- The city's parts (CITY) are read apart from the events and from each other. In the workflow each has a cache folder of
  its own (TE_CITY_DIR/<part>, its TE_CACHE_DIR): counters, map points and copies of pages never meet another job's.
- save_turn(): when a part was last read whole and what it could not get to, for the next day's plan (scripts/ci/plan.py)."""

from __future__ import annotations

import copy
import json
import logging
import os
import time
from datetime import datetime
from pathlib import Path

from . import archive, call, http, snapshot
from .ai import gemini
from .models import Event

log = logging.getLogger(__name__)

CITY = {"utrudnienia": "Utrudnienia", "budzet": "Budżet obywatelski", "syreny": "Syreny", "powstaje": "Co tu powstaje", "wybory": "Wybory", "rada": "Jak kto głosował", "ceny": "Ceny mieszkań", "parkowanie": "Strefa parkowania"}  # part: its step in the report
_AI_COUNTS = {"ai_calls": "calls", "ai_cache_hits": "cache_hits", "ai_stale_reuses": "stale_reuses", "ai_desc_calls": "desc_calls",
              "ai_aud_calls": "aud_calls", "ai_info_calls": "info_calls", "ai_info_open_calls": "info_open_calls", "ai_info_own_calls": "own_calls"}
# Counted by one pass of a stage; a stage run once more (Stage.run) did both passes' work.
_PER_PASS = ("descriptions_new", "audiences_new", "trips_new", "pictures_read")


def run_key() -> str:
    """The run the stages belong to: the workflow's, or this process."""
    return os.environ.get("GITHUB_RUN_ID") or f"local-{os.getpid()}"


class Steps:
    """How long each step of a build took, in seconds, for the owner's report (run_report.py)."""

    def __init__(self):
        self.seconds: dict[str, float] = {}
        self._since = time.monotonic()

    def done(self, name: str) -> None:
        """The step that ends here; the next one starts."""
        now = time.monotonic()
        self.seconds[name] = round(self.seconds.get(name, 0) + now - self._since, 1)
        self._since = now


def _ai_now(settings) -> dict:
    ai = gemini(settings)
    return {"counts": {k: getattr(ai, a, 0) for k, a in _AI_COUNTS.items()},
            "report": copy.deepcopy(ai.report()) if hasattr(ai, "report") else {}}


def _ai_since(before: dict, now: dict) -> dict:
    """What the AI was asked between two _ai_now()."""
    old, new = before["report"], copy.deepcopy(now["report"])
    for k, u in new.get("used", {}).items():
        u["run"] -= old["used"][k]["run"]
    new["waiting"] = {k: n for k, v in new.get("waiting", {}).items() if (n := v - old["waiting"].get(k, 0))}
    if "sections" in new:
        was_in = old.get("sections", {}).get("run", {})
        new["sections"]["run"] = {part: {k: n - was_in.get(part, {}).get(k, 0) for k, n in c.items()} for part, c in new["sections"]["run"].items()}
    models = {}
    for m, c in new.get("models", {}).items():
        was = old["models"].get(m, {})
        diff = {k: v - was.get(k, 0) for k, v in c.items()}
        if any(diff.values()):
            models[m] = diff
    new["models"] = models
    return {"counts": {k: v - before["counts"][k] for k, v in now["counts"].items()}, "report": new}


class Stage:
    def __init__(self, settings, name: str, save: bool = True):
        self.settings, self.name, self.keep = settings, name, save
        self.steps, self.t0 = Steps(), time.monotonic()
        self.partial = False  # only a few of the part's things are read: the others' pages stay on the proxy's list
        self.lane = name if name in CITY else ""  # the city's parts keep their own list of pages for the proxy
        folder = settings.cache_dir / snapshot.DIR
        self.calls = call.Calls(folder / f"calls{'-' * bool(self.lane)}{self.lane}.json" if save else None, run_key())
        self.ai = None if name == "site" else _ai_now(settings)
        if name in ("merge", "texts"):  # the pages the stage before asked for stay on the list
            _want(snapshot.load_wanted(settings.cache_dir))

    def run(self, once, again: int = 1):
        """once(): the stage's work. Pages of the proxy it missed are asked for at once, and when some came it is done again
        from where it began: what was read and answered before is cached. again: how many times at most, for a stage whose
        pages lead one to another."""
        out = once()
        for _ in range(again):
            if not self.calls.send():
                break
            self.steps.done("pages the proxy was called for")
            came = self.calls.collect(wait=True)
            self.steps.done("pages the proxy was called for")
            if not came:
                break
            log.info("%s: once more, with %d pages that came", self.name, len(came))
            first, out = out, once()
            was, now = first.get("summary") or {}, out.get("summary") or {}
            now.update({k: now[k] + was[k] for k in _PER_PASS if k in was and k in now})
        if self.keep:
            self.save(self.partial)
        return out

    def report(self) -> dict:
        out = {"run": run_key(), "at": time.time(), "seconds": round(time.monotonic() - self.t0, 1), "steps": self.steps.seconds}
        if self.ai:
            out["ai"] = _ai_since(self.ai, _ai_now(self.settings))
        if http.PROXY_BUNDLE:
            out["proxy"] = {**http.load_bundle(), **({"called": self.calls.stats} if self.calls.stats["calls"] else {})}
        return out

    def save(self, keep_wanted: bool = False) -> None:
        """keep_wanted: the pages asked for by the build before stay on the list, those of sources not read now."""
        cache = self.settings.cache_dir
        folder = cache / snapshot.DIR
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"report-{self.name}.json").write_text(json.dumps(self.report(), ensure_ascii=False))
        # A page of the sources' own that was missed is in both: its own entry says more (the articles a search brings along).
        asked = dict(http._wanted)
        for w in http.own_pages():
            asked[w["url"]] = {**asked.get(w["url"], {}), **w}
        snapshot.save_wanted(cache, {**snapshot.load_wanted(cache, self.lane), **asked} if keep_wanted else asked, self.lane, http._gone)


def _want(pages: dict[str, dict]) -> None:
    for url, entry in pages.items():
        http._wanted.setdefault(url, entry)


def city_dir(settings, part: str) -> Path:
    """Where the part's data is: its own folder, or the build's cache (local builds; the workflow's before it had one)."""
    own = Path(os.environ["TE_CITY_DIR"]) / part if os.environ.get("TE_CITY_DIR") else None
    return own if own and own.is_dir() else settings.cache_dir


def load_wanted(settings) -> None:
    """Every page the events' stages and the city's parts asked of the proxy, for the list the site publishes."""
    for part in ("", *CITY):
        folder = city_dir(settings, part) if part else settings.cache_dir
        _want(snapshot.load_wanted(folder, part))
        http._gone.update(snapshot.load_gone(folder, part))


# ── the city's turns ─────────────────────────────────────────────────────────────────────────────
def _turn_file(folder: Path, part: str) -> Path:
    return folder / snapshot.DIR / f"turn-{part}.json"


def turn(settings, part: str) -> dict:
    try:
        return json.loads(_turn_file(city_dir(settings, part), part).read_text())
    except (OSError, ValueError):
        return {}


def save_turn(folder: Path, part: str, got: dict, now: datetime) -> dict:
    """After an error the day it was last read stays, so that the next day's build tries again. got["only"]: a few chosen things were
    done anew, what the last whole reading left still waits."""
    path = _turn_file(folder, part)
    try:
        was = json.loads(path.read_text())
    except (OSError, ValueError):
        was = {}
    if "only" in got:
        new = {**was, "run": run_key()}
    elif got.get("error"):
        new = {**was, "error": True, "run": run_key()}
    else:
        waiting = sum(int(got.get(k) or 0) for k in ("ai_waiting", "out_of_time", "left", "failed"))
        new = {"done": now.date().isoformat(), "waiting": waiting, "stats": got, "run": run_key()}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(new, ensure_ascii=False))
    log.info("%s: %s", part, "an error: the last data stays" if new.get("error") else f"read, {new.get('waiting', 0)} left for the next build")
    return new


# ── the run, for status.json ─────────────────────────────────────────────────────────────────────
def _reports(settings) -> dict[str, dict]:
    """The stages of this run that have ended: {name: report}."""
    out = {}
    folders = dict.fromkeys([settings.cache_dir, *(city_dir(settings, p) for p in CITY)])
    for name in ("sources", "merge", "texts", *CITY):
        for folder in folders:
            try:
                rec = json.loads((folder / snapshot.DIR / f"report-{name}.json").read_text())
            except (OSError, ValueError):
                continue
            if rec.get("run") == run_key():
                out[name] = rec
    return out


def _sum(into: dict, more: dict) -> None:
    for k, v in more.items():
        into[k] = into.get(k, 0) + v


def status(settings, stage: Stage, last: dict) -> dict:
    """What this run did: its stages' times, AI requests and calls to the proxy put together."""
    done = {**_reports(settings), "site": stage.report()}
    turns = {p: t for p in CITY if (t := turn(settings, p))}
    out: dict = {"mode": last.get("mode", "full") if "sources" in done else "city" if any(p in done for p in CITY) else "site",
                 "stages": {k: r["seconds"] for k, r in done.items()}, "seconds": round(sum(r["seconds"] for r in done.values()), 1),
                 "steps": {}, "city": {p: {k: t[k] for k in ("done", "waiting", "error") if k in t} for p, t in turns.items()},
                 **{p: t["stats"] for p, t in turns.items() if t.get("stats")}}
    ai: dict = {"used": {}, "waiting": {}, "models": {}, "exhausted": []}
    proxy: dict = {}
    apart = bool(os.environ.get("TE_CITY_DIR"))  # each part of the city counts its requests by itself
    parts = [n for n in done if n in CITY]
    for name, r in done.items():
        _sum(out["steps"], r["steps"])
        if r.get("proxy"):
            called = {**proxy.get("called", {})}
            _sum(called, r["proxy"].get("called") or {})
            proxy = {**proxy, **r["proxy"], **({"called": called} if called else {})}
        if not (a := r.get("ai")):
            continue
        _sum(out, a["counts"])
        for k, u in a["report"].get("used", {}).items():
            was, city = ai["used"].get(k), k.startswith("informacje")
            if apart and city and parts and name not in parts:
                continue
            add = sum if apart and city else max
            ai["used"][k] = {"run": u["run"] + was["run"], "today": add((u["today"], was["today"])),
                             "limit": None if u["limit"] is None else add((u["limit"], was["limit"]))} if was else dict(u)
        for when, by_part in (a["report"].get("sections") or {}).items():
            for part, c in by_part.items():
                into = ai.setdefault("sections", {"run": {}, "today": {}})[when].setdefault(part, {})
                if when == "run" or apart:
                    _sum(into, c)
                else:
                    into.update(c)
        _sum(ai["waiting"], a["report"].get("waiting", {}))
        for m, c in a["report"].get("models", {}).items():
            _sum(ai["models"].setdefault(m, {}), c)
        ai["exhausted"] = sorted({*ai["exhausted"], *a["report"].get("exhausted", [])})
        ai["run_limit"] = a["report"].get("run_limit")
    if ai["used"]:
        out["ai"] = ai
    if proxy:
        out["proxy_pages"] = proxy
    return out


# ── one event ────────────────────────────────────────────────────────────────────────────────────
def find_event(settings, page: str) -> dict:
    """The finished event a page of the site is about: {"uid", "sources"}."""
    path = page.split("://", 1)[-1].split("/", 1)[-1] if "://" in page else page
    path = path.split("#")[0].split("?")[0].strip("/") + "/"
    kept = archive.load(settings.out_dir / archive.FILE, settings.cache_dir / archive.FILE)
    uid = next((u for u, r in kept.items() if r.get("path", "").strip("/") + "/" == path), None) \
        or next((u for u, r in kept.items() if path in [p.strip("/") + "/" for p in r.get("old") or []]), None)
    last = snapshot.load_final(settings.cache_dir)
    e = next((e for e in (last or {}).get("events", []) if e.uid == uid), None)
    if not e:
        raise SystemExit(f"no event of the last build has the page /{path}")
    return {"uid": uid, "sources": [{"source_id": r.source_id, "url": r.url} for r in e.all_sources()]}


def only_event(settings, merged: list[Event], target: dict) -> tuple[list[Event], list[Event]]:
    """([the event as its sources give it now], every other one as the last build finished it)."""
    urls = {r["url"] for r in target["sources"]}
    mine = [e for e in merged if e.uid == target["uid"]] or [e for e in merged if urls & {r.url for r in e.all_sources()}]
    if len(mine) != 1:
        raise SystemExit(f"its sources give {len(mine)} events for it now: read the sources instead (source=…)")
    return mine, [e for e in snapshot.load_final(settings.cache_dir)["events"] if e.uid != target["uid"]]


def put_back(settings, new: dict, target: dict) -> dict:
    """The last finished build with this one event in its place."""
    was = snapshot.load_final(settings.cache_dir)
    [event] = new["events"]
    read_now = {r["source_id"] for r in target["sources"]}
    return {**was, "t": new["t"], "mode": "event", "events": [event if e.uid == target["uid"] else e for e in was["events"]],
            "stats": {**was["stats"], **{k: v for k, v in new["stats"].items() if k in read_now}},
            "uids": {**(was.get("uids") or {}), **new["uids"]}}
