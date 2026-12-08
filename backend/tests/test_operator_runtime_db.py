"""Read API, lifecycle and additive migration on a guarded disposable PostgreSQL."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.operator import operator_session
from app.integrations.provider import (
    MockProvider,
    ProviderFailed,
    ProviderRateLimited,
    ProviderStreamInterrupted,
    ProviderTimeout,
)
from app.main import create_app
from app.models.chat_job import ChatJob
from app.models.conversation import Conversation
from app.models.quota import QuotaReservation
from app.models.user import User
from app.runtime_metrics_schema import migrate_runtime_metrics, runtime_metrics_ready
from app.security.tokens import issue_access_token
from app.services import chat_queue, chat_runner, operator_runtime
from app.services.quota import MemberQuota
from chat_db_helpers import committed_sessions as committed_sessions

pytestmark = pytest.mark.db
NOW = datetime(2027, 1, 15, 2, tzinfo=timezone.utc)
LEDGER = MemberQuota()


def admit(session, accepted_at, *, admin=False):
    user = User(email=f"operator-runtime-{uuid4().hex}@example.test", password_hash="fixture-hash", is_admin=admin)
    session.add(user)
    session.flush()
    conversation = Conversation(user_id=user.id)
    session.add(conversation)
    session.flush()
    admission = chat_queue.admit_question(
        session, LEDGER, user.id, conversation.id, "sensitive synthetic question", "synthetic-key", now=accepted_at
    )
    assert admission.job is not None
    return user, admission.job


def start(session, job, now):
    claimed, _ = chat_queue.claim_next(session, LEDGER, job.user_id, now=now)
    assert claimed is not None and claimed.job_id == job.id
    return claimed


def finish(session, job, state, now):
    claimed = start(session, job, job.accepted_at + timedelta(seconds=1))
    if state == "completed":
        outcome = chat_queue.Outcome("completed", text="sensitive synthetic answer")
    else:
        outcome = chat_queue.Outcome("failed", error_code="provider_failed", failure_category="provider_http_429")
    assert chat_queue.finish(session, LEDGER, job.id, claimed.run_token, outcome, now=now) is not None


@pytest.fixture
def client_and_headers(auth_settings, committed_sessions, monkeypatch):
    monkeypatch.setattr(operator_runtime, "database_time", lambda session: NOW)
    app = create_app(auth_settings)

    def session():
        with committed_sessions() as active:
            yield active

    with committed_sessions.begin() as writer:
        regular = User(email="runtime-regular@example.test", password_hash="synthetic")
        operator = User(email="runtime-admin@example.test", password_hash="synthetic", is_admin=True)
        writer.add_all([regular, operator])
        writer.flush()
        ids = regular.id, operator.id
    app.dependency_overrides[operator_session] = session

    def header(user_id):
        return {"Authorization": "Bearer " + issue_access_token(user_id, auth_settings).token}

    with TestClient(app) as client:
        yield client, header(ids[0]), header(ids[1]), ids[1]


def test_routes_use_current_db_authority_and_reject_bad_filters(client_and_headers, committed_sessions, monkeypatch):
    client, member, operator, operator_id = client_and_headers

    def unread(*args):
        raise AssertionError("unauthenticated host or metrics access")

    with monkeypatch.context() as guarded:
        guarded.setattr("app.api.operator.read_host_metrics", unread)
        guarded.setattr(operator_runtime, "metrics", unread)
        guarded.setattr(operator_runtime, "job_page", unread)
        for route in ("/api/operator/runtime", "/api/operator/jobs"):
            assert client.get(route).status_code == 401
            assert client.get(route, headers={**member, "X-Operator": "true"}).status_code == 403
    blank = client.get("/api/operator/runtime", headers=operator)
    assert blank.status_code == 200
    assert blank.json()["snapshot"] == {"pending": 0, "running": 0, "oldest_wait_seconds": None}
    for params in (
        {"cursor": "sensitive-credential"},
        {"from": "2027-01-15T00:00:00", "to": NOW.isoformat()},
        {"from": (NOW + timedelta(days=1)).isoformat()},
        {"outcome": "sensitive-credential"},
    ):
        response = client.get("/api/operator/jobs", headers=operator, params=params)
        assert response.status_code == 422
        assert "sensitive-credential" not in response.text
    with committed_sessions.begin() as writer:
        writer.get(User, operator_id).is_admin = False
    assert client.get("/api/operator/runtime", headers=operator).status_code == 403
    assert client.get("/api/operator/jobs", headers=operator).status_code == 403


def test_snapshot_and_event_buckets_use_each_event_time(client_and_headers, committed_sessions):
    client, _, operator, _ = client_and_headers
    start_at = NOW - timedelta(hours=1)
    with committed_sessions.begin() as session:
        # The completion belongs to this hour even though the submission does not.
        _, previous = admit(session, start_at - timedelta(seconds=20))
        finish(session, previous, "completed", start_at)
        _, boundary = admit(session, start_at)
        finish(session, boundary, "failed", start_at + timedelta(minutes=5))
        _, running = admit(session, NOW - timedelta(seconds=30))
        start(session, running, NOW - timedelta(seconds=20))
        admit(session, NOW - timedelta(seconds=60))
        # Exclusive upper bound.
        admit(session, NOW)
    response = client.get("/api/operator/runtime", headers=operator)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["snapshot"] == {"pending": 2, "running": 1, "oldest_wait_seconds": 60}
    assert body["host"] == {"status": "missing", "data": None}
    assert body["window"]["counts"] == {
        "submitted": 3,
        "completed": 1,
        "failed": 1,
        "interrupted": 0,
        "expired": 0,
        "canceled": 0,
    }
    bins = body["window"]["buckets"]
    assert len(bins) == 12
    assert bins[0]["started_at"] == "2027-01-15T01:00:00Z"
    assert bins[0]["completed"] == bins[0]["submitted"] == 1
    assert bins[1]["failed"] == 1 and bins[1]["submitted"] == 0
    assert bins[-1]["submitted"] == 2


def test_details_filter_globally_before_stable_twenty_row_pages(client_and_headers, committed_sessions):
    client, _, operator, _ = client_and_headers
    inside = NOW - timedelta(minutes=20)
    earlier = NOW - timedelta(days=1)
    with committed_sessions.begin() as session:
        # Higher IDs of matching jobs in another state/range should not crowd out the failure subset.
        matches = []
        for _ in range(23):
            _, job = admit(session, inside)
            finish(session, job, "failed", inside + timedelta(seconds=2))
            matches.append(job.id)
        for _ in range(22):
            admit(session, inside)
        _, old_failure = admit(session, earlier)
        finish(session, old_failure, "failed", earlier + timedelta(seconds=2))
    query = {
        "outcome": "failed",
        "failure_category": "provider_http_429",
        "from": inside.isoformat(),
        "to": NOW.isoformat(),
    }
    first = client.get("/api/operator/jobs", headers=operator, params=query)
    assert first.status_code == 200 and first.headers["cache-control"] == "no-store"
    page = first.json()
    assert [int(item["id"]) for item in page["items"]] == list(reversed(matches))[:20]
    assert set(page["items"][0]) == {
        "id",
        "kind",
        "state",
        "accepted_at",
        "started_at",
        "provider_started_at",
        "first_visible_text_at",
        "finished_at",
        "failure_category",
    }
    assert page["items"][0]["provider_started_at"] is None
    assert "sensitive" not in first.text and "synthetic-key" not in first.text
    assert page["next_cursor"]
    # Inserting a higher tuple between pages must not duplicate or shift the lower end.
    with committed_sessions.begin() as session:
        _, job = admit(session, inside)
        finish(session, job, "failed", inside + timedelta(seconds=2))
    second = client.get("/api/operator/jobs", headers=operator, params={**query, "cursor": page["next_cursor"]})
    assert [int(item["id"]) for item in second.json()["items"]] == list(reversed(matches))[20:]
    assert second.json()["next_cursor"] is None
    changed = client.get(
        "/api/operator/jobs", headers=operator, params={**query, "outcome": "completed", "cursor": page["next_cursor"]}
    )
    assert changed.status_code == 422


@pytest.mark.parametrize("partial", [False, True])
def test_run_next_persists_observations_atomically_and_keeps_sse(partial, committed_sessions):
    class Provider(MockProvider):
        def stream(self, messages, *, timeout_seconds):
            yield " "
            yield "first useful text"
            if partial:
                raise ProviderFailed("sensitive provider payload")
            yield " last"

    with committed_sessions.begin() as session:
        user, job = admit(session, operator_runtime.database_time(session))
        user_id, job_id, reservation_id = user.id, job.id, job.reservation_id
    deltas = []
    assert chat_runner.run_next(
        committed_sessions, Provider(), LEDGER, user_id, on_delta=lambda key, part: deltas.append((key, part))
    )
    with committed_sessions() as reader:
        job = reader.get(ChatJob, job_id)
        assert (
            job.accepted_at <= job.started_at <= job.provider_started_at <= job.first_visible_text_at <= job.finished_at
        )
        assert job.state == ("failed" if partial else "completed")
        assert job.failure_category == ("provider_stream_interrupted" if partial else None)
        assert reader.get(QuotaReservation, reservation_id).state == ("refunded" if partial else "settled")
    expected = [(job_id, " "), (job_id, "first useful text")]
    assert deltas == (expected if partial else [*expected, (job_id, " last")])


def test_recovery_and_expiry_do_not_fabricate_provider_observations(committed_sessions):
    with committed_sessions.begin() as session:
        user, job = admit(session, NOW)
        claimed = start(session, job, NOW)
        _, queued = admit(session, NOW)
        chat_queue.recover(session, LEDGER, user.id, now=NOW + timedelta(minutes=6))
        chat_queue.recover(session, LEDGER, queued.user_id, now=NOW + timedelta(minutes=6))
        late = chat_queue.Outcome("completed", text="late", provider_started_at=NOW)
        assert chat_queue.finish(session, LEDGER, job.id, claimed.run_token, late) is None
        assert (job.state, job.failure_category, job.provider_started_at) == ("interrupted", "worker_interrupted", None)
        assert (queued.state, queued.failure_category, queued.started_at) == ("expired", "queue_expired", None)


def test_additive_migration_preserves_legacy_rows_and_rejects_unknown_categories(committed_sessions):
    with committed_sessions.begin() as session:
        _, admitted = admit(session, NOW)
        finish(session, admitted, "completed", NOW + timedelta(seconds=2))
        row_id = admitted.id
        connection = session.connection()
        schema = connection.schema_for_object(ChatJob.__table__)
        table = f"{connection.dialect.identifier_preparer.quote_schema(schema)}.chat_jobs"
        connection.exec_driver_sql(f"DROP INDEX {schema}.chat_jobs_operator_accepted_idx")
        connection.exec_driver_sql(f"DROP INDEX {schema}.chat_jobs_operator_finished_idx")
        for column in ("provider_started_at", "first_visible_text_at", "failure_category"):
            connection.exec_driver_sql(f"ALTER TABLE {table} DROP COLUMN {column}")
        assert not runtime_metrics_ready(connection)
        migrate_runtime_metrics(connection)
        migrate_runtime_metrics(connection)
        assert runtime_metrics_ready(connection)
        session.expire_all()
        job = session.scalar(select(ChatJob).where(ChatJob.id == row_id))
        assert job is not None and job.state == "completed" and job.accepted_at == NOW
        assert job.provider_started_at is job.first_visible_text_at is job.failure_category is None
        with pytest.raises(IntegrityError):
            with session.begin_nested():
                job.failure_category = "sensitive raw failure"
                session.flush()


@pytest.mark.parametrize(
    ("error_type", "state", "category"),
    [
        (ProviderRateLimited, "failed", "provider_http_429"),
        (ProviderStreamInterrupted, "failed", "provider_stream_interrupted"),
        (ProviderTimeout, "interrupted", "provider_timeout"),
        (RuntimeError, "interrupted", "provider_error"),
    ],
)
def test_provider_failures_store_only_the_bounded_operational_category(committed_sessions, error_type, state, category):
    class Provider(MockProvider):
        def stream(self, messages, *, timeout_seconds):
            raise error_type("sensitive synthetic exception")

    with committed_sessions.begin() as session:
        user, job = admit(session, operator_runtime.database_time(session))
        user_id, job_id = user.id, job.id
    assert chat_runner.run_next(committed_sessions, Provider(), LEDGER, user_id)
    with committed_sessions() as reader:
        job = reader.get(ChatJob, job_id)
        assert (job.state, job.failure_category) == (state, category)
        assert job.provider_started_at is not None
        assert job.first_visible_text_at is None
