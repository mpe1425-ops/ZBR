-- Validate deferred foreign keys queued by migration 0002 before changing table definitions.
-- All eight migrations may run in one transaction on a freshly restored schema.
SET CONSTRAINTS ALL IMMEDIATE;

-- Retain all question revisions and archived IDs. Only active rows participate in new attempts.
ALTER TABLE zbr_web.azs_sections ADD COLUMN active boolean NOT NULL DEFAULT true;
ALTER TABLE zbr_web.azs_questions ADD COLUMN active boolean NOT NULL DEFAULT true;
ALTER TABLE zbr_web.azs_sections DROP CONSTRAINT azs_sections_sort_order_key;
ALTER TABLE zbr_web.azs_questions DROP CONSTRAINT azs_questions_primary_section_id_sort_order_key;
CREATE UNIQUE INDEX azs_active_section_order ON zbr_web.azs_sections(sort_order) WHERE active;
CREATE UNIQUE INDEX azs_active_question_order ON zbr_web.azs_questions(primary_section_id,sort_order) WHERE active;
-- Remember the original primary section for all revisions. Existing phase 2–6
-- versions have never been moved; future edits append versions instead.
ALTER TABLE zbr_web.azs_question_versions ADD COLUMN source_primary_section_id text REFERENCES zbr_web.azs_sections(id);
UPDATE zbr_web.azs_question_versions v SET source_primary_section_id=q.primary_section_id
FROM zbr_web.azs_questions q WHERE q.id=v.question_id;
ALTER TABLE zbr_web.azs_question_versions ALTER COLUMN source_primary_section_id SET NOT NULL;
