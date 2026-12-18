# ADR 0006 — Se `robots.txt` non si può leggere, il sito non si legge

**Data**: 15/12/2026 · **Stato**: deciso in autonomia nella fase 0 (Lettore pagine), recuperato
come ADR nella fase 2; da rivedere se l'utente non è d'accordo.

## Contesto
Il vincolo 1 del contratto impone di leggere solo dove è permesso. Un `robots.txt` può mancare,
rispondere con errore o non rispondere. Lo standard (RFC 9309) tratta i casi in modo diverso.

## Decisione
Nel Lettore pagine (`app/reader/reader.py`):
- `robots.txt` risponde con un codice 4xx (assente): tutto è permesso, come da RFC 9309.
- `robots.txt` risponde 5xx, non risponde, rimanda a un indirizzo non ammesso (lista dei siti
  vietati, rete interna) o supera i rimandi consentiti: **la pagina non si legge** e l'esito è
  `unreachable` con motivo «robots.txt could not be read», registrato in `page_reads`.
- Il risultato (anche «non leggibile») resta in cache per `robots_ttl_hours`.

## Alternative scartate
- Leggere comunque se `robots.txt` è illeggibile: più aziende lette, ma contro il vincolo 1 (nel
  dubbio non si legge). Gli errori sono non bloccanti (vincolo 8): l'azienda resta con i dati
  della fonte.

## Conseguenze
- Un sito con un guasto temporaneo del server viene saltato fino alla scadenza della cache.
- Test del contratto 3 e 5 coprono i casi.
