#!/usr/bin/env bash
# Renders scripts/form-header.html (1600×400 Google Form header images) with headless Chromium from the official
# Playwright image. Needs Docker and internet (Google Fonts).
#   scripts/render_form_header.sh             → docs/kontakt/form-header.png ("Kontakt")
#   scripts/render_form_header.sh wydarzenie  → docs/formularze/naglowek-wydarzenie.png (the owner's event form)
#   scripts/render_form_header.sh promocja    → docs/formularze/naglowek-promocja.png (the owner's promotion form)
set -euo pipefail
cd "$(dirname "$0")/.."
VARIANT="${1:-kontakt}"
case "$VARIANT" in
  kontakt) DIR=docs/kontakt; FILE=form-header.png; QUERY= ;;
  wydarzenie|promocja) DIR=docs/formularze; FILE="naglowek-$VARIANT.png"; QUERY="?v=$VARIANT" ;;
  *) echo "usage: $0 [kontakt|wydarzenie|promocja]" >&2; exit 2 ;;
esac
mkdir -p "$DIR"

docker run --rm --network host \
  -v "$PWD/scripts:/in:ro" -v "$PWD/$DIR:/out" -e FILE="$FILE" -e QUERY="$QUERY" -w /tmp \
  --user "$(id -u):$(id -g)" -e HOME=/tmp mcr.microsoft.com/playwright:v1.49.1-noble sh -c '
    npm i -s playwright@1.49.1 >/dev/null 2>&1 && node -e "
      const { chromium } = require(\"playwright\");
      (async () => {
        const b = await chromium.launch();
        const p = await b.newPage({ viewport: { width: 1600, height: 400 }, deviceScaleFactor: 1 });
        await p.goto(\"file:///in/form-header.html\" + process.env.QUERY, { waitUntil: \"networkidle\" });
        await p.evaluate(() => document.fonts.ready);
        await p.waitForTimeout(300);
        await p.screenshot({ path: \"/out/\" + process.env.FILE });
        await b.close();
      })();"'
echo "wrote $DIR/$FILE"
