"""Shared auth chat helpers; no test-module dependencies."""

from uuid import uuid4


ORIGIN = {"Origin": "http://127.0.0.1:5173"}


BASE_URL = "http://127.0.0.1:8000"


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def register_and_login(client):
    body = {"email": f"chat-{uuid4().hex}@example.test", "password": "fixture-only-password"}
    from app.db import get_session_factory
    from signup_helpers import verified_body

    with get_session_factory()() as proof_session:
        verified = verified_body(proof_session, body)
        proof_session.commit()
    registered = client.post("/api/auth/register", json=verified, headers=ORIGIN)
    assert registered.status_code == 201
    logged_in = client.post("/api/auth/login", json=body, headers=ORIGIN)
    assert logged_in.status_code == 200
    assert logged_in.json()["user"]["id"] == registered.json()["user"]["id"]
    return body, logged_in.json()


def create_conversation(client, access):
    response = client.post("/api/conversations", json={}, headers=bearer(access))
    assert response.status_code == 201
    return response.json()["conversation"]["id"]
