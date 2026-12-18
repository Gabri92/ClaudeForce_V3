# Roadmap — ClaudeForce v3

**Approved on 2026-12-15.** It comes from pages 1-3 of the whiteboard. The roadmaps of v1 and v2
remain in the branches `master` and `v2` of the private repository. C = complexity from 1 to 5.

## Phases

| Phase | Content | C | Ends with |
|---|---|---|---|
| 0 · Base | v3 branch emptied of the v2 code; Gateway with web search and cost; Page Reader with the list of forbidden sites; v3 database schema; simulated LLM and web | 3 | Contract tests 3, 4, 5, 13, 15, 20, 21 green |
| 1 · Manual | template, Manual Agent, questions on missing fields, versions, Manual page | 3 | Complete Manual from your profile; tests 10 and 16 |
| 2 · Hubs | Hubs Agent, Zones page, choice of zones | 3 | Zones with reason and sources; test 19 |
| 3 · Companies | Companies Agent per zone in parallel, deduplication, site reading, contacts, Search page | 4 | Companies with source and contact or `contact_missing`; tests 2, 6, 9, 11, 18 |
| 4 · Evaluator and dashboard | Evaluator Agent, bands, Companies page, quality test set | 3 | **MVP**: first real search; tests 1, 7, 8, 12, 17 |
| 5 · Working on clients | Contacted, archive and exclude, feedback, metrics, weights calibration from feedback | 3 | Test 14; dashboard used every day |
| 6 · Later | cost confirmation before starting and spending cap, other parameters (keywords, technologies, language), MCP adapter, app or bot | — | To be decided |

**MVP milestone** (end of phase 4): a real search on one or more chosen zones, with evaluated
companies, contacts and sources, and the contract tests of phases 0-4 green.

**Rule from phase 0**: every phase follows the flow of DEVELOPMENT.md (lean since 2026-12-16) and
closes with the short summary and the approval of the user; manual testing only for the critical
parts and the end-to-end tests (DEVELOPMENT.md).

## State
| Phase | State |
|---|---|
| 0 | **code and tests complete (3.5.0)**, waiting for the user's approval on the summary |
| 1 | **code and tests complete (3.9.0)**, in 4 stacked PRs (#2-#5); the real Claude client has not been tried over the network yet; waiting for the user's approval |
| 2 | **code and tests complete (3.13.0)**, in 4 stacked PRs (#7-#10, merged); the first real call with web search has not been tried |
| 3 | **code and tests complete (3.18.0)**, in 5 stacked PRs (#12-#16); never tried with real Claude or real sites; waiting for the user's approval |
| 4 | **code and tests complete (3.26.0)**, in 3 stacked PRs (Evaluator, evaluation in the runner, Companies page); never tried with real Claude: the first real evaluation is to be tried by hand (`scripts/measure_evaluator.py` measures the test set); actions on companies (contacted, archive, exclude, feedback) postponed to phase 5, as in the table |
| 5 | **code and tests complete (3.31.0)**, in 4 stacked PRs (actions on the card, feedback, Metrics, weights calibration); never tried by hand with real data; the calibration is a simple rule (average of the criteria between «fit» and «not a fit»), to be reviewed after the first real feedback |
| 6 | to be started |
