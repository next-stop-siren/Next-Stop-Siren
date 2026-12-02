"""Explicit additive migration. Prints counts only; never addresses, credentials, or SQL."""

import argparse
import sys
from pathlib import Path
from sqlalchemy import inspect, text


def main() -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app.db import create_db_engine, database_url
    from app.admin import admin_schema_ready
    from app.db_init import initialize_with_engine
    from app.readiness import expected_columns

    parser = argparse.ArgumentParser(
        description="Inspect/apply additive email ownership and administrator schema; back up first."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Explicitly create missing tables, add false admin flag and install email guard",
    )
    args = parser.parse_args()
    engine = None
    try:
        engine = create_db_engine(database_url())
        with engine.begin() as connection:
            if args.apply:
                initialize_with_engine(connection)
            if not inspect(connection).has_table("users"):
                print("email_ownership_guard=migration_required")
                return 2
            duplicate_groups = connection.scalar(
                text(
                    "SELECT count(*) FROM (SELECT lower(email) FROM users "
                    "GROUP BY lower(email) HAVING count(*) > 1) AS duplicates"
                )
            )
            ambiguous_local = connection.scalar(
                text(
                    "SELECT count(*) FROM (SELECT lower(email) FROM users "
                    "WHERE password_hash IS NOT NULL GROUP BY lower(email) HAVING count(*) > 1) AS duplicates"
                )
            )
            print(f"legacy_duplicate_email_groups={duplicate_groups} ambiguous_local_groups={ambiguous_local}")
            tables = set(inspect(connection).get_table_names())
            guard = connection.scalar(
                text(
                    "SELECT count(*) FROM pg_trigger WHERE tgrelid=to_regclass('users') "
                    "AND tgname='users_email_guard' AND tgenabled='O' AND NOT tgisinternal"
                )
            )
            inspector = inspect(connection)
            expected = expected_columns()
            ready = (
                set(expected) <= tables
                and guard == 1
                and admin_schema_ready(connection)
                and all(
                    wanted <= {column["name"] for column in inspector.get_columns(name)}
                    for name, wanted in expected.items()
                )
            )
            print("email_ownership_guard=ready" if ready else "email_ownership_guard=migration_required")
            if not ready:
                if args.apply:
                    raise RuntimeError("Incomplete schema requires explicit review")
                return 2
            print("email_ownership_migration=applied" if args.apply else "email_ownership_migration=check_only")
        return 0
    except Exception:
        # CLI tracebacks can contain SQL parameters and connection strings.
        print("Email ownership migration/check failed; no sensitive details emitted.", file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
