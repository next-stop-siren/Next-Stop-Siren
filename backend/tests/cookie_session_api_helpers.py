"""Shared cookie session api helpers; no test-module dependencies."""

from datetime import datetime, timedelta, timezone

from types import SimpleNamespace

from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

import pytest

from sqlalchemy.orm import Session


from app.main import create_app


from app.security.session_values import create_csrf_token

from app.security.tokens import issue_access_token, issue_refresh_token

from cookie_session_helpers import seed_auth_cookies

from app.services.refresh import (
    RefreshResult,
)


MODULE = "app.api.cookie_sessions"


ORIGIN = "http://127.0.0.1:5173"


@pytest.fixture
def api(auth_settings):
    original = issue_refresh_token(101, auth_settings, now=datetime.now(timezone.utc) - timedelta(days=7))
    result = RefreshResult(
        access=issue_access_token(101, auth_settings),
        refresh=issue_refresh_token(101, auth_settings, absolute_expires_at=original.expires_at),
    )
    session = Mock(spec=Session)
    opened = Mock()
    csrf = create_csrf_token(original.jti, auth_settings)

    def sessions():
        opened()
        yield session

    with (
        patch(f"{MODULE}.registration_session", side_effect=sessions),
        patch(f"{MODULE}.read_csrf_token", return_value=csrf) as read,
        patch(f"{MODULE}.rotate_refresh_session", return_value=result) as rotate,
        patch(f"{MODULE}.logout_refresh_session") as logout,
        patch(f"{MODULE}.cancel_refresh_rotation") as cancel,
        TestClient(create_app(auth_settings), base_url="http://127.0.0.1:8000") as client,
    ):
        seed_auth_cookies(client, original, auth_settings)
        yield SimpleNamespace(
            client=client,
            original=original,
            result=result,
            session=session,
            opened=opened,
            read=read,
            rotate=rotate,
            logout=logout,
            cancel=cancel,
            settings=auth_settings,
            headers={"Origin": ORIGIN, "X-CSRF-Token": csrf},
        )
