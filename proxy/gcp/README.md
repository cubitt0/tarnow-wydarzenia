# Live fetch proxy (Cloud Run function)

Sources marked `proxy: true` in `sources.yaml` can be fetched through this Cloud Run function
when the proxy's copy does not have their page. The scraper uses it only when `TE_PROXY_URL` and
`TE_PROXY_TOKEN` are set.

- Auth: `X-Proxy-Token` header; only hosts in `ALLOWED_HOSTS` are fetched (redirects included).
- Hard caps, counted in Firestore and refused with 429 (refusals don't count):
  - `DAILY_PER_HOST` (1) request per site host per day (`daily/<YYYY-MM-DD>_<host>`).
    The scraper keeps each answer in `cache/proxy/`, so later builds that day reuse it without
    asking, and a refusal falls back to the last copy. Only sources' own URLs are proxied.
  - `MONTHLY_LIMIT` requests per calendar month in total (`usage/<YYYY-MM>`).
- `?url=ip` shows the IP and country the sites see (counts as one request).
- `?resolve=1&url=<short link>`: where a short link from an "event website" field leads. Only hosts
  in `SHORTENER_HOSTS`, one request, the redirect not followed: answers 200 with `X-Status` and
  `X-Location`, and the target page is never fetched, so it needs no `ALLOWED_HOSTS` entry. Capped
  per shortener host at `DAILY_PER_SHORTENER` (default 20) a day, within `MONTHLY_LIMIT`. The
  scraper keeps every answer for good in `cache/short_links.json`, so each link costs one request ever.

`env.yaml` (gitignored) holds `PROXY_TOKEN`, `ALLOWED_HOSTS` and `MONTHLY_LIMIT`. When adding a
`proxy: true` source on a new host, add the host there and redeploy:

```bash
gcloud functions deploy <function> --gen2 --runtime=python312 --region=<region> \
  --source=. --entry-point=fetch --trigger-http --allow-unauthenticated \
  --env-vars-file=env.yaml --memory=256Mi --timeout=60s --max-instances=2 \
  --service-account=<service account> --project=<project> --format=none
```

`--format=none` keeps the deploy from printing the environment variables, token included.
