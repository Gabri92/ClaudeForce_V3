# ADR 0003 — Eccezioni a robots.txt per Overpass e Common Crawl

> **Superato dalla v3 (15/12/2026).** Riguardava una fonte della v2 (Nominatim, Overpass, Overture, Common Crawl, OpenStreetMap) che la v3 non usa: il codice è stato tolto. Resta come storia della decisione.

**Data**: 13/12/2026 · **Stato**: accettato dall'utente («Sì, approvo»), dopo aver chiesto
conseguenze e rischi.

## Contesto
Il vincolo 1 impone il rispetto di `robots.txt`. Letti il 13/12/2026:
- `overpass-api.de`: `Disallow: /api/` per tutti gli agenti, quindi anche `/api/interpreter`.
- `index.commoncrawl.org`: `Disallow: /` (permessi solo `collinfo.json` e poche pagine); nel file
  si legge che «this file is for crawlers, and doesn't mean that you should not talk to the CDX API».
- `data.commoncrawl.org`: `Disallow: /`; nel file: «this disallow is for crawlers. of course you
  are welcome to download our data via https».
Sono API e archivi pensati per essere interrogati da programmi, come per Nominatim (ADR 0001): il
divieto è per i crawler. Senza eccezione la fonte OSM darebbe solo errori e Common Crawl sarebbe
sempre «non trovato».

## Decisione
In `config.toml`, `[fetcher] robots_exempt_prefixes`, si aggiungono:
`https://overpass-api.de/api/interpreter?`, `https://index.commoncrawl.org/`,
`https://data.commoncrawl.org/`. Per questi prefissi il Fetcher non consulta `robots.txt`
(il confronto è un `startswith` sull'URL). Ogni altro URL degli stessi host resta soggetto a
`robots.txt`; **i siti delle aziende restano sempre soggetti a `robots.txt`**, anche quando la
pagina viene letta da Common Crawl (il controllo avviene prima, vedi `site_reader.py`).

## Conseguenze
- Valgono le usage policy dei servizi: uso moderato di Overpass (una query per cella), lettura
  parsimoniosa di Common Crawl con timeout breve. Il Fetcher applica già User-Agent identificabile,
  una richiesta alla volta per dominio con pausa di 2 s e cache.
- Rischio se si esagera: limiti di frequenza (429/504) o blocco dell'indirizzo IP; in quel caso le
  fonti registrano un errore e la ricerca prosegue.
- `[fetcher] contact` in `config.toml` è impostato (email e pagina dell'utente), come chiedono le usage policy.
- Nessuna chiamata vera a questi servizi è ancora stata provata (vedi `notes/fase2.md`).
- Altre eccezioni richiedono un nuovo ADR e l'approvazione dell'utente.
- Test: `test_the_real_config_exempts_only_the_approved_endpoints`.
