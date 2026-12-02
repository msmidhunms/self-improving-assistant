CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY,
    source      TEXT NOT NULL CHECK (source IN ('user', 'scheduler')),
    text        TEXT NOT NULL,
    channel     TEXT NOT NULL,
    chat_id     TEXT NOT NULL,
    external_id TEXT,  -- the channel's message id, used to drop redeliveries
    priority    INTEGER NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'processing', 'done', 'failed')),
    attempts    INTEGER NOT NULL DEFAULT 0,
    agent       TEXT NOT NULL DEFAULT 'assistant',
    batch_id    INTEGER,  -- id of the first event of the run that handled this one
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (channel, chat_id, external_id)
);

CREATE INDEX IF NOT EXISTS events_queue ON events (status, priority, id);

CREATE TABLE IF NOT EXISTS outbox (
    id         INTEGER PRIMARY KEY,
    event_id   INTEGER REFERENCES events (id),
    channel    TEXT NOT NULL,
    chat_id    TEXT NOT NULL,
    text       TEXT NOT NULL,
    buttons    TEXT,  -- JSON list of [label, data] pairs, for channels that can show them
    dedupe_key TEXT,  -- stops a retried run from repeating a tool call
    status     TEXT NOT NULL DEFAULT 'pending'
               CHECK (status IN ('pending', 'processing', 'done', 'failed')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS timers (
    id         INTEGER PRIMARY KEY,
    due_at     TEXT NOT NULL,  -- UTC
    cron       TEXT,           -- NULL for a one-off timer
    text       TEXT NOT NULL,
    channel    TEXT NOT NULL,
    chat_id    TEXT NOT NULL,
    dedupe_key TEXT,
    agent      TEXT NOT NULL DEFAULT 'assistant',
    status     TEXT NOT NULL DEFAULT 'pending'
               CHECK (status IN ('pending', 'processing', 'done', 'failed')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS routing_log (
    id            INTEGER PRIMARY KEY,
    event_id      INTEGER NOT NULL REFERENCES events (id),
    decision      TEXT NOT NULL,   -- what was done: handle_self, route, multi or spawn
    proposed      TEXT NOT NULL,   -- what the router first asked for, before confidence rules
    agents        TEXT NOT NULL,   -- JSON list of the agents that ran
    confidence    REAL NOT NULL,
    reason        TEXT NOT NULL,
    input_tokens  INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    seconds       REAL NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS approvals (
    id         INTEGER PRIMARY KEY,
    kind       TEXT NOT NULL,
    payload    TEXT NOT NULL,  -- JSON
    channel    TEXT NOT NULL,
    chat_id    TEXT NOT NULL,
    event_id   INTEGER REFERENCES events (id),
    status     TEXT NOT NULL DEFAULT 'pending'
               CHECK (status IN ('pending', 'approved', 'denied', 'expired', 'failed')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TEXT NOT NULL,  -- UTC; a request not answered by then counts as denied
    decided_at TEXT,
    UNIQUE (kind, event_id)
);

CREATE TABLE IF NOT EXISTS job_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL  -- JSON
);

CREATE TABLE IF NOT EXISTS memory_grants (
    id          INTEGER PRIMARY KEY,
    owner       TEXT NOT NULL,   -- the agent whose note it is
    note        TEXT NOT NULL,
    grantee     TEXT NOT NULL,   -- the agent allowed to read it
    approval_id INTEGER REFERENCES approvals (id),
    granted_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL,   -- UTC
    revoked_at  TEXT
);

-- every read or write that crosses an agent boundary
CREATE TABLE IF NOT EXISTS memory_access_log (
    id     INTEGER PRIMARY KEY,
    at     TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    agent  TEXT NOT NULL,        -- who did it
    tier   TEXT NOT NULL CHECK (tier IN ('profile', 'granted', 'pool')),
    action TEXT NOT NULL,        -- read, write, denied, grant, revoke
    owner  TEXT,                 -- whose memory, for a granted read
    note   TEXT
);

-- every tool call an agent makes, with what happened: an audit trail
CREATE TABLE IF NOT EXISTS tool_log (
    id       INTEGER PRIMARY KEY,
    at       TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    agent    TEXT NOT NULL,
    event_id INTEGER,
    tool     TEXT NOT NULL,
    args     TEXT NOT NULL,  -- JSON, cut short
    outcome  TEXT NOT NULL   -- ok, or error: and the reason
);
