"""Ownership, migration and concurrency in dedicated test schemas; never external email."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import os
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema
from fastapi.testclient import TestClient

from app.db import create_db_engine
from app.db_init import initialize_with_engine
from app.email_schema import migrate_email_guard
from app.integrations.signup_mail import MailUnavailable, SmtpSettings
from app.models.auth_identity import AuthIdentity
from app.models.conversation import Conversation, Message
from app.models.email_verification import EmailClaim, EmailVerification
from app.models.refresh_session import RefreshSession
from app.models.user import User
from app.schemas.auth import RegisterRequest, LoginRequest
from app.security.google_identity import VerifiedGoogleIdentity
from app.security.passwords import verify_password
from app.services.email_verification import VerificationInvalid, request_verification
from app.services.google_accounts import GoogleAccountUnavailable, get_or_create_google_user
from app.services.registration import LocalEmailExists, RegistrationUnavailable, register_local_user
from app.services.login import create_login_session
from app.api.auth import registration_session
from app.main import create_app

pytestmark = pytest.mark.db
SMTP = SmtpSettings("127.0.0.1", 1025, "sender@example.test", "local", "", "")
EMAIL = "owner@example.test"
PASSWORD = "owners-new-password"
IDENTITY = VerifiedGoogleIdentity(issuer="https://accounts.google.com", subject="synthetic-subject", email=EMAIL)


@pytest.fixture
def ownership_sessions():
    # New suite can use a task-owned disposable DB; exact target prevents accidental production access.
    url = os.environ.get("EMAIL_OWNERSHIP_TEST_URL")
    expected = "postgresql://obs064_test:synthetic-fixture-password@127.0.0.1:55439/obs064_test"
    if url is None:
        from db_guard import guarded_live_url

        url = guarded_live_url()
    elif url != expected:
        raise ValueError("Only the dedicated synthetic ownership test target is supported")
    engine = create_db_engine(url)
    schema = "ownership_test_" + uuid4().hex
    scoped = engine.execution_options(schema_translate_map={None: schema})
    with engine.begin() as c:
        c.execute(CreateSchema(schema))
    try:
        initialize_with_engine(scoped)
        yield sessionmaker(scoped, autoflush=False, expire_on_commit=False)
    finally:
        with engine.begin() as c:
            c.execute(DropSchema(schema, cascade=True))
        engine.dispose()


def proof(sessions, email=EMAIL):
    with sessions() as s, patch("app.services.email_verification.send_verification") as send:
        request_verification(email, s, SMTP)
        assert s.scalar(select(func.count()).select_from(User)) == 0
        assert s.scalar(select(func.count()).select_from(RefreshSession)) == 0
        return send.call_args.args[2]


def finish(sessions, settings, token, email=EMAIL, password=PASSWORD):
    with sessions() as s:
        return register_local_user(
            RegisterRequest(email=email, password=password, verification_token=token), s, settings
        )


def test_proof_required_and_only_owner_supplied_password_is_activated(ownership_sessions, auth_settings):
    with pytest.raises(VerificationInvalid):
        finish(ownership_sessions, auth_settings, "", password="attackers-password")
    token = proof(ownership_sessions)
    result = finish(ownership_sessions, auth_settings, token)
    with ownership_sessions() as s:
        user = s.get(User, int(result.user.id))
        assert verify_password(PASSWORD, user.password_hash)
        assert not verify_password("attackers-password", user.password_hash)
        assert s.get(EmailVerification, EMAIL).token_digest is None
    with pytest.raises(VerificationInvalid):
        finish(ownership_sessions, auth_settings, token)


def test_resend_rate_expiry_attempts_and_delivery_failure(ownership_sessions, auth_settings):
    from app.security.registration_limits import RegistrationRateLimited

    token = proof(ownership_sessions)
    with ownership_sessions() as s:
        with pytest.raises(RegistrationRateLimited):
            request_verification(EMAIL, s, SMTP)
        row = s.get(EmailVerification, EMAIL)
        row.sent_at -= timedelta(seconds=61)
        s.commit()
        with patch("app.services.email_verification.send_verification", side_effect=MailUnavailable):
            with pytest.raises(MailUnavailable):
                request_verification(EMAIL, s, SMTP)
        assert s.get(EmailVerification, EMAIL).sends == 2
    # Previously delivered token survives a failed resend.
    finish(ownership_sessions, auth_settings, token)


def test_successful_resend_invalidates_old_and_wrong_attempts_lock_latest(ownership_sessions, auth_settings):
    old = proof(ownership_sessions)
    with ownership_sessions() as s:
        s.get(EmailVerification, EMAIL).sent_at -= timedelta(seconds=61)
        s.commit()
    new = proof(ownership_sessions)
    assert new != old
    for _ in range(5):
        with pytest.raises(VerificationInvalid):
            finish(ownership_sessions, auth_settings, old)
    with pytest.raises(VerificationInvalid):
        finish(ownership_sessions, auth_settings, new)
    with ownership_sessions() as s:
        assert s.get(EmailVerification, EMAIL).attempts == 5
        assert s.scalar(select(func.count()).select_from(User)) == 0


def test_expired_token_and_wrong_email_do_not_create_accounts(ownership_sessions, auth_settings):
    token = proof(ownership_sessions)
    with ownership_sessions() as s:
        s.get(EmailVerification, EMAIL).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        s.commit()
    for email in [EMAIL, "other@example.test"]:
        with pytest.raises(VerificationInvalid):
            finish(ownership_sessions, auth_settings, token, email)


def test_two_consumers_only_one_creates_account_and_session(ownership_sessions, auth_settings):
    token = proof(ownership_sessions)
    barrier = Barrier(2)

    def run():
        barrier.wait(timeout=10)
        try:
            finish(ownership_sessions, auth_settings, token)
            return "created"
        except VerificationInvalid:
            return "rejected"

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(lambda _: run(), range(2))) == ["created", "rejected"]
    with ownership_sessions() as s:
        assert s.scalar(select(func.count()).select_from(User)) == 1
        assert s.scalar(select(func.count()).select_from(RefreshSession)) == 1


def test_local_google_same_email_race_never_links_or_duplicates(ownership_sessions, auth_settings):
    token = proof(ownership_sessions)
    barrier = Barrier(2)

    def local():
        barrier.wait(timeout=10)
        try:
            finish(ownership_sessions, auth_settings, token)
            return True
        except LocalEmailExists:
            return False

    def google():
        barrier.wait(timeout=10)
        with ownership_sessions() as s:
            try:
                get_or_create_google_user(IDENTITY, s)
                s.commit()
                return True
            except GoogleAccountUnavailable:
                s.rollback()
                return False

    with ThreadPoolExecutor(2) as pool:
        a, b = pool.submit(local), pool.submit(google)
        assert sum([a.result(timeout=20), b.result(timeout=20)]) == 1
    with ownership_sessions() as s:
        assert s.scalar(select(func.count()).select_from(User)) == 1
        user = s.scalar(select(User))
        identities = s.scalar(select(func.count()).select_from(AuthIdentity))
        assert identities == (0 if user.password_hash else 1)


def test_two_google_subjects_same_email_fail_and_existing_subject_survives(ownership_sessions):
    with ownership_sessions() as s:
        first = get_or_create_google_user(IDENTITY, s)
        user_id = first.user.id
        s.commit()
        with pytest.raises(GoogleAccountUnavailable):
            get_or_create_google_user(replace(IDENTITY, subject="other-subject"), s)
        s.rollback()
        existing = get_or_create_google_user(replace(IDENTITY, email="new-email@example.test"), s)
        assert existing.user.id == user_id and not existing.created


def test_migration_preserves_duplicate_legacy_accounts_and_blocks_new_users(ownership_sessions, auth_settings):
    from app.security.passwords import hash_password
    from app.repositories.auth_identities import add_google_identity

    with ownership_sessions() as s:
        schema = s.connection().schema_for_object(User.__table__)
        s.execute(text(f'DROP TRIGGER users_email_guard ON "{schema}".users'))
        local = User(email=EMAIL.upper(), password_hash=hash_password(PASSWORD))
        google = User(email=EMAIL, password_hash=None)
        s.add_all([local, google])
        s.flush()
        add_google_identity(s, google.id, IDENTITY.issuer, IDENTITY.subject)
        conversations = [Conversation(user_id=local.id), Conversation(user_id=google.id)]
        s.add_all(conversations)
        s.flush()
        for index, conversation in enumerate(conversations):
            s.add(
                Message(
                    conversation_id=conversation.id,
                    role="user",
                    status="completed",
                    content="synthetic retained history",
                    request_key=f"legacy-{index}",
                    completed_at=datetime.now(timezone.utc),
                )
            )
        s.commit()
        history = list(
            s.execute(
                select(Conversation.id, Conversation.user_id, Message.id, Message.content).join(
                    Message, Message.conversation_id == Conversation.id
                )
            )
        )
        # Missing trigger fails closed for new signup, without disabling legacy login.
        with pytest.raises(RegistrationUnavailable):
            register_local_user(RegisterRequest(email="new@example.test", password=PASSWORD), s, auth_settings)
        migrate_email_guard(s.connection())
        s.commit()
        assert s.scalar(select(func.count()).select_from(User)) == 2
        assert s.scalar(select(func.count()).select_from(EmailClaim)) == 1
        assert (
            list(
                s.execute(
                    select(Conversation.id, Conversation.user_id, Message.id, Message.content).join(
                        Message, Message.conversation_id == Conversation.id
                    )
                )
            )
            == history
        )
        migrate_email_guard(s.connection())  # Repeated migration is additive and preserves identity/history.
        s.commit()
        assert s.scalar(select(func.count()).select_from(Message)) == 2
        login = create_login_session(LoginRequest(email=EMAIL, password=PASSWORD), s, auth_settings)
        assert int(login.user.id) == local.id
        assert get_or_create_google_user(IDENTITY, s).user.id == google.id
        s.commit()
        with pytest.raises(GoogleAccountUnavailable):
            get_or_create_google_user(replace(IDENTITY, subject="new-subject"), s)
        s.rollback()
        with patch("app.services.email_verification.send_verification") as send:
            request_verification(EMAIL, s, SMTP)
            send.assert_not_called()


def test_email_http_is_origin_protected_and_creates_no_session(ownership_sessions, auth_settings, monkeypatch):
    app = create_app(auth_settings)

    def db():
        with ownership_sessions() as s:
            yield s

    app.dependency_overrides[registration_session] = db
    for k, v in {
        "SIGNUP_SMTP_HOST": "127.0.0.1",
        "SIGNUP_SMTP_PORT": "1025",
        "SIGNUP_SMTP_MODE": "local",
        "SIGNUP_SMTP_FROM": "sender@example.test",
        "SIGNUP_SMTP_USERNAME": "",
        "SIGNUP_SMTP_PASSWORD": "",
    }.items():
        monkeypatch.setenv(k, v)
    with TestClient(app) as client, patch("app.services.email_verification.send_verification") as send:
        body = {"email": EMAIL}
        assert client.post("/api/auth/register/email", json=body).status_code == 403
        response = client.post("/api/auth/register/email", json=body, headers={"Origin": "http://127.0.0.1:5173"})
        assert response.status_code == 202 and "set-cookie" not in response.headers
        token = send.call_args.args[2]
        assert token not in response.text
        final = client.post(
            "/api/auth/register",
            json={**body, "password": PASSWORD, "verification_token": token},
            headers={"Origin": "http://127.0.0.1:5173"},
        )
        assert final.status_code == 201


def test_pruning_respects_live_rate_window_and_owner_can_resend_after_attempt_lock(ownership_sessions, auth_settings):
    proof(ownership_sessions)
    for _ in range(5):
        with pytest.raises(VerificationInvalid):
            finish(ownership_sessions, auth_settings, "bad-proof")
    with ownership_sessions() as s:
        row = s.get(EmailVerification, EMAIL)
        row.sent_at -= timedelta(seconds=61)
        s.commit()
    latest = proof(ownership_sessions)
    finish(ownership_sessions, auth_settings, latest)
    with ownership_sessions() as s:
        now = datetime.now(timezone.utc)
        for key, age in [("stale@example.test", 61), ("limited@example.test", 50)]:
            s.add(
                EmailVerification(
                    email_key=key,
                    token_digest=None,
                    expires_at=now - timedelta(minutes=20),
                    sent_at=now - timedelta(minutes=age),
                    window_started=now - timedelta(minutes=age),
                    sends=5,
                    attempts=5,
                )
            )
        s.commit()
        with patch("app.services.email_verification.send_verification"):
            request_verification("another@example.test", s, SMTP)
        assert s.get(EmailVerification, "stale@example.test") is None
        assert s.get(EmailVerification, "limited@example.test") is not None


def test_ambiguous_legacy_local_email_fails_closed_without_merging(ownership_sessions, auth_settings):
    from app.security.passwords import hash_password
    from app.services.login import InvalidCredentials

    with ownership_sessions() as s:
        schema = s.connection().schema_for_object(User.__table__)
        s.execute(text(f'DROP TRIGGER users_email_guard ON "{schema}".users'))
        s.execute(text(f'DROP INDEX "{schema}".users_local_email_uq'))
        s.add_all(
            [
                User(email=EMAIL, password_hash=hash_password(PASSWORD)),
                User(email=EMAIL.upper(), password_hash=hash_password("second-legacy-password")),
            ]
        )
        s.commit()
        migrate_email_guard(s.connection())
        s.commit()
        with pytest.raises(InvalidCredentials):
            create_login_session(LoginRequest(email=EMAIL, password=PASSWORD), s, auth_settings)
        s.rollback()
        assert s.scalar(select(func.count()).select_from(User)) == 2
        assert s.scalar(select(func.count()).select_from(RefreshSession)) == 0


def test_concurrent_mail_requests_share_db_resend_limit(ownership_sessions):
    from app.security.registration_limits import RegistrationRateLimited

    barrier = Barrier(2)

    def send():
        barrier.wait(timeout=10)
        with ownership_sessions() as s:
            try:
                request_verification(EMAIL, s, SMTP)
                return "sent"
            except RegistrationRateLimited:
                return "limited"

    with patch("app.services.email_verification.send_verification") as delivered, ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(lambda _: send(), range(2))) == ["limited", "sent"]
        assert delivered.call_count == 1
    with ownership_sessions() as s:
        assert s.get(EmailVerification, EMAIL).sends == 1


def test_reused_session_refreshes_cached_proof_before_consuming(ownership_sessions, auth_settings):
    token = proof(ownership_sessions)
    with ownership_sessions() as stale:
        cached = stale.get(EmailVerification, EMAIL)
        stale.commit()
        finish(ownership_sessions, auth_settings, token)
        assert cached.token_digest is not None  # A long-lived identity map still holds the old value.
        with pytest.raises(VerificationInvalid):
            register_local_user(
                RegisterRequest(email=EMAIL, password=PASSWORD, verification_token=token), stale, auth_settings
            )
