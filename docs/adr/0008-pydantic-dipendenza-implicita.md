# ADR 0008 — `pydantic` è una dipendenza ammessa

**Data**: 15/12/2026 · **Stato**: **accettato dall'utente** («aggiorna ADR e contratto con
pydantic», 15/12/2026). Il contratto è aggiornato nello stesso commit.

## Contesto
I formati dei dati e le uscite degli agenti sono modelli `pydantic` (`app/common/models.py`,
`manual/model.py`, gli agenti), e il Gateway valida le risposte di Claude contro questi schemi
(vincolo 12, test 17). Fino alla fase 3 `pydantic` non era nell'elenco delle dipendenze ammesse
dal contratto né in `requirements.txt`: arrivava con FastAPI, che ne dipende. Il contratto dice
che ogni dipendenza nuova va chiesta prima, e questa era usata senza averla chiesta.

## Decisione
`pydantic` (versione 2 o successiva) è una dipendenza ammessa, elencata nel contratto
(«Strumenti e dipendenze») e in `requirements.txt`. Resta la libreria dei formati dei dati e degli
schemi degli agenti; non si usa per altro.

## Alternative scartate
- Lasciarla implicita (portata da FastAPI): se FastAPI cambiasse le sue dipendenze, l'installazione
  si romperebbe in silenzio.
- Validare a mano con la libreria standard: molto più codice e più errori su una parte che protegge
  dall'iniezione.

## Conseguenze
- Nessuna modifica al codice. `requirements.txt` dichiara `pydantic>=2`.
