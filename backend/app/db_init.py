"""Create missing tables and transactionally install the additive email ownership guard."""

from sqlalchemy.engine import Connection, Engine

from app.db import Base, create_db_engine
from app.models import register_models
from app.email_schema import migrate_email_guard
from app.admin import migrate_admin_flag


def initialize_schema(url: str) -> int:
    register_models()
    tables = len(Base.metadata.tables)
    if tables:
        engine = create_db_engine(url)
        try:
            initialize_with_engine(engine)
        finally:
            engine.dispose()
    return tables


def initialize_with_engine(engine: Engine | Connection) -> int:
    """Testable initialization of the registered application metadata."""
    register_models()
    if isinstance(engine, Engine):
        with engine.begin() as connection:
            Base.metadata.create_all(connection)
            migrate_admin_flag(connection)
            migrate_email_guard(connection)
    else:
        Base.metadata.create_all(engine)
        migrate_admin_flag(engine)
        migrate_email_guard(engine)
    return len(Base.metadata.tables)
