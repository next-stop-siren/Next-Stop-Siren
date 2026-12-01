"""Shared refresh db helpers; no test-module dependencies."""

from datetime import datetime, timedelta, timezone


from uuid import uuid4

import pytest

from sqlalchemy import select


from app.models.refresh_session import RefreshSession

from app.repositories.refresh_sessions import add_initial_refresh_session

from app.repositories.users import add_google_user, add_local_user

from app.security.session_values import create_refresh_digest

from app.security.tokens import issue_refresh_token


@pytest.fixture(params=["local", "google"])
def stored(committed_signup_sessions, auth_settings, request):
    factory = committed_signup_sessions
    with factory() as session:
        email = f"rotation-{uuid4().hex}@example.test"
        user = (
            add_local_user(session, email, "fixture-hash")
            if request.param == "local"
            else add_google_user(session, email)
        )
        other = add_local_user(session, f"other-{uuid4().hex}@example.test", "fixture-hash")
        issued_at = datetime.now(timezone.utc) - timedelta(days=7)
        refresh = issue_refresh_token(user.id, auth_settings, now=issued_at)
        initial = add_initial_refresh_session(
            session, user.id, create_refresh_digest(refresh.token, auth_settings), refresh.issued_at, refresh.expires_at
        )
        others = []
        for user_id in (user.id, other.id):
            token = issue_refresh_token(user_id, auth_settings)
            others.append(
                add_initial_refresh_session(
                    session,
                    user_id,
                    create_refresh_digest(token.token, auth_settings),
                    token.issued_at,
                    token.expires_at,
                )
            )
        session.commit()
        yield factory, user.id, refresh, initial.id, tuple(row.id for row in others)


def snapshot(stored):
    factory = stored[0]
    with factory() as session:
        return tuple(
            (row.id, row.user_id, row.token_digest, row.rotated_from_id, row.issued_at, row.expires_at, row.revoked_at)
            for row in session.scalars(select(RefreshSession).order_by(RefreshSession.id))
        )
