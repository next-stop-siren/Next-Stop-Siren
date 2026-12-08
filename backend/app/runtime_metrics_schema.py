"""Explicit additive schema maintenance for operator runtime metrics."""

import argparse
import sys
from typing import NoReturn, cast

from sqlalchemy import DateTime, Table, Text, inspect, text
from sqlalchemy.engine import Connection

from app.db import create_db_engine, database_url
from app.models.chat_job import FAILURE_CATEGORY_CHECK, ChatJob

TABLE = cast(Table, ChatJob.__table__)
FIELDS = {
    "provider_started_at": "timestamp with time zone",
    "first_visible_text_at": "timestamp with time zone",
    "failure_category": "text",
}
CHECK = "chat_jobs_failure_category_ck"
INDEX_NAMES = {"chat_jobs_operator_accepted_idx", "chat_jobs_operator_finished_idx"}


def _schema(connection: Connection) -> str:
    schema = connection.schema_for_object(TABLE) or connection.scalar(text("SELECT current_schema()"))
    if not isinstance(schema, str):
        raise ValueError("missing schema")
    return schema


def runtime_metrics_ready(connection: Connection) -> bool:
    schema = _schema(connection)
    inspector = inspect(connection)
    if not inspector.has_table(TABLE.name, schema=schema):
        return False
    columns = {item["name"]: item for item in inspector.get_columns(TABLE.name, schema=schema)}
    for name in FIELDS:
        column = columns.get(name)
        if column is None or not column["nullable"] or column["default"] is not None:
            return False
        kind = column["type"]
        if name == "failure_category":
            if not isinstance(kind, Text):
                return False
        elif not isinstance(kind, DateTime) or not kind.timezone:
            return False
    checks = {item["name"] for item in inspector.get_check_constraints(TABLE.name, schema=schema)}
    indexes = {item["name"]: item["column_names"] for item in inspector.get_indexes(TABLE.name, schema=schema)}
    return (
        CHECK in checks
        and indexes.get("chat_jobs_operator_accepted_idx") == ["accepted_at", "id"]
        and indexes.get("chat_jobs_operator_finished_idx") == ["finished_at"]
    )


def migrate_runtime_metrics(connection: Connection) -> None:
    """Add nullable observations and the two time-window indexes without rewriting old rows."""
    connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
    connection.exec_driver_sql("SET LOCAL statement_timeout = '120s'")
    schema = _schema(connection)
    quoted_schema = connection.dialect.identifier_preparer.quote_schema(schema)
    table = f"{quoted_schema}.chat_jobs"
    connection.exec_driver_sql(f"LOCK TABLE {table} IN ACCESS EXCLUSIVE MODE")
    inspector = inspect(connection)
    columns = {item["name"] for item in inspector.get_columns(TABLE.name, schema=schema)}
    for name, kind in FIELDS.items():
        if name not in columns:
            connection.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
    checks = {item["name"] for item in inspector.get_check_constraints(TABLE.name, schema=schema)}
    if CHECK not in checks:
        connection.exec_driver_sql(f"ALTER TABLE {table} ADD CONSTRAINT {CHECK} CHECK ({FAILURE_CATEGORY_CHECK})")
    for index in TABLE.indexes:
        if index.name in INDEX_NAMES:
            index.create(connection, checkfirst=True)
    if not runtime_metrics_ready(connection):
        raise ValueError("runtime metrics schema requires review")


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.exit(2, "Invalid runtime metrics maintenance arguments; use --help.\n")


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(description="Check or explicitly add operator runtime metrics columns and indexes.")
    parser.add_argument("--apply", action="store_true", help="Apply the additive migration in one transaction")
    args = parser.parse_args(argv)
    engine = None
    try:
        engine = create_db_engine(database_url())
        with engine.begin() as connection:
            if args.apply:
                migrate_runtime_metrics(connection)
            ready = runtime_metrics_ready(connection)
        print(f"runtime_metrics_schema={'ready' if ready else 'migration_required'}")
        return 0 if ready else 2
    except Exception:
        print("Runtime metrics schema check or migration failed; no sensitive details emitted.", file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
