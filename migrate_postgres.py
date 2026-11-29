import hashlib
import re
from pathlib import Path

from postgres_database import get_postgres_connection


MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def discover_migrations():
    if not MIGRATIONS_DIR.is_dir():
        raise RuntimeError("Migration directory not found")

    migrations = []
    seen_versions = set()

    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if not re.fullmatch(r"\d{3}_[a-z0-9_]+\.sql", path.name):
            raise RuntimeError(
                f"Invalid migration filename: {path.name}"
            )

        version = path.name.split("_", 1)[0]

        if version in seen_versions:
            raise RuntimeError(
                f"Duplicate migration version: {version}"
            )

        seen_versions.add(version)

        sql = path.read_text(encoding="utf-8")

        if not sql.strip():
            raise RuntimeError(
                f"Empty migration file: {path.name}"
            )

        checksum = hashlib.sha256(
            sql.encode("utf-8")
        ).hexdigest()

        migrations.append(
            {
                "version": version,
                "filename": path.name,
                "sql": sql,
                "checksum": checksum,
            }
        )

    if not migrations:
        raise RuntimeError("No migration files found")

    return migrations

def ensure_migration_table(connection):
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS public.schema_migrations (
            version TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            checksum TEXT NOT NULL,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def get_applied_migrations(connection):
    rows = connection.execute(
        """
        SELECT version, filename, checksum
        FROM public.schema_migrations
        ORDER BY version
        """
    ).fetchall()

    return {
        row[0]: {
            "filename": row[1],
            "checksum": row[2],
        }
        for row in rows
    }

def validate_applied_migrations(migrations, applied):
    expected_versions = [
        migration["version"] for migration in migrations
    ]

    applied_versions = sorted(applied)

    for version in applied_versions:
        if version not in expected_versions:
            raise RuntimeError(
                f"Unknown applied migration: {version}"
            )

    if applied_versions != expected_versions[:len(applied_versions)]:
        raise RuntimeError(
            "Applied migration history is out of order"
        )

    for migration in migrations:
        version = migration["version"]

        if version not in applied:
            continue

        recorded = applied[version]

        if recorded["filename"] != migration["filename"]:
            raise RuntimeError(
                f"Migration filename mismatch: {version}"
            )

        if recorded["checksum"] != migration["checksum"]:
            raise RuntimeError(
                f"Migration checksum mismatch: {version}"
            )

def run_migrations(expected_database):
    if not expected_database:
        raise ValueError("Expected database name is required")

    migrations = discover_migrations()
    executed = []

    with get_postgres_connection() as connection:
        actual_database = connection.execute(
            "SELECT current_database()"
        ).fetchone()[0]

        if actual_database != expected_database:
            raise RuntimeError(
                "Migration target database mismatch"
            )

        connection.execute(
            "SELECT pg_advisory_xact_lock(728194601)"
        )

        ensure_migration_table(connection)

        applied = get_applied_migrations(connection)

        validate_applied_migrations(migrations, applied)

        for migration in migrations:
            version = migration["version"]

            if version in applied:
                continue

            connection.execute(migration["sql"])

            connection.execute(
                """
                INSERT INTO public.schema_migrations
                    (version, filename, checksum)
                VALUES (%s, %s, %s)
                """,
                (
                    version,
                    migration["filename"],
                    migration["checksum"],
                ),
            )

            executed.append(version)

    return executed

def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="Agent Router PostgreSQL migration runner"
    )

    parser.add_argument(
        "--database",
        required=True,
        help="Expected target PostgreSQL database name",
    )

    args = parser.parse_args()

    try:
        executed = run_migrations(args.database)
    except RuntimeError as exc:
        import sys

        print(f"Migration failed: {exc}", file=sys.stderr)
        return 1

    if executed:
        print("Applied migrations:", ", ".join(executed))
    else:
        print("Database is already up to date")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
