# ADR 0005 — Manual format, required fields, versions and proposals

**Date**: 2026-12-15 · **Status**: decided on my own in the plan of phase 1 (CONVENTIONS.md leaves
the formats as proposals to be fixed); to be reviewed if the user disagrees.
Source of the template: whiteboard, page 3 «Manual template».

## Context
Phase 1 builds the Manual: nine sections, required fields, versions, the Manual Agent, proposals
to confirm (contract: goal 1, constraints 6, 11; tests 10 and 16).

## Decisions
1. **Uniform sections.** The nine sections (`profile`, `offer`, `ideal_client`, `zones`,
   `known_sources`, `criteria`, `need_signals`, `rules`, `decisions`) all have the form
   `{"text": str, "fields": {name: value}, "sources": [{"ref": url|"user"|"default", "on": date,
   "note": str}], "unverified": [field name]}`. `rules` is fixed. The old example of
   CONVENTIONS.md (fields directly in the section) is replaced by this.
2. **Required fields** (path `section.field`): `profile.skills` (skills), `offer.services`,
   `ideal_client.sectors`, `ideal_client.size`, `zones.countries`. A field is missing if it is
   absent, empty, or listed in `unverified` («unverified»). `missing` is computed, not saved by
   hand.
3. **Template** in `reference/manual_template.json` (versioned, with source and date): empty
   sections, the default values of criteria and weights (sum 100) and of signals, the question for
   every required field, the type of every field (list of strings, string). The text of `rules`
   lives in the template and the service always puts it back: a change to `rules` is an error.
4. **Versions.** Every change that alters the content is a new row in `manual_versions`
   (`created_by` = `user` or `manual_agent`); a change that alters nothing creates no version. The
   version number is assigned by the Database Manager.
5. **The search starts only with a complete Manual**: `ManualService.start_search(sector, size)`
   raises `ManualIncomplete` with the list of missing fields, otherwise it creates the search.
6. **Questions without an LLM.** The field to ask is the first missing one in the order of the
   template, the question is the text of the template (one at a time). The LLM is used for two
   things: filling in the Manual from the profile and turning the free answer into values of the
   field.
7. **Proposals.** An agent proposes (`proposals`, status `pending`); only `confirm_proposal`
   applies the change by creating a version with `created_by = "user"`; `reject_proposal` closes
   it. A decided proposal is not decided again. Types: `manual_change`, `known_source`,
   `decision`, `weights`, with a payload to a schema.
8. **Source and date.** Every value put by an agent carries a source (`ref`, `on`); the user's
   values have `ref = "user"`.
9. **The profile is data.** PDF (pypdf, limits in `config.toml`), URL (only through the Page
   Reader; LinkedIn is refused with a clear message) and text enter the prompt only between
   delimiters.

## Alternatives discarded
- Sections with different shapes (as in the example of CONVENTIONS.md): longer validation and API,
  no advantage for now.
- Questions worded by the LLM: cost and non-determinism without need; the template is enough.

## Consequences
- The Database Manager and the queries grow by a few operations (versions, proposals).
- Phases 2-4 read the Manual only through `ManualService`.
