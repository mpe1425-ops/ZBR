-- Review is independent of level completion, XP and the legacy progress JSON.
CREATE TABLE zbr_web.azs_review_responses (
    login text NOT NULL REFERENCES zbr_web.profiles(login),
    submission_id uuid NOT NULL,
    question_id text NOT NULL,
    question_version integer NOT NULL,
    submitted jsonb NOT NULL,
    is_correct boolean NOT NULL,
    answered_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (login,submission_id),
    FOREIGN KEY(question_id,question_version)
      REFERENCES zbr_web.azs_question_versions(question_id,version)
);
CREATE INDEX azs_review_question_idx
    ON zbr_web.azs_review_responses(login,question_id,question_version,answered_at DESC);
CREATE VIEW zbr_web.azs_review_due AS
WITH errors AS (
    SELECT login,question_id,question_version,count(*) AS mistakes,max(answered_at) AS last_mistake
    FROM zbr_web.azs_learning_events WHERE NOT is_correct
    GROUP BY login,question_id,question_version
), solved AS (
    SELECT login,question_id,question_version,max(answered_at) AS last_correct
    FROM zbr_web.azs_review_responses WHERE is_correct
    GROUP BY login,question_id,question_version
)
SELECT e.login,e.question_id,e.question_version,e.mistakes,e.last_mistake
FROM errors e LEFT JOIN solved s USING(login,question_id,question_version)
WHERE s.last_correct IS NULL OR e.last_mistake>s.last_correct;
