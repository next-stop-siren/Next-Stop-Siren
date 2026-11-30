"""Additive, transactional email guard migration. Never merge or delete legacy users."""

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session
from app.models.user import User


class EmailGuardMissing(Exception):
    pass


def migrate_email_guard(connection: Connection) -> None:
    connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
    connection.exec_driver_sql("SET LOCAL statement_timeout = '120s'")
    # ACCESS EXCLUSIVE closes the seed/trigger installation race with old writers.
    schema = connection.schema_for_object(User.metadata.tables["users"])
    if schema is None:
        schema = connection.scalar(text("SELECT current_schema()"))
    quoted = connection.dialect.identifier_preparer.quote_schema(schema)
    connection.exec_driver_sql(f"LOCK TABLE {quoted}.users IN ACCESS EXCLUSIVE MODE")
    connection.exec_driver_sql(
        f"INSERT INTO {quoted}.email_claims(email_key) SELECT DISTINCT lower(email) FROM {quoted}.users "
        "ON CONFLICT DO NOTHING"
    )
    connection.exec_driver_sql(f"""
    CREATE OR REPLACE FUNCTION {quoted}.reserve_user_email() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP = 'UPDATE' AND lower(NEW.email) = lower(OLD.email) THEN RETURN NEW; END IF;
      INSERT INTO {quoted}.email_claims(email_key) VALUES (lower(NEW.email));
      RETURN NEW;
    END $$;
    DROP TRIGGER IF EXISTS users_email_guard ON {quoted}.users;
    CREATE TRIGGER users_email_guard BEFORE INSERT OR UPDATE OF email ON {quoted}.users
      FOR EACH ROW EXECUTE FUNCTION {quoted}.reserve_user_email();
    """)


def require_email_guard(session: Session) -> None:
    """Old DBs must migrate before new accounts; legacy login never calls this guard."""
    schema = session.connection().schema_for_object(User.metadata.tables["users"])
    present = session.scalar(
        text("""
        SELECT EXISTS (SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname=coalesce(:schema, current_schema()) AND c.relname='users'
        AND t.tgname='users_email_guard' AND t.tgenabled='O' AND NOT t.tgisinternal)
    """),
        {"schema": schema},
    )
    if not present:
        raise EmailGuardMissing("Email ownership migration required")
