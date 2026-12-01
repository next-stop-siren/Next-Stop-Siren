"""Shared login api helpers; no test-module dependencies."""

from datetime import datetime, timezone


from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

import pytest


from sqlalchemy.orm import Session

from app.api.auth import login_session


from app.main import create_app

from app.models.user import User

from app.security.login_limits import LoginFailureLimiter


PATH = "/api/auth/login"


BODY = {"email": "fixture@example.test", "password": "fixture-only-password"}


ORIGIN = "http://127.0.0.1:5173"


HEADERS = {"Origin": ORIGIN}


@pytest.fixture
def login_client(auth_settings):
    app = create_app(auth_settings)
    clock = [0.0]
    app.state.login_failure_limiter = LoginFailureLimiter(clock=lambda: clock[0])
    session = Mock(spec=Session)
    app.dependency_overrides[login_session] = lambda: session
    user = User(
        id=9007199254740993, email=BODY["email"], password_hash="private-hash", created_at=datetime.now(timezone.utc)
    )
    with (
        patch("app.services.login.local_email_key", side_effect=lambda session, email: email.lower()),
        patch("app.services.login.authenticate_local_user", return_value=user) as authenticate,
        patch("app.services.login.find_user_for_update", return_value=user),
        patch("app.services.login.add_initial_refresh_session") as insert,
        TestClient(app, base_url="http://127.0.0.1:8000", client=("192.0.2.1", 123)) as client,
    ):
        yield client, session, authenticate, insert, user, clock
