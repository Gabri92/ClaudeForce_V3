# Analysis of CLAUDE.md and RULES.md (v1)

> **v2 note (2026-12-12)**: this document contains the analysis of v1 and remains valid for the
> choices that v2 inherited (sources, GDPR, polite scraping, bands, deletions). The reasons of v2
> (Consultant, NACE, hybrid architecture, mockups, risks, roadmap) are on the project whiteboard
> (a private document of the author, not included); the decisions taken are summarized in
> CLAUDE.md, section «Decisions already taken».
>
> **v3 note**: v3 replaced the data sources and the search flow described here (see the contract in
> `CLAUDE.md`). This file is kept only as the history of the reasoning; the names of the roles
> (Researcher, Analyst) and the open-data sources below belong to v1/v2.

Status: proposal, no change applied yet to CLAUDE.md or RULES.md.
How to use it: one point at a time is discussed; for each one the decision is noted in the
**Decision** line.

[RULES.md](RULES.md) contained only the title. In [CLAUDE.md](CLAUDE.md) the sections
"Constraints", "To try it", "Tests" and "How you work" were empty or barely started.

---

## 1. Gaps that block the implementation

### 1.1 Source of the company data
"Takes the companies of the area from the map" does not say where they come from.
- Realistic options: OpenStreetMap/Overpass (free), Google Places (paid), chamber of commerce
  registers or company registers, directories such as the Yellow Pages.
- **Proposal**: OpenStreetMap as the initial source (free and legal), with a replaceable
  interface.
- To decide: which source, and whether there is a budget for APIs.
- **Decision**: DECIDED. Global search over several free sources, no paid API (no Google Places,
  HERE, TomTom, Mapbox, Hunter/Apollo etc.).
  - Sources: OpenStreetMap (Overpass), Overture Maps, Foursquare Open Source Places, Wikidata,
    open company registers per country (added only where needed), discovery from the web (Common
    Crawl, keyword search with free methods).
  - Every source is a module with the same interface, replaceable and addable without touching
    the rest.
  - The area is divided into cells; the cells already searched are saved with a date, to resume
    and update only what is old.
  - Deduplication by website domain, normalized name and distance between coordinates.
  - A cheap filter (rules) before the in-depth evaluation.
  - A permanent cache of every response and page read; polite scraping (robots.txt, rate limits,
    one access per domain at a time).
  - Initial countries: Spain, Italy, the Netherlands, Germany, Switzerland, the United Kingdom,
    the USA. The list must stay editable: countries can be added and removed from configuration,
    without touching the code.
  - Note on company registers (from my knowledge, to be verified during development): open
    coverage differs a lot from country to country. The United Kingdom (Companies House) and
    Switzerland (Zefix) are the most accessible; the Netherlands partial; Spain, Italy, Germany
    and the USA are more fragmented or paid. Where there is no open register, only the other
    sources apply for that country (OSM, Overture, Foursquare, Wikidata, Common Crawl).

### 1.2 How to "search the web"
- A search engine (with an API or not) and a choice on how to read the pages are needed.
- "As few dependencies as possible" conflicts: web search almost always requires an API or a
  scraper.
- **Proposal**: list the allowed dependencies (HTTP client, HTML parser, database library).
- **Decision**: DECIDED. In the first version no search engine (neither Google nor SearXNG):
  scraping the engines violates constraint no. 1 and the official APIs are paid.
  - Discovery: the sources of point 1.1 plus Common Crawl (index per domain/country, then a
    keyword filter on the text of the pages).
  - Enrichment: the Researcher reads the site of every company directly (contacts, about,
    services), respecting robots.txt.
  - The search engine remains an optional module, off by default, with the same interface as the
    other sources, to be added only if the coverage turns out insufficient.
  - Allowed dependencies: still to be listed when the language is chosen (point 4.4).

### 1.3 Who does the comparison and how (Analyst)
The Analyst must evaluate the fit. Possible ways:
- rules and keywords;
- an LLM (Claude API);
- embeddings.

Missing:
- the **fit scale** (0-100? high/medium/low/minimal?) and the thresholds for the dashboard pages;
- the **scoring criteria** (sector, size, technologies, distance);
- the format of the **rationale**: a proposal to save a sentence that explains why the company
  fits.
- **Decision**: DECIDED (two minor details remain, at the bottom). A hybrid approach with an LLM:
  rules and keywords immediately discard the obvious cases (cheap filter), the LLM evaluates only
  the remaining companies. The use of the paid LLM API is allowed for the Analyst (the exclusion
  of paid APIs concerns data sources).
  - The companies discarded by the rules are NOT deleted: they go to the "low fit" section with
    the reason for the discard.
  - Scale: score 0-100 with four bands for the dashboard pages: 75-100 high, 50-74 medium, 25-49
    low, 0-24 minimal (a dedicated section).
  - Criteria: match between the services of the profile and the needs of the company, sector,
    suitable size, geographic proximity, need signals (e.g. a dated site, absence of a certain
    skill). Weights settable by the user in the profile, initially equal.
  - Rationale: two or three sentences that explain the score, plus the list of the criteria that
    weighed the most.
  - Cost control: a maximum LLM spending cap per search, settable; when reached it stops and
    saves what it has already evaluated.
  - LLM: the Claude API, with the user's personal key. The model is a parameter of `config.toml`,
    not written in the code.
  - Default spending cap: 10 euros per search, editable.
  - Default model: Haiku 5.5 (`claude-haiku-5-5`), the cheapest, for mass evaluation; replaceable
    from `config.toml` with a more capable one (e.g. Sonnet 5.5, `claude-sonnet-5-5`).

### 1.4 How the profile is read
- LinkedIn forbids scraping, in contradiction with constraint no. 1.
- **Proposal**: the user uploads a PDF exported from LinkedIn, or pastes the text, or gives the
  URL of the portfolio.
- A **profile schema** is needed (skills, sectors, services, rates, languages, work area).
- The **integrated chat** must say when it is activated (e.g. required fields are missing).
- **Decision**: DECIDED. No LinkedIn scraping. Three inputs, combinable:
  1. the PDF of the LinkedIn profile ("Save as PDF");
  2. pasted text;
  3. the URL of the portfolio (a public site, read with the polite scraping already decided).
  - The LLM fills in the profile schema (skills, sectors, services, rates, languages, work area);
    the user edits it in the dashboard.
  - Required fields to start a search: services offered, sectors of interest, work area.
  - The integrated chat is activated only when required fields are missing and asks only for
    those.

### 1.5 Database
Neither the type (proposal: SQLite) nor the schema is indicated.
- Minimum tables: `companies`, `contacts`, `searches`, `profile`.
- Fields per company: name, address, coordinates, website, LinkedIn, contacts, score, rationale,
  source, date of detection, status.
- Missing are **deduplication** (the same company in two searches) and the **update** of old data.
- **Decision**: DECIDED. SQLite (a single file, no server).
  - Tables:
    - `companies`: name, address, coordinates, website, LinkedIn, sector, size, sources, date of
      detection, score, band, rationale, status (`new`, `contacted`, `archived`,
      `contact_missing`).
    - `contacts`: linked to the company; type (email, phone, web form, LinkedIn), value, page of
      origin.
    - `searches`: area, filters, date, LLM cost, number of companies found.
    - `searched_cells`: cell, source, date.
    - `profile`: the freelancer's data, with the history of the changes.
    - `cache`: responses and pages already read, with a date.
  - Deduplication: a company found in several sources or searches remains one row; it is
    recognized by the website domain, then by name and position; the sources are merged into a
    list.
  - Update: data older than 6 months is rechecked at the next search; the previous score remains
    in the history.
  - No deletion: the application never runs `DELETE` on the companies; a company that is no
    longer interesting only changes status or band.

---

## 2. Contradictions and ambiguous points

### 2.1 "Always find a contact"
Sometimes there is no public email. **Proposal**: the company is saved anyway with the status
"contact missing" and a further search, without discarding it (consistent with "never delete").
- **Decision**: DECIDED.
  - The Researcher searches in this order: email on the site (contact page, footer, "about"), a
    contact form, phone, the company's LinkedIn page.
  - A web form and a phone number are also valid contacts, not only email.
  - If it finds nothing the company is saved with the status `contact_missing`; the search for
    the contact is retried at the next search.
  - The `contact_missing` companies have a dedicated page in the dashboard.
  - The "always" of the contract becomes: every company has a contact or an explicit status that
    says why it is missing.

### 2.2 "Never delete"
Does it also apply to searches and the user's edits? How is "archived" distinguished from "low
fit"?
- **Decision**: DECIDED.
  - Protected: companies, contacts, historical scores and searches. The code never runs `DELETE`
    on these tables. Changes to the profile are saved with a history.
  - *Low fit*: a judgment of the Analyst (band 0-24); it changes if the evaluation changes.
  - *Archived*: a choice of the user ("I am not interested"), independent of the score; hidden
    from the normal pages but viewable and restorable.
  - An archived company that reappears in a later search is not proposed again as new and keeps
    its status.
  - The only exception: the cache (pages and responses) can be cleaned because it is
    reconstructible; it must be written explicitly in the contract.

### 2.3 Filters
Which ones? Sector, size, number of employees, revenue, technologies, distance? For each one:
required or not, and whether it applies before or after the search.
- **Decision**: DECIDED.

  | Filter | Required | When it applies |
  |---|---|---|
  | Geographic area | Yes | Before: decides where to search |
  | Sector / category | No | Before, on the categories of the sources; then reconfirmed after reading the site |
  | Keywords | No | After, on the text of the site |
  | Size (micro, small, medium, large) | No | After, estimated from the site and from the registers where they exist |
  | Technologies used | No | After, detected from the site |
  | Language of the site | No | After |
  | Only companies with a website | No | Before, on the data of the sources |
  | Distance from the chosen point | No | Before, from the radius on the map |

  - The filters applied "after" do not discard companies: they lower the score or put them in
    "low fit".
  - Revenue and number of employees are not filters, because the free sources almost never have
    this data.

### 2.4 Map
A web component is needed (Leaflet/OSM). Is the area drawn as a polygon or a radius? Does the
search bar do geocoding?
- **Decision**: DECIDED.
  - Component: Leaflet with OpenStreetMap tiles (free, no API key); respect the policy of the
    public tiles (moderate use, visible attribution).
  - Area selection, three ways that produce the same thing (a GeoJSON area):
    1. circle: a point plus a radius (it also gives the "distance" filter);
    2. a rectangle or polygon drawn on the map;
    3. a search bar with geocoding (Nominatim, free, max one request per second) that returns the
       boundaries, which can then be narrowed.
  - Cap on the size of the area: about 50 km of radius or equivalent, with a warning; the user can
    split it into several searches.
  - Before the evaluation the dashboard shows how many companies are in the raw list and the
    estimated LLM cost, and asks for confirmation.

### 2.5 Execution
Synchronous or background search? Maximum number of companies per search? How is the progress
seen? With hundreds of companies it can take minutes.
- **Decision**: DECIDED.
  - In the background: the search is a separate job; the dashboard stays usable and shows the
    progress (source in progress, companies found, read, evaluated, LLM cost so far).
  - Phases with immediate saving: 1) the raw list from the sources, 2) reading the sites, 3)
    evaluation. The companies appear in the dashboard as they come.
  - Resume: after a close or an error the search restarts from where it got to (cells searched
    and cache).
  - Cancel: a button to stop; what is already saved stays.
  - Limit: 500 companies to evaluate with the LLM per search (editable), besides the spending
    cap. The remaining ones stay in the raw list with the status `to_evaluate` and can be
    evaluated later.
  - One search at a time in the first version.

### 2.6 Users
A single local user or several users with a login? Presumed: only one, and local.
- **Decision**: DECIDED. A single, local user.
  - The application runs on the user's computer; the dashboard opens on `localhost`, reachable
    only by them.
  - No login or account management; a single profile.
  - Several users or remote access would be an extension to be designed separately; the database
    schema does not prevent it.
- Note for the contract: add the status `to_evaluate` to the list of company statuses (point 1.5).

---

## 3. Constraints (point 2 is empty)

Candidates to add:
- respect `robots.txt`, an identifiable User-Agent, a request rate limit;
- **GDPR**: the contacts of natural persons are personal data. Save only generic company contacts
  (info@, pec@) or also names? For how long?
- no automatic sending of messages to the contacts found (search only);
- API keys never in the code, but in `.env`;
- if a company cannot be read the search continues and the error is recorded.
- **Decision**: DECIDED. Constraints to write in the contract:
  1. Scraping only where it is allowed: respect for `robots.txt` and the terms of use, an
     identifiable User-Agent, only one access at a time per domain with a pause between
     requests. If a site does not allow it, it is not read and the company keeps the data of the
     sources.
  2. No scraping of LinkedIn or of search engines.
  3. No paid data APIs. The only paid API allowed is the LLM's for the Analyst, always under the
     spending cap.
  4. GDPR: only public company contacts are saved (info@, contact@, pec, phone, web form). No
     names of natural persons and no personal emails.
  5. No automatic sending: the program never writes to or calls companies.
  6. No deletion of companies, contacts and scores (exception: the cache, point 2.2).
  7. Secrets out of the code: the LLM key in an `.env` file, excluded from any commit.
  8. Non-blocking errors: if a company or a site cannot be read, the error is recorded and the
     search continues.
  9. Respect for open sources: attribution of OSM and the other sources in the dashboard,
     moderate use of Overpass and Nominatim.

---

## 4. Sections to complete

### 4.1 To try it
A start command and a complete example: a small zone, 3 filters, expected result.
- **Decision**: DECIDED. Everything from the interface, except the LLM key.
  - Start: create the environment and install the dependencies (`pip install -r
    requirements.txt`); copy `.env.example` to `.env` and put in the LLM key; start with
    `uvicorn` and open `http://localhost:8000`.
  - The LLM key lives only in the `.env` file (no "Settings" page to enter it).
  - No example profile file to upload by hand: the profile is created from the "Profile" page
    (tabs: upload PDF, paste text, give the portfolio URL), with editable fields and a chat for
    the missing required fields.
  - Complete example: upload the profile, choose a small zone on the map (a circle of ~2 km), set
    2-3 filters, start and confirm the estimate.
  - Expected result: after a few minutes the dashboard shows the companies sorted by score, each
    with a contact or the status `contact_missing`, rationale and source; no company deleted; LLM
    cost within the cap.
  - Demo mode: a "Load example data" button in the interface; it inserts a fictitious profile and
    companies already evaluated with a simulated LLM, to try the pages and filters without a key
    or network. The tests also use the simulated LLM.
  - Test zone: the metropolitan area of Barcelona (boundaries from geocoding). It is much bigger
    than the planned ~2 km circle: for the example, tight filters (sector + only with a website)
    and the cap of 500 companies evaluated by the LLM are needed; the raw list will remain large
    and the rest goes to `to_evaluate`. The automatic tests do not use this zone but small
    example data.
  - Note: the sites will be in Spanish and Catalan; the "site language" filter and the LLM's
    reading must handle them.

### 4.2 Tests that must pass
Proposals:
1. no company is ever deleted;
2. every saved company has at least one contact or the "missing" status;
3. scraping respects `robots.txt`;
4. the same input produces the same ordering;
5. the profile edited by the user is saved.
- **Decision**: DECIDED. All runnable without network and without a key (simulated LLM and
  sources):
  1. No deletion: after a search, a new search, archiving, restoring, the number of companies,
     contacts and scores does not decrease.
  2. Every saved company has at least one contact or the status `contact_missing`.
  3. robots.txt: a site that forbids access is not read; the company keeps the data of the
     sources.
  4. Polite scraping: never more than one access at a time per domain, with the planned pause.
  5. Deduplication: the same company from two sources becomes a single row with the sources
     merged.
  6. The same input data, the same order and the same bands.
  7. Scores 0-24 end up in the "low fit" section, they are not discarded.
  8. Spending cap and company limit: the search stops, saves what it evaluated and leaves the
     rest `to_evaluate`.
  9. Resume: an interrupted search restarts without redoing the cells already searched.
  10. Profile: the changes are saved with a history; without the required fields the search does
      not start.
  11. GDPR: no personal name and no personal email is saved.
  12. An archived company that reappears is not proposed again as new.
  13. The LLM key does not appear in the code or in the logs.

### 4.3 How you work
Examples: a plan before the code, small steps, frequent commits, no new dependency without asking,
questions instead of assumptions.
- **Decision**: DECIDED.
  1. Read CLAUDE.md every time you plan. CLAUDE.md refers to RULES.md, STRUCTURE.md and
     CONVENTIONS.md, which must be read with it.
  2. A short plan before the code for each part (Researcher, Analyst, Database Manager,
     Dashboard), but WITHOUT waiting for the go-ahead: proceed on your own. **Updated**: do not
     stop at every step; stop only for the critical decisions (see below).
  3. One part at a time, in the order database → sources and Researcher → Analyst → dashboard,
     each with its tests working before the next one.
  - **Critical decisions** (here you stop and ask):
    - adding a new library or dependency;
    - introducing a paid API or service, or choosing between a paid one and a free alternative;
    - anything that violates or requires changing a constraint of the contract (scraping, GDPR,
      deletions, spending);
    - changing the database schema in a way that is not compatible with the data already saved;
    - external or irreversible actions (installing software, requests to unplanned external
      services, push or publications);
    - an ambiguity in the contract that changes the behaviour visible to the user and has no
      obvious default.
  - For everything else (implementation choices, names, internal structure, reversible details)
    decide on your own and note the choice in the summary at the end of the part.
  4. Tests together with the code, among those of point 4.2.
  5. No new dependency without asking, beyond the allowed ones (point 4.4).
  6. Questions instead of assumptions if something in the contract is unclear, but only for the
     critical decisions above; for reversible details, choose and note.
  7. No external actions without warning: do not install or run anything external and do not make
     requests to external services without saying so; tests use simulated data.
  8. Commit only on request, with clear messages, one per finished step.
  9. At the end of every part: a summary of what is done, what is tested and what is not, with
     the problems found.
  10. Project structure and architecture: defined in STRUCTURE.md and CONVENTIONS.md (to be
      written, see below), not in the contract.
- New files to create: STRUCTURE.md (project structure) and CONVENTIONS.md (architecture and code
  conventions). The contract carries the references.

### 4.4 Stack
TypeScript or Python must be chosen now, because it changes the rest. **Proposal**: Python
(FastAPI or http.server) with SQLite and plain HTML/JS.
- **Decision**: DECIDED. Python + FastAPI, SQLite, plain HTML/JS.
  - Allowed dependencies: FastAPI + Uvicorn (server), httpx (HTTP client), selectolax or
    BeautifulSoup (HTML), anthropic (the Analyst's LLM), pypdf (profile PDF), pytest (tests);
    browser side Leaflet from a local file.
  - Everything else is the standard library (`sqlite3`, `urllib.robotparser`, etc.).
  - Every new dependency must be asked for first.
  - It also closes point 1.2: the list of allowed dependencies.
  - Still open: the LLM model and the default value of the spending cap (point 1.3).

---

## 5. What to put in RULES.md

The file is empty. The rules apply to all projects, not only this one. Examples:
- language of comments and messages (Italian?);
- code style and naming conventions;
- how you want the commits;
- doubt: ask or choose a default?;
- do not install or run anything external without warning;
- where to save data and temporary files.
- **Decision**: DECIDED.
  - Language: everything concerning the codebase is in English: names of folders, files, modules,
    functions, variables, tables and fields, comments, commit messages, test texts. For the rest
    (communication with the user, documents such as CLAUDE.md, RULES.md, ANALYSIS.md, interface
    texts) Italian is used. *(Superseded on 2026-12-18: everything is now in English, see
    RULES.md.)*
  - When in doubt: ask. No default chosen on your own.
  - Consequence: the drafts STRUCTURE.md and CONVENTIONS.md use Italian names in the code
    (`ricercatore`, `analista`, `gestore.py`, `aziende`, `contatti`, ...) and must be translated
    into English. The names of the roles in the contract remain in Italian.
  - Names in the code (translation approved):
    - roles: Ricercatore → `researcher`, Analista → `analyst`, Database Manager → `db_manager`
      (file `manager.py` in the `database` module), Dashboard → `dashboard`;
    - terms: sources → `sources`, cells → `cells`, companies/contacts/searches →
      `companies`/`contacts`/`searches`, profile → `profile`, cache → `cache`;
    - statuses: `new`, `to_evaluate`, `contacted`, `archived`, `contact_missing`;
    - bands: `high`, `medium`, `low`, `minimal`;
    - the fields of the JSONs go into English (`name`, `address`, `score`, `rationale`, ...);
    - the texts shown to the user in the interface remain in Italian. *(Superseded: they are now
      in English.)*
  - Style: formatting and checks with ruff (a development dependency, added to the list of 4.4),
    lines up to 100 characters.
  - Already decided elsewhere, to be carried into RULES.md: do not install or run anything
    external without warning (4.3); data and temporary files in `data/`, outside git
    (STRUCTURE.md).

---

## The five decisions that unblock almost everything

1. **Source of the companies**: is OpenStreetMap fine?
2. **Language**: Python or TypeScript?
3. **Fit evaluation**: rules, an LLM or both?
4. **Profile**: PDF/text/URL instead of LinkedIn scraping?
5. **Contacts**: only company ones or also names?
