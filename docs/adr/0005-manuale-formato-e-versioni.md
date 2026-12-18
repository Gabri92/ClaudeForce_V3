# ADR 0005 — Formato del Manuale, campi obbligatori, versioni e proposte

**Data**: 15/12/2026 · **Stato**: deciso in autonomia nel piano della fase 1 (CONVENZIONI.md lascia
i formati come proposte da fissare); da rivedere se l'utente non è d'accordo.
Fonte del template: lavagna, pagina 3 «Template del Manuale».

## Contesto
La fase 1 costruisce il Manuale: nove sezioni, campi obbligatori, versioni, Agente Manuale,
proposte da confermare (contratto: obiettivo 1, vincoli 6, 11; test 10 e 16).

## Decisioni
1. **Sezioni uniformi.** Le nove sezioni (`profile`, `offer`, `ideal_client`, `zones`,
   `known_sources`, `criteria`, `need_signals`, `rules`, `decisions`) hanno tutte la forma
   `{"text": str, "fields": {nome: valore}, "sources": [{"ref": url|"user"|"default", "on": data,
   "note": str}], "unverified": [nome campo]}`. `rules` è fissa. Il vecchio esempio di CONVENZIONI.md
   (campi direttamente nella sezione) è sostituito da questo.
2. **Campi obbligatori** (percorso `sezione.campo`): `profile.skills` (competenze),
   `offer.services`, `ideal_client.sectors`, `ideal_client.size`, `zones.countries`. Un campo
   manca se è assente, vuoto, o elencato in `unverified` («non verificato»). `missing` si calcola,
   non si salva a mano.
3. **Template** in `reference/manual_template.json` (versionato, con fonte e data): sezioni vuote,
   i valori predefiniti di criteri e pesi (somma 100) e di segnali, la domanda italiana per ogni
   campo obbligatorio, il tipo di ogni campo (lista di stringhe, stringa). Il testo di `rules` sta
   nel template e il servizio lo rimette sempre: una modifica a `rules` è un errore.
4. **Versioni.** Ogni modifica che cambia il contenuto è una nuova riga in `manual_versions`
   (`created_by` = `user` o `manual_agent`); una modifica che non cambia nulla non crea versioni.
   Il numero di versione lo assegna il Gestore database.
5. **La ricerca parte solo con il Manuale completo**: `ManualService.start_search(sector, size)`
   solleva `ManualIncomplete` con l'elenco dei campi mancanti, altrimenti crea la ricerca.
6. **Domande senza LLM.** Il campo da chiedere è il primo mancante nell'ordine del template, la
   domanda è il testo del template (uno alla volta). L'LLM serve per due cose: compilare il Manuale
   dal profilo e trasformare la risposta libera in valori del campo.
7. **Proposte.** Un agente propone (`proposals`, stato `pending`); solo `confirm_proposal` applica
   la modifica creando una versione con `created_by = "user"`; `reject_proposal` la chiude. Una
   proposta decisa non si decide di nuovo. Tipi: `manual_change`, `known_source`, `decision`,
   `weights`, con payload a schema.
8. **Fonte e data.** Ogni valore messo da un agente porta una fonte (`ref`, `on`); i valori
   dell'utente hanno `ref = "user"`.
9. **Il profilo è un dato.** PDF (pypdf, limiti in `config.toml`), URL (solo dal Lettore pagine;
   LinkedIn si rifiuta con un messaggio chiaro) e testo entrano nel prompt solo fra delimitatori.

## Alternative scartate
- Sezioni con forme diverse (come nell'esempio di CONVENZIONI.md): validazione e API più lunghe,
  nessun vantaggio per ora.
- Domande formulate dall'LLM: costo e non determinismo senza bisogno; il template basta.

## Conseguenze
- Il Gestore database e le query crescono di poche operazioni (versioni, proposte).
- Le fasi 2-4 leggono il Manuale solo tramite `ManualService`.
