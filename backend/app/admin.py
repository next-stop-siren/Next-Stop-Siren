"""Database-authoritative operator access and explicit ID-only maintenance.

No public role-management route, email lookup, account creation, or JWT role cache.
"""

import argparse
import sys
from typing import NoReturn

from sqlalchemy import Boolean, inspect, select
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from app.models.user import User


class AdminSchemaRequired(Exception):
    pass


class UserNotFound(Exception):
    pass


def admin_schema_ready(connection: Connection) -> bool:
    schema = connection.schema_for_object(User.metadata.tables["users"])
    columns = inspect(connection).get_columns("users", schema=schema)
    column = next((column for column in columns if column["name"] == "is_admin"), None)
    return bool(
        column
        and isinstance(column["type"], Boolean)
        and column["nullable"] is False
        and column["default"] in ("false", "false::boolean")
    )


def migrate_admin_flag(connection: Connection) -> None:
    """Add false for every legacy row; never overwrite an existing valid privilege."""
    connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
    connection.exec_driver_sql("SET LOCAL statement_timeout = '120s'")
    schema = connection.schema_for_object(User.metadata.tables["users"])
    if schema is None:
        from sqlalchemy import text

        schema = connection.scalar(text("SELECT current_schema()"))
    quoted = connection.dialect.identifier_preparer.quote_schema(schema)
    connection.exec_driver_sql(f"LOCK TABLE {quoted}.users IN ACCESS EXCLUSIVE MODE")
    names = {column["name"] for column in inspect(connection).get_columns("users", schema=schema)}
    if "is_admin" not in names:
        connection.exec_driver_sql(f"ALTER TABLE {quoted}.users ADD COLUMN is_admin boolean NOT NULL DEFAULT false")
    if not admin_schema_ready(connection):
        raise AdminSchemaRequired("Administrator column requires explicit schema review")


def is_admin(session: Session, user_id: int) -> bool:
    if not admin_schema_ready(session.connection()):
        raise AdminSchemaRequired("Administrator migration required")
    # Select current DB state on every request; do not trust cached JWT/email/env roles.
    return session.scalar(select(User.id).where(User.id == user_id, User.is_admin.is_(True))) is not None


def set_admin(session: Session, user_id: int, enabled: bool | None) -> bool:
    """Caller owns transaction/DB credentials. Never find or promote by email."""
    if not admin_schema_ready(session.connection()):
        raise AdminSchemaRequired("Administrator migration required")
    user = session.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise UserNotFound()
    if enabled is not None:
        user.is_admin = enabled
        session.flush()
    return user.is_admin


def parse_user_id(value: str) -> int:
    if not value.isascii() or not value.isdigit() or value.startswith("0") or len(value) > 19:
        raise argparse.ArgumentTypeError("user ID must be a positive decimal bigint")
    number = int(value)
    if number > 2**63 - 1:
        raise argparse.ArgumentTypeError("user ID must be a positive decimal bigint")
    return number


class MaintenanceParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # Do not echo unknown arguments: an operator may accidentally paste a credential.
        self.exit(2, "Invalid administrator maintenance arguments; use --help.\n")


def main(argv: list[str] | None = None) -> int:
    parser = MaintenanceParser(description="Operator-only DB maintenance for an existing explicit user ID.")
    parser.add_argument("--user-id", required=True, type=parse_user_id)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--grant", action="store_true")
    action.add_argument("--revoke", action="store_true")
    args = parser.parse_args(argv)
    from app.db import create_db_engine, database_url

    engine = None
    try:
        engine = create_db_engine(database_url())
        with Session(engine) as session, session.begin():
            value = set_admin(session, args.user_id, True if args.grant else False if args.revoke else None)
        # Print only after commit; never print email/password, URL, SQL or a traceback.
        print(f"user_id={args.user_id} is_admin={str(value).lower()}")
        return 0
    except UserNotFound:
        print("No such user ID; no account was created.", file=sys.stderr)
        return 2
    except Exception:
        print("Administrator maintenance failed; no changes committed or sensitive details emitted.", file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
