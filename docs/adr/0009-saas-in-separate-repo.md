# ADR 0009 — The SaaS version lives in a separate private repository

**Date**: 2026-12-18 · **Status**: **accepted by the user** (discussion on publishing as a
portfolio, 2026-12-18). The contract is updated in the same commit (section «Decisions»).

## Context
The v3 repository becomes public as a portfolio. Later the author wants to offer the program also
as a subscription service (SaaS), with parts that make no sense or must not live in a local app
for a single person: accounts and access for several users, payments, a server exposed on the
internet, management of keys on behalf of users, spending limits per user. The v3 contract today
forbids some of these things for the local app (constraint 13: server only on `127.0.0.1`;
constraint 7: the key only in `.env`).

## Decision
- The public v3 remains the **self-hosted version**: a local app, one person, their own Claude
  key, the constraints of the v3 contract unchanged.
- The **SaaS version** is developed in a **separate private repository**, with its own contract.
  It may reuse the v3 code (*open core* model); the changes useful to both are born in the public
  repository and pass from there to the SaaS, not the other way round.
- No SaaS code, configuration, secrets, domain names or documents enter the public repository.

## Alternatives discarded
- **A single repository with a SaaS branch or folder**: the private code would end up in the
  public history at the first push mistake, and the constraints of the local app (local server
  only, key in `.env`) would have to be rewritten with exceptions.
- **A single private repository, no public version**: the portfolio is lost.

## Consequences
- No code change now. The license of the public repository was chosen taking this decision into
  account (AGPL-3.0).
- When the SaaS is born, its repository declares which version of v3 it starts from.
