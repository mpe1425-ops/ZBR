-- Server-side practice attempts; no legacy progress or XP writes.
DO $azs_attempts$
BEGIN
    CREATE TABLE zbr_web.azs_quiz_attempts (
        id uuid PRIMARY KEY,
        login text NOT NULL REFERENCES zbr_web.profiles(login),
        request_id uuid NOT NULL,
        mode text NOT NULL CHECK (mode = 'practice'),
        section_id text REFERENCES zbr_web.azs_sections(id),
        requested_count integer NOT NULL CHECK (requested_count BETWEEN 1 AND 15),
        total_questions integer NOT NULL CHECK (total_questions BETWEEN 1 AND requested_count),
        created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
        expires_at timestamptz NOT NULL,
        completed_at timestamptz,
        UNIQUE (login, request_id),
        CHECK (expires_at > created_at),
        CHECK (completed_at IS NULL OR completed_at BETWEEN created_at AND expires_at)
    );
    CREATE INDEX azs_quiz_attempts_login_created_idx
        ON zbr_web.azs_quiz_attempts(login, created_at DESC);

    CREATE TABLE zbr_web.azs_attempt_questions (
        attempt_id uuid NOT NULL REFERENCES zbr_web.azs_quiz_attempts(id),
        ordinal integer NOT NULL CHECK (ordinal BETWEEN 1 AND 15),
        question_id text NOT NULL,
        question_version integer NOT NULL,
        match_options jsonb NOT NULL DEFAULT '[]'::jsonb
            CHECK (jsonb_typeof(match_options) = 'array'),
        presented_at timestamptz,
        PRIMARY KEY (attempt_id, ordinal),
        UNIQUE (attempt_id, question_id),
        FOREIGN KEY (question_id, question_version)
            REFERENCES zbr_web.azs_question_versions(question_id, version)
    );

    CREATE TABLE zbr_web.azs_answer_attempts (
        attempt_id uuid NOT NULL,
        ordinal integer NOT NULL,
        submitted jsonb NOT NULL,
        is_correct boolean NOT NULL,
        answered_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
        elapsed_ms bigint NOT NULL CHECK (elapsed_ms >= 0),
        PRIMARY KEY (attempt_id, ordinal),
        FOREIGN KEY (attempt_id, ordinal)
            REFERENCES zbr_web.azs_attempt_questions(attempt_id, ordinal)
    );
END;
$azs_attempts$;
