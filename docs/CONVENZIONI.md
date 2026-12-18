# Convenzioni e architettura (v3)

**Approvato il 15/12/2026.** Si legge insieme al contratto ([CLAUDE.md](CLAUDE.md)), a REGOLE.md,
STRUTTURA.md e ROADMAP.md. Testo in italiano, nomi nel codice in inglese. I formati sotto sono
proposte: si fissano nel piano della fase 0 e poi si cambiano solo con un nuovo commit di questo file.

## Flusso generale
```
Profile (PDF/text/URL) → Manual agent → Manual (versioned)        (user answers missing fields)
Search (sector, size from the Manual):
  Hubs agent (web search) → zones with reason and source links     (user picks zones)
  Job runner, one Companies agent per zone, in parallel:
      web search + page reader → companies with site, city, source link
      dedup → page reader reads each company site → contacts, site summary
  When every site is read: Evaluator agent (no tools, a few at a time, at most
      `evaluator.max_per_search` per search) → score, band, rationale
      DB manager: write as soon as ready
  → Dashboard / API: read
```
Ogni fase salva appena ha un risultato; le aziende compaiono man mano. Le zone cercate insieme
restano separate: ogni azienda è legata alla zona (e alla ricerca) che l'ha trovata.

## Agenti
- Un agente è una funzione: `run_<agent>(context, input) -> output a schema`, che chiama il
  Gateway con il prompt e gli strumenti del suo ruolo. Nessun agente scrive nel database.
- Il contesto di ogni agente contiene solo le sezioni del Manuale che gli servono (tabella nel
  contratto) più l'input del momento.
- Ogni prompt ha una versione nel modulo dei prompt; cambia il prompt, cambia la versione.
- Strumenti degli agenti: `web_search` (lo strumento server dell'API di Claude, dal Gateway) e
  `read_page` (il Lettore pagine). Il Valutatore non ha strumenti.
- Un'uscita fuori schema è un errore registrato, non un risultato.

## Formati dei dati

### Manual (il Manuale)
```json
{
  "version": 3,
  "sections": {
    "profile":      { "text": "...", "fields": {}, "sources": ["..."] },
    "offer":        { "...": "..." },
    "ideal_client": { "sectors": ["62"], "size": "50-249", "avoid": [], "roles": ["CTO"] },
    "zones":        { "home": "...", "countries": ["NL", "DE"], "known_hubs": [], "languages": [] },
    "known_sources":{ "items": [ { "url": "...", "zone": "...", "checked_on": "2026-12-15",
                                  "reading_allowed": true } ] },
    "criteria":     { "weights": { "sector": 20 }, "bands": { "high": 75, "medium": 50, "low": 25 } },
    "need_signals": { "items": ["..."] },
    "rules":        { "fixed": true },
    "decisions":    { "items": [ { "on": "2026-12-15", "text": "..." } ] }
  },
  "missing": ["ideal_client.size"],
  "created_by": "user|manual_agent",
  "created_at": "2026-12-15T10:00:00Z"
}
```
Ogni modifica è una nuova riga in `manual_versions`; la versione corrente è l'ultima.

### Zone (uscita dell'Agente Poli)
```json
{ "name": "Eindhoven", "country": "NL", "reason": "two or three sentences",
  "sources": [ { "url": "https://...", "title": "..." } ], "estimated_companies": null }
```

### FoundCompany (uscita dell'Agente Aziende)
```json
{ "name": "Example B.V.", "website": "https://example.example", "city": "Eindhoven",
  "country": "NL", "zone": "Eindhoven", "source_url": "https://cluster.example/members",
  "sector_hint": "62", "size_hint": "50-249|unknown" }
```

### CompanyReport (dopo la lettura del sito, va al Valutatore)
```json
{
  "company": { "...": "FoundCompany fields", "sources": ["https://..."] },
  "contacts": [ { "type": "email|phone|form|linkedin_page", "value": "...", "page": "https://..." } ],
  "site_summary": "short rule-based summary, passed to the evaluator between delimiters",
  "read_status": "ok|blocked_by_robots|blocked_by_list|unreachable|error",
  "pages_date": "2026-12-15"
}
```

### Evaluation (uscita del Valutatore)
```json
{ "score": 0, "band": "high|medium|low|minimal",
  "criteria": [ { "name": "sector", "value": 0 } ],
  "rationale": "two or three sentences", "prompt_version": "1",
  "model": "claude-haiku-5-5", "llm_cost": 0.0 }
```
Il punteggio è la media pesata dei criteri con i pesi del Manuale, calcolata fuori dall'LLM. Il
modello dà solo un valore 0-100 per criterio e la motivazione (in italiano); un criterio omesso
esce dalla media, uno sconosciuto si ignora, una risposta senza alcun criterio noto è fuori schema.
Il testo del sito non si salva: il runner lo tiene in memoria fino alla valutazione (una ripresa
rilegge i siti dalla cache del Lettore). Un'azienda con sito non letto o senza contatto si valuta
sui dati dell'elenco. Si valutano solo le aziende `to_evaluate` o `contact_missing` mai valutate;
archiviate, escluse e contattate no.

### StatusChange, Feedback, Proposal
Cambio di stato con data ed esito; feedback `fit|not_fit` con motivo; proposta
`pending|confirmed|rejected` confermata solo da una chiamata dell'utente
(`POST /api/proposals/{id}/confirm`). Tipi di proposta v3: `manual_change`, `known_source`,
`decision`, `weights`.

## Database
- Unico scrittore: `db/manager.py`. Nessuna cancellazione tranne la cache.
- Tabelle proposte: `manual_versions`, `searches`, `zones`, `search_zones`, `companies`,
  `company_sources`, `contacts`, `evaluations` (con cronologia), `status_history`, `feedback`,
  `exclusions`, `proposals`, `llm_calls` (con le ricerche web e il costo), `page_reads`
  (url, esito, motivo dello stop), `cache`.
- Stati azienda: `new`, `to_evaluate`, `contacted`, `archived`, `excluded`, `contact_missing`.
- Esiti: `contacted`, `replied`, `client`. Fasce: `high` 75-100, `medium` 50-74, `low` 25-49,
  `minimal` 0-24 (soglie modificabili dal Manuale).
- Date ISO 8601 (UTC), importi in dollari.

## Gateway LLM
- Unica funzione d'ingresso per tutte le chiamate a Claude, ricerca web compresa.
- Prima della chiamata: ricerca in cache dove ha senso (Valutatore; non la ricerca web). Nessun
  tetto di spesa per ora (contratto, vincolo 14).
- Dopo: validazione dello schema, costo (token e ricerche web), riga in `llm_calls`.
- Il testo esterno (sito, PDF, risultati di ricerca) entra nel prompt solo fra delimitatori, con
  l'avvertenza che è un dato.
- Un LLM simulato (`FakeLLM`) con ricerca web simulata sostituisce Claude in test e demo.

## Lettore pagine
- Unico client HTTP per le pagine. Applica `robots.txt`, la **lista dei siti vietati**
  (`reference/blocked_sites.toml`: LinkedIn, motori di ricerca e i siti che vietano la lettura nei
  termini), User-Agent identificabile, un accesso alla volta per dominio con pausa, tetto alla
  dimensione, timeout, cache.
- Rifiuta indirizzi non http/https e locali o di rete interna.
- `access(url)` dice se un indirizzo si può leggere senza leggerlo; ogni stop si registra in
  `page_reads` con il motivo e si mostra nella pagina Ricerca («siti saltati»).
- Per sito al massimo 3-4 pagine (home, contatti, chi siamo).

## Job runner
- Un worker nel processo del server; stato e coda nel database, così un riavvio riprende.
- Una ricerca alla volta; dentro la ricerca le zone procedono in parallelo (numero massimo in
  `config.toml`), ognuna con il proprio Agente Aziende.
- Annullamento e pausa: il worker si ferma al passo successivo; ciò che è salvato resta.

## Regole di codice
1. **Lingua**: tutto in inglese nel codice; testi dell'interfaccia in italiano.
2. **Tipi**: annotazioni sulle funzioni pubbliche; i formati sopra sono modelli in `common/models.py`.
3. **Errori**: un errore su un'azienda, un sito o una zona non ferma la ricerca; si registra con
   contesto. Gli errori di configurazione fermano subito con un messaggio chiaro.
4. **Log**: utili, mai chiavi, mai dati personali.
5. **Ordine stabile**: ciò che si mostra si ordina con spareggio fisso (punteggio, nome, id), anche
   se i risultati degli agenti non sono deterministici.
6. **Test**: `pytest`, senza rete né chiavi; Claude, ricerca web e siti simulati.
7. **Configurazione**: valori regolabili in `config.toml`, segreti in `.env`.
8. **Dipendenze**: solo quelle ammesse nel contratto; nuove solo dopo conferma.
9. **Stile**: ruff, righe fino a 100 caratteri.
10. **SOLID e KISS**: ogni funzione e modulo fa una cosa; le dipendenze entrano dall'esterno; il
    codice più semplice che funziona vince.
11. **Niente ripetizioni**: una logica che compare due volte davvero si estrae in un punto solo.
