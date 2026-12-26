-- Administrative groups are opt-in associations of existing accounts.
-- No passwords, sessions, legacy progress or Telegram identities are changed.
CREATE TABLE zbr_web.azs_learning_groups (
    id uuid PRIMARY KEY,
    title text NOT NULL CHECK (length(btrim(title)) BETWEEN 1 AND 100),
    teacher_login text REFERENCES zbr_web.profiles(login),
    active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX azs_group_title_key ON zbr_web.azs_learning_groups(lower(title));
CREATE INDEX azs_group_teacher_idx ON zbr_web.azs_learning_groups(teacher_login) WHERE active;
CREATE TABLE zbr_web.azs_group_members (
    group_id uuid NOT NULL REFERENCES zbr_web.azs_learning_groups(id),
    login text NOT NULL REFERENCES zbr_web.profiles(login),
    joined_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(group_id,login)
);
CREATE INDEX azs_group_members_login_idx ON zbr_web.azs_group_members(login);
