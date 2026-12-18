# Conventions and architecture (v3)

**Approved on 2026-12-15.** Read it together with the contract ([CLAUDE.md](CLAUDE.md)), RULES.md,
STRUCTURE.md and ROADMAP.md. The formats below are proposals: they are fixed in the plan of
phase 0 and then changed only with a new commit of this file.

## General flow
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
Every phase saves as soon as it has a result; companies appear as they come. Zones searched
together stay separate: every company is tied to the zone (and the search) that found it.

## Agents
- An agent is a function: `run_<agent>(context, input) -> output to a schema`, which calls the
  Gateway with the prompt and the tools of its role. No agent writes to the database.
- The context of every agent contains only the sections of the Manual it needs (table in the
  contract) plus the input of the moment.
- Every prompt has a version in the prompts module; when the prompt changes, the version changes.
- Tools of the agents: `web_search` (the server tool of the Claude API, from the Gateway) and
  `read_page` (the Page Reader). The Evaluator has no tools.
- An output outside the schema is a recorded error, not a result.

## Data formats

### Manual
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
Every change is a new row in `manual_versions`; the current version is the last one.

### Zone (output of the Hubs Agent)
```json
{ "name": "Eindhoven", "country": "NL", "reason": "two or three sentences",
  "sources": [ { "url": "https://...", "title": "..." } ], "estimated_companies": null }
```

### FoundCompany (output of the Companies Agent)
```json
{ "name": "Example B.V.", "website": "https://example.example", "city": "Eindhoven",
  "country": "NL", "zone": "Eindhoven", "source_url": "https://cluster.example/members",
  "sector_hint": "62", "size_hint": "50-249|unknown" }
```

### CompanyReport (after the site is read, goes to the Evaluator)
```json
{
  "company": { "...": "FoundCompany fields", "sources": ["https://..."] },
  "contacts": [ { "type": "email|phone|form|linkedin_page", "value": "...", "page": "https://..." } ],
  "site_summary": "short rule-based summary, passed to the evaluator between delimiters",
  "read_status": "ok|blocked_by_robots|blocked_by_list|unreachable|error",
  "pages_date": "2026-12-15"
}
```

### Evaluation (output of the Evaluator)
```json
{ "score": 0, "band": "high|medium|low|minimal",
  "criteria": [ { "name": "sector", "value": 0 } ],
  "rationale": "two or three sentences", "prompt_version": "2",
  "model": "claude-haiku-5-5", "llm_cost": 0.0 }
```
The score is the weighted average of the criteria with the weights of the Manual, computed outside
the LLM. The model gives only a value 0-100 per criterion and the rationale (in English); an
omitted criterion drops out of the average, an unknown one is ignored, an answer without any known
criterion is outside the schema. The site text is not saved: the runner keeps it in memory until
the evaluation (a resume reads the sites again from the Reader cache). A company with an unread
site or without a contact is evaluated on the data of the list. Only companies that are
`to_evaluate` or `contact_missing` and never evaluated are evaluated; archived, excluded and
contacted ones are not.

### StatusChange, Feedback, Proposal
A status change with date and outcome; feedback `fit|not_fit` with a reason; a proposal
`pending|confirmed|rejected` confirmed only by a call of the user
(`POST /api/proposals/{id}/confirm`). v3 proposal types: `manual_change`, `known_source`,
`decision`, `weights`.

## Database
- Single writer: `db/manager.py`. No deletion except the cache.
- Proposed tables: `manual_versions`, `searches`, `zones`, `search_zones`, `companies`,
  `company_sources`, `contacts`, `evaluations` (with history), `status_history`, `feedback`,
  `exclusions`, `proposals`, `llm_calls` (with the web searches and the cost), `page_reads`
  (url, outcome, reason of the stop), `cache`.
- Company statuses: `new`, `to_evaluate`, `contacted`, `archived`, `excluded`, `contact_missing`.
- Outcomes: `contacted`, `replied`, `client`. Bands: `high` 75-100, `medium` 50-74, `low` 25-49,
  `minimal` 0-24 (thresholds editable from the Manual).
- ISO 8601 dates (UTC), amounts in dollars.

## LLM Gateway
- A single entry function for all calls to Claude, web search included.
- Before the call: cache lookup where it makes sense (Evaluator; not web search). No spending cap
  for now (contract, constraint 14).
- After: schema validation, cost (tokens and web searches), a row in `llm_calls`.
- External text (site, PDF, search results) enters the prompt only between delimiters, with the
  warning that it is data.
- A simulated LLM (`FakeLLM`) with simulated web search replaces Claude in tests and demos.

## Page Reader
- The only HTTP client for pages. It applies `robots.txt`, the **list of forbidden sites**
  (`reference/blocked_sites.toml`: LinkedIn, search engines and the sites that forbid reading in
  their terms), an identifiable User-Agent, one access at a time per domain with a pause, a size
  cap, a timeout, a cache.
- It refuses addresses that are not http/https and local or internal-network ones.
- `access(url)` says whether an address can be read without reading it; every stop is recorded in
  `page_reads` with the reason and shown on the Search page («skipped sites»).
- At most 3-4 pages per site (home, contacts, about).

## Job runner
- One worker inside the server process; state and queue in the database, so a restart resumes.
- One search at a time; inside the search the zones proceed in parallel (maximum number in
  `config.toml`), each with its own Companies Agent.
- Cancel and pause: the worker stops at the next step; what is saved stays.

## Code rules
1. **Language**: everything in English, in the code and in the interface texts.
2. **Types**: annotations on public functions; the formats above are models in
   `common/models.py`.
3. **Errors**: an error on a company, a site or a zone does not stop the search; it is recorded
   with context. Configuration errors stop immediately with a clear message.
4. **Logs**: useful, never keys, never personal data.
5. **Stable order**: what is shown is sorted with a fixed tiebreak (score, name, id), even if the
   results of the agents are not deterministic.
6. **Tests**: `pytest`, without network or keys; Claude, web search and websites simulated.
7. **Configuration**: adjustable values in `config.toml`, secrets in `.env`.
8. **Dependencies**: only those allowed in the contract; new ones only after confirmation.
9. **Style**: ruff, lines up to 100 characters.
10. **SOLID and KISS**: every function and module does one thing; dependencies come in from
    outside; the simplest code that works wins.
11. **No repetition**: logic that really appears twice is extracted into one place.
