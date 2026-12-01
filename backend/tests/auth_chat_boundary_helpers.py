"""Shared auth chat boundary helpers; no test-module dependencies."""

from datetime import timedelta

from types import SimpleNamespace

from unittest.mock import patch


from fastapi.testclient import TestClient

import pytest

from sqlalchemy import select

from app.models.chat_job import ChatJob, ChatQueueMember, ConversationHold

from app.models.conversation import Conversation, Message

from app.models.quota import ChatQuota, QuotaReservation

from app.services import chat_queue, quota

from auth_chat_helpers import BASE_URL, ORIGIN, bearer, create_conversation, register_and_login

from signup_helpers import post_verified


MODELS = (Conversation, Message, ChatQuota, QuotaReservation, ChatQueueMember, ChatJob, ConversationHold)


LEDGER = quota.MemberQuota()


@pytest.fixture
def boundary_database(committed_google_sessions, monkeypatch):
    factory = committed_google_sessions
    Conversation.metadata.create_all(factory.kw["bind"], tables=[model.__table__ for model in MODELS])
    monkeypatch.setenv("CHAT_WORKER", "off")
    with patch("app.db._session_factory", factory):
        yield factory


@pytest.fixture(params=["email", "google"])
def members(boundary_database, google_callback_flow, request):
    flow = google_callback_flow
    first = flow.client
    if request.param == "email":
        _, login_a = register_and_login(first)
    else:
        callback = first.get("/api/auth/google/callback", params=flow.params)
        assert callback.status_code == 302
        csrf = first.get("/api/auth/csrf")
        assert csrf.status_code == 200
        refreshed = first.post("/api/auth/refresh", headers={**ORIGIN, "X-CSRF-Token": csrf.json()["csrf_token"]})
        assert refreshed.status_code == 200
        login_a = refreshed.json()
        me = first.get("/api/me", headers=bearer(login_a["access_token"]))
        assert me.status_code == 200
        login_a["user"] = me.json()["user"]

    with TestClient(flow.app, base_url=BASE_URL, client=("192.0.2.2", 123)) as second:
        # New accounts must use distinct emails; legacy duplicates are covered by migration tests.
        credentials = {"email": "second-member@example.test", "password": "fixture-local-password"}
        assert post_verified(second, credentials, headers=ORIGIN).status_code == 201
        logged_in = second.post("/api/auth/login", json=credentials, headers=ORIGIN)
        assert logged_in.status_code == 200
        login_b = logged_in.json()
        assert login_a["user"]["id"] != login_b["user"]["id"]
        users = []
        for client, login in ((first, login_a), (second, login_b)):
            token = login["access_token"]
            conversation = create_conversation(client, token)
            accepted = client.post(
                f"/api/conversations/{conversation}/messages",
                headers=bearer(token),
                json={"content": f"합성 질문 {login['user']['id']}", "request_key": "same-member-scoped-key"},
            )
            assert accepted.status_code == 202 and accepted.json()["answer"] is None
            users.append(
                SimpleNamespace(
                    client=client,
                    token=token,
                    user_id=int(login["user"]["id"]),
                    conversation=conversation,
                    job=accepted.json()["job"]["id"],
                    question=accepted.json()["question"]["id"],
                )
            )
        yield SimpleNamespace(factory=boundary_database, users=users)


def database_state(factory):
    """Read every chat/queue/ledger column in a fresh session, with no authentication secrets."""
    with factory() as reader:
        return {
            model.__tablename__: reader.execute(select(model.__table__).order_by(*model.__table__.primary_key)).all()
            for model in MODELS
        }


def prepare_outcome(members, owner, state):
    if state == "queued":
        return
    with members.factory() as session:
        claimed, _ = chat_queue.claim_next(session, LEDGER, owner.user_id)
        assert claimed is not None and str(claimed.job_id) == owner.job
        session.commit()
        if state != "running":
            outcome = chat_queue.PROVIDER_FAILED if state == "failed" else chat_queue.Outcome("completed", "합성 답변")
            assert chat_queue.finish(session, LEDGER, claimed.job_id, claimed.run_token, outcome) is not None
            session.commit()


def allow_next_admission(factory, user_id):
    with factory() as session:
        row = session.get(ChatQuota, user_id)
        row.last_reserved_at -= timedelta(seconds=11)
        session.commit()
