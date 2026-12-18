-- ClaudeForce v3 schema. Only app/db/manager.py writes to it; nothing is ever deleted
-- (contract constraint 6), except rows of `cache`. Dates are ISO 8601 UTC, money is in dollars.

CREATE TABLE IF NOT EXISTS manual_versions (
    id          INTEGER PRIMARY KEY,
    version     INTEGER NOT NULL UNIQUE,
    content     TEXT NOT NULL,                 -- the Manual as JSON
    created_by  TEXT NOT NULL CHECK (created_by IN ('user', 'manual_agent')),
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS searches (
    id              INTEGER PRIMARY KEY,
    manual_version  INTEGER NOT NULL REFERENCES manual_versions(version),
    sector          TEXT NOT NULL,
    size            TEXT NOT NULL,
    status          TEXT NOT NULL CHECK (status IN
                        ('created', 'running', 'paused', 'cancelled', 'done', 'failed')),
    phase           TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS zones (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    country     TEXT NOT NULL,
    reason      TEXT NOT NULL,
    sources     TEXT NOT NULL,                 -- JSON list of {url, title}; never empty
    created_at  TEXT NOT NULL,
    UNIQUE (name, country)
);

CREATE TABLE IF NOT EXISTS search_zones (
    search_id   INTEGER NOT NULL REFERENCES searches(id),
    zone_id     INTEGER NOT NULL REFERENCES zones(id),
    status      TEXT NOT NULL DEFAULT 'proposed' CHECK (status IN
                    ('proposed', 'selected', 'searching', 'done', 'error')),
    PRIMARY KEY (search_id, zone_id)
);

CREATE TABLE IF NOT EXISTS companies (
    id          INTEGER PRIMARY KEY,
    domain      TEXT NOT NULL,                 -- site domain, '' when unknown
    name_norm   TEXT NOT NULL,                 -- normalized name, for deduplication
    name        TEXT NOT NULL,
    website     TEXT NOT NULL,
    city        TEXT NOT NULL,
    country     TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN
                    ('new', 'to_evaluate', 'contacted', 'archived', 'excluded',
                     'contact_missing')),
    search_id   INTEGER NOT NULL REFERENCES searches(id),
    zone_id     INTEGER NOT NULL REFERENCES zones(id),
    created_at  TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS companies_domain ON companies(domain) WHERE domain <> '';
CREATE UNIQUE INDEX IF NOT EXISTS companies_name ON companies(name_norm, country)
    WHERE domain = '';

CREATE TABLE IF NOT EXISTS company_sources (
    company_id  INTEGER NOT NULL REFERENCES companies(id),
    url         TEXT NOT NULL,
    search_id   INTEGER NOT NULL REFERENCES searches(id),
    zone_id     INTEGER NOT NULL REFERENCES zones(id),
    PRIMARY KEY (company_id, url)
);

CREATE TABLE IF NOT EXISTS contacts (
    id          INTEGER PRIMARY KEY,
    company_id  INTEGER NOT NULL REFERENCES companies(id),
    type        TEXT NOT NULL CHECK (type IN ('email', 'phone', 'form', 'linkedin_page')),
    value       TEXT NOT NULL,
    page        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    UNIQUE (company_id, type, value)
);

CREATE TABLE IF NOT EXISTS evaluations (       -- history: a new evaluation is a new row
    id              INTEGER PRIMARY KEY,
    company_id      INTEGER NOT NULL REFERENCES companies(id),
    search_id       INTEGER NOT NULL REFERENCES searches(id),
    score           INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
    band            TEXT NOT NULL CHECK (band IN ('high', 'medium', 'low', 'minimal')),
    criteria        TEXT NOT NULL,             -- JSON
    rationale       TEXT NOT NULL,
    prompt_version  TEXT NOT NULL,
    model           TEXT NOT NULL,
    llm_cost        REAL NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS status_history (
    id          INTEGER PRIMARY KEY,
    company_id  INTEGER NOT NULL REFERENCES companies(id),
    from_status TEXT,
    to_status   TEXT NOT NULL,
    outcome     TEXT CHECK (outcome IN ('contacted', 'replied', 'client')),
    note        TEXT NOT NULL DEFAULT '',
    at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS feedback (
    id          INTEGER PRIMARY KEY,
    company_id  INTEGER NOT NULL REFERENCES companies(id),
    verdict     TEXT NOT NULL CHECK (verdict IN ('fit', 'not_fit')),
    reason      TEXT NOT NULL DEFAULT '',
    at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS exclusions (
    id          INTEGER PRIMARY KEY,
    domain      TEXT NOT NULL UNIQUE,
    reason      TEXT NOT NULL DEFAULT '',
    at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS proposals (
    id          INTEGER PRIMARY KEY,
    type        TEXT NOT NULL CHECK (type IN
                    ('manual_change', 'known_source', 'decision', 'weights')),
    payload     TEXT NOT NULL,                 -- JSON
    status      TEXT NOT NULL DEFAULT 'pending' CHECK (status IN
                    ('pending', 'confirmed', 'rejected')),
    created_at  TEXT NOT NULL,
    decided_at  TEXT
);

CREATE TABLE IF NOT EXISTS llm_calls (
    id              INTEGER PRIMARY KEY,
    search_id       INTEGER REFERENCES searches(id),
    agent           TEXT NOT NULL,
    model           TEXT NOT NULL,
    input_tokens    INTEGER NOT NULL DEFAULT 0,
    output_tokens   INTEGER NOT NULL DEFAULT 0,
    web_searches    INTEGER NOT NULL DEFAULT 0,
    cost_usd        REAL NOT NULL DEFAULT 0,
    status          TEXT NOT NULL CHECK (status IN ('ok', 'error', 'out_of_schema')),
    error           TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS page_reads (
    id          INTEGER PRIMARY KEY,
    search_id   INTEGER REFERENCES searches(id),
    url         TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN
                    ('ok', 'blocked_by_robots', 'blocked_by_list', 'unreachable', 'error')),
    reason      TEXT NOT NULL DEFAULT '',
    at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cache (             -- the only table whose rows may be deleted
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL
);
