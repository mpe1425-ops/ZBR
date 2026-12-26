-- Sequential slots use the shared bank. No curriculum or XP is fabricated.
INSERT INTO zbr_web.azs_levels(level_number,title,enabled)
SELECT i,'Уровень '||i,true FROM generate_series(4,1000) AS s(i)
ON CONFLICT(level_number) DO NOTHING;
CREATE INDEX azs_review_attempts ON zbr_web.azs_attempt_questions(question_id,question_version,attempt_id);
