import os

import psycopg

from postgres_database import validate_postgres_columns


def main():
    database_url = os.environ["DATABASE_URL"]

    with psycopg.connect(database_url) as connection:
        database_name = connection.execute(
            "SELECT current_database()"
        ).fetchone()[0]

        if database_name != "agent_router_fresh_test":
            raise RuntimeError(
                "Safety check failed: incorrect test database"
            )

        print("PASS: Correct test database confirmed")

        validate_postgres_columns(connection)
        print("PASS: Original schema is valid")

        cases = [
            ("admin_audit_logs", "actor"),
            ("customer_rate_limits", "request_count"),
        ]

        for table, column in cases:
            try:
                connection.execute(
                    f'ALTER TABLE public."{table}" '
                    f'DROP COLUMN "{column}"'
                )

                try:
                    validate_postgres_columns(connection)
                except RuntimeError as error:
                    expected = (
                        f"Missing columns in {table}: {column}"
                    )

                    if str(error) != expected:
                        raise

                    print(
                        f"PASS: Missing {table}.{column} rejected"
                    )
                else:
                    raise AssertionError(
                        f"Missing {table}.{column} was accepted"
                    )

            finally:
                connection.rollback()

            validate_postgres_columns(connection)

            print(
                f"PASS: {table}.{column} restored by rollback"
            )

        print("PASS: Final schema validation")
        print("PASS: PostgreSQL invalid-schema protection")


if __name__ == "__main__":
    main()