# Pages fetched through the proxy

Sources marked `proxy: true` (or `proxy: render`, which runs the page in a real browser) in
`sources.yaml` are not fetched directly by the build but through the proxy.

## 1. The proxy's copy (main route)

1. Each build writes `proxy-wanted.json` to the site. It holds the proxied sources' own URLs, the event
   pages on those hosts that failed or came back empty, and short links to resolve. The list is signed
   (HMAC-SHA256) with `TE_PROXY_KEY`.
2. Once a day, well before the build, the proxy reads the list and takes it only if the signature checks
   out. It fetches each page about once a day, from these hosts only: those of the `proxy:` sources plus
   the link shorteners. That allowlist is set on the proxy itself, never by the site.
   - Plain requests go out as desktop Chrome.
   - `render` pages are rendered in a browser. Pictures are not loaded.
   - Short links: the proxy notes where the link leads, and the target page is not loaded.
3. It uploads every page fetched in the last 4 days as one zip to the release `proxy` of a private
   repository (secret `TE_PROXY_REPO`). The zip's `index.json` lists each page with its SHA-256 and is
   signed in `index.sig`.
4. The next build downloads the zip (step "Pages from the proxy", secret `TE_PROXY_CACHE_TOKEN`:
   read-only, that repository). It uses the zip only if the signature and every hash match. Further
   limits:
   - at most 400 pages, 20 MB each and 200 MB in all, checked while unpacking;
   - only pages on hosts it routes to the proxy are used;
   - a copy is used for up to 3 days.

   The pages go into `cache/proxy/`.

A page the proxy has no copy of yet goes onto the next list, so a new source or event page arrives
one build later. Secrets: `TE_PROXY_KEY` (shared with the proxy), `TE_PROXY_REPO` and
`TE_PROXY_CACHE_TOKEN`.

5. After an upload the proxy may start a build itself (`workflow_dispatch` of `build.yml` with
   `after_upload: true`, a fine-grained token for this repository only, Actions: read and write). That
   build fetches only the sources it fetches for (`--sources via:proxy`), the rest from the last build. The
   proxy starts none while another build is waiting for its turn: that one reads the same copies. About
   40 minutes later it reads the list again and fetches only the pages the list did not have before
   (new event pages, posters, short links), uploads and starts one more build, so those pages arrive the
   same day.

## 2. The live proxy (fallback)

`proxy/gcp/` is only asked for a page the proxy's copy does not have (`TE_PROXY_URL`, `TE_PROXY_TOKEN`).
Drop those secrets to stop using it altogether.
