-- Sign-ins that ended before their time ran out, because the person signed out.
-- Only a hash of each is kept, and only until it would have ended anyway.
CREATE TABLE ended_sessions (
    token_hash text        PRIMARY KEY,
    expires_at timestamptz NOT NULL
);
