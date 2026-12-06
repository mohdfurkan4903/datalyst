-- Traces of questions, queries and background jobs (OpenTelemetry spans), and
-- the log lines written while they ran, so both can be read in the web UI.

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
    duration_ms double precision NOT NULL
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

ALTER TABLE query_history ADD COLUMN trace_id text;
