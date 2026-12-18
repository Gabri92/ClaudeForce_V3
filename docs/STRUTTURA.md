# Struttura del progetto (v3)

**Approvata il 15/12/2026.** Si legge insieme al contratto, REGOLE.md, CONVENZIONI.md e ROADMAP.md.
Struttura di arrivo. La v3 riparte da zero: nessun modulo si riprende dalla v2.

## Principi
- **Un motore, un'API**: la dashboard (e in futuro altri ingressi) chiama solo l'API.
- **Agenti come funzioni a schema**: ingressi e uscite in `common/models.py`.
- **Tre punti di passaggio**: `gateway` (unico verso Claude), `reader` (unico verso il web), `db`
  (unico che scrive).
- Tutto ciò che si regola sta in `config.toml`; i segreti solo in `.env`.

## Cartelle
```
ClaudeForce/
├── CLAUDE.md               # loads docs/CLAUDE.md
├── README.md
├── docs/
│   ├── CLAUDE.md           # the contract
│   ├── REGOLE.md  SVILUPPO.md  CONVENZIONI.md  STRUTTURA.md  ROADMAP.md  ANALISI.md
│   └── adr/                # architecture decision records, one decision per file
├── requirements.txt  requirements-dev.txt  pyproject.toml  config.toml  .env.example
├── app/
│   ├── main.py  version.py
│   ├── api/                # HTTP routes, SSE for progress
│   ├── search/             # search service: zones
│   ├── jobs/               # background runner, zones in parallel, resume, cancel
│   ├── gateway/            # the only Anthropic client: web search, cap, schema, cost; fake LLM
│   ├── reader/             # the only web client: robots.txt, blocked sites, per-domain lock, cache
│   ├── db/                 # schema.sql, manager.py (only writer), queries.py
│   ├── manual/             # template, Manual agent, versions, required fields
│   ├── agents/
│   │   ├── hubs.py         # Hubs agent: zones with reason and sources
│   │   ├── companies.py    # Companies agent: one per zone
│   │   ├── evaluator.py    # Evaluator agent: no tools
│   │   └── prompts.py      # prompts and their versions
│   ├── companies/          # dedup, site reading through the reader, contacts (GDPR filter), dashboard lists
│   ├── common/             # models.py, settings.py, errors.py, urls.py
│   └── web/                # static dashboard: Manuale, Zone, Ricerca, Aziende, Metriche
├── reference/              # Manual template, blocked sites list, small static data
├── data/                   # database, cache, archive/ (excluded from git)
├── scripts/hooks/          # pre-commit: version bump, ruff, pytest
└── tests/
    ├── fakes/              # fake LLM, fake web search, fake web
    ├── quality/            # agent test set: companies with expected band (see SVILUPPO.md)
    └── ...                 # one test file per area
```

## Regole di struttura
1. **Direzione delle dipendenze**: `api` → `manual`, `agents`, `companies` → `gateway`, `reader`,
   `db` → `common`. `jobs` chiama i moduli. Nessun giro all'indietro. Eccezione nota: gli agenti del prodotto leggono il formato del Manuale (`manual/model.py`) e l'Agente Manuale (`manual/agent.py`) usa i prompt di `agents/prompts.py`; nessun modulo importa servizi dell'altro pacchetto.
2. **Un solo scrittore del database**: solo `db/manager.py`.
3. **Un solo client verso Claude**: solo `gateway` importa `anthropic`.
4. **Un solo client verso il web**: solo `reader` importa `httpx`.
5. **Nessun modulo legge `.env`** tranne `common/settings.py`.
6. **La dashboard non ha logica**.
7. **I test rispecchiano le cartelle** e non usano rete né chiavi.
8. **Dati e segreti fuori da git**; `reference/` è versionata.
