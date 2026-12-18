# ADR 0002 — Overture Maps read with pyarrow, outside the Fetcher

> **Superseded by v3 (2026-12-15).** It concerned a v2 source (Nominatim, Overpass, Overture, Common Crawl, OpenStreetMap) that v3 does not use: the code was removed. It remains as the history of the decision.

**Date**: 2026-12-13 · **Status**: decided on my own during phase 2 (point «To decide during
development» of STRUCTURE.md); to be reviewed if the user disagrees.

## Context
Overture Maps has no HTTP API: the data are public parquet files (a local folder or an anonymous
S3 bucket). The Fetcher reads only text pages, one at a time, and applies `robots.txt`, which is
meant for websites. CONVENTIONS.md says that the sources do not open connections of their own.

## Decision
`researcher/sources/overture.py` reads the parquet files with `pyarrow.dataset`, with filters that
the engine pushes down to the files (the bounding box of the cell and the NACE→Overture
categories): only the rows of the cell are downloaded, never the whole dataset. It is the **only**
module that imports `pyarrow` (test `test_only_the_overture_module_imports_pyarrow`). The source
is off as long as `[research.overture] dataset` in `config.toml` is empty: the name of the current
release is needed (docs.overturemaps.org). The reader is replaceable (`PlacesReader`): the tests
use local parquet files, without network.

## Consequences
- It is not scraping: it is open data published to be downloaded; constraint 1 is not touched. No
  secret, no cost.
- This is the only access to the web that does not go through the Fetcher; the Fetcher remains
  the only HTTP client.
- Overture is moving from `categories` to `taxonomy`: if the chosen release no longer has
  `categories`, reading fails with a recorded source error and `reference/nace_sources.json` is
  updated.
- Local folder: whoever wants to work offline can download a release and point to its folder.
