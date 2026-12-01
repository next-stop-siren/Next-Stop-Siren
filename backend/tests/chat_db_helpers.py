"""Shared chat db helpers; no test-module dependencies."""

from uuid import uuid4

import pytest


from sqlalchemy.orm import sessionmaker

from sqlalchemy.schema import CreateSchema, DropSchema

from app.db import create_db_engine


from app.models.chat_job import ChatJob, ChatQueueMember, ConversationHold

from app.models.conversation import Conversation, Message

from app.models.quota import ChatQuota, QuotaReservation

from app.models.user import User


from db_guard import guarded_live_url


@pytest.fixture
def committed_sessions():
    engine = create_db_engine(guarded_live_url())
    schema = f"chat_api_test_{uuid4().hex}"
    scoped = engine.execution_options(schema_translate_map={None: schema})
    models = (User, Conversation, Message, ChatQuota, QuotaReservation, ChatQueueMember, ChatJob, ConversationHold)
    created = False
    try:
        with engine.begin() as connection:
            connection.execute(CreateSchema(schema))
        created = True
        User.metadata.create_all(scoped, tables=[model.__table__ for model in models])
        yield sessionmaker(bind=scoped, autoflush=False, expire_on_commit=False)
    finally:
        try:
            if created:
                with engine.begin() as connection:
                    connection.execute(DropSchema(schema, cascade=True))
        finally:
            engine.dispose()
