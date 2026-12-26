-- Who signed in, and who changed people, groups, access, sources, settings and
-- tokens. The names are kept as text, so a line stays readable when what it is
-- about, or the person who did it, is deleted.
CREATE TABLE audit_log (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at        timestamptz NOT NULL DEFAULT now(),
    person    text        NOT NULL,
    action    text        NOT NULL,
    target    text        NOT NULL DEFAULT '',
    details   text        NOT NULL DEFAULT '',
    reference text
);
