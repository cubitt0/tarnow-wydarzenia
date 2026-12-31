#!/usr/bin/env bash
# The road works, the citizens' budget and the sirens kept their data together until 31.12.2026 (<city>/informacje). Each of them
# that is in LANES and has no folder of its own yet gets a copy of what is its own. Used by .github/actions/prepare.
set -euo pipefail
city=$1
for part in utrudnienia budzet syreny; do
  case " $LANES " in *" $part "*) ;; *) continue ;; esac
  [ -d "$city/$part" ] && continue
  mkdir "$city/$part"
  cp -r "$city/informacje/." "$city/$part/"
  kept="$city/$part/informacje"
  if [ "$part" = utrudnienia ]; then  # its turn and its pages for the proxy go under its new name
    rm -f "$kept/miasto.json" "$kept/realizacja.json"
    for f in "$city/$part"/last_run/*informacje*; do
      if [ -e "$f" ]; then mv "$f" "$city/$part/last_run/$(basename "$f" | sed s/informacje/utrudnienia/)"; fi
    done
  else
    rm -rf "$city/$part/last_run" "$kept/state.json" "$kept/site.json" "$kept/osm"
  fi
  if [ "$part" = syreny ]; then rm -f "$kept"/archiwum-*.json "$kept/realizacja.json"; fi
done
rm -r "$city/informacje"
