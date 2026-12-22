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
