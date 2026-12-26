-- Mastery levels are separate from practice. One level attempt per learner;
-- an incomplete level can be resumed indefinitely and must reach 15 of 15.
DO $azs_levels$
BEGIN
    ALTER TABLE zbr_web.azs_quiz_attempts
        DROP CONSTRAINT azs_quiz_attempts_mode_check,
        ADD CONSTRAINT azs_quiz_attempts_mode_check CHECK (mode IN ('practice','level')),
        ALTER COLUMN expires_at DROP NOT NULL,
        ADD CONSTRAINT azs_quiz_attempts_mode_rules CHECK (
            (mode='practice' AND expires_at IS NOT NULL)
            OR (mode='level' AND expires_at IS NULL AND requested_count=15
                AND total_questions=15 AND section_id IS NULL)
        ),
        ADD CONSTRAINT azs_quiz_attempts_completed_order CHECK (
            completed_at IS NULL OR completed_at >= created_at
        ),
        ADD CONSTRAINT azs_quiz_attempts_owner_mode_key UNIQUE(id,login,mode);

    CREATE TABLE zbr_web.azs_levels (
        level_number integer PRIMARY KEY CHECK (level_number BETWEEN 1 AND 1000),
        title text NOT NULL,
        enabled boolean NOT NULL DEFAULT false
    );

    -- Staging map shells only, not a curriculum or new educational material.
    INSERT INTO zbr_web.azs_levels(level_number,title,enabled)
    SELECT n, 'Уровень ' || n::text, true FROM generate_series(1,3) AS n;

    CREATE TABLE zbr_web.azs_level_attempts (
        attempt_id uuid PRIMARY KEY,
        login text NOT NULL,
        mode text NOT NULL DEFAULT 'level' CHECK (mode='level'),
        level_number integer NOT NULL REFERENCES zbr_web.azs_levels(level_number),
        section_ids jsonb NOT NULL CHECK (jsonb_typeof(section_ids)='array'),
        UNIQUE(login,level_number),
        FOREIGN KEY(attempt_id,login,mode)
            REFERENCES zbr_web.azs_quiz_attempts(id,login,mode)
    );

    -- Every submission, including repeated wrong answers. The canonical
    -- azs_answer_attempts table gets exactly one row on mastery of a question.
    CREATE TABLE zbr_web.azs_level_responses (
        attempt_id uuid NOT NULL REFERENCES zbr_web.azs_level_attempts(attempt_id),
        ordinal integer NOT NULL,
        try_number integer NOT NULL CHECK (try_number > 0),
        submission_id uuid NOT NULL,
        submitted jsonb NOT NULL,
        is_correct boolean NOT NULL,
        answered_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
        elapsed_ms bigint NOT NULL CHECK (elapsed_ms >= 0),
        PRIMARY KEY(attempt_id,ordinal,try_number),
        UNIQUE(attempt_id,submission_id),
        FOREIGN KEY(attempt_id,ordinal)
            REFERENCES zbr_web.azs_attempt_questions(attempt_id,ordinal)
    );
END;
$azs_levels$;
