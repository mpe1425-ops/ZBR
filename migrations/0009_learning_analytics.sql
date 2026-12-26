-- Only server-verified, completed attempts enter educational analytics.
-- Level submissions are taken from the retry history, not counted again from
-- the canonical mastery answer table. Practice questions have one submission.
CREATE VIEW zbr_web.azs_learning_events AS
SELECT a.login,a.id AS attempt_id,a.mode,r.ordinal,1 AS try_number,
       aq.question_id,aq.question_version,r.is_correct,r.answered_at
FROM zbr_web.azs_quiz_attempts a
JOIN zbr_web.azs_xp_awards x ON x.attempt_id=a.id
JOIN zbr_web.azs_answer_attempts r ON r.attempt_id=a.id
JOIN zbr_web.azs_attempt_questions aq ON (aq.attempt_id,aq.ordinal)=(r.attempt_id,r.ordinal)
WHERE a.mode='practice' AND a.completed_at IS NOT NULL
UNION ALL
SELECT a.login,a.id,a.mode,r.ordinal,r.try_number,
       aq.question_id,aq.question_version,r.is_correct,r.answered_at
FROM zbr_web.azs_quiz_attempts a
JOIN zbr_web.azs_xp_awards x ON x.attempt_id=a.id
JOIN zbr_web.azs_level_responses r ON r.attempt_id=a.id
JOIN zbr_web.azs_attempt_questions aq ON (aq.attempt_id,aq.ordinal)=(r.attempt_id,r.ordinal)
WHERE a.mode='level' AND a.completed_at IS NOT NULL;
