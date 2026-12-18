# Development workflow (v3)

**Approved on 2026-12-16**: it replaces the workflow of 2026-12-15, too slow and expensive for an
MVP for personal use. A level-3 document: the contract ([CLAUDE.md](CLAUDE.md)) cites it and it
cannot contradict the contract. It says who does what and with which checks, with the minimum of
steps.

## Principles
- **One session does everything.** The main session designs, writes code and tests, and commits.
  No sub-agents to implement or review a normal step.
- **Machines check, models do not.** ruff, pytest (with the contract tests) and the pre-commit
  hook are the check of every commit. A review with a model is the exception.
- **Read only what is needed.** The contract is already in context; the other documents are read
  only if the task touches them (CONVENTIONS.md if you write code in a new area, STRUCTURE.md if
  you create modules, ROADMAP.md if you choose what to do next).
- **Unit of work = one feature**: one branch, one or a few commits, one PR. No ceremony on the
  intermediate steps.

## Roles and models
| Role | Who | What they do |
|---|---|---|
| Decision maker | The user | Requirements, critical decisions (list in the contract), approval of the phase, manual tests where indicated |
| Developer | The main session | Short plan, code, tests, commits, documents, summary |

- **Default model: Sonnet 5.5** (`claude-sonnet-5-5`) for routine work.
- **Opus 5.5** (`claude-opus-5-5`) when designing (new phase, ADR, change of architecture) or when
  a problem resists. The user makes the switch from the model selector; the session suggests it
  when needed.
- **Sub-agents** only for truly parallel and independent work or for wide searches in the code.
  The brief says what to read and never contains secrets.

## Flow of a feature
1. **Requirement** from the user.
2. **Short plan** (a few lines, in the chat); an ADR only for an architecture decision.
3. **Code and tests together**, on the feature branch.
4. **Automatic checks**: ruff and pytest green; the hook repeats them at commit.
5. **Targeted review, only if needed** (below).
6. **Commit** with the version raised (RULES.md); push and PR remain decisions of the user.

A **critical decision** (list in the contract) stops the work until the user answers.

### When a review with a model is done
Only if the diff touches a point where no test would see an error:
- LLM Gateway, Page Reader (robots.txt, forbidden sites), writes of the Database Manager and the
  schema;
- secrets, security, untrusted data (site text, PDFs, search results);
- prompts of the product agents.

Use `/code-review low` on the branch diff. The same session fixes the remarks; there is no second
round unless the fixes change the logic. Documents, configuration, dashboard pages and routes that
call modules already done have no review with a model.

### Checklist (for the author and for the review)
- The diff does what the plan says, and nothing more.
- No contract constraint violated; the relevant contract tests exist and pass.
- No secret or personal data; no page read outside the Reader; no call to Claude outside the
  Gateway; no write outside the Database Manager.
- No new dependency that was not approved.

## End of phase
- **Short summary**: what is done, what is not tested with real data, what is worth trying by
  hand, choices made on your own. Development costs only if notable.
- **Whiteboard and documents** are updated when the project changes, not at every phase; the
  documents are updated in the same commit as the change that makes them true.
- The user approves the phase on the summary.

### When the user tries by hand
- **The critical parts** flagged in the summary: what cannot be verified with simulated data and
  can cost money or break (first real call to Claude or to web search, real sites, secrets,
  irreversible actions);
- **the end-to-end tests**, from phase 4 (MVP) onwards.

## Tests and simulated data
- Tests are written together with the code, one file per area, without network or key.
- Claude, web search and websites are simulated: a fake LLM with recorded answers, a fake search
  engine, a fake web with real `robots.txt` files and forbidden sites.
- Contract tests are numbered as in the contract and cite the number in the name or in the
  docstring.

## Quality of the product agents
Non-determinism is accepted, so quality is measured on a **test set**:
- A list of test companies (site saved locally, test Manual) with the **expected band** and,
  where needed, the expected score with a tolerance.
- For Hubs and Companies: known zones and companies that must appear, and forbidden sites that
  must not be read.
- It is measured again when a prompt, the model or the test Manual changes, **only if the user
  asks or at the end of a phase**: measures with real Claude cost money.

## Costs
- **Product**: every search records the cost of the calls and of the web searches; the test set
  gives the average cost per evaluated company.
- **Development**: no cap. If a job costs much more than expected the session says so.

## Decisions and documents
- Every important architecture decision becomes an ADR in `docs/adr/`.
- The contract changes only with the explicit yes of the user; the other documents are updated by
  the session, in the same commit as the change that makes them true.

## Security
- `.env` never in commits, logs, briefs or prompts; the tests check that the key does not appear.
- No requests to external services without warning; tests use simulated data.

## History
- **2026-12-15**: Opus designs and orchestrates, Sonnet implements the core, Haiku the rest,
  Sonnet reviews every step with fresh context.
- **2026-12-16**: superseded. Every step cost 70-120k tokens per sub-agent plus about 100k for
  every round of fixes: too slow and expensive for an MVP for personal use. Now one session does
  everything, the automatic checks are the gate and the review with a model remains only on the
  critical parts. If escaped bugs grow, the choice is reopened.
