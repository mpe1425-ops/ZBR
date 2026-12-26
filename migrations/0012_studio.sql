CREATE TABLE zbr_web.azs_study_tasks (
 id uuid PRIMARY KEY, group_id uuid NOT NULL, login text NOT NULL,
 author text NOT NULL REFERENCES zbr_web.profiles(login),
 task text NOT NULL CHECK(length(task) BETWEEN 1 AND 240),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(), done_at timestamptz,
 FOREIGN KEY(group_id,login) REFERENCES zbr_web.azs_group_members(group_id,login) ON DELETE CASCADE
);
CREATE INDEX azs_tasks_by_student ON zbr_web.azs_study_tasks(login,created_at DESC);
CREATE OR REPLACE VIEW zbr_web.azs_review_due AS
WITH errors AS (
 SELECT login,question_id,question_version,count(*) AS mistakes,max(answered_at) AS last_mistake
 FROM zbr_web.azs_learning_events WHERE NOT is_correct GROUP BY 1,2,3
), schedule AS (
 SELECT e.*,count(r.answered_at) FILTER(WHERE r.is_correct) AS successes,
 max(r.answered_at) FILTER(WHERE r.is_correct) AS last_success,
 max(r.answered_at) FILTER(WHERE NOT r.is_correct) AS last_error
 FROM errors e LEFT JOIN zbr_web.azs_review_responses r
 ON r.login=e.login AND r.question_id=e.question_id AND r.question_version=e.question_version AND r.answered_at>=e.last_mistake
 GROUP BY e.login,e.question_id,e.question_version,e.mistakes,e.last_mistake
)
SELECT login,question_id,question_version,mistakes,last_mistake FROM schedule
WHERE successes=0 OR last_error>last_success OR last_success+
 CASE successes WHEN 1 THEN interval '24 hours' WHEN 2 THEN interval '72 hours'
 WHEN 3 THEN interval '168 hours' WHEN 4 THEN interval '336 hours' ELSE interval '720 hours' END <=clock_timestamp();
