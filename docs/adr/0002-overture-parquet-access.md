# ADR 0002 — Overture Maps letto con pyarrow, fuori dal Fetcher

> **Superato dalla v3 (15/12/2026).** Riguardava una fonte della v2 (Nominatim, Overpass, Overture, Common Crawl, OpenStreetMap) che la v3 non usa: il codice è stato tolto. Resta come storia della decisione.

**Data**: 13/12/2026 · **Stato**: deciso in autonomia durante la fase 2 (punto «Da decidere durante lo
sviluppo» di STRUTTURA.md); da rivedere se l'utente non è d'accordo.

## Contesto
Overture Maps non ha un'API HTTP: i dati sono file parquet pubblici (cartella locale o bucket S3
anonimo). Il Fetcher legge solo pagine di testo, una alla volta, e applica `robots.txt`, pensato per
i siti. CONVENZIONI.md dice che le fonti non aprono connessioni proprie.

## Decisione
`researcher/sources/overture.py` legge i parquet con `pyarrow.dataset`, con filtri che il motore
spinge sui file (riquadro della cella e categorie NACE→Overture): si scaricano solo le righe
della cella, mai il dataset intero. È l'**unico** modulo che importa `pyarrow` (test
`test_only_the_overture_module_imports_pyarrow`). La fonte è spenta finché `[research.overture]
dataset` in `config.toml` è vuoto: serve il nome della release corrente (docs.overturemaps.org).
Il lettore è sostituibile (`PlacesReader`): i test usano file parquet locali, senza rete.

## Conseguenze
- Non si tratta di scraping: sono dati aperti pubblicati per essere scaricati; il vincolo 1 non è
  toccato. Nessun segreto, nessun costo.
- Questo è l'unico accesso al web che non passa dal Fetcher; il Fetcher resta l'unico client HTTP.
- Overture sta passando da `categories` a `taxonomy`: se la release scelta non ha più `categories`,
  la lettura fallisce con un errore di fonte registrato e si aggiorna `reference/nace_sources.json`.
- Cartella locale: chi vuole lavorare offline può scaricare una release e indicarne la cartella.
