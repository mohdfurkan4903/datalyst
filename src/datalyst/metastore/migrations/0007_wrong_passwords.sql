-- Wrong passwords by where they came from, so that one address that keeps guessing
-- is stopped without stopping the person at theirs. users.failed_logins counts all.
CREATE TABLE wrong_passwords (
    user_id      bigint      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    address      text        NOT NULL,
    tries        integer     NOT NULL,
    locked_until timestamptz,
    updated_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, address)
);
