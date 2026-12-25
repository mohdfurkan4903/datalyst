-- Groups of users, such as a department. A source shared with a group can be used by
-- everyone who is in it at that moment.
CREATE TABLE user_groups (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name       text        NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX user_groups_name_unique ON user_groups (lower(name));

CREATE TABLE user_group_members (
    group_id bigint NOT NULL REFERENCES user_groups (id) ON DELETE CASCADE,
    user_id  bigint NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    PRIMARY KEY (group_id, user_id)
);

CREATE INDEX user_group_members_user_idx ON user_group_members (user_id);

CREATE TABLE source_groups (
    source_id bigint NOT NULL REFERENCES data_sources (id) ON DELETE CASCADE,
    group_id  bigint NOT NULL REFERENCES user_groups (id) ON DELETE CASCADE,
    PRIMARY KEY (source_id, group_id)
);

CREATE INDEX source_groups_group_idx ON source_groups (group_id);
