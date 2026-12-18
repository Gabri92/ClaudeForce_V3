# ADR 0008 — `pydantic` is an allowed dependency

**Date**: 2026-12-15 · **Status**: **accepted by the user** («update ADR and contract with
pydantic», 2026-12-15). The contract is updated in the same commit.

## Context
The data formats and the outputs of the agents are `pydantic` models (`app/common/models.py`,
`manual/model.py`, the agents), and the Gateway validates Claude's answers against these schemas
(constraint 12, test 17). Until phase 3 `pydantic` was not in the contract's list of allowed
dependencies nor in `requirements.txt`: it came with FastAPI, which depends on it. The contract
says that every new dependency must be asked for first, and this one was used without asking.

## Decision
`pydantic` (version 2 or later) is an allowed dependency, listed in the contract («Tools and
dependencies») and in `requirements.txt`. It remains the library of the data formats and of the
agent schemas; it is not used for anything else.

## Alternatives discarded
- Leave it implicit (brought by FastAPI): if FastAPI changed its dependencies, the installation
  would break silently.
- Validate by hand with the standard library: much more code and more errors in a part that
  protects against injection.

## Consequences
- No code change. `requirements.txt` declares `pydantic>=2`.
