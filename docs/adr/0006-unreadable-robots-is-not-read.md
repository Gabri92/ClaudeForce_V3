# ADR 0006 — If `robots.txt` cannot be read, the site is not read

**Date**: 2026-12-15 · **Status**: decided on my own in phase 0 (Page Reader), recovered as an ADR
in phase 2; to be reviewed if the user disagrees.

## Context
Constraint 1 of the contract requires reading only where it is allowed. A `robots.txt` can be
missing, answer with an error or not answer. The standard (RFC 9309) treats the cases differently.

## Decision
In the Page Reader (`app/reader/reader.py`):
- `robots.txt` answers with a 4xx code (absent): everything is allowed, as per RFC 9309.
- `robots.txt` answers 5xx, does not answer, redirects to a disallowed address (list of forbidden
  sites, internal network) or exceeds the allowed redirects: **the page is not read** and the
  outcome is `unreachable` with the reason «robots.txt could not be read», recorded in
  `page_reads`.
- The result (even «unreadable») stays in the cache for `robots_ttl_hours`.

## Alternatives discarded
- Read anyway if `robots.txt` is unreadable: more companies read, but against constraint 1 (when
  in doubt, do not read). Errors are non-blocking (constraint 8): the company keeps the data of
  its source.

## Consequences
- A site with a temporary server fault is skipped until the cache expires.
- Contract tests 3 and 5 cover the cases.
