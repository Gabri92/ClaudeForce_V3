# ADR 0001 — Eccezione a robots.txt per l'API di Nominatim

> **Superato dalla v3 (15/12/2026).** Riguardava una fonte della v2 (Nominatim, Overpass, Overture, Common Crawl, OpenStreetMap) che la v3 non usa: il codice è stato tolto. Resta come storia della decisione.

**Data**: 13/12/2026 · **Stato**: accettato dall'utente (scelta «Eccezione per Nominatim»).

## Contesto
Il vincolo 1 del contratto impone il rispetto di `robots.txt`. Il `robots.txt` di
`nominatim.openstreetmap.org` (verificato il 13/12/2026) contiene `Disallow: /search` per tutti gli
agenti, quindi il Fetcher bloccava ogni geocoding («non permette questa richiesta»). Quel file è
pensato per i crawler; l'uso dell'API è regolato dalla *Nominatim Usage Policy* (massimo 1
richiesta al secondo, User-Agent identificabile, risultati in cache, uso moderato).

## Decisione
Il solo endpoint di ricerca di Nominatim (`https://nominatim.openstreetmap.org/search?`) è
elencato in `config.toml`, `[fetcher] robots_exempt_prefixes`. Per quel prefisso il Fetcher non
consulta `robots.txt`; valgono la usage policy e le regole che già applica (1 richiesta al
secondo, User-Agent, cache). Ogni altro URL, anche dello stesso host, resta soggetto a `robots.txt`.
Il vincolo 1 di `CLAUDE.md` richiama questa eccezione.

## Conseguenze
- La Usage Policy chiede un User-Agent che identifichi chi usa il servizio: va impostato
  `[fetcher] contact` in `config.toml` (oggi vuoto) con un'email o una pagina.
- Altre eccezioni richiedono un nuovo ADR e l'approvazione dell'utente.
- Test: `test_robots_exception_covers_only_the_listed_endpoint`.
