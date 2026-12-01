#!/usr/bin/env bash
# Runs scripts/fetch_icons.py (sources' icons → src/tarnow_events/web/ikony/) in the full Python image, which
# has the cairo library for SVG icons. Needs Docker; run it from a Polish IP. Arguments go to the script
# (--force, --only host…, --archive file).
set -euo pipefail
cd "$(dirname "$0")/.."

docker run --rm --network host -v "$PWD:/w" -w /w python:3.12 sh -c "
  pip install -q --root-user-action=ignore --disable-pip-version-check Pillow cairosvg httpx PyYAML selectolax &&
  python scripts/fetch_icons.py $* ; status=\$?
  chown -R $(id -u):$(id -g) src/tarnow_events/web/ikony 2>/dev/null; exit \$status"
