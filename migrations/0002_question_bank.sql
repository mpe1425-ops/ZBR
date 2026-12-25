-- Initial shadow copy of the legacy course. The legacy course remains authoritative.
DO $azs_bank$
DECLARE
    source_rev integer;
    raw_content text;
    course_data jsonb;
BEGIN
    LOCK TABLE zbr_web.zbr_course IN SHARE MODE;
    SELECT rev, content INTO STRICT source_rev, raw_content
    FROM zbr_web.zbr_course WHERE id = 1;
    course_data := raw_content::jsonb;
    IF jsonb_typeof(course_data->'modules') IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'Invalid legacy course modules';
    END IF;
    IF EXISTS (
        SELECT 1 FROM jsonb_array_elements(course_data->'modules') AS m(module)
        WHERE jsonb_typeof(module->'questions') IS DISTINCT FROM 'array'
    ) THEN
        RAISE EXCEPTION 'Invalid legacy section questions';
    END IF;

    CREATE TABLE zbr_web.azs_sections (
        id text PRIMARY KEY CHECK (id ~ '^[A-Za-z0-9_-]{1,60}$'),
        title text NOT NULL,
        description text NOT NULL,
        symbol text NOT NULL,
        theme text NOT NULL,
        sort_order integer NOT NULL UNIQUE CHECK (sort_order >= 0),
        legacy_metadata jsonb NOT NULL CHECK (jsonb_typeof(legacy_metadata) = 'object')
    );

    CREATE TABLE zbr_web.azs_questions (
        id text PRIMARY KEY CHECK (id ~ '^[A-Za-z0-9_-]{1,60}$'),
        primary_section_id text NOT NULL REFERENCES zbr_web.azs_sections(id),
        sort_order integer NOT NULL CHECK (sort_order >= 0),
        current_version integer NOT NULL CHECK (current_version > 0),
        UNIQUE (primary_section_id, sort_order)
    );

    CREATE TABLE zbr_web.azs_question_versions (
        question_id text NOT NULL REFERENCES zbr_web.azs_questions(id),
        version integer NOT NULL CHECK (version > 0),
        kind text NOT NULL CHECK (kind IN ('single','multi','text','odd','gap','match')),
        difficulty integer NOT NULL CHECK (difficulty IN (1,2,3)),
        question_text text NOT NULL CHECK (length(question_text) > 0),
        options jsonb NOT NULL CHECK (jsonb_typeof(options) = 'array'),
        topic text NOT NULL,
        image text NOT NULL,
        pictures jsonb NOT NULL CHECK (jsonb_typeof(pictures) = 'array'),
        source_course_revision integer NOT NULL CHECK (source_course_revision >= 0),
        created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (question_id, version)
    );

    -- Private answer material is not stored in the public question version table.
    CREATE TABLE zbr_web.azs_question_keys (
        question_id text NOT NULL,
        version integer NOT NULL,
        answer_key jsonb NOT NULL CHECK (
            jsonb_typeof(answer_key) = 'array' AND jsonb_array_length(answer_key) > 0
        ),
        explanation text NOT NULL,
        legacy_snapshot jsonb NOT NULL CHECK (jsonb_typeof(legacy_snapshot) = 'object'),
        PRIMARY KEY (question_id, version),
        FOREIGN KEY (question_id, version)
            REFERENCES zbr_web.azs_question_versions(question_id, version)
    );

    CREATE TABLE zbr_web.azs_question_sections (
        question_id text NOT NULL REFERENCES zbr_web.azs_questions(id),
        section_id text NOT NULL REFERENCES zbr_web.azs_sections(id),
        sort_order integer NOT NULL CHECK (sort_order >= 0),
        PRIMARY KEY (question_id, section_id),
        UNIQUE (question_id, sort_order)
    );

    CREATE TABLE zbr_web.azs_bank_state (
        id integer PRIMARY KEY CHECK (id = 1),
        source_course_revision integer NOT NULL CHECK (source_course_revision >= 0),
        source_sha256 text NOT NULL CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
        imported_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
    );

    ALTER TABLE zbr_web.azs_questions ADD CONSTRAINT azs_current_version_fk
        FOREIGN KEY (id, current_version)
        REFERENCES zbr_web.azs_question_versions(question_id, version)
        DEFERRABLE INITIALLY DEFERRED;
    ALTER TABLE zbr_web.azs_questions ADD CONSTRAINT azs_primary_section_membership_fk
        FOREIGN KEY (id, primary_section_id)
        REFERENCES zbr_web.azs_question_sections(question_id, section_id)
        DEFERRABLE INITIALLY DEFERRED;
    ALTER TABLE zbr_web.azs_question_versions ADD CONSTRAINT azs_version_key_fk
        FOREIGN KEY (question_id, version)
        REFERENCES zbr_web.azs_question_keys(question_id, version)
        DEFERRABLE INITIALLY DEFERRED;

    CREATE INDEX azs_question_sections_section_idx
        ON zbr_web.azs_question_sections(section_id, question_id);
    CREATE INDEX azs_question_versions_difficulty_kind_idx
        ON zbr_web.azs_question_versions(difficulty, kind);

    INSERT INTO zbr_web.azs_sections(id, title, description, symbol, theme, sort_order, legacy_metadata)
    SELECT module->>'id', module->>'title', module->>'description', module->>'symbol',
           module->>'theme', (section_ord - 1)::integer, module - 'questions'
    FROM jsonb_array_elements(course_data->'modules') WITH ORDINALITY AS m(module, section_ord);

    INSERT INTO zbr_web.azs_questions(id, primary_section_id, sort_order, current_version)
    SELECT question->>'id', module->>'id', (question_ord - 1)::integer, 1
    FROM jsonb_array_elements(course_data->'modules') AS m(module)
    CROSS JOIN LATERAL jsonb_array_elements(module->'questions') WITH ORDINALITY AS q(question, question_ord);

    INSERT INTO zbr_web.azs_question_versions(
        question_id, version, kind, difficulty, question_text, options, topic, image, pictures, source_course_revision
    )
    SELECT question->>'id', 1, question->>'type', COALESCE((question->>'level')::integer, 1),
        question->>'question', question->'options', COALESCE(question->>'topic', ''),
        COALESCE(question->>'image', ''), COALESCE(question->'pictures', '[]'::jsonb), source_rev
    FROM jsonb_array_elements(course_data->'modules') AS m(module)
    CROSS JOIN LATERAL jsonb_array_elements(module->'questions') AS q(question);

    INSERT INTO zbr_web.azs_question_keys(question_id, version, answer_key, explanation, legacy_snapshot)
    SELECT question->>'id', 1, question->'answer', question->>'explanation', question
    FROM jsonb_array_elements(course_data->'modules') AS m(module)
    CROSS JOIN LATERAL jsonb_array_elements(module->'questions') AS q(question);

    INSERT INTO zbr_web.azs_question_sections(question_id, section_id, sort_order)
    SELECT question->>'id', module->>'id', 0
    FROM jsonb_array_elements(course_data->'modules') AS m(module)
    CROSS JOIN LATERAL jsonb_array_elements(module->'questions') AS q(question);

    INSERT INTO zbr_web.azs_question_sections(question_id, section_id, sort_order)
    SELECT question->>'id', extra.section_id, extra.section_ord::integer
    FROM jsonb_array_elements(course_data->'modules') AS m(module)
    CROSS JOIN LATERAL jsonb_array_elements(module->'questions') AS q(question)
    CROSS JOIN LATERAL jsonb_array_elements_text(COALESCE(question->'also', '[]'::jsonb))
        WITH ORDINALITY AS extra(section_id, section_ord);

    IF NOT EXISTS (SELECT 1 FROM zbr_web.azs_questions) THEN
        RAISE EXCEPTION 'Cannot initialize an empty question bank';
    END IF;

    INSERT INTO zbr_web.azs_bank_state(id, source_course_revision, source_sha256)
    VALUES (1, source_rev, encode(sha256(convert_to(raw_content, 'UTF8')), 'hex'));
END;
$azs_bank$;
