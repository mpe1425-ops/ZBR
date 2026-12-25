"""Explicit, transactional AZS SQL migrations. Phase 1 writes to staging only."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import sys

MIGRATIONS = Path(__file__).resolve().parent / "migrations"
MIGRATION_FILE = re.compile(r"(\d{4})_[a-z][a-z0-9_]*\.sql\Z")
STAGING_DB = "azs_staging"


class MigrationError(RuntimeError):
    pass


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    checksum: str
    sql: str


def load_migrations(directory: Path = MIGRATIONS) -> list[Migration]:
    records = []
    for path in sorted(directory.glob("*.sql")):
        match = MIGRATION_FILE.fullmatch(path.name)
        if not match:
            raise MigrationError(f"Invalid migration filename: {path.name}")
        # Universal newlines make checksums stable across Windows/Linux checkouts.
        sql = path.read_text(encoding="utf-8")
        if not sql.strip():
            raise MigrationError(f"Empty migration: {path.name}")
        records.append(Migration(
            int(match[1]), path.stem,
            hashlib.sha256(sql.encode("utf-8")).hexdigest(), sql
        ))
    if not records or [m.version for m in records] != list(range(1, len(records) + 1)):
        raise MigrationError("Migration versions must be unique and consecutive, starting at 0001")
    return records


def pending_migrations(migrations: list[Migration], history: list[tuple]) -> list[Migration]:
    """Applied rows must be an exact prefix of the migrations shipped in source."""
    if len(history) > len(migrations):
        raise MigrationError("Database contains unknown migrations")
    for record, m in zip(history, migrations):
        if tuple(record) != (m.version, m.name, m.checksum):
            raise MigrationError(f"Migration history/checksum mismatch at version {m.version:04d}")
    return migrations[len(history):]


def require_staging(database: str, confirmation: str | None) -> None:
    if database != STAGING_DB or confirmation != STAGING_DB:
        raise MigrationError("Phase 1 apply is only permitted for explicitly confirmed azs_staging")


def history_rows(conn) -> list[tuple]:
    exists = conn.execute(
        "SELECT to_regclass('zbr_web.schema_migrations') IS NOT NULL"
    ).fetchone()[0]
    if not exists:
        return []
    return conn.execute(
        "SELECT version, name, sha256 FROM zbr_web.schema_migrations ORDER BY version"
    ).fetchall()


def run(command: str, dsn: str, confirmation: str | None) -> tuple[str, list[Migration], int]:
    import psycopg

    migrations = load_migrations()
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        with conn.transaction():
            if command == "status":
                conn.execute("SET TRANSACTION READ ONLY")
            conn.execute("SET LOCAL lock_timeout = '5s'")
            conn.execute("SET LOCAL statement_timeout = '60s'")
            database = conn.execute("SELECT current_database()").fetchone()[0]
            if command == "apply":
                require_staging(database, confirmation)
                conn.execute("SELECT pg_advisory_xact_lock(4282963, 1)")
            if not conn.execute(
                "SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspname = 'zbr_web')"
            ).fetchone()[0]:
                raise MigrationError("Required existing schema zbr_web is absent; restore the baseline first")
            pending = pending_migrations(migrations, history_rows(conn))
            if command == "apply":
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS zbr_web.schema_migrations (
                        version integer PRIMARY KEY CHECK (version > 0),
                        name text NOT NULL,
                        sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
                        applied_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                for migration in pending:
                    conn.execute(migration.sql, prepare=False)
                    conn.execute(
                        "INSERT INTO zbr_web.schema_migrations(version, name, sha256) VALUES (%s, %s, %s)",
                        (migration.version, migration.name, migration.checksum),
                    )
    # Return only after the connection context successfully commits.
    return database, pending, len(migrations)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["status", "apply"])
    parser.add_argument("--confirm-database", help="Required for apply; must be azs_staging")
    args = parser.parse_args(argv)
    dsn = os.environ.get("AZS_DATABASE_URL")
    if not dsn:
        parser.error("Set AZS_DATABASE_URL in the environment (do not put passwords in arguments)")
    try:
        database, pending, count = run(args.command, dsn, args.confirm_database)
    except MigrationError as exc:
        print(f"MIGRATION_ERROR: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        # Never echo the connection string or an arbitrary exception containing credentials.
        diag = getattr(exc, "diag", None)
        message = getattr(diag, "message_primary", None)
        if message:
            print(f"MIGRATION_ERROR: {type(exc).__name__}: {message}", file=sys.stderr)
        else:
            print(f"MIGRATION_ERROR: {type(exc).__name__}", file=sys.stderr)
        return 1
    print(f"Database: {database}")
    if args.command == "status":
        print(f"Applied: {count - len(pending)}/{count}")
        for migration in pending:
            print(f"PENDING {migration.name}")
        print("MIGRATION_STATUS_OK")
    else:
        for migration in pending:
            print(f"APPLIED {migration.name}")
        print(f"Applied now: {len(pending)}")
        print("MIGRATIONS_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
