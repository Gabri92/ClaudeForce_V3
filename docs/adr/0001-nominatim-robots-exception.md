# ADR 0001 — Exception to robots.txt for the Nominatim API

> **Superseded by v3 (2026-12-15).** It concerned a v2 source (Nominatim, Overpass, Overture, Common Crawl, OpenStreetMap) that v3 does not use: the code was removed. It remains as the history of the decision.

**Date**: 2026-12-13 · **Status**: accepted by the user (choice «Exception for Nominatim»).

## Context
Constraint 1 of the contract requires respecting `robots.txt`. The `robots.txt` of
`nominatim.openstreetmap.org` (checked on 2026-12-13) contains `Disallow: /search` for all agents,
so the Fetcher blocked every geocoding («does not allow this request»). That file is meant for
crawlers; the use of the API is governed by the *Nominatim Usage Policy* (at most 1 request per
second, an identifiable User-Agent, cached results, moderate use).

## Decision
Only the search endpoint of Nominatim (`https://nominatim.openstreetmap.org/search?`) is listed in
`config.toml`, `[fetcher] robots_exempt_prefixes`. For that prefix the Fetcher does not consult
`robots.txt`; the usage policy and the rules it already applies (1 request per second,
User-Agent, cache) hold. Every other URL, even on the same host, remains subject to `robots.txt`.
Constraint 1 of `CLAUDE.md` refers to this exception.

## Consequences
- The Usage Policy asks for a User-Agent that identifies who uses the service: `[fetcher] contact`
  must be set in `config.toml` (empty today) with an email or a page.
- Other exceptions require a new ADR and the approval of the user.
- Test: `test_robots_exception_covers_only_the_listed_endpoint`.
