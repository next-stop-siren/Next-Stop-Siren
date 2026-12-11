"""Credential lookup semantics against the guarded test PostgreSQL database."""

from uuid import uuid4
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select

from app.main import create_app
from app.models.user import User
from login_api_helpers import HEADERS, PATH
from signup_helpers import seed_legacy_users
from app.schemas.auth import LoginRequest
from app.security.passwords import hash_password
from app.services.login import (
    InvalidCredentials,
    LoginUnavailable,
    authenticate_local_user,
)

pytestmark = pytest.mark.db


@pytest.fixture(scope="module")
def password_hash() -> str:
    return hash_password("fixture-only-password")


def test_case_insensitive_local_lookup_preserves_legacy_separate_google_user(
    orm_test_session, password_hash: str
) -> None:
    email = f"login-{uuid4().hex}@example.test"
    local = User(email=email, password_hash=password_hash)
    google = User(email=email, password_hash=None)
    seed_legacy_users(orm_test_session, google, local)

    body = LoginRequest(email=f" {email.upper()} ", password="fixture-only-password")
    result = authenticate_local_user(body, orm_test_session)

    assert result.id == local.id
    assert result.id != google.id
    assert result.password_hash == password_hash
    assert google.password_hash is None
    assert not orm_test_session.new and not orm_test_session.dirty and not orm_test_session.deleted


@pytest.mark.parametrize("account_kind", ["missing", "google", "local"])
def test_missing_google_only_and_wrong_password_all_fail(
    orm_test_session, password_hash: str, account_kind: str
) -> None:
    email = f"login-{uuid4().hex}@example.test"
    if account_kind != "missing":
        orm_test_session.add(User(email=email, password_hash=password_hash if account_kind == "local" else None))
        orm_test_session.flush()
    body = LoginRequest(email=email, password="fixture-only-wrong-password")
    with pytest.raises(InvalidCredentials, match="로그인 정보를 확인해 주세요."):
        authenticate_local_user(body, orm_test_session)
    assert not orm_test_session.new and not orm_test_session.dirty and not orm_test_session.deleted


def test_corrupt_database_hash_is_an_internal_failure(orm_test_session) -> None:
    email = f"login-{uuid4().hex}@example.test"
    orm_test_session.add(User(email=email, password_hash="fixture-corrupt-hash"))
    orm_test_session.flush()
    body = LoginRequest(email=email, password="fixture-only-password")
    with pytest.raises(LoginUnavailable):
        authenticate_local_user(body, orm_test_session)


@pytest.fixture
def login_db_app(committed_signup_sessions, auth_settings):
    with patch("app.db._session_factory", committed_signup_sessions):
        yield create_app(auth_settings)


def test_database_email_comparison_also_controls_failure_limit(
    committed_signup_sessions, login_db_app, password_hash: str
) -> None:
    email = f"İΣ-login-{uuid4().hex}@Example.TEST"
    with committed_signup_sessions() as session:
        session.add(User(email=email, password_hash=password_hash))
        session.commit()
        compared_email = session.scalar(select(func.lower(User.email)).where(User.email == email))
    assert compared_email
    with (
        TestClient(login_db_app, client=("192.0.2.1", 123)) as first,
        TestClient(login_db_app, client=("192.0.2.2", 123)) as second,
    ):
        for spelling in (email, compared_email, email, compared_email, email):
            body = {"email": f" {spelling} ", "password": "fixture-only-wrong-password"}
            assert first.post(PATH, json=body, headers=HEADERS).status_code == 401
        correct = {"email": compared_email, "password": "fixture-only-password"}
        assert second.post(PATH, json=correct, headers=HEADERS).status_code == 429


def test_successful_login_resets_email_failures_in_database_flow(
    committed_signup_sessions, login_db_app, password_hash: str
) -> None:
    email = f"login-{uuid4().hex}@example.test"
    with committed_signup_sessions() as session:
        user = User(email=email, password_hash=password_hash)
        session.add(user)
        session.flush()
        user_id = str(user.id)
        session.commit()
    wrong = {"email": email, "password": "fixture-only-wrong-password"}
    correct = {"email": email, "password": "fixture-only-password"}
    with TestClient(login_db_app, client=("192.0.2.1", 123)) as client:
        for _ in range(4):
            assert client.post(PATH, json=wrong, headers=HEADERS).status_code == 401
        response = client.post(PATH, json=correct, headers=HEADERS)
        assert response.status_code == 200 and response.json()["user"]["id"] == user_id
        for _ in range(5):
            assert client.post(PATH, json=wrong, headers=HEADERS).status_code == 401
        assert client.post(PATH, json=correct, headers=HEADERS).status_code == 429
