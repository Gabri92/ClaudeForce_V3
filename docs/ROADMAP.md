# Roadmap — ClaudeForce v3

**Approvata il 15/12/2026.** Viene dalle pagine 1-3 della lavagna. Le roadmap della v1
e della v2 restano nei rami `master` e `v2`. C = complessità da 1 a 5.

## Fasi

| Fase | Contenuto | C | Esce con |
|---|---|---|---|
| 0 · Base | ramo v3 svuotato dal codice della v2; Gateway con ricerca web e costo; Lettore pagine con lista dei siti vietati; schema del database v3; LLM e web simulati | 3 | Test del contratto 3, 4, 5, 13, 15, 20, 21 verdi |
| 1 · Manuale | template, Agente Manuale, domande sui campi mancanti, versioni, pagina Manuale | 3 | Manuale completo dal tuo profilo; test 10 e 16 |
| 2 · Poli | Agente Poli, pagina Zone, scelta delle zone | 3 | Zone con motivo e fonti; test 19 |
| 3 · Aziende | Agente Aziende per zona in parallelo, deduplica, lettura dei siti, contatti, pagina Ricerca | 4 | Aziende con fonte e contatto o `contact_missing`; test 2, 6, 9, 11, 18 |
| 4 · Valutatore e dashboard | Agente Valutatore, fasce, pagina Aziende, set di prova della qualità | 3 | **MVP**: prima ricerca vera; test 1, 7, 8, 12, 17 |
| 5 · Lavoro sui clienti | Contattate, archivia ed escludi, feedback, metriche, calibrazione dei pesi dai feedback | 3 | Test 14; dashboard usata ogni giorno |
| 6 · Più avanti | conferma del costo prima di partire e tetto di spesa, altri parametri (parole chiave, tecnologie, lingua), adattatore MCP, app o bot | — | Da decidere |

**Traguardo MVP** (fine fase 4): una ricerca vera su una o più zone scelte, con aziende valutate,
contatti e fonti, e i test del contratto delle fasi 0-4 verdi.

**Regola dalla fase 0**: ogni fase segue il flusso di SVILUPPO.md (snello dal 16/12/2026) e si chiude con
il riepilogo breve e l'approvazione dell'utente; la prova a mano solo per le parti critiche e i test end-to-end (SVILUPPO.md).

## Stato
| Fase | Stato |
|---|---|
| 0 | **codice e test completi (3.5.0)**, in attesa dell'approvazione dell'utente sul riepilogo |
| 1 | **codice e test completi (3.9.0)**, in 4 PR impilate (#2-#5); il client Claude vero non è ancora provato in rete; in attesa dell'approvazione dell'utente |
| 2 | **codice e test completi (3.13.0)**, in 4 PR impilate (#7-#10, mergiate); la prima chiamata vera con ricerca web non è provata |
| 3 | **codice e test completi (3.18.0)**, in 5 PR impilate (#12-#16); mai provata con Claude vero né con siti veri; in attesa dell'approvazione dell'utente |
| 4 | **codice e test completi (3.26.0)**, in 3 PR impilate (Valutatore, valutazione nel runner, pagina Aziende); mai provata con Claude vero: la prima valutazione vera è da provare a mano (`scripts/measure_evaluator.py` misura il set di prova); azioni sulle aziende (contattata, archivia, escludi, feedback) rimandate alla fase 5, come da tabella |
| 5 | **codice e test completi (3.31.0)**, in 4 PR impilate (azioni sulla scheda, feedback, Metriche, calibrazione dei pesi); mai provata a mano con dati veri; la calibrazione è una regola semplice (media dei criteri fra «adatte» e «non adatte»), da rivedere dopo i primi feedback veri |
| 6 | da iniziare |
