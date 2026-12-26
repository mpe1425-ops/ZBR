-- Support ordered reads of completed, verified practice history.
CREATE INDEX azs_quiz_attempts_login_completed_idx
    ON zbr_web.azs_quiz_attempts(login, completed_at, id)
    WHERE completed_at IS NOT NULL;
