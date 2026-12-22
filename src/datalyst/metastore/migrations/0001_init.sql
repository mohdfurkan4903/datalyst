CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS vector;

-- Installation ---------------------------------------------------------------

CREATE TABLE instance (
    id          boolean PRIMARY KEY DEFAULT true CHECK (id),
    signing_key text        NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

INSERT INTO instance (signing_key)
VALUES (replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', ''));

-- People ---------------------------------------------------------------------

CREATE TABLE users (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email         text        NOT NULL,
    name          text        NOT NULL DEFAULT '',
    password_hash text        NOT NULL,
    role          text        NOT NULL DEFAULT 'analyst' CHECK (role IN ('admin', 'analyst')),
    active        boolean     NOT NULL DEFAULT true,
    token_version integer     NOT NULL DEFAULT 0,
    created_at    timestamptz NOT NULL DEFAULT now(),
    last_login_at timestamptz,
    -- Wrong passwords in a row, and until when too many of them lock the account.
    failed_logins integer     NOT NULL DEFAULT 0,
    locked_until  timestamptz
);

CREATE UNIQUE INDEX users_email_unique ON users (lower(email));

-- Data sources ---------------------------------------------------------------

CREATE TABLE data_sources (
    id                    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name                  text        NOT NULL UNIQUE
                          CHECK (name ~ '^[a-z0-9][a-z0-9_-]{0,62}$'),
    kind                  text        NOT NULL,
    connection_url        text        NOT NULL,
    include_schemas       text[]      NOT NULL DEFAULT '{}',
    llm_data_policy       text        NOT NULL DEFAULT 'rows'
                          CHECK (llm_data_policy IN ('rows', 'stats', 'names')),
    open_to_all           boolean     NOT NULL DEFAULT true,
    sync_interval_seconds integer     NOT NULL DEFAULT 300
                          CHECK (sync_interval_seconds >= 60),
    catalog_version       bigint      NOT NULL DEFAULT 0,
    status                text        NOT NULL DEFAULT 'new'
                          CHECK (status IN ('new', 'ready', 'syncing', 'error')),
    status_detail         text,
    last_synced_at        timestamptz,
    last_checked_at       timestamptz,
    next_check_at         timestamptz NOT NULL DEFAULT now(),
    created_at            timestamptz NOT NULL DEFAULT now(),
    updated_at            timestamptz NOT NULL DEFAULT now(),
    -- Who uploaded it. A user's own upload is private to them and the admins.
    owner_id              bigint      REFERENCES users (id) ON DELETE SET NULL,
    -- TLS certificates, an SSH tunnel and cloud sign-in, as JSON. Text rather than
    -- jsonb: like the address, it is encrypted when DATALYST_SECRET_KEY is set.
    connection_options    text
);

CREATE INDEX data_sources_owner_idx ON data_sources (owner_id);

-- Users who may use a source that is not open to all.
CREATE TABLE source_users (
    source_id bigint NOT NULL REFERENCES data_sources (id) ON DELETE CASCADE,
    user_id   bigint NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    PRIMARY KEY (source_id, user_id)
);

CREATE INDEX source_users_user_idx ON source_users (user_id);

-- Catalog --------------------------------------------------------------------

CREATE TABLE catalog_tables (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id          bigint      NOT NULL REFERENCES data_sources (id) ON DELETE CASCADE,
    schema_name        text        NOT NULL,
    name               text        NOT NULL,
    kind               text        NOT NULL DEFAULT 'table'
                       CHECK (kind IN ('table', 'view', 'materialized_view')),
    fingerprint        text,
    row_estimate       bigint,
    comment            text,
    description        text,
    description_origin text        CHECK (description_origin IN ('human', 'ai')),
    description_status text        CHECK (description_status IN ('auto', 'approved', 'stale')),
    description_hash   text,
    synonyms           text[]      NOT NULL DEFAULT '{}',
    example_questions  text[]      NOT NULL DEFAULT '{}',
    synced_at          timestamptz,
    profiled_at        timestamptz,
    described_at       timestamptz,
    removed_at         timestamptz,
    UNIQUE (source_id, schema_name, name)
);

CREATE TABLE catalog_columns (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    table_id           bigint  NOT NULL REFERENCES catalog_tables (id) ON DELETE CASCADE,
    ordinal            integer NOT NULL,
    name               text    NOT NULL,
    data_type          text    NOT NULL,
    nullable           boolean NOT NULL DEFAULT true,
    is_primary_key     boolean NOT NULL DEFAULT false,
    comment            text,
    description        text,
    description_origin text    CHECK (description_origin IN ('human', 'ai')),
    description_status text    CHECK (description_status IN ('auto', 'approved', 'stale')),
    synonyms           text[]  NOT NULL DEFAULT '{}',
    semantic_type      text,
    sample_values      text[]  NOT NULL DEFAULT '{}',
    profile            jsonb   NOT NULL DEFAULT '{}',
    UNIQUE (table_id, name)
);

CREATE TABLE column_values (
    column_id bigint NOT NULL REFERENCES catalog_columns (id) ON DELETE CASCADE,
    value     text   NOT NULL,
    frequency bigint NOT NULL,
    PRIMARY KEY (column_id, value)
);

CREATE INDEX column_values_trgm_idx ON column_values USING gin (value gin_trgm_ops);

CREATE TABLE relationships (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id      bigint      NOT NULL REFERENCES data_sources (id) ON DELETE CASCADE,
    from_column_id bigint      NOT NULL REFERENCES catalog_columns (id) ON DELETE CASCADE,
    to_column_id   bigint      NOT NULL REFERENCES catalog_columns (id) ON DELETE CASCADE,
    origin         text        NOT NULL CHECK (origin IN ('declared', 'inferred', 'human')),
    confidence     real        NOT NULL DEFAULT 1 CHECK (confidence BETWEEN 0 AND 1),
    status         text        NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'rejected')),
    evidence       jsonb       NOT NULL DEFAULT '{}',
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (from_column_id, to_column_id)
);

CREATE INDEX relationships_source_idx ON relationships (source_id);

CREATE TABLE schema_changes (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id   bigint      NOT NULL REFERENCES data_sources (id) ON DELETE CASCADE,
    schema_name text        NOT NULL,
    table_name  text        NOT NULL,
    change      text        NOT NULL CHECK (change IN ('added', 'removed', 'altered')),
    details     jsonb       NOT NULL DEFAULT '{}',
    detected_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX schema_changes_source_idx ON schema_changes (source_id, detected_at DESC);

CREATE TABLE embeddings (
    source_id    bigint      NOT NULL REFERENCES data_sources (id) ON DELETE CASCADE,
    object_type  text        NOT NULL CHECK (object_type IN ('table', 'column', 'query')),
    object_id    bigint      NOT NULL,
    model        text        NOT NULL,
    content_hash text        NOT NULL,
    embedding    vector      NOT NULL,
    updated_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (source_id, object_type, object_id, model)
);

-- Business knowledge ---------------------------------------------------------

CREATE TABLE glossary_terms (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id  bigint      NOT NULL REFERENCES data_sources (id) ON DELETE CASCADE,
    term       text        NOT NULL,
    definition text        NOT NULL,
    sql_hint   text,
    created_by text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source_id, term)
);

CREATE TABLE verified_queries (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id   bigint      NOT NULL REFERENCES data_sources (id) ON DELETE CASCADE,
    question    text        NOT NULL,
    sql         text        NOT NULL,
    tables      text[]      NOT NULL DEFAULT '{}',
    status      text        NOT NULL DEFAULT 'approved'
                CHECK (status IN ('approved', 'pending', 'rejected')),
    created_by  text,
    approved_by text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX verified_queries_source_idx ON verified_queries (source_id, status);

-- Background work ------------------------------------------------------------

CREATE TABLE sync_jobs (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id    bigint      NOT NULL REFERENCES data_sources (id) ON DELETE CASCADE,
    kind         text        NOT NULL,
    target       text        NOT NULL DEFAULT '',
    payload      jsonb       NOT NULL DEFAULT '{}',
    priority     integer     NOT NULL DEFAULT 100,
    status       text        NOT NULL DEFAULT 'queued'
                 CHECK (status IN ('queued', 'running', 'done', 'failed')),
    attempts     integer     NOT NULL DEFAULT 0,
    max_attempts integer     NOT NULL DEFAULT 5,
    run_after    timestamptz NOT NULL DEFAULT now(),
    locked_by    text,
    locked_at    timestamptz,
    error        text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    finished_at  timestamptz
);

CREATE UNIQUE INDEX sync_jobs_queued_unique
    ON sync_jobs (source_id, kind, target) WHERE status = 'queued';

CREATE INDEX sync_jobs_ready_idx
    ON sync_jobs (priority, run_after, id) WHERE status = 'queued';

CREATE INDEX sync_jobs_running_idx
    ON sync_jobs (locked_at) WHERE status = 'running';

CREATE INDEX sync_jobs_source_idx ON sync_jobs (source_id, created_at DESC);

CREATE TABLE sync_workers (
    id           text PRIMARY KEY,
    hostname     text        NOT NULL,
    pid          integer     NOT NULL,
    started_at   timestamptz NOT NULL DEFAULT now(),
    heartbeat_at timestamptz NOT NULL DEFAULT now()
);

-- Chats and memory -----------------------------------------------------------

CREATE TABLE conversations (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id    bigint      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    source_id  bigint      NOT NULL REFERENCES data_sources (id) ON DELETE CASCADE,
    title      text        NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX conversations_user_idx ON conversations (user_id, source_id, updated_at DESC);

-- source_id NULL means the memory applies to every data source.
CREATE TABLE memories (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id    bigint      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    source_id  bigint      REFERENCES data_sources (id) ON DELETE CASCADE,
    text       text        NOT NULL CHECK (char_length(text) BETWEEN 1 AND 1000),
    origin     text        NOT NULL CHECK (origin IN ('user', 'agent')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX memories_user_idx ON memories (user_id, updated_at DESC);

-- Activity -------------------------------------------------------------------

CREATE TABLE query_history (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id            bigint REFERENCES users (id) ON DELETE SET NULL,
    source_id          bigint REFERENCES data_sources (id) ON DELETE CASCADE,
    question           text        NOT NULL,
    rewritten_question text,
    tables             text[]      NOT NULL DEFAULT '{}',
    sql                text,
    -- 'noted': the message only said how to answer later questions.
    status             text        NOT NULL
                       CHECK (status IN ('success', 'error', 'declined', 'noted')),
    error              text,
    attempts           integer     NOT NULL DEFAULT 0,
    row_count          integer,
    duration_ms        integer,
    feedback           smallint CHECK (feedback IN (-1, 1)),
    feedback_note      text,
    created_at         timestamptz NOT NULL DEFAULT now(),
    conversation_id    bigint REFERENCES conversations (id) ON DELETE SET NULL,
    result_preview     text,
    trace_id           text
);

CREATE INDEX query_history_user_idx ON query_history (user_id, created_at DESC);
CREATE INDEX query_history_source_idx ON query_history (source_id, created_at DESC);
CREATE INDEX query_history_conversation_idx ON query_history (conversation_id, id);

CREATE TABLE llm_usage (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id     bigint REFERENCES data_sources (id) ON DELETE SET NULL,
    purpose       text        NOT NULL,
    model         text        NOT NULL,
    input_tokens  integer,
    output_tokens integer,
    duration_ms   integer,
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX llm_usage_created_idx ON llm_usage (created_at DESC);

-- Traces and logs ------------------------------------------------------------

-- One row per operation worth looking at (a question, a query, a job): written
-- from the span that carries the datalyst.operation attribute.
CREATE TABLE traces (
    trace_id    text        PRIMARY KEY,
    operation   text        NOT NULL,
    name        text        NOT NULL,
    user_id     bigint      REFERENCES users (id) ON DELETE SET NULL,
    source_id   bigint      REFERENCES data_sources (id) ON DELETE SET NULL,
    service     text        NOT NULL,
    status      text        NOT NULL CHECK (status IN ('ok', 'error')),
    summary     text,
    started_at  timestamptz NOT NULL,
    duration_ms double precision NOT NULL,
    -- Where it came from: the web app, or an AI tool over MCP.
    channel     text        NOT NULL DEFAULT 'web'
);

CREATE INDEX traces_started_idx ON traces (started_at DESC);
CREATE INDEX traces_user_idx ON traces (user_id, started_at DESC);

-- Spans are not tied to traces by a foreign key: they can arrive before the
-- span that creates the trace row, and spans of other operations are kept too.
CREATE TABLE spans (
    trace_id       text        NOT NULL,
    span_id        text        NOT NULL,
    parent_span_id text,
    name           text        NOT NULL,
    service        text        NOT NULL,
    status         text        NOT NULL CHECK (status IN ('ok', 'error', 'unset')),
    status_message text,
    started_at     timestamptz NOT NULL,
    duration_ms    double precision NOT NULL,
    attributes     jsonb       NOT NULL DEFAULT '{}',
    events         jsonb       NOT NULL DEFAULT '[]',
    PRIMARY KEY (trace_id, span_id)
);

CREATE INDEX spans_started_idx ON spans (started_at);

CREATE TABLE log_records (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at timestamptz NOT NULL,
    level      text        NOT NULL,
    logger     text        NOT NULL,
    message    text        NOT NULL,
    service    text        NOT NULL,
    trace_id   text,
    span_id    text
);

CREATE INDEX log_records_created_idx ON log_records (created_at DESC);
CREATE INDEX log_records_trace_idx ON log_records (trace_id) WHERE trace_id IS NOT NULL;

-- AI tools (MCP) -------------------------------------------------------------

-- Personal access tokens: how AI tools connected over MCP act for a user. Only
-- a SHA-256 hash of each token is kept; the token itself is shown once.
CREATE TABLE access_tokens (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id      bigint      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    name         text        NOT NULL,
    token_hash   text        NOT NULL UNIQUE,
    prefix       text        NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    expires_at   timestamptz NOT NULL,
    last_used_at timestamptz
);

CREATE INDEX access_tokens_user_idx ON access_tokens (user_id, created_at DESC);

-- OAuth sign-in for AI tools (ChatGPT, Claude, Gemini...): the app sends the
-- user to Datalyst, who signs in and approves it. Codes, tokens and client
-- secrets are kept only as SHA-256 hashes.

-- Apps that registered themselves. Anyone can register one: it gives no access
-- until a user approves it.
CREATE TABLE oauth_clients (
    id            text        PRIMARY KEY,
    name          text        NOT NULL,
    redirect_uris text[]      NOT NULL,
    auth_method   text        NOT NULL,
    secret_hash   text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    last_used_at  timestamptz
);

CREATE INDEX oauth_clients_unused_idx ON oauth_clients (created_at)
    WHERE last_used_at IS NULL;

-- A user's approval of an app. Deleting it disconnects the app at once.
CREATE TABLE oauth_connections (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    client_id    text        NOT NULL REFERENCES oauth_clients (id) ON DELETE CASCADE,
    user_id      bigint      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    -- users.token_version at approval: a changed password ends the connection.
    user_version integer     NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    expires_at   timestamptz NOT NULL,
    last_used_at timestamptz,
    UNIQUE (client_id, user_id)
);

CREATE INDEX oauth_connections_user_idx ON oauth_connections (user_id);

-- One-time codes an app exchanges for tokens. A used code is kept until it
-- expires, so that using it twice is noticed.
CREATE TABLE oauth_codes (
    code_hash      text        PRIMARY KEY,
    client_id      text        NOT NULL REFERENCES oauth_clients (id) ON DELETE CASCADE,
    user_id        bigint      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    user_version   integer     NOT NULL,
    redirect_uri   text        NOT NULL,
    code_challenge text        NOT NULL,
    expires_at     timestamptz NOT NULL,
    connection_id  bigint REFERENCES oauth_connections (id) ON DELETE SET NULL,
    used_at        timestamptz
);

CREATE TABLE oauth_tokens (
    token_hash    text        PRIMARY KEY,
    connection_id bigint      NOT NULL REFERENCES oauth_connections (id) ON DELETE CASCADE,
    kind          text        NOT NULL CHECK (kind IN ('access', 'refresh')),
    expires_at    timestamptz NOT NULL,
    -- Set when a refresh token is exchanged for a new one.
    replaced_at   timestamptz
);

CREATE INDEX oauth_tokens_connection_idx ON oauth_tokens (connection_id);

-- Settings edited in the web UI ----------------------------------------------

CREATE TABLE settings (
    name       text        PRIMARY KEY,
    value      jsonb       NOT NULL,
    updated_by bigint      REFERENCES users (id) ON DELETE SET NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE settings_version (
    id      boolean PRIMARY KEY DEFAULT true CHECK (id),
    version bigint  NOT NULL DEFAULT 0
);

INSERT INTO settings_version DEFAULT VALUES;
