"""S18 HTTP/JWT ownership boundaries on the guarded PostgreSQL temporary schema.

Google discovery/token/JWKS HTTP is replaced by google_callback_flow; RSA/OIDC,
the application's JWT verification, cookies and database commits stay real.
The worker is off. Queue claim/finish and the admission interval are controlled
only to prepare stable states; this suite does not prove provider/SSE execution.
"""

from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.models.chat_job import ChatJob
from app.models.conversation import Conversation, Message
from app.models.quota import QuotaReservation
from auth_chat_helpers import bearer, create_conversation


from auth_chat_boundary_helpers import (
    allow_next_admission,
    boundary_database as boundary_database,
    database_state,
    members as members,
    prepare_outcome,
)

pytestmark = pytest.mark.db
MISSING = "9223372036854775807"


def protected_requests(conversation, question, job):
    path = f"/api/conversations/{conversation}/messages"
    return [
        ("POST", "/api/conversations", {}),
        ("GET", "/api/conversations", None),
        ("GET", path, None),
        ("POST", path, {"content": "거부할 합성 질문", "request_key": "denied"}),
        ("GET", "/api/chat/jobs", None),
        ("GET", f"/api/chat/jobs?conversation_id={conversation}", None),
        ("GET", f"/api/chat/jobs/{job}", None),
        ("GET", "/api/chat/limits", None),
        ("GET", "/api/chat/events", None),
        ("POST", f"/api/chat/jobs/{job}/cancel", {}),
        ("POST", f"{path}/{question}/retry", {"retry_key": "denied"}),
        ("POST", f"{path}/{question}/skip", {}),
    ]


@pytest.mark.parametrize("credential", ["missing", "tampered", "expired", "refresh-as-access"])
def test_all_routes_reject_invalid_http_credentials_without_chat_db_changes(members, credential):
    owner = members.users[0]
    token = owner.token
    if credential == "tampered":
        unsigned, signature = token.rsplit(".", 1)
        token = unsigned + "." + ("A" if signature[0] != "A" else "B") + signature[1:]
    elif credential == "refresh-as-access":
        token = owner.client.cookies["refresh_token"]
    headers = {} if credential == "missing" else bearer(token)
    assert owner.client.cookies.get("refresh_token")
    before = database_state(members.factory)

    # Advance only PyJWT's verification clock: the HTTP-issued access really expires,
    # and its signature/claims are still checked by the unchanged verifier.
    class VerificationClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(minutes=16)

    with patch("jwt.api_jwt.datetime", VerificationClock if credential == "expired" else datetime):
        for method, path, body in protected_requests(owner.conversation, owner.question, owner.job):
            response = owner.client.request(method, path, headers=headers, json=body)
            assert response.status_code == 401, (method, path, response.status_code)
            assert response.json()["error"]["code"] == "unauthenticated"
            assert "text/event-stream" not in response.headers.get("content-type", "")
            assert database_state(members.factory) == before, (method, path)


@pytest.mark.parametrize("state", ["queued", "running", "failed", "completed"])
def test_foreign_resources_match_missing_in_both_directions_and_preserve_all_chat_rows(members, state):
    for owner in members.users:
        prepare_outcome(members, owner, state)
    before = database_state(members.factory)
    for actor, foreign in (members.users, members.users[::-1]):
        foreign_calls = protected_requests(foreign.conversation, foreign.question, foreign.job)
        missing_calls = protected_requests(MISSING, MISSING, MISSING)
        # These endpoints select the authenticated member rather than a resource ID.
        skip_paths = {"/api/conversations", "/api/chat/jobs", "/api/chat/limits", "/api/chat/events"}
        for (method, path, body), (_, missing_path, missing_body) in zip(foreign_calls, missing_calls, strict=True):
            if path in skip_paths:
                continue
            denied = actor.client.request(method, path, headers=bearer(actor.token), json=body)
            absent = actor.client.request(method, missing_path, headers=bearer(actor.token), json=missing_body)
            assert denied.status_code == absent.status_code == 404, (method, path)
            denied_error, absent_error = denied.json()["error"], absent.json()["error"]
            # Each request has its own trace ID; all public error details must match.
            assert UUID(denied_error.pop("trace_id"))
            assert UUID(absent_error.pop("trace_id"))
            assert denied_error == absent_error
            assert denied_error["code"] == "not_found"
            assert database_state(members.factory) == before, (method, path)
        for action in ("retry", "skip"):
            path = f"/api/conversations/{actor.conversation}/messages/{foreign.question}/{action}"
            body = {"retry_key": "mixed-owner"} if action == "retry" else {}
            response = actor.client.post(path, headers=bearer(actor.token), json=body)
            assert response.status_code == 404 and response.json()["error"]["code"] == "not_found"
            assert database_state(members.factory) == before


def test_member_reads_and_cookie_bearer_mismatch_use_only_the_verified_member(members):
    for actor, other in (members.users, members.users[::-1]):
        headers = bearer(actor.token)
        conversations = actor.client.get("/api/conversations?limit=1", headers=headers)
        assert conversations.status_code == 200
        assert [row["id"] for row in conversations.json()["items"]] == [actor.conversation]
        messages = actor.client.get(f"/api/conversations/{actor.conversation}/messages", headers=headers)
        assert messages.status_code == 200
        assert [row["id"] for row in messages.json()["items"]] == [actor.question]
        for path in ("/api/chat/jobs", f"/api/chat/jobs?conversation_id={actor.conversation}&limit=1"):
            response = actor.client.get(path, headers=headers)
            assert response.status_code == 200
            assert [row["id"] for row in response.json()["items"]] == [actor.job]
        found = actor.client.get(f"/api/chat/jobs/{actor.job}", headers=headers)
        assert found.status_code == 200
        assert found.json()["question"]["id"] == actor.question
        assert found.json()["job"]["conversation_id"] == actor.conversation
        limits = actor.client.get("/api/chat/limits", headers=headers)
        assert limits.status_code == 200
        assert limits.json()["daily"]["reserved"] == limits.json()["six_hour"]["reserved"] == 1
    for actor, other in (members.users, members.users[::-1]):
        # The actor's cookies name A; only the supplied B Bearer chooses the owner.
        created = actor.client.post("/api/conversations", headers=bearer(other.token), json={})
        assert created.status_code == 201
        with members.factory() as reader:
            row = reader.get(Conversation, int(created.json()["conversation"]["id"]))
            assert row.user_id == other.user_id


def test_conversation_message_and_job_pages_never_include_the_other_member(members):
    for actor in members.users:
        headers = bearer(actor.token)
        extra = create_conversation(actor.client, actor.token)
        for index in range(2):
            allow_next_admission(members.factory, actor.user_id)
            response = actor.client.post(
                f"/api/conversations/{actor.conversation}/messages",
                headers=headers,
                json={"content": f"페이지 합성 질문 {index}", "request_key": f"page-{index}"},
            )
            assert response.status_code == 202
        actor.conversation_ids = {actor.conversation, extra}

    for actor, other in (members.users, members.users[::-1]):
        headers = bearer(actor.token)
        pages = [
            ("/api/conversations", "before_id", actor.conversation_ids),
            (f"/api/conversations/{actor.conversation}/messages", "after_id", None),
            ("/api/chat/jobs", "before_id", None),
        ]
        for path, cursor_name, expected in pages:
            seen = []
            cursor = None
            for _ in range(5):
                params = {"limit": 1}
                if path == "/api/chat/jobs":
                    params["conversation_id"] = actor.conversation
                if cursor is not None:
                    params[cursor_name] = cursor
                response = actor.client.get(path, headers=headers, params=params)
                assert response.status_code == 200
                body = response.json()
                assert len(body["items"]) == 1
                for item in body["items"]:
                    seen.append(item["id"])
                    if "conversation_id" in item:
                        assert item["conversation_id"] == actor.conversation
                cursor = body["next_cursor"]
                if cursor is None:
                    break
            assert cursor is None
            assert len(seen) == len(set(seen))
            if expected is not None:
                assert set(seen) == expected
                assert not set(seen) & other.conversation_ids
            else:
                model = ChatJob if path.startswith("/api/chat/jobs") else Message
                with members.factory() as reader:
                    expected_ids = reader.scalars(
                        select(model.id).where(model.conversation_id == int(actor.conversation))
                    )
                    assert set(seen) == {str(value) for value in expected_ids}


def test_owner_can_cancel_retry_and_skip_with_http_issued_access(members):
    for actor in members.users:
        headers = bearer(actor.token)
        canceled = actor.client.post(f"/api/chat/jobs/{actor.job}/cancel", headers=headers, json={})
        assert canceled.status_code == 200 and canceled.json()["job"]["state"] == "canceled"
        allow_next_admission(members.factory, actor.user_id)
        path = f"/api/conversations/{actor.conversation}/messages"
        question = actor.client.post(path, headers=headers, json={"content": "실패 준비", "request_key": uuid4().hex})
        assert question.status_code == 202
        actor.job, actor.question = question.json()["job"]["id"], question.json()["question"]["id"]
        prepare_outcome(members, actor, "failed")
        allow_next_admission(members.factory, actor.user_id)
        paused = actor.client.post(path, headers=headers, json={"content": "정지된 후속 질문", "request_key": "paused"})
        assert paused.status_code == 202 and paused.json()["job"]["state"] == "paused"
        paused_id = paused.json()["job"]["id"]
        canceled_paused = actor.client.post(f"/api/chat/jobs/{paused_id}/cancel", headers=headers, json={})
        assert canceled_paused.status_code == 200 and canceled_paused.json()["job"]["state"] == "canceled"
        actions = f"{path}/{actor.question}"
        skipped = actor.client.post(f"{actions}/skip", headers=headers, json={})
        assert skipped.status_code == 200 and skipped.json()["skipped_message_id"] == actor.question
        allow_next_admission(members.factory, actor.user_id)
        retried = actor.client.post(f"{actions}/retry", headers=headers, json={"retry_key": "owner-retry"})
        assert retried.status_code == 202 and retried.json()["job"]["kind"] == "retry"
        retry_id = retried.json()["job"]["id"]
        canceled_retry = actor.client.post(f"/api/chat/jobs/{retry_id}/cancel", headers=headers, json={})
        assert canceled_retry.status_code == 200 and canceled_retry.json()["job"]["state"] == "canceled"
        with members.factory() as reader:
            job = reader.get(ChatJob, int(retry_id))
            assert job.user_id == actor.user_id
            assert reader.get(QuotaReservation, job.reservation_id).state == "refunded"
