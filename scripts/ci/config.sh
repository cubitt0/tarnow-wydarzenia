#!/usr/bin/env bash
# The build's configuration from the owner's private repository (until 28.12.2026 packed in secrets, 48 KB each at most).
#   config.sh version          its newest commit
#   config.sh <path> <file>    one of its files, as of VERSION (empty: the newest)
# Needs GH_TOKEN and REPO. Nothing of it is printed but the commit; without it the build stops, the live site stays.
set -euo pipefail
get() {
  local try
  for try in 1 2 3; do
    if gh api "$@" 2>/dev/null; then return 0; fi
    [ "$try" = 3 ] || sleep $((try * 10))
  done
  echo "::error::the private configuration could not be read" >&2
  return 1
}
if [ "$1" = version ]; then
  get "repos/$REPO/commits/HEAD" --jq .sha
else
  get "repos/$REPO/contents/$1${VERSION:+?ref=$VERSION}" -H "Accept: application/vnd.github.raw+json" > "$2.part"
  [ -s "$2.part" ] || { echo "::error::the private configuration came empty" >&2; exit 1; }
  mv "$2.part" "$2"
fi
