"""What a build takes over from the live site: scripts/ci/live_state.py <folder>, with the site's address in SITE.

state.json (the events' UIDs: calendar apps see updates, not delete and create), archive.json.gz (the page archive,
src/tarnow_events/archive.py) and submissions.json (the handled submissions) go into the folder, events.json (the live events,
for the comparison, src/tarnow_events/compare.py) to live-events.json beside it.

A file that does not come, or comes empty or as something else (an error page), stops the build: written without it, the site
would lose its event pages and its calendars' UIDs, and nobody would notice. Only submissions.json may be missing (404): a
site has none before its first submission. STATE_OPTIONAL=true turns the errors into warnings, for publishing an earlier
run's site: that is how a site that lost these files is put right.
"""

import gzip
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

AGENT = "tarnow-wydarzenia build"
WAITS = (5, 15, 30)  # seconds before each new try: a deploy may be on its way, or the network short of breath


def _state(data: bytes) -> bool:
    return bool(json.loads(data)["uids"])


def _archive(data: bytes) -> bool:
    return bool(json.loads(gzip.decompress(data))["events"])


def _submissions(data: bytes) -> bool:
    return isinstance(json.loads(data), dict)


def _events(data: bytes) -> bool:
    found = json.loads(data)
    return isinstance(found, list) and bool(found)


# file on the site, where it goes (from the folder), is it good, may it be missing
FILES = (("state.json", "state.json", _state, False),
         ("archive.json.gz", "archive.json.gz", _archive, False),
         ("submissions.json", "submissions.json", _submissions, True),
         ("events.json", "../live-events.json", _events, False))


def _get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT}), timeout=60) as r:
        return r.read()


def read(url: str, good, waits=WAITS) -> tuple[bytes | None, str]:
    """The file, or None and what was wrong at the last try."""
    wrong = ""
    for wait in (0, *waits):
        time.sleep(wait)
        try:
            data = _get(url)
        except urllib.error.HTTPError as e:
            wrong = f"HTTP {e.code}"
            continue
        except OSError as e:
            wrong = f"{type(e).__name__}: {e}"
            continue
        try:
            if good(data):
                return data, ""
            wrong = "it is empty"
        except (OSError, EOFError, ValueError, KeyError, TypeError):
            wrong = f"it is not what it should be ({len(data)} bytes)"
    return None, wrong


def main(folder: str, env=os.environ, waits=WAITS) -> int:
    site, optional = env["SITE"].rstrip("/"), env.get("STATE_OPTIONAL") == "true"
    out, lost = Path(folder), 0
    out.mkdir(parents=True, exist_ok=True)
    for name, to, good, may_miss in FILES:
        target = out / to
        target.unlink(missing_ok=True)
        data, wrong = read(f"{site}/{name}", good, waits)
        if data is not None:
            target.write_bytes(data)
            print(f"{name}: {len(data)} bytes")
        elif may_miss and wrong == "HTTP 404":
            print(f"{name}: the site has none")
        else:
            lost += 1
            print(f"::{'warning' if optional else 'error'}::{name} of the live site was not read: {wrong}")
    if not lost or optional:
        return 0
    print("::error::The build stops: without these files the site would lose its event pages or the calendars' UIDs. HTTP 403: "
          "Cloudflare turned the build away. HTTP 404: the site lost the file, publish an earlier run: "
          "gh workflow run build.yml -f what=deploy=<run id>")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
