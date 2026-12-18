# Workflow di sviluppo (v3)

**Approvato il 16/12/2026**: sostituisce il workflow del 15/12/2026, troppo lento e costoso per un
MVP a uso personale. Documento di livello 3: lo cita il contratto ([CLAUDE.md](CLAUDE.md)) e non
può contraddirlo. Dice chi fa cosa e con quali controlli, con il minimo di passaggi.

## Principi
- **Una sessione fa tutto.** La sessione principale progetta, scrive codice e test, fa il commit.
  Niente sotto-agenti per implementare o rivedere un passo normale.
- **Le macchine controllano, non i modelli.** ruff, pytest (con i test del contratto) e il
  pre-commit hook sono il controllo di ogni commit. Una revisione con un modello è l'eccezione.
- **Leggere solo ciò che serve.** Il contratto è già nel contesto; gli altri documenti si leggono
  solo se il compito li tocca (CONVENZIONI.md se si scrive codice in un'area nuova, STRUTTURA.md se
  si creano moduli, ROADMAP.md se si sceglie cosa fare dopo).
- **Unità di lavoro = una funzionalità**: un ramo, uno o pochi commit, una PR. Niente cerimonia sui
  passi intermedi.

## Ruoli e modelli
| Ruolo | Chi | Cosa fa |
|---|---|---|
| Decisore | L'utente | Requisiti, decisioni critiche (elenco nel contratto), approvazione della fase, prove a mano dove indicato |
| Sviluppatore | La sessione principale | Piano breve, codice, test, commit, documenti, riepilogo |

- **Modello di default: Sonnet 5.5** (`claude-sonnet-5-5`) per il lavoro di routine.
- **Opus 5.5** (`claude-opus-5-5`) quando si progetta (nuova fase, ADR, cambio di architettura) o
  quando un problema resiste. Il cambio lo fa l'utente dal selettore del modello; la sessione lo
  suggerisce quando serve.
- **Sotto-agenti** solo per lavori davvero paralleli e indipendenti o per ricerche ampie nel
  codice. Il brief dice cosa leggere e non contiene mai segreti.

## Flusso di una funzionalità
1. **Requisito** dall'utente.
2. **Piano breve** (poche righe, nella chat); ADR solo per una decisione di architettura.
3. **Codice e test insieme**, sul ramo della funzionalità.
4. **Controlli automatici**: ruff e pytest verdi; l'hook li ripete al commit.
5. **Revisione mirata, solo se serve** (sotto).
6. **Commit** con versione alzata (REGOLE.md); push e PR restano decisioni dell'utente.

Una **decisione critica** (elenco nel contratto) ferma il lavoro finché l'utente non risponde.

### Quando si fa una revisione con un modello
Solo se il diff tocca un punto in cui un errore non lo vedrebbe nessun test:
- Gateway LLM, Lettore pagine (robots.txt, siti vietati), scritture del Gestore database e schema;
- segreti, sicurezza, dati non fidati (testo dei siti, PDF, risultati di ricerca);
- prompt degli agenti del prodotto.

Si usa `/code-review low` sul diff del ramo. Le osservazioni le corregge la stessa sessione; non si
fa un secondo giro salvo correzioni che cambiano la logica. Documenti, configurazione, pagine della
dashboard e rotte che chiamano moduli già fatti non hanno revisione con un modello.

### Checklist (per chi scrive e per la revisione)
- Il diff fa ciò che dice il piano, e niente di più.
- Nessun vincolo del contratto violato; i test del contratto pertinenti esistono e passano.
- Nessun segreto né dato personale; nessuna pagina letta fuori dal Lettore; nessuna chiamata a
  Claude fuori dal Gateway; nessuna scrittura fuori dal Gestore database.
- Nessuna dipendenza nuova non approvata.

## Fine fase
- **Riepilogo breve**: cosa è fatto, cosa non è testato con dati veri, cosa conviene provare a mano,
  scelte prese in autonomia. Costi di sviluppo solo se notevoli.
- **Lavagna e documenti** si aggiornano quando cambia il progetto, non a ogni fase; i documenti si
  aggiornano nello stesso commit della modifica che li rende veri.
- L'utente approva la fase sul riepilogo.

### Quando l'utente prova a mano
- **Le parti critiche** segnalate nel riepilogo: ciò che non si verifica con dati simulati e può
  costare o rompersi (prima chiamata vera a Claude o alla ricerca web, siti veri, segreti, azioni
  irreversibili);
- **i test end-to-end**, dalla fase 4 (MVP) in poi.

## Test e dati simulati
- I test si scrivono insieme al codice, un file per area, senza rete né chiave.
- Claude, la ricerca web e i siti sono simulati: un LLM finto con risposte registrate, un motore di
  ricerca finto, un web finto con `robots.txt` veri e siti vietati.
- I test del contratto sono numerati come nel contratto e citano il numero nel nome o nella
  docstring.

## Qualità degli agenti del prodotto
Il non determinismo è accettato, quindi la qualità si misura su un **set di prova**:
- Un elenco di aziende di prova (sito salvato in locale, Manuale di prova) con la **fascia attesa**
  e, dove serve, il punteggio atteso con una tolleranza.
- Per Poli e Aziende: zone e aziende note che devono comparire, e siti vietati che non devono
  essere letti.
- Si rimisura quando cambia un prompt, il modello o il Manuale di prova, **solo se l'utente lo
  chiede o a fine fase**: le misure con Claude vero costano.

## Costi
- **Prodotto**: ogni ricerca registra costo delle chiamate e delle ricerche web; il set di prova
  dà il costo medio per azienda valutata.
- **Sviluppo**: nessun tetto. Se un lavoro costa molto più del previsto la sessione lo dice.

## Decisioni e documenti
- Ogni decisione di architettura importante diventa un ADR in `docs/adr/`.
- Il contratto cambia solo con il sì esplicito dell'utente; gli altri documenti li aggiorna la
  sessione, nello stesso commit della modifica che li rende veri.

## Sicurezza
- `.env` mai nei commit, nei log, nei brief né nei prompt; i test controllano che la chiave non
  compaia.
- Niente richieste a servizi esterni senza avviso; le prove usano dati simulati.

## Storia
- **15/12/2026**: Opus progetta e orchestra, Sonnet implementa il core, Haiku il resto, Sonnet rivede
  ogni passo a contesto fresco.
- **16/12/2026**: superato. Ogni passo costava 70-120k token per sotto-agente più circa 100k per
  ogni giro di correzione: troppo lento e costoso per un MVP a uso personale. Ora una sessione fa
  tutto, i controlli automatici sono il cancello e la revisione con un modello resta solo sulle
  parti critiche. Se i bug sfuggiti crescono, la scelta si riapre.
