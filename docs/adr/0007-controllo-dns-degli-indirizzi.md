# ADR 0007 — Il Lettore pagine controlla dove risolve un indirizzo

**Data**: 15/12/2026 · **Stato**: deciso in autonomia nella fase 0, recuperato come ADR nella
fase 2.

## Contesto
Gli indirizzi da leggere arrivano da agenti che a loro volta leggono il web: sono dati non fidati.
Un indirizzo «pubblico» può risolvere a un indirizzo locale o di rete interna (SSRF), anche
dopo un rimando (redirect) o con forme numeriche insolite (`0x7f000001`, `2130706433`).

## Decisione
Il Lettore pagine (unico client HTTP, vincolo 1) rifiuta:
- indirizzi non http/https, senza host, `localhost` e suffissi interni (`urlcheck.check_url`);
- indirizzi numerici che spelano un IP non globale, anche in forma ottale, esadecimale o
  IPv6-mapped (`literal_ip`);
- nomi che **risolvono** a un indirizzo non globale (`_resolves_to_internal`), controllati prima
  di ogni richiesta, compresi i rimandi (`robots.txt` e pagine);
- gli indirizzi con `user:password@` non vengono mai salvati (`strip_userinfo`).
Il risolutore è iniettabile (`resolver=`) per i test, che non usano la rete.

## Alternative scartate
- Solo controllo testuale del nome: non ferma un nome pubblico che punta a una rete interna.

## Conseguenze
- Un controllo DNS in più per richiesta; nessuna dipendenza nuova.
- Resta una finestra teorica tra controllo e connessione (DNS rebinding): accettata per l'uso
  personale e locale; da rivedere se il programma diventasse un servizio.
