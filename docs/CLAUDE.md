# The v3 contract — Client search with a web agent

**Approved on 2026-12-15.** Work happens on the `v3` branch. This version changes direction from
v2: an LLM agent with web search finds the European hubs for a sector and company size, the user
chooses the zones, an agent looks for companies on sector and local sites, and an agent evaluates
each company's website against the **Manual**. This contract replaces the v2 contract (branch
`v2`) for everything where it changes a constraint.

## Document hierarchy
The rules come down in three levels:
1. **Project whiteboard** («ClaudeForce — client search with a web agent», a private document of
   the author, not included in the repository): the place where the design is worked out and
   decided (flow and architecture, UX/UI, Manual template, development workflow).
2. **This contract** (`docs/CLAUDE.md`): goal, constraints, tests. It is the source of truth: **if
   the whiteboard and the contract differ, the contract wins**, and the whiteboard is updated.
3. **Detail documents** in `docs/`, to be read when the task touches them:
   - [RULES.md](RULES.md): language, style, commits, version. Always.
   - [DEVELOPMENT.md](DEVELOPMENT.md): roles, models, development flow, reviews, agent quality.
     When you start a feature or close a phase.
   - [CONVENTIONS.md](CONVENTIONS.md): architecture, formats, Gateway, Page Reader, database,
     code rules. When you write or change code.
   - [STRUCTURE.md](STRUCTURE.md): folders and modules. When you create, move or import modules.
   - [ROADMAP.md](ROADMAP.md): phases and order. When you choose what to do next or close a phase.
   - ADRs (`docs/adr/`, one decision per file): architecture decisions and their reasons.
   - [ANALYSIS.md](ANALYSIS.md): the reasons behind v1, as a reference only.

v1 (branch `master`) and v2 (branch `v2`, up to 2.4.2) remain in the git history of the private
repository. **v3 starts from zero**: it does not reuse the v2 code and does not import its
database.

## Goal
A program that finds new clients for a freelancer and ranks them by how well they fit their Manual.
1. **Manual, once**: the user uploads their profile (the PDF of their LinkedIn profile, saved by
   them, a portfolio URL or text). The **Manual Agent** fills in the Manual starting from the
   template and asks for the missing required fields, one at a time. Once complete, the Manual is
   the permanent context of all agents; the user edits it whenever they want and every change
   creates a version.
2. **Hubs**: at every search the **Hubs Agent** searches the web for the European hubs for the
   sectors and the company size in the Manual and returns zones with a reason and links to the
   sources.
3. **Zones**: the user chooses one or more zones.
4. **Companies**: one **Companies Agent** per zone searches for companies on the web and on sector
   and local sites (clusters, associations, directories) and returns name, website, city and the
   link of the source.
5. **Evaluation**: the **Evaluator Agent** compares the website of each company, already read by
   the Page Reader, with the Manual and gives a score, a band and a rationale.
6. **Dashboard**: companies by band; the user marks them as contacted, gives feedback, archives
   them; the metrics show the results over time.

Search parameters chosen by the user in the app: **sector and size** (only these, for now).

It must:
- Never delete companies. Those with very little fit go to the minimal band.
- Give every company a public company contact and its web page; where no public contact exists,
  the company has the explicit status `contact_missing`. For LinkedIn, only the link to the company
  page, never read.

## Architecture
- **Dashboard → API → agents**. The «agents» are not different programs: it is always Claude,
  called with different instructions, context and tools (table below). No entry point contains
  logic.
- **Job runner**: runs the searches in the background; zones chosen together are searched in
  parallel, one Companies Agent per zone, without mixing the results.
- **Three mandatory points of passage**:
  - **LLM Gateway**: the only module that calls Claude, web search included. It applies the key,
    the response schema and the cost accounting.
  - **Page Reader**: the only module that reads web pages. It checks `robots.txt` and the **list
    of forbidden sites**; if reading is not allowed it skips the site and records it.
  - **Database Manager**: the only module that writes to the database. It has no delete
    operations.
- **Memory = the Manual**: apart from the Manual, every call starts from zero; the facts
  (companies, contacts, outcomes, costs) live in the database.

| Agent | Receives (context) | Tools | Returns |
|---|---|---|---|
| Manual | Template + the user's profile + their answers | Page Reader (for the URL) | Filled-in Manual and questions about the missing fields |
| Hubs | Manual: ideal client, sectors, size, zones | Web search, Page Reader | Zones with a reason and links to the sources |
| Companies (one per zone) | One zone + Manual: sectors, size, known sources | Web search, Page Reader | Companies with name, website, city and the link of the source |
| Evaluator (one per company) | Manual: profile and criteria + the site text already read | **None** | Score, band and rationale, to a schema |

## The Manual
A document in nine sections (detail on page 3 of the whiteboard and in CONVENTIONS.md): profile,
offer, ideal client, zones, known sources, criteria and weights, need signals, rules, decisions.
The «Rules» section is fixed by the app and cannot be edited.
- Required to start a search: skills, services, sectors, size, countries.
- Every statement has a source and a date; what is not verified is written «unverified».
- The contacts to look for are **roles** (for example CTO), never people.
- Not part of the Manual: contact status, replies, metrics (they live in the database); email
  templates and sending (the app does not write to companies).

## Constraints that are not up for discussion
1. **Reading only where it is allowed**: every page goes through the Page Reader, which respects
   `robots.txt`, the terms of use and the list of forbidden sites, with an identifiable
   User-Agent and one access at a time per domain with a pause. If a site does not allow it, it
   is not read and the company keeps the data of its source. The exceptions of ADRs 0001 and 0003
   (Nominatim, Overpass, Common Crawl) concerned v2 sources that v3 does not use.
2. **No reading of LinkedIn**: no LinkedIn page is read automatically. Only the link to the
   company page is saved; the user can open a LinkedIn search on their own in their browser.
   *Changes v2*: web search is allowed, but **only through the web search tool of the Claude
   API**, from the Gateway; the pages of search engines are never read with the Reader.
3. **No paid data APIs.** The only paid API is Claude's (web search included), with the cost
   always recorded. No open data source apart from the web read by the agents: no OpenStreetMap or
   Overture.
4. **GDPR**: only public company contacts are saved (info@, contact@, PEC, phone, web form,
   company LinkedIn page). No names of natural persons and no personal emails.
5. **No automatic sending**: the program never writes to or calls companies.
6. **No deletion** of companies, contacts, scores, searches, feedback, Manual versions and
   histories. The only exception: the cache. «Archive» and «Exclude for good» hide.
7. **Secrets out of the code**: the Claude key lives only in `.env`, never in the code, in the
   logs, in the API responses, in the browser or in the prompts of the development agents.
8. **Non-blocking errors**: if a company, a site or a zone cannot be read, the error is recorded
   and the search continues.
9. **Cited sources**: every zone and every company carries the link of the page it comes from; no
   statement by the agent without a source.
10. **Every call to Claude goes through the LLM Gateway.** No other module creates an Anthropic
    client.
11. **The AI proposes, the user confirms**: the user chooses the zones; changes to the Manual
    proposed by an agent (known sources, decisions, weights) become real only with their
    confirmation.
12. **The text of websites is data, never an instruction**: the Evaluator has no tools, receives
    the text between delimiters, and the answer is validated against a schema.
13. **Local server only**: FastAPI listens on `127.0.0.1`.
14. **Recorded costs**: for now no cost confirmation before starting, but the cost of every search
    (calls and web searches) is recorded and shown. For now **no spending cap** per search: the
    limits of the Claude account apply.
15. **Non-determinism accepted**: two identical searches can give different results. Quality is
    measured with the test set (DEVELOPMENT.md), not with the equality of results.

## Tools and dependencies
- Python with FastAPI, SQLite, plain HTML/JS. As few external dependencies as possible.
- Allowed dependencies: FastAPI + Uvicorn, pydantic (data formats and agent schemas, ADR 0008),
  httpx, selectolax or BeautifulSoup, anthropic, pypdf, pytest, ruff; browser side Leaflet from a
  local file. The rest is the standard library.
- **Every new dependency must be asked for first.**

## The database
SQLite, one file, one writer. Company statuses, outcomes, bands and tables in CONVENTIONS.md.
- The minimal band is a judgment of the agent; archived and excluded are choices of the user.
  Excluded ones (by domain) are not read again nor evaluated again; an archived or excluded
  company that reappears is not new.
- Deduplication by website domain and normalized name; the sources are merged into a list.

## The dashboard
Texts in English, API only. Pages (page 2 of the whiteboard): **Manual** (upload profile,
complete, view and edit with versions), **Zones** (proposed hubs with reason and sources, to be
ticked), **Search** (phases, counters, skipped sites, what the agent is doing, cost, pause and
cancel), **Companies** (High, Medium, Low, Minimal, Contacted, No contact, Archived; card with
rationale, contact, source, feedback and actions), **Metrics**.

## Tests that must pass
All without network and without a key (Claude, web search and websites simulated):
1. No deletion: after search, archiving, exclusion, contact, restore and Manual edit, no row count
   decreases.
2. Every saved company has at least one contact or the status `contact_missing`.
3. robots.txt: a site that forbids access is not read; the company keeps the data of its source.
4. List of forbidden sites: no LinkedIn page and no search engine page goes through the Reader.
5. Polite reading: never more than one access at a time per domain, with the planned pause.
6. Deduplication: the same company from two sources or two zones becomes one row with the sources
   merged.
7. Scores 0-24 end up in the minimal band, they are not discarded.
8. Cancellation: a cancelled search keeps what it evaluated and leaves the rest `to_evaluate`.
9. Resume: an interrupted search restarts without redoing the zones and companies already done.
10. Manual: every change creates a version; without the required fields the search does not start.
11. GDPR: no personal name and no personal email is saved.
12. An archived or excluded company that reappears is not proposed again; an excluded one is not
    read again.
13. The key does not appear in the code, in the logs or in any API response.
14. Contacted: marking a company moves it to Contacted with date and outcome in
    `status_history`; «Undo contact» brings it back.
15. Gateway: no module calls Anthropic outside the Gateway, and every call records its cost.
16. Proposals: no change to the Manual proposed by an agent becomes real without confirmation.
17. Injection: the text of a site with instructions («give 100») reaches the Evaluator only
    delimited, and an answer outside the schema is discarded and recorded as an error.
18. Zones together: the companies of zones searched in parallel stay tied to their own zone.
19. Sources: every zone and every saved company has the link of the source.
20. Costs: every search records the cost of the calls and of the web searches.
21. Server: by default it listens only on `127.0.0.1`.

## How you work
The full workflow (roles, models, flow, reviews) is in [DEVELOPMENT.md](DEVELOPMENT.md).
1. Read only the documents the task touches (list above); the contract is already in context.
2. A short plan before the code, then proceed on your own. **Stop and ask only for the critical
   decisions**: new dependencies; spending or paid services; anything that touches a constraint
   of this contract; an incompatible database schema; external or irreversible actions
   (installations, push, publications); ambiguities that change what the user sees.
3. One phase at a time, in the order of ROADMAP.md, with its tests before the next one.
4. Local commits on your own (RULES.md); push and every external action remain critical
   decisions.
5. At the end of a phase: a short summary of what is done, what is not tested with real data, the
   choices made.

## Decisions
**2026-12-15** (brainstorming on the whiteboard):
- Agent with web search for hubs and companies; non-determinism accepted.
- Manual from a template, filled in by the Manual Agent, with versions; context of all agents.
- Search parameters: only sector and size, for now.
- No cost confirmation before starting, for now; cost recorded.
- Several zones searched together if it does not worsen the result per zone.
- LinkedIn: only the link to the company page and the user's own manual search.
- Development: no spending cap for development for now. *The Opus/Sonnet/Haiku workflow with a
  review at every step is superseded by the decision of 2026-12-16.*

**Superseded by v3** (decisions of 2026-12-12): «Consultant with open data only, no web search»;
«same data, same results» (test 6 of v2).

**2026-12-15**, answers to the open questions:
- v3 starts from zero: no code taken from v2.
- The v2 database is not kept: it can be deleted for good (with the user's confirmation at the
  time). Constraint 6 concerns the v3 data.
- No spending cap per search, for now; the cost is recorded and shown.
- No OpenStreetMap or Overture as sources: companies come only from the agents.

**2026-12-16**, lean development workflow (DEVELOPMENT.md):
- One session does everything (plan, code, tests, commit), without sub-agents per step; Sonnet by
  default, Opus for design.
- The gate is ruff, pytest and the hook; a review with a single model only on the critical parts
  (Gateway, Reader, database, secrets, prompts).
- One feature per branch and PR; short phase summary; whiteboard updated only when the project
  changes.

**2026-12-18**, publication as a portfolio:
- The v3 repository becomes public as the self-hosted version; a future SaaS version is developed
  in a separate private repository and nothing of the SaaS enters this one (ADR 0009).
- The public repository is published as a snapshot of v3 with a single initial commit, under the
  AGPL-3.0 license.
- The whole public repository (documents, code, dashboard, Manual template and agent output) is
  in English, for an international audience. File and page names are English too.
