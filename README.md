# ClaudeForce

> Personal project, not affiliated with Anthropic or Salesforce. Claude is a trademark of
> Anthropic; this program uses the Claude API. License: [AGPL-3.0](LICENSE).

A client search engine for freelancers. An agent with web search finds the European hubs for a
sector and company size, you choose the zones, an agent looks for the companies there, and an
agent evaluates each company's website against your **Manual** (your profile, offer, ideal client
and criteria). It runs locally: FastAPI on `127.0.0.1`, SQLite, and a plain HTML/JS dashboard.

The program never writes to or calls companies, never deletes data, reads only pages that
`robots.txt` allows, and never reads LinkedIn. The project contract and all design documents are
in `docs/`: `CLAUDE.md` (the contract), `RULES.md`, `DEVELOPMENT.md`, `STRUCTURE.md`,
`CONVENTIONS.md`, `ROADMAP.md`, and the decision records in `docs/adr/`.

Current version: **3.34.0**

## State

- **Phase 0 (Base)**: strict configuration and secrets, v3 database with a single writer and no
  deletions, LLM Gateway with web search and cost (a fake LLM for tests), Page Reader with the
  list of forbidden sites, `robots.txt` and polite reading, local server only. The real Anthropic
  client has not been tried over the network yet.
- **Phase 1 (Manual)**: template and versions, proposals to confirm, Manual Agent (PDF, URL or
  text), API and the Manual page of the dashboard (`/manual.html`).
- **Phase 4 (Evaluator and dashboard)**: Evaluator Agent (no tools, score from the weights of the
  Manual, bands from `config.toml`), evaluation of the companies in the search (cap per search,
  stop and resume) and the Companies page (`/companies.html`). Not yet tried with real Claude. The
  Companies page has the «Evaluate the companies still to evaluate» command, which evaluates the
  companies already saved (Evaluator only, up to the cap per run).
- **Phase 5 (working on clients)**, in progress: on the card of a company you mark it Contacted
  (outcome contacted, replied, client), «Undo contact», Archive and Restore, «Exclude for good»
  (by domain: it is not read or evaluated again), feedback «Fit» / «Not a fit» with a reason, the
  Metrics page (`/metrics.html`) and the weights calibration from feedback, which only creates a
  proposal to confirm in the Manual. Nothing is deleted.

See `docs/ROADMAP.md` for the phases.

## Getting started

```
pip install -r requirements-dev.txt
copy .env.example .env      # then put your Claude key in .env
git config core.hooksPath scripts/hooks   # enables the pre-commit (version, ruff, pytest)
pytest
ruff check .
```
