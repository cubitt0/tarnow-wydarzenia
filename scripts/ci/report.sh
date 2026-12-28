#!/usr/bin/env bash
# The owner's quality report (src/tarnow_events/quality.py), with what the run itself did at its top (run_report.py): kept
# in the owner's private repository only, never in public/, never on the run's page and never in its log (all public: they
# get counts at most). It never fails the build: a missing secret or a refused push is a warning.
# Needs GH_TOKEN, REPO (the private repository) and public/ as the build wrote it.
set -e
if [ -z "$GH_TOKEN" ] || [ -z "$REPO" ]; then
  echo "::warning::quality report skipped (no repository or token configured)"; exit 0
fi
[ -f public/events.json ] || { echo "::warning::quality report skipped (no events)"; exit 0; }
rm -rf quality-repo quality-out
auth="AUTHORIZATION: basic $(printf 'x-access-token:%s' "$GH_TOKEN" | base64 -w0)"
echo "::add-mask::$(printf 'x-access-token:%s' "$GH_TOKEN" | base64 -w0)"
# Only the report's folder of the repository is checked out.
if ! git -c http.extraheader="$auth" clone -q --depth 1 --filter=blob:none --sparse \
    "https://github.com/$REPO.git" quality-repo >/dev/null 2>&1; then
  echo "::warning::quality report skipped (the repository could not be read)"; exit 0
fi
# The folder's files come with the next command, so the token goes into this clone's own settings (it is
# removed with the clone below): passed to the clone alone, the files never came and the second build's
# report found an empty folder and stopped (21.12.2026).
git -C quality-repo config http.extraheader "$auth"
git -C quality-repo config user.name "github-actions[bot]"  # also for a retry's rebase
git -C quality-repo config user.email "41898282+github-actions[bot]@users.noreply.github.com"
if ! git -C quality-repo sparse-checkout set jakosc informacje >/dev/null 2>&1; then
  echo "::warning::quality report skipped (the report's folder could not be read)"; rm -rf quality-repo; exit 0
fi
mkdir -p quality-repo/jakosc/historia
# Its errors are not shown: a message could quote an event.
if ! tarnow-events quality public/events.json quality-out --previous quality-repo/jakosc --live live-events.json 2>/dev/null; then
  echo "::warning::quality report failed"; rm -rf quality-repo; exit 0
fi
cp quality-out/quality.md quality-repo/jakosc/README.md
cp quality-out/quality.md "quality-repo/jakosc/historia/$(TZ=Europe/Warsaw date +%Y-%m-%d-%H%M).md"
cp quality-out/quality.json quality-out/first_seen.json.gz quality-repo/jakosc/
# The road works' report (src/tarnow_events/informacje/): private, here and in the cache only, never on the site.
if [ -f cache/informacje/raport.md ]; then
  mkdir -p quality-repo/informacje && cp cache/informacje/raport.md quality-repo/informacje/README.md
fi
cd quality-repo
git add jakosc $([ -d informacje ] && echo informacje) >/dev/null 2>&1 || { echo "::warning::quality report not stored (could not be added)"; cd ..; rm -rf quality-repo; exit 0; }
git -c user.name="github-actions[bot]" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
  commit -qm "quality report $(TZ=Europe/Warsaw date '+%Y-%m-%d %H:%M')" >/dev/null 2>&1 || true
branch=$(git rev-parse --abbrev-ref HEAD)
pushed=false
for attempt in 1 2; do  # once more after taking in a change pushed meanwhile
  # The token is in this clone's settings (above): given here again, two Authorization headers go, refused.
  if git push -q origin "HEAD:$branch" >/dev/null 2>&1; then pushed=true; break; fi
  git fetch -q --deepen=50 origin "$branch" >/dev/null 2>&1 && git rebase -q "origin/$branch" >/dev/null 2>&1 || break
done
$pushed || echo "::warning::quality report not stored (the push was refused)"
cd ..
# Something got worse: one open issue collects the changes, a comment each build. Skipped if not allowed.
if [ -s quality-out/changes.md ]; then
  title="Jakość – zmiany"
  n=$(gh issue list -R "$REPO" --state open --search "in:title \"$title\"" --json number,title \
        --jq ".[] | select(.title == \"$title\") | .number" 2>/dev/null | head -n 1)
  if [ -n "$n" ]; then
    gh issue comment "$n" -R "$REPO" -F quality-out/changes.md >/dev/null 2>&1 || true
  else
    gh issue create -R "$REPO" -t "$title" -F quality-out/changes.md >/dev/null 2>&1 || true
  fi
fi
rm -rf quality-repo quality-out
