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

-- Where a traced operation came from: the web app, or an AI tool over MCP.
ALTER TABLE traces ADD COLUMN channel text NOT NULL DEFAULT 'web';
