"""Global operator read queries on the admitted chat jobs and terminal events."""

from base64 import b64decode, urlsafe_b64encode
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
from typing import cast

from sqlalchemy import BigInteger, DateTime, Integer, func, literal, select, tuple_, union_all
from sqlalchemy.orm import Session

from app.models.chat_job import ACTIVE_STATES, FAILURE_CATEGORIES, WAITING_STATES, ChatJob, FailureCategory
from app.repositories.chat_jobs import database_time
from app.schemas.chat import JobState, parse_decimal_id
from app.schemas.operator import (
    OperatorJob,
    OperatorJobPage,
    QueueSnapshot,
    RuntimeBucket,
    RuntimeCounts,
    RuntimeWindow,
)

BUCKET_SECONDS = 300
BUCKET_COUNT = 12
WINDOW = timedelta(seconds=BUCKET_SECONDS * BUCKET_COUNT)
PAGE_SIZE = 20
COUNTS = ("submitted", "completed", "failed", "interrupted", "canceled", "expired")


def metrics(session: Session) -> tuple[QueueSnapshot, RuntimeWindow]:
    end = database_time(session)
    start = end - WINDOW
    waiting = ChatJob.state.in_(WAITING_STATES)
    pending, running, oldest = session.execute(
        select(
            func.count().filter(waiting),
            func.count().filter(ChatJob.state == "running"),
            func.min(ChatJob.accepted_at).filter(waiting),
        ).where(ChatJob.state.in_(ACTIVE_STATES))
    ).one()
    oldest_wait = None if oldest is None else max(0, int((end - oldest).total_seconds()))
    snapshot = QueueSnapshot(pending=pending, running=running, oldest_wait_seconds=oldest_wait)

    origin = literal(start, type_=DateTime(timezone=True))
    admitted_bin = func.floor(func.extract("epoch", ChatJob.accepted_at - origin) / BUCKET_SECONDS).cast(Integer)
    terminal_bin = func.floor(func.extract("epoch", ChatJob.finished_at - origin) / BUCKET_SECONDS).cast(Integer)
    groups = union_all(
        select(admitted_bin.label("bucket"), literal("submitted").label("event"), func.count().label("count"))
        .where(ChatJob.accepted_at >= start, ChatJob.accepted_at < end)
        .group_by(admitted_bin),
        select(terminal_bin, ChatJob.state, func.count())
        .where(ChatJob.finished_at >= start, ChatJob.finished_at < end)
        .group_by(terminal_bin, ChatJob.state),
    )
    by_bin = [dict.fromkeys(COUNTS, 0) for _ in range(BUCKET_COUNT)]
    totals = dict.fromkeys(COUNTS, 0)
    for number, event, count in session.execute(groups):
        if event in totals:
            by_bin[number][event] = count
            totals[event] += count
    buckets = [
        RuntimeBucket(started_at=start + timedelta(seconds=index * BUCKET_SECONDS), **counts)
        for index, counts in enumerate(by_bin)
    ]
    return snapshot, RuntimeWindow(started_at=start, ended_at=end, counts=RuntimeCounts(**totals), buckets=buckets)


class InvalidJobFilter(ValueError):
    """Malformed time window, cursor, or cursor reused with different filters."""


def _time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError("timezone required")
    return parsed.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class JobFilter:
    start: datetime
    end: datetime
    outcome: JobState | None
    category: FailureCategory | None
    before: tuple[datetime, int] | None = None

    @classmethod
    def resolve(
        cls,
        session: Session,
        start: datetime | None,
        end: datetime | None,
        outcome: JobState | None,
        category: FailureCategory | None,
        cursor: str | None,
    ) -> "JobFilter":
        try:
            if cursor is None:
                until = database_time(session) if end is None else end
                since = until - WINDOW if start is None else start
                if since >= until:
                    raise ValueError("empty window")
                return cls(since, until, outcome, category)
            cursor_start, cursor_end, cursor_outcome, cursor_category, accepted, item_id = json.loads(
                b64decode(cursor, altchars=b"-_", validate=True)
            )
            since, until, accepted_at = map(_time, (cursor_start, cursor_end, accepted))
            if (
                (start is not None and start != since)
                or (end is not None and end != until)
                or outcome != cursor_outcome
                or category != cursor_category
                or not since <= accepted_at < until
            ):
                raise ValueError("cursor filters changed")
            return cls(since, until, outcome, category, (accepted_at, parse_decimal_id(item_id)))
        except (ValueError, TypeError, OverflowError, RecursionError):
            raise InvalidJobFilter from None

    def cursor_for(self, accepted_at: datetime, item_id: int) -> str:
        token = [
            self.start.isoformat(),
            self.end.isoformat(),
            self.outcome,
            self.category,
            accepted_at.isoformat(),
            str(item_id),
        ]
        return urlsafe_b64encode(json.dumps(token, separators=(",", ":")).encode()).decode()


def job_page(session: Session, filters: JobFilter) -> OperatorJobPage:
    statement = select(
        ChatJob.id,
        ChatJob.kind,
        ChatJob.state,
        ChatJob.accepted_at,
        ChatJob.started_at,
        ChatJob.provider_started_at,
        ChatJob.first_visible_text_at,
        ChatJob.finished_at,
        ChatJob.failure_category,
    ).where(ChatJob.accepted_at >= filters.start, ChatJob.accepted_at < filters.end)
    if filters.outcome is not None:
        statement = statement.where(ChatJob.state == filters.outcome)
    if filters.category is not None:
        statement = statement.where(ChatJob.failure_category == filters.category)
    if filters.before is not None:
        before_at, before_id = filters.before
        boundary = tuple_(literal(before_at, DateTime(timezone=True)), literal(before_id, BigInteger))
        statement = statement.where(tuple_(ChatJob.accepted_at, ChatJob.id) < boundary)
    rows = session.execute(statement.order_by(ChatJob.accepted_at.desc(), ChatJob.id.desc()).limit(PAGE_SIZE + 1)).all()
    entries = [
        OperatorJob.model_validate(
            {
                **row._mapping,
                "id": str(row.id),
                "failure_category": cast(FailureCategory, row.failure_category)
                if row.failure_category in FAILURE_CATEGORIES
                else None,
            }
        )
        for row in rows[:PAGE_SIZE]
    ]
    next_cursor = (
        filters.cursor_for(rows[PAGE_SIZE - 1].accepted_at, rows[PAGE_SIZE - 1].id) if len(rows) > PAGE_SIZE else None
    )
    return OperatorJobPage(items=entries, next_cursor=next_cursor)
