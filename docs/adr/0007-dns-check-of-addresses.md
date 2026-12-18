# ADR 0007 — The Page Reader checks where an address resolves

**Date**: 2026-12-15 · **Status**: decided on my own in phase 0, recovered as an ADR in phase 2.

## Context
The addresses to read come from agents that in turn read the web: they are untrusted data. A
«public» address can resolve to a local or internal-network address (SSRF), even after a redirect
or with unusual numeric forms (`0x7f000001`, `2130706433`).

## Decision
The Page Reader (the only HTTP client, constraint 1) refuses:
- addresses that are not http/https, without a host, `localhost` and internal suffixes
  (`urlcheck.check_url`);
- numeric addresses that spell a non-global IP, also in octal, hexadecimal or IPv6-mapped form
  (`literal_ip`);
- names that **resolve** to a non-global address (`_resolves_to_internal`), checked before every
  request, redirects included (`robots.txt` and pages);
- addresses with `user:password@` are never saved (`strip_userinfo`).
The resolver is injectable (`resolver=`) for the tests, which use no network.

## Alternatives discarded
- Only a textual check of the name: it does not stop a public name that points to an internal
  network.

## Consequences
- One more DNS check per request; no new dependency.
- A theoretical window remains between the check and the connection (DNS rebinding): accepted for
  personal, local use; to be reviewed if the program became a service.
