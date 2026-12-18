# ADR 0004 — Licenses of the data sources and commercial use

> **Superseded by v3 (2026-12-15).** It concerned a v2 source (Nominatim, Overpass, Overture, Common Crawl, OpenStreetMap) that v3 does not use: the code was removed. It remains as the history of the decision.

**Date**: 2026-12-15 · **Status**: **proposed**, to be approved by the user. It is not legal
advice: before any commercial use a lawyer's review is needed. The licenses below are the ones the
author remembers and **must be verified** at the date of each release (column «To verify»).

## Context
Today the program is a personal, local tool. If it became a commercial product (a hosted service,
lists handed to others) the licenses of the data and the policies of the public services would
become real obligations. This ADR fixes the inventory and the way of keeping the data, so the
choice stays open without work to redo.

## Inventory
| Source | License (to verify) | Main obligations | Note for commercial use |
|---|---|---|---|
| OpenStreetMap (Overpass) | ODbL 1.0 | Attribution «© OpenStreetMap contributors»; share-alike of the derived database if it is distributed | A product list needs only attribution; a derived database handed over is the grey case |
| Overture Maps, places | CDLA Permissive 2.0 (other themes: different licenses) | Attribution as per the release | Check the license of every release and theme |
| Wikidata | CC0 | None | No constraint |
| Public Nominatim | ODbL on the data; usage policy of the service | Max 1 request/s, User-Agent, no heavy use | For a service: own instance |
| Public Overpass | ODbL; usage policy | Moderate use | For a service: own instance or local extracts |
| Common Crawl | Terms of use; the contents remain the owners' | Facts are extracted, texts are not republished | As for websites |
| Company websites | Rights of the owners, `robots.txt`, terms | Only public company contacts (GDPR) | Legal review on GDPR and database rights |
| Claude API | Anthropic commercial terms | The user's key | With the customer's key, the costs do not pass through us |

## Proposed decision
1. **No change now**: the use remains personal and local; the `robots.txt` exceptions
   (ADR 0001 and 0003) hold only like that.
2. **Separable layers**: every company already keeps the list of its sources (`sources`). The data
   is never merged in a way that the OSM layer is no longer distinguishable.
3. **Attribution** of the sources in the interface (already present) and, in the future, in the
   exports.
4. **Inventory in `reference/`**: when needed, a file with license, attribution text and
   share-alike obligation per source, with the date of verification.
5. **For a product**: OSM extracts and Overture data locally (no public endpoints), own geocoder.
   A paid commercial geocoder would require changing constraint 3 of the contract. Before the
   launch: legal review (ODbL on the lists handed over, GDPR).
6. **Simpler alternative**: stay «bring your own key and your own data» (the program runs at the
   customer's), which reduces the redistribution obligations.

## Consequences
- No code changes with this ADR.
- Decisions 5 and 6 are critical (spending, contract constraints) and remain with the user.
