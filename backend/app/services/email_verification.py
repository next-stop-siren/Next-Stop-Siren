"""Single-use emailed proof. No password/account exists until proof and final signup commit."""

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from app.email_schema import require_email_guard
from app.integrations.signup_mail import MailUnavailable, SmtpSettings, send_verification
from app.models.email_verification import EmailClaim, EmailVerification
from app.repositories.users import local_email_key
from app.security.registration_limits import RegistrationRateLimited


class VerificationInvalid(Exception):
    pass


def request_verification(email: str, session: Session, smtp: SmtpSettings) -> None:
    require_email_guard(session)
    now = datetime.now(timezone.utc)
    stale = (
        select(EmailVerification.email_key)
        .where(
            EmailVerification.expires_at <= now,
            EmailVerification.window_started <= now - timedelta(hours=1),
            EmailVerification.sent_at <= now - timedelta(hours=1),
        )
        .limit(200)
        .with_for_update(skip_locked=True)
    )
    session.execute(delete(EmailVerification).where(EmailVerification.email_key.in_(stale)))
    key = local_email_key(session, email)
    session.execute(
        insert(EmailVerification)
        .values(
            email_key=key,
            token_digest=None,
            expires_at=now,
            sent_at=now - timedelta(hours=1),
            window_started=now,
            sends=0,
            attempts=0,
        )
        .on_conflict_do_nothing()
    )
    row = session.scalar(
        select(EmailVerification)
        .where(EmailVerification.email_key == key)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert row is not None
    if row.window_started + timedelta(hours=1) <= now:
        row.window_started, row.sends = now, 0
    wait = max(
        (row.sent_at + timedelta(seconds=60) - now).total_seconds(),
        (row.window_started + timedelta(hours=1) - now).total_seconds() if row.sends >= 5 else 0,
    )
    if wait > 0:
        session.rollback()
        raise RegistrationRateLimited(max(1, int(wait) + 1))
    row.sends += 1
    row.sent_at = now
    # Existing identities get the same HTTP response but no new proof or account.
    if session.get(EmailClaim, key) is not None:
        session.commit()
        return
    token = secrets.token_urlsafe(32)
    try:
        send_verification(smtp, email, token)
    except MailUnavailable:
        session.commit()  # Retain resend limits; previous successfully delivered proof remains usable.
        raise
    row.token_digest = hashlib.sha256(token.encode("ascii", errors="replace")).hexdigest()
    row.expires_at, row.attempts = now + timedelta(minutes=10), 0
    session.commit()


def consume_verification(email: str, token: str, session: Session) -> datetime:
    require_email_guard(session)
    key = local_email_key(session, email)
    row = session.scalar(
        select(EmailVerification)
        .where(EmailVerification.email_key == key)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise VerificationInvalid
    valid = (
        row.token_digest is not None
        and row.expires_at > datetime.now(timezone.utc)
        and row.attempts < 5
        and hmac.compare_digest(row.token_digest, hashlib.sha256(token.encode("ascii", errors="replace")).hexdigest())
    )
    if not valid:
        row.attempts = min(5, row.attempts + 1)
        if row.attempts >= 5:
            row.token_digest = None
        # Persist failed attempts, never a supplied password/account.
        session.commit()
        raise VerificationInvalid
    row.token_digest = None  # Consumed atomically with user/session creation, rollback restores proof on DB failure.
    return row.sent_at
