-- Validate the existing PostgreSQL schema. Do not copy, alter, or delete user data.
DO $azs_baseline$
DECLARE
    problem text;
BEGIN
    SELECT string_agg(format('%s.%s (%s, nullable=%s)', e.tbl, e.col, e.typ, e.nullable), ', ' ORDER BY e.tbl, e.col)
    INTO problem
    FROM (VALUES
        ('buddies','login','text','NO'),
        ('buddies','code','text','YES'),
        ('buddies','partner','text','YES'),
        ('buddies','since_day','text','YES'),
        ('buddies','opt','integer','YES'),
        ('buddies','zone','integer','YES'),
        ('deliveries','login','text','NO'),
        ('deliveries','day','text','NO'),
        ('deliveries','slot','text','NO'),
        ('deliveries','status','text','YES'),
        ('profiles','login','text','NO'),
        ('profiles','salt','text','NO'),
        ('profiles','digest','text','NO'),
        ('profiles','progress','text','NO'),
        ('profiles','rev','integer','NO'),
        ('sessions','keyhash','text','NO'),
        ('sessions','login','text','YES'),
        ('sessions','expires','bigint','NO'),
        ('tg_launch','sig','text','NO'),
        ('tg_launch','ticket','text','YES'),
        ('tg_launch','uid','bigint','NO'),
        ('tg_launch','expires','bigint','NO'),
        ('tg_links','uid','bigint','NO'),
        ('tg_links','login','text','NO'),
        ('zbr_course','id','integer','NO'),
        ('zbr_course','rev','integer','NO'),
        ('zbr_course','content','text','NO'),
        ('zbr_images','id','text','NO'),
        ('zbr_images','data','bytea','NO'),
        ('zbr_roles','login','text','NO'),
        ('zbr_roles','role','text','NO')
    ) AS e(tbl,col,typ,nullable)
    LEFT JOIN information_schema.columns c
        ON c.table_schema = 'zbr_web' AND c.table_name = e.tbl AND c.column_name = e.col
    WHERE c.column_name IS NULL OR c.data_type <> e.typ OR c.is_nullable <> e.nullable;
    IF problem IS NOT NULL THEN
        RAISE EXCEPTION 'Baseline columns missing or incompatible: %', problem;
    END IF;

    SELECT string_agg(format('%s.%s', e.tbl, e.key), ', ' ORDER BY e.tbl, e.key)
    INTO problem
    FROM (VALUES
        ('buddies','buddies_pkey','p'),
        ('buddies','buddies_code_key','u'),
        ('deliveries','deliveries_pkey','p'),
        ('profiles','profiles_pkey','p'),
        ('sessions','sessions_pkey','p'),
        ('sessions','sessions_login_fkey','f'),
        ('tg_launch','tg_launch_pkey','p'),
        ('tg_launch','tg_launch_ticket_key','u'),
        ('tg_links','tg_links_pkey','p'),
        ('tg_links','tg_links_login_key','u'),
        ('tg_links','tg_links_login_fkey','f'),
        ('zbr_course','zbr_course_pkey','p'),
        ('zbr_images','zbr_images_pkey','p'),
        ('zbr_roles','zbr_roles_pkey','p'),
        ('zbr_roles','zbr_roles_login_fkey','f')
    ) AS e(tbl,key,typ)
    WHERE NOT EXISTS (
        SELECT 1
        FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE n.nspname = 'zbr_web' AND t.relname = e.tbl
          AND c.conname = e.key AND c.contype::text = e.typ
    );
    IF problem IS NOT NULL THEN
        RAISE EXCEPTION 'Baseline constraints missing or incompatible: %', problem;
    END IF;
END;
$azs_baseline$;
