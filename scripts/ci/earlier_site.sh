#!/usr/bin/env bash
# The site an earlier run finished, into public/: the given run's, else the newest one. Only of a run whose tests passed.
# Needs GH_TOKEN (actions: read) and GH_REPO.
set -euo pipefail
wanted="${1:-}"
case "$wanted" in *[!0-9]*) echo "::error::the run is a number"; exit 1 ;; esac

tested() {
  [ "$(gh run view "$1" --json jobs --jq '[.jobs[] | select(.name == "test") | .conclusion] | first')" = success ]
}

# "github-pages": the name until 28.12.2026
gh api "repos/$GH_REPO/actions/artifacts?per_page=100" --jq '[.artifacts[]
    | select((.expired | not) and (.name == "site" or .name == "site-city" or .name == "github-pages"))]
    | sort_by(.created_at) | reverse | .[] | "\(.workflow_run.id) \(.name)"' > sites.txt
if [ -n "$wanted" ]; then
  grep "^$wanted " sites.txt > wanted.txt || { echo "::error::no finished site of run $wanted is kept"; exit 1; }
  mv wanted.txt sites.txt
fi
while read -r id name; do
  if ! tested "$id" < /dev/null; then echo "run $id: its tests did not pass"; continue; fi
  gh run download "$id" -n "$name" -D earlier < /dev/null
  rm -rf public && mkdir public
  tar -xf earlier/artifact.tar -C public
  rm -r earlier sites.txt
  echo "the site of run $id"
  exit 0
done < sites.txt
echo "::error::no finished site is kept: write it again (what=site)"
exit 1
