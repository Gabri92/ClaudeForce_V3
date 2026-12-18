# Project structure (v3)

**Approved on 2026-12-15.** Read it together with the contract, RULES.md, CONVENTIONS.md and ROADMAP.md.
Target structure. v3 starts from zero: no module is taken from v2.

## Principles
- **One engine, one API**: the dashboard (and other entry points in the future) calls only the API.
- **Agents as schema functions**: inputs and outputs in `common/models.py`.
- **Three points of passage**: `gateway` (the only one towards Claude), `reader` (the only one
  towards the web), `db` (the only one that writes).
- Everything adjustable lives in `config.toml`; secrets only in `.env`.

## Folders
```
ClaudeForce/
├── CLAUDE.md               # loads docs/CLAUDE.md
├── README.md
├── docs/
│   ├── CLAUDE.md           # the contract
│   ├── RULES.md  DEVELOPMENT.md  CONVENTIONS.md  STRUCTURE.md  ROADMAP.md  ANALYSIS.md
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
│   └── web/                # static dashboard: Manual, Zones, Search, Companies, Metrics
├── reference/              # Manual template, blocked sites list, small static data
├── data/                   # database, cache, archive/ (excluded from git)
├── scripts/hooks/          # pre-commit: version bump, ruff, pytest
└── tests/
    ├── fakes/              # fake LLM, fake web search, fake web
    ├── quality/            # agent test set: companies with expected band (see DEVELOPMENT.md)
    └── ...                 # one test file per area
```

## Structure rules
1. **Direction of dependencies**: `api` → `manual`, `agents`, `companies` → `gateway`, `reader`,
   `db` → `common`. `jobs` calls the modules. No backward loop. Known exception: the product agents read the Manual format (`manual/model.py`) and the Manual Agent (`manual/agent.py`) uses the prompts of `agents/prompts.py`; no module imports services of the other package.
2. **A single database writer**: only `db/manager.py`.
3. **A single client towards Claude**: only `gateway` imports `anthropic`.
4. **A single client towards the web**: only `reader` imports `httpx`.
5. **No module reads `.env`** except `common/settings.py`.
6. **The dashboard has no logic**.
7. **Tests mirror the folders** and use no network or keys.
8. **Data and secrets outside git**; `reference/` is versioned.
