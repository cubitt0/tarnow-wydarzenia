# Pages from sites that block GitHub

Some sources answer GitHub Actions' US datacenter IPs with 403, an empty page or a browser check
(Cloudflare). Sources marked `proxy: true` (or `proxy: render`, which runs the page in a real browser) in
`sources.yaml` are fetched from a Polish IP instead.

## 1. The home tablet (main route, free)

An always-on Android tablet at home runs "Pobieracz" (`fetcher/` in the tablet project; install and set
up with `tools/fetcher-setup.sh` there). It only makes outgoing connections. Nothing at home listens,
and the connection is DS-Lite behind Play's carrier NAT, so nothing can reach it from outside anyway.

1. Each build writes `proxy-wanted.json` to the site. It holds the proxied sources' own URLs, the event
   pages on those hosts that failed or came back empty, and short links (tiny.pl…) to resolve. The list
   is signed (HMAC-SHA256) with `TE_PROXY_KEY`.
2. Every morning at a random time between 7:00 and 9:59 (at least two hours before the noon build) the tablet reads the list and takes it only if the signature checks out. It fetches
   each page about once a day, from these hosts only: those of the `proxy:` sources plus the link
   shorteners. That allowlist is given over USB by the setup script, never by the site.
   - Plain requests go out as desktop Chrome.
   - `render` pages and pages that answer 403 or show a browser check open in an off-screen WebView
     (the system Chrome). Pictures are not loaded, and the WebView cannot reach anything at home.
   - Short links: the WebView notes where the link leads, and the target page is not loaded.
   - The connection's own public IP is scrubbed from the pages.
3. It uploads every page fetched in the last 4 days as one zip to the release `proxy` of a private
   repository (`TE_PROXY_REPO`, default `cubitt0/tarnow-wydarzenia-tablet`). Its fine-grained token can
   only write that repository. The zip's `index.json` lists each page with its SHA-256 and is signed in
   `index.sig`.
4. The next build downloads the zip (step "Pages from the home tablet", secret `TE_PROXY_CACHE_TOKEN`:
   read-only, that repository). It uses the zip only if the signature and every hash match. Further
   limits:
   - at most 400 pages, 20 MB each and 200 MB in all, checked while unpacking;
   - only pages on hosts it routes to the tablet are used;
   - a copy is used for up to 3 days.

   The pages go into `cache/proxy/`.

A page the tablet has no copy of yet goes onto the next list, so a new source or event page arrives
one build later. Secrets: `TE_PROXY_KEY` (the same as `FETCHER_KEY` in the tablet project's
`config.env`) and `TE_PROXY_CACHE_TOKEN`.

## 2. GCP Warsaw (fallback, paid per request)

`proxy/gcp/` is only asked for a page the tablet has no copy of (`TE_PROXY_URL`, `TE_PROXY_TOKEN`).
Once the tablet runs, it is barely used. Drop those secrets to stop using it altogether.
