-- Only server-verified completed practice attempts generate XP.
-- Legacy profile JSON is not modified or counted in the new ledger.
DO $azs_xp$
BEGIN
    CREATE TABLE zbr_web.azs_xp_awards (
        attempt_id uuid PRIMARY KEY REFERENCES zbr_web.azs_quiz_attempts(id),
        correct_count integer NOT NULL,
        total_questions integer NOT NULL CHECK (total_questions BETWEEN 1 AND 15),
        xp integer NOT NULL,
        awarded_at timestamptz NOT NULL,
        CHECK (correct_count BETWEEN 0 AND total_questions),
        CHECK (xp = 10 * correct_count + 5)
    );

    -- If earlier staging versions already completed attempts, derive their
    -- awards from the actual stored answers, not the old client progress.
    IF EXISTS (
        SELECT 1
        FROM zbr_web.azs_quiz_attempts a
        LEFT JOIN zbr_web.azs_answer_attempts r ON r.attempt_id = a.id
        WHERE a.completed_at IS NOT NULL
        GROUP BY a.id, a.total_questions
        HAVING count(r.ordinal) <> a.total_questions
            OR min(r.ordinal) IS DISTINCT FROM 1
            OR max(r.ordinal) IS DISTINCT FROM a.total_questions
    ) THEN
        RAISE EXCEPTION 'Completed attempt has incomplete answer history';
    END IF;

    INSERT INTO zbr_web.azs_xp_awards(attempt_id, correct_count, total_questions, xp, awarded_at)
    SELECT a.id, (count(*) FILTER (WHERE r.is_correct))::integer, a.total_questions,
           (10 * (count(*) FILTER (WHERE r.is_correct)) + 5)::integer, a.completed_at
    FROM zbr_web.azs_quiz_attempts a
    JOIN zbr_web.azs_answer_attempts r ON r.attempt_id=a.id
    WHERE a.completed_at IS NOT NULL
    GROUP BY a.id, a.total_questions, a.completed_at;
END;
$azs_xp$;
