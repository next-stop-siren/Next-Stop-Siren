"""Shared refresh helpers; no test-module dependencies."""

from datetime import datetime, timedelta, timezone


import pytest


from app.models.refresh_session import RefreshSession

from app.security.session_values import create_refresh_digest

from app.security.tokens import issue_refresh_token


from app.services.refresh_sessions import LockedRefreshLineage


@pytest.fixture
def rotation(auth_settings):
    issued = issue_refresh_token(101, auth_settings, now=datetime.now(timezone.utc) - timedelta(days=7))
    row = RefreshSession(
        id=1,
        user_id=101,
        token_digest=create_refresh_digest(issued.token, auth_settings),
        issued_at=issued.issued_at,
        expires_at=issued.expires_at,
        revoked_at=None,
        rotated_from_id=None,
    )
    return issued, LockedRefreshLineage(current=row, sessions=(row,))
