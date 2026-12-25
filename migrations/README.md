# AZS PostgreSQL migrations (phase 1)

The current application remains compatible with its existing database. Migration
commands are explicit and never invoked by importing server.py or starting
Uvicorn. No existing data is rewritten by 0001.

- `0001_baseline.sql`: validates the columns and named constraints observed
  in the production schema `zbr_web`.
- `zbr_web.schema_migrations`: a transactionally updated ledger of applied
  versions and SHA-256 checksums. Migration SQL is read as UTF-8 with normalized
  line endings. Never edit an applied migration; add a new numbered file instead.
- Concurrent applies are serialized by a PostgreSQL transaction advisory lock.
- The initial runner deliberately permits writes only to a restored staging
  database named `azs_staging`, and only with explicit confirmation.
- The existing DDL in server.py is not removed in this phase; moving it into
  migrations requires a separate compatibility step.
- No automatic destructive downgrade is implemented. Rollback of a failed
  migration is transactional; recovery after a committed migration needs a
  reviewed migration or a verified backup.

Use an isolated PostgreSQL 17 staging database restored from the verified
baseline. Supply the connection URL through AZS_DATABASE_URL (do not commit it).

    python azs_migrate.py status
    python azs_migrate.py apply --confirm-database azs_staging
    python azs_migrate.py status
    python azs_migrate.py apply --confirm-database azs_staging

Expected: first status shows 0/1; first apply reports APPLIED 0001_baseline;
second status shows 1/1; repeated apply reports Applied now: 0.
Do not apply on the live database. Compare row counts before and after staging.
Python unit tests do not require a live database:

    python -m unittest discover -s tests -p test_migrations.py -v

PostgreSQL integration tests on the restored staging database are required
before considering the migration ready.
