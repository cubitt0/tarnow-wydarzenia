"""The top of the owner's quality report: what the build itself did. Why it ran and on which commits, how long each step
took, what the AI was asked and what still waits for it, how many events came through, which sources failed.

Counts come from status.json (pipeline.finish), the rest from the workflow's environment and git. Kept in the owner's
private repository with the report (quality.py); nothing of it goes to the build's public log."""

from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path

from . import compare
from .models import TZ

COMMITS = 30  # looked through for those since the last report (the workflow's checkout fetches as many)
SLOWEST = 5
FAILED_CAP = 40

MODES = {"full": "every source read", "sources": "only some sources read, the rest from the last build",
         "event": "one event read again, the rest from the last build", "city": "the city's pages read, no source",
         "site": "the site written again, no source read, no AI"}
CITY = {"utrudnienia": "Utrudnienia", "budzet": "Budżet obywatelski", "syreny": "Syreny", "powstaje": "Co tu powstaje", "wybory": "Wybory", "rada": "Jak kto głosował", "ceny": "Ceny mieszkań", "parkowanie": "Strefa parkowania"}
AI_ROWS = (("sources", "Reading sources and posters"), ("descriptions", "Descriptions"),
           ("audiences", "Audiences, trips"), ("informacje", "The city's pages"),
           ("informacje_open", "the same, open model"), ("informacje_own", "the same, our own model"))
SECTIONS = (("drogi", "Road works"), ("budzet", "Citizens' budget"), ("syreny", "Siren tests"), ("powstaje", "Co tu powstaje"), ("rada", "Jak kto głosował"))


# --- collected after the build --------------------------------------------------------------------------------------

def _json(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def commits(folder: Path | None = None) -> list[dict]:
    """The last commits, newest first, with their whole messages. None outside a git checkout."""
    try:
        out = subprocess.run(["git", "log", f"-{COMMITS}", "--format=%H%x1f%cI%x1f%B%x1e"], cwd=folder, check=True,
                             capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    rows = [r.strip("\n").split("\x1f") for r in out.split("\x1e") if r.strip()]
    return [{"sha": sha, "at": at, "message": message.strip()} for sha, at, message in rows]


def why(env) -> str:
    """What started the run."""
    event = env.get("GITHUB_EVENT_NAME", "")
    if event == "schedule":
        return "on schedule"
    if event == "push":
        return "a push with a [build] tag"
    if (env.get("RUN_AGAIN") or "0") != "0":
        return f"the build itself, to read failed sources again (try {env['RUN_AGAIN']})"
    return "by hand" if event else "on this computer"


def collect(events_path: Path, live: Path | None = None, env=os.environ) -> dict:
    """What this run did, for quality.json. Empty without the build's status.json beside events.json."""
    status = _json(events_path.parent / "status.json")
    if not status:
        return {}
    sources = status.pop("sources", {})
    read = {sid: s for sid, s in sources.items() if "reused_from" not in s}
    run = {
        "status": status, "why": why(env), "commits": commits(),
        "asked": {k: v for k, v in (("asked for", env.get("RUN_WHAT")), ("read again", env.get("RUN_FORGET")),
                                         ("failed, their last data published", env.get("RUN_FAILED"))) if v},
        "sources": len(sources), "sources_read": len(read),
        "failed": {sid: {"error": s.get("error", ""), "kept": s.get("events", 0) if s.get("stale_from") else 0,
                         "read": sid in read} for sid, s in sorted(sources.items()) if s.get("ok") is False},
        "slowest": sorted(((s["seconds"], sid) for sid, s in read.items() if s.get("seconds")), reverse=True)[:SLOWEST],
    }
    if (started := env.get("TE_JOB_STARTED") or "").isdigit():
        run["job_seconds"] = round(time.time() - int(started))
    if env.get("GITHUB_RUN_ID"):
        run["url"] = (f"{env.get('GITHUB_SERVER_URL', 'https://github.com')}/{env.get('GITHUB_REPOSITORY')}"
                      f"/actions/runs/{env['GITHUB_RUN_ID']}")
    if live and live.exists():
        diff = compare.run(live, events_path, None)
        run["live"] = {"before": diff["upcoming_before"], "now": diff["upcoming_now"], "lost": len(diff["lost"]),
                       "held": diff["held"], "accepted": env.get("TE_ACCEPT_CHANGES") in ("1", "true")}
    return run


# --- markdown ------------------------------------------------------------------------------------------------------

def _time(seconds: float) -> str:
    s = round(seconds)
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min {s % 60:02d} s"
    return f"{s // 3600} h {s % 3600 // 60:02d} min"


def _cell(text) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def _table(head: list[str], rows: list[list], right: int = 0) -> list[str]:
    """right: how many of the last columns are numbers."""
    marks = ["---"] * (len(head) - right) + ["---:"] * right
    return ["| " + " | ".join(head) + " |", "|" + "|".join(marks) + "|",
            *("| " + " | ".join(str(c) for c in r) + " |" for r in rows), ""]


def waiting(status: dict) -> dict[str, list[tuple[int, str]]]:
    """What each AI allowance left for a later build: {allowance: [(how many, of what)]}."""
    sources = (status.get("ai") or {}).get("waiting") or {}
    out = {
        "sources": [*((sources.get(k, 0), k) for k in ("pages", "articles", "posts")),
                    (status.get("pictures_waiting", 0), "events' posters")],
        "descriptions": [(status.get("descriptions_waiting_new", 0), "events with none yet"),
                         (status.get("descriptions_waiting_earlier", 0), "to write again (an earlier one shown)"),
                         (status.get("descriptions_to_redo", 0), "by a weaker model, to improve")],
        "audiences": [(status.get("audiences_waiting", 0), "events"), (status.get("trips_waiting", 0), "trips")],
        "informacje": [((status.get("utrudnienia") or {}).get("ai_waiting", 0), "road works' texts"), ((status.get("budzet") or {}).get("ai_waiting", 0), "budget's texts"),
                       ((status.get("syreny") or {}).get("ai_waiting", 0), "sirens' texts")],
    }
    return {k: [(n, what) for n, what in v if n] for k, v in out.items()}


def _message(commit: dict) -> list[str]:
    fence = "`" * 3
    while fence in commit["message"]:
        fence += "`"
    at = datetime.fromisoformat(commit["at"]).astimezone(TZ)
    return [f"`{commit['sha'][:7]}`, {at:%d.%m.%Y %H:%M}", "", f"{fence}text", commit["message"], fence, ""]


def _commits(run: dict, previous: dict) -> list[str]:
    """The built commit's whole message, then those of the others since the last report, folded."""
    found = run.get("commits") or []
    if not found:
        return []
    last = ((previous.get("commits") or [{}])[0]).get("sha")
    n = next((i for i, c in enumerate(found) if c["sha"] == last), None)
    note = " (the same code as in the last report)" if n == 0 else ""
    out = [f"### 💬 Commit{note}", "", *_message(found[0])]
    if n and n > 1:  # with no last report, or one too old to be among them, only the built one
        out += [f"<details><summary><b>{n - 1} more since the last report</b></summary>", ""]
        for c in found[1:n]:
            out += _message(c)
        out += ["</details>", ""]
    return out


def markdown(run: dict, previous: dict) -> list[str]:
    """The section, for the top of the report. previous: the last report's run."""
    status, old = run["status"], previous.get("status") or {}
    mode = status.get("mode", "full")
    reads = mode in ("full", "sources", "event")
    ai = status.get("ai") or {}
    used, waits = ai.get("used") or {}, waiting(status)

    took = f"**{_time(status['seconds'])}**"
    if run.get("job_seconds"):
        took += f"; {_time(run['job_seconds'])} with the setup, until this report"
    if old.get("seconds"):
        took += f" (last report's: {_time(old['seconds'])}, {old.get('mode', 'full')})"
    facts = [["Started by", _cell(run["why"]) + (f" · [log]({run['url']})" if run.get("url") else "")],
             ["Mode", _cell("; ".join([MODES.get(mode, mode), *(f"{k}: {v}" for k, v in run["asked"].items())]))],
             ["Time", took]]
    if used:
        asked = sum(u["run"] for u in used.values())
        queue = sum(n for k, v in waits.items() for n, _ in v)
        facts.append(["AI", f"**{asked}** requests, **{queue}** items in the queue"
                      + (" (the queue as the last build left it)" if not reads else "")])
    if reads:
        dropped = sum((status.get("dropped") or {}).values())
        facts.append(["Events", f"{status.get('raw_events', 0)} read → {dropped} dropped "
                      f"({(status.get('dropped') or {}).get('window', 0)} of them outside the dates) → "
                      f"**{status.get('published', 0)}** published once duplicates were joined"
                      + (f" (last report's: {old['published']})" if old.get("published") else "")])
        failed = [s for s in run["failed"].values() if s["read"]]
        facts.append(["Sources", f"{run['sources_read']} of {run['sources']} read, **{len(failed)}** failed"])
    if city := status.get("city"):
        facts.append(["City", "; ".join(
            f"{CITY.get(p, p)}: read {t.get('done', 'never')}" + (f", **{t['waiting']}** left for the next day" if t.get("waiting") else "")
            + (", ❌ failed the last time" if t.get("error") else "") for p, t in city.items())])
    if live := run.get("live"):
        verdict = "✅ may be published" if not live["held"] else \
            "⚠️ lost a lot, published all the same (accept_changes)" if live["accepted"] else \
            "⛔ **held, not published**: " + _cell("; ".join(live["held"]))
        facts.append(["Against the live site", f"{live['before']} → {live['now']} upcoming, {live['lost']} lost; {verdict}"])
    out = ["## ⏱️ This run", "", *_table(["", ""], facts), *_commits(run, previous)]

    if used:
        rows = []
        for key, name in AI_ROWS:
            u = used.get(key) or {"run": 0, "today": 0, "limit": None}
            if key in ("informacje_open", "informacje_own") and not u["today"]:
                continue
            full = " 🔴" if u["limit"] is not None and u["today"] >= u["limit"] else ""
            rows.append([name, "; ".join(f"{n} {what}" for n, what in waits.get(key, [])) or "–", u["run"],
                         f"{u['today']}{full}", "–" if u["limit"] is None else u["limit"]])
        out += ["### 🤖 AI", "", *_table(["For", "In the queue for a later build", "Requests", "Today", "Daily limit"],
                                         rows, right=3)]
        if parts := ai.get("sections"):
            n = lambda when, key, kind: parts[when].get(key, {}).get(kind, 0)  # noqa: E731
            out += ["Informacje by section:", "", *_table(
                ["Section", "Requests", "of them open model", "our own", "Today", "of them open model", "our own"],
                [[name, *(x for when in ("run", "today") for x in (n(when, key, "info") + n(when, key, "info_open") + n(when, key, "info_own"), n(when, key, "info_open"), n(when, key, "info_own")))]
                 for key, name in SECTIONS] + [[name, "no AI", "–", "–", "no AI", "–", "–"] for name in ("Wybory", "Ceny mieszkań", "Strefa parkowania")], right=6)]
            if same := (status.get("powstaje") or {}).get("unchanged"):
                out += [f"Co tu powstaje: {same} investors' sites are as they were at the last reading, the AI was not asked about them.", ""]
        if mode in ("sources", "event"):
            out += ["The queue counts only what this run looked at: the sources it did not read may have more.", ""]
        if models := ai.get("models"):
            out += ["Models (requests, answered): " + ", ".join(
                f"{_cell(m)} {c['asked']}, {c['answered']}" for m, c in sorted(models.items())) + ".", ""]
        if ai.get("exhausted"):
            out += [f"🔴 Used up or unavailable at Google: {_cell(', '.join(ai['exhausted']))}.", ""]
        if reads:
            out += [f"Written by it in this run: {status.get('descriptions_new', 0)} descriptions, "
                    f"{status.get('audiences_new', 0)} audiences, {status.get('trips_new', 0)} trips' destinations, "
                    f"{status.get('pictures_read', 0)} events' posters read. Answers used again from earlier builds: "
                    f"{status.get('ai_cache_hits', 0)}.", ""]

    if stages := status.get("stages"):
        out += ["Stages: " + ", ".join(f"{k} {_time(s)}" for k, s in stages.items()) + ".", ""]
    if steps := {k: s for k, s in (status.get("steps") or {}).items() if s >= 1}:
        total = sum(steps.values())
        out += ["<details><summary><b>🕐 Where the time went</b></summary>", "",
                *_table(["Step", "Time", "Share"], [[k, _time(s), f"{100 * s / total:.0f}%"] for k, s in steps.items()],
                        right=2)]
        if run["slowest"]:
            out += ["Slowest sources: " + ", ".join(f"{_cell(sid)} {_time(s)}" for s, sid in run["slowest"]) + ".", ""]
        out += ["</details>", ""]

    failed = {sid: s for sid, s in run["failed"].items() if s["read"]} if reads else {}
    if failed:
        before = previous.get("failed")
        rows = [[_cell(sid) + (" 🆕" if before is not None and sid not in before else ""), _cell(s["error"])[:160],
                 s["kept"] or "–"] for sid, s in list(failed.items())[:FAILED_CAP]]
        out += [f"<details><summary><b>🔌 Sources that failed ({len(failed)})</b></summary>", "",
                "🆕: did not fail in the last report. Kept: events shown from its last good read.", "",
                *_table(["Source", "Error", "Kept"], rows, right=1), "</details>", ""]
    return out
