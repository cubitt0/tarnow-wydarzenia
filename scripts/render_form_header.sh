#!/usr/bin/env bash
# Renders scripts/form-header.html to docs/kontakt/form-header.png (1600×400, header image of the
# "Kontakt" Google Form) with headless Chromium from the official Playwright image.
# Needs Docker and internet (Google Fonts).
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p docs/kontakt

docker run --rm --network host \
  -v "$PWD/scripts:/in:ro" -v "$PWD/docs/kontakt:/out" -w /tmp \
  --user "$(id -u):$(id -g)" -e HOME=/tmp mcr.microsoft.com/playwright:v1.49.1-noble sh -c '
    npm i -s playwright@1.49.1 >/dev/null 2>&1 && node -e "
      const { chromium } = require(\"playwright\");
      (async () => {
        const b = await chromium.launch();
        const p = await b.newPage({ viewport: { width: 1600, height: 400 }, deviceScaleFactor: 1 });
        await p.goto(\"file:///in/form-header.html\", { waitUntil: \"networkidle\" });
        await p.evaluate(() => document.fonts.ready);
        await p.waitForTimeout(300);
        await p.screenshot({ path: \"/out/form-header.png\" });
        await b.close();
      })();"'
echo "wrote docs/kontakt/form-header.png"
