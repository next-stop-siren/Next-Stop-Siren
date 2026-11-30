"""Verified synthetic signup setup for storage/session regression tests.

Only new ownership tests exercise mail transport/proof rejection; these helpers issue
an explicit test proof, then run the unchanged real final-registration service.
"""

from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from sqlalchemy.dialects.postgresql import insert
from app.models.email_verification import EmailVerification
from app.repositories.users import local_email_key
from app.services.registration import register_local_user


def verified_body(session, body):
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    values = dict(
        email_key=local_email_key(session, body["email"]),
        token_digest=hashlib.sha256(token.encode()).hexdigest(),
        expires_at=now + timedelta(minutes=10),
        sent_at=now,
        window_started=now,
        sends=1,
        attempts=0,
    )
    session.execute(
        insert(EmailVerification).values(**values).on_conflict_do_update(index_elements=["email_key"], set_=values)
    )
    return {**body, "verification_token": token}


def register_verified_user(request, session, settings):
    request = type(request).model_validate(verified_body(session, request.model_dump()))
    return register_local_user(request, session, settings)


def post_verified(client, body, *, headers):
    """Synthetic mailbox proof for a real HTTP registration in an already-owned test DB."""
    from app.db import get_session_factory

    with get_session_factory()() as session:
        verified = verified_body(session, body)
        session.commit()
    return client.post("/api/auth/register", json=verified, headers=headers)
