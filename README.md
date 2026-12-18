# ClaudeForce

> Progetto personale, non affiliato con Anthropic né con Salesforce. Claude è un marchio di
> Anthropic; il programma usa l'API di Claude. Licenza: [AGPL-3.0](LICENSE).
>
> *Personal project, not affiliated with Anthropic or Salesforce. Claude is a trademark of
> Anthropic; this program uses the Claude API. License: [AGPL-3.0](LICENSE).*

Motore di ricerca clienti per freelance (**ramo `v3`**): un agente con ricerca web trova i poli
europei per settore e taglia, l'utente sceglie le zone, un agente cerca le aziende, un agente
valuta il sito di ogni azienda contro il Manuale. La v3 riparte da zero: il codice della v2 è
stato tolto (resta nella cronologia, ramo `v2`).

Contratto e documenti di progetto, approvati il 15/12/2026, stanno in `docs/`: `CLAUDE.md`
(contratto), `REGOLE.md`, `SVILUPPO.md`, `STRUTTURA.md`, `CONVENZIONI.md`, `ROADMAP.md`.

Versione attuale: **3.33.0**

## Stato

Fase 0 (Base) completata nel codice, in attesa dell'approvazione: configurazione stretta e
segreti, database v3 con Gestore unico e senza cancellazioni, Gateway LLM con ricerca web e costo
(LLM finto per i test), Lettore pagine con lista dei siti vietati, `robots.txt` e lettura
educata, server solo locale. Il client Anthropic vero non è ancora provato con la rete.
Vedi `docs/ROADMAP.md`.

Fase 1 (Manuale) completata nel codice: template e versioni, proposte da confermare, Agente
Manuale (PDF, URL o testo), API e prima pagina della dashboard (`/manual.html`). Il client
Anthropic vero non è ancora provato in rete.

Fase 4 (Valutatore e dashboard) completata nel codice: Agente Valutatore (senza strumenti, punteggio
dai pesi del Manuale, fasce da `config.toml`), valutazione delle aziende nella ricerca (tetto per
ricerca, stop e ripresa) e pagina Aziende (`/aziende.html`) in sola lettura. Non ancora provata
con Claude vero. La pagina Aziende ha il comando «Valuta le aziende da valutare», che valuta le aziende già salvate (solo il Valutatore, fino al tetto per avvio).

Fase 5 (lavoro sui clienti), in corso: sulla scheda di un'azienda si segna Contattata (con esito
contattata, ha risposto, cliente), «Annulla contatto», Archivia e Ripristina, «Escludi per sempre»
(per dominio, non si rilegge né si rivaluta), un feedback «Adatta» / «Non adatta» con motivo
la pagina Metriche (`/metriche.html`) e la calibrazione dei pesi dai feedback, che crea solo una proposta da confermare nel Manuale. Nulla si cancella e il programma non scrive mai alle
aziende.

## Avvio

```
pip install -r requirements-dev.txt
copy .env.example .env      # poi inserire la chiave in .env
git config core.hooksPath scripts/hooks   # attiva il pre-commit (versione, ruff, pytest)
pytest
ruff check .
```
