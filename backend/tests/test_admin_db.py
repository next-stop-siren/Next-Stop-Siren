"""Real additive schema and normal-email-signup/ID-maintenance lifecycle; synthetic DB only."""

import secrets
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

from app.admin import AdminSchemaRequired, admin_schema_ready, is_admin, main, migrate_admin_flag, set_admin
from app.db import create_db_engine
from app.db_init import initialize_with_engine
from app.main import create_app
from app.models.user import User
from app.readiness import Readiness
from app.schemas.auth import RegisterRequest
from db_guard import guarded_live_url

pytestmark = pytest.mark.db


@pytest.fixture
def admin_db():
    engine = create_db_engine(guarded_live_url())
    schema = "admin_flag_test_" + uuid4().hex
    scoped = engine.execution_options(schema_translate_map={None: schema})
    with engine.begin() as connection:
        connection.execute(CreateSchema(schema))
    try:
        yield scoped, schema
    finally:
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        engine.dispose()


def test_empty_initialize_defaults_false_and_repeat_preserves_grant(admin_db):
    engine, schema = admin_db
    initialize_with_engine(engine)
    with engine.begin() as connection:
        connection.execute(
            text(f'INSERT INTO "{schema}".users(email) VALUES (:email)'), {"email": "google@example.test"}
        )
    with Session(engine) as session:
        user = session.scalar(select(User))
        assert user.is_admin is False
        user_id = user.id
        assert not is_admin(session, user_id)
        assert set_admin(session, user_id, True)
        session.commit()
    initialize_with_engine(engine)
    with Session(engine) as session:
        assert is_admin(session, user_id)
        assert not is_admin(session, user_id + 100)
        assert session.scalar(select(User.email)) == "google@example.test"


def test_legacy_missing_flag_is_additive_and_keeps_same_email_accounts(admin_db):
    engine, schema = admin_db
    with engine.begin() as connection:
        connection.execute(
            text(f'''CREATE TABLE "{schema}".users (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, email text NOT NULL,
            password_hash text, created_at timestamptz NOT NULL DEFAULT now())''')
        )
        connection.execute(
            text(f'''INSERT INTO "{schema}".users(email,password_hash)
            VALUES ('legacy@example.test','existing-hash'),('LEGACY@example.test',NULL)''')
        )
        before = connection.execute(text(f'SELECT * FROM "{schema}".users ORDER BY id')).all()
    initialize_with_engine(engine)
    with engine.begin() as connection:
        assert admin_schema_ready(connection)
        assert (
            connection.execute(
                text(f'SELECT id,email,password_hash,created_at FROM "{schema}".users ORDER BY id')
            ).all()
            == before
        )
        assert connection.execute(text(f'SELECT is_admin FROM "{schema}".users')).all() == [(False,), (False,)]
        assert connection.scalar(text(f'SELECT count(*) FROM "{schema}".email_claims')) == 1
    initialize_with_engine(engine)
    with engine.begin() as connection:
        assert connection.scalar(text(f'SELECT count(*) FROM "{schema}".users')) == 2


@pytest.mark.parametrize("definition", ["text NOT NULL DEFAULT 'false'", "boolean", "boolean NOT NULL DEFAULT true"])
def test_incompatible_existing_flag_fails_closed_without_rewriting_data(admin_db, definition):
    engine, schema = admin_db
    initialize_with_engine(engine)
    with engine.begin() as connection:
        connection.execute(text(f'ALTER TABLE "{schema}".users DROP COLUMN is_admin'))
        connection.execute(text(f'ALTER TABLE "{schema}".users ADD COLUMN is_admin {definition}'))
    with engine.begin() as connection:
        assert not admin_schema_ready(connection)
        with pytest.raises(AdminSchemaRequired):
            migrate_admin_flag(connection)
    with Session(engine) as session, pytest.raises(AdminSchemaRequired):
        is_admin(session, 1)
    with engine.begin() as connection:
        assert len(inspect(connection).get_columns("users", schema=schema)) == 5


def test_normal_proof_signup_login_then_explicit_id_grant_revoke(admin_db, auth_settings, monkeypatch, capsys):
    engine, _ = admin_db
    initialize_with_engine(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    # No universal account/password: each disposable exercise owns a new unique identity and password.
    email = uuid4().hex + "@example.test"
    password = secrets.token_urlsafe(32)
    credentials = {"email": email, "password": password}
    origin = {"Origin": "http://127.0.0.1:5173"}
    for key, value in {
        "SIGNUP_SMTP_HOST": "127.0.0.1",
        "SIGNUP_SMTP_PORT": "1025",
        "SIGNUP_SMTP_MODE": "local",
        "SIGNUP_SMTP_FROM": "sender@example.test",
    }.items():
        monkeypatch.setenv(key, value)
    app = create_app(auth_settings)
    app.state.readiness_check = Mock(return_value=Readiness("ok", "ok", "ok", "disabled"))
    with (
        patch("app.db._session_factory", sessions),
        patch("app.services.email_verification.send_verification") as mail,
        TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 12345)) as client,
    ):
        assert client.post("/api/auth/register/email", headers=origin, json={"email": email}).status_code == 202
        token = mail.call_args.args[2]
        for field in ("is_admin", "role", "admin"):
            rejected = client.post(
                "/api/auth/register", headers=origin, json={**credentials, "verification_token": token, field: True}
            )
            assert rejected.status_code == 422
            assert rejected.json()["error"]["code"] == "validation_error"
            with pytest.raises(ValidationError) as invalid:
                RegisterRequest.model_validate({**credentials, "verification_token": token, field: True})
            assert any(
                error["loc"] == (field,) and error["type"] == "extra_forbidden" for error in invalid.value.errors()
            )
        # Successful use of this same token proves rejected fields did not consume the proof.
        registered = client.post(
            "/api/auth/register", headers=origin, json={**credentials, "verification_token": token}
        )
        assert registered.status_code == 201
        user_id = int(registered.json()["user"]["id"])
        assert "is_admin" not in registered.json()["user"]
        logged_in = client.post("/api/auth/login", headers=origin, json=credentials)
        assert logged_in.status_code == 200
        headers = {"Authorization": "Bearer " + logged_in.json()["access_token"], "X-Operator": "true"}
        monkeypatch.setenv("OPS_OPERATOR_IDS", str(user_id))
        assert client.get("/api/operator/status?is_admin=true", headers=headers).status_code == 403
        assert main_for_engine(engine, ["--user-id", str(user_id)]) == 0
        for _ in range(2):
            assert main_for_engine(engine, ["--user-id", str(user_id), "--grant"]) == 0
            assert client.get("/api/operator/status", headers=headers).status_code == 200
        initialize_with_engine(engine)
        assert client.get("/api/operator/status", headers=headers).status_code == 200
        for _ in range(2):
            assert main_for_engine(engine, ["--user-id", str(user_id), "--revoke"]) == 0
            assert client.get("/api/operator/status", headers=headers).status_code == 403
        assert main_for_engine(engine, ["--user-id", str(user_id + 100), "--grant"]) == 2
        with sessions() as session:
            users = list(session.scalars(select(User)))
            assert len(users) == 1 and users[0].is_admin is False
            from app.security.passwords import verify_password

            assert verify_password(password, users[0].password_hash)
        assert client.get("/api/me", headers=headers).status_code == 200
    output = capsys.readouterr()
    assert (
        email not in output.out + output.err
        and password not in output.out + output.err
        and token not in output.out + output.err
    )


def main_for_engine(engine, args):
    with (
        patch("app.db.create_db_engine", return_value=engine),
        patch("app.db.database_url", return_value="synthetic-fixture-target"),
    ):
        return main(args)


def test_real_readiness_requires_role_column_and_recovers_after_additive_init(admin_db, monkeypatch):
    import psycopg
    from app import readiness

    engine, schema = admin_db
    initialize_with_engine(engine)
    monkeypatch.setenv("DATABASE_URL", guarded_live_url())
    connect = psycopg.connect

    def scoped_connect(url, **kwargs):
        # Only readiness's already-read-only connection gets the owned schema search path.
        if "default_transaction_read_only=on" in kwargs.get("options", ""):
            kwargs["options"] += " -c search_path=" + schema
        return connect(url, **kwargs)

    monkeypatch.setattr("app.readiness.psycopg.connect", scoped_connect)
    assert readiness.check_database() == ("ok", "ok", (), None)
    with engine.begin() as connection:
        connection.execute(text(f'ALTER TABLE "{schema}".users DROP COLUMN is_admin'))
    assert readiness.check_database() == ("ok", "missing_columns", ("users.is_admin",), None)
    initialize_with_engine(engine)
    assert readiness.check_database() == ("ok", "ok", (), None)


def test_cli_commit_failure_rolls_back_flag_and_does_not_echo_internal_values(admin_db, capsys):
    from sqlalchemy import event

    engine, _ = admin_db
    initialize_with_engine(engine)
    with Session(engine) as session:
        user = User(email="commit-failure@example.test", password_hash="synthetic-hash")
        session.add(user)
        session.commit()
        user_id = user.id

    class FailingSession(Session):
        pass

    def fail(_session):
        raise RuntimeError("SECRET credentials/sql should not be printed")

    event.listen(FailingSession, "before_commit", fail)
    with patch("app.admin.Session", FailingSession):
        assert main_for_engine(engine, ["--user-id", str(user_id), "--grant"]) == 1
    with Session(engine) as session:
        assert session.get(User, user_id).is_admin is False
    output = capsys.readouterr()
    assert "SECRET" not in output.out + output.err and "is_admin=true" not in output.out
