# ADR 0003 — Exceptions to robots.txt for Overpass and Common Crawl

> **Superseded by v3 (2026-12-15).** It concerned a v2 source (Nominatim, Overpass, Overture, Common Crawl, OpenStreetMap) that v3 does not use: the code was removed. It remains as the history of the decision.

**Date**: 2026-12-13 · **Status**: accepted by the user («Yes, I approve»), after asking about
consequences and risks.

## Context
Constraint 1 requires respecting `robots.txt`. Read on 2026-12-13:
- `overpass-api.de`: `Disallow: /api/` for all agents, so also `/api/interpreter`.
- `index.commoncrawl.org`: `Disallow: /` (only `collinfo.json` and a few pages allowed); the file
  says that «this file is for crawlers, and doesn't mean that you should not talk to the CDX API».
- `data.commoncrawl.org`: `Disallow: /`; the file says: «this disallow is for crawlers. of course
  you are welcome to download our data via https».
They are APIs and archives meant to be queried by programs, as with Nominatim (ADR 0001): the
prohibition is for crawlers. Without an exception the OSM source would only give errors and
Common Crawl would always be «not found».

## Decision
In `config.toml`, `[fetcher] robots_exempt_prefixes`, add:
`https://overpass-api.de/api/interpreter?`, `https://index.commoncrawl.org/`,
`https://data.commoncrawl.org/`. For these prefixes the Fetcher does not consult `robots.txt`
(the comparison is a `startswith` on the URL). Every other URL of the same hosts remains subject
to `robots.txt`; **company websites always remain subject to `robots.txt`**, even when the page is
read from Common Crawl (the check happens first, see `site_reader.py`).

## Consequences
- The usage policies of the services hold: moderate use of Overpass (one query per cell), sparing
  reading of Common Crawl with a short timeout. The Fetcher already applies an identifiable
  User-Agent, one request at a time per domain with a pause of 2 s, and a cache.
- Risk if overdone: rate limits (429/504) or a block of the IP address; in that case the sources
  record an error and the search goes on.
- `[fetcher] contact` in `config.toml` is set (email and page of the user), as the usage policies
  ask.
- No real call to these services has been tried yet (see the v2 notes, not included here).
- Other exceptions require a new ADR and the approval of the user.
- Test: `test_the_real_config_exempts_only_the_approved_endpoints`.
