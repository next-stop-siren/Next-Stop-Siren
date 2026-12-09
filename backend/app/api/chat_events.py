"""Member subscriptions of the chat queue (`GET /api/chat/events`) and the worker that feeds them (#53).

One `ChatEvents` per app keeps the open subscriptions of this process. A change is
published only after its transaction commits: the publisher reads the committed rows
again and sends a `job` event per changed or related job, then a `limits` event. An
outcome whose commit failed is therefore never announced, and a `completed` event
always carries the answer as stored. If the committed change cannot be read back to
announce it, the member's connections are ended instead, so each screen reconnects
with `since` and its snapshot carries what was stored.

Publishing and opening a subscription take the member's publish lock around their
reads, so the events of one member reach each subscription in the order they were
read, and the `snapshot` comes first. A subscription is not the owner of any work:
closing it, or logging out, leaves every job running. Missed `delta` pieces are not
replayed; a reconnect gets the stored results through `since`.

Subscriptions live in this process only. With several server processes, a
subscriber still receives what the other processes changed through the next
reconnect's snapshot, not as live events.
"""

import asyncio
import logging
import threading
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Literal
from datetime import datetime

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.chat_payloads import item_out, limits_out
from app.schemas.chat import AnswerDelta, Snapshot
from app.observability import SafeError
from app.repositories import chat_jobs as repository
from app.services import chat_views
from app.services.chat_runner import ChatJobWorker

logger = logging.getLogger(__name__)

PING_SECONDS = 15.0
# A subscriber this far behind is closed; it reconnects with `since` and loses nothing stored.
MAX_PENDING = 500

SessionOpener = Callable[[], AbstractContextManager[Session]]


def _ids(job_ids: Sequence[int]) -> str:
    return ",".join(str(job_id) for job_id in job_ids)


def _not_sent(user_id: int, job_ids: Sequence[int], reason: str, *, connections: int | None = None) -> None:
    """A committed change that missed every connection, or the `connections` named; a snapshot carries it (#70).

    `backlog`: the connection fell too far behind and was closed instead. `closed`: it had
    already ended. `no_subscription`/`no_worker`: nobody was listening.
    """
    if not job_ids:
        return
    if connections is None:
        logger.info("Chat events not sent, user_id=%s, job_ids=%s, reason=%s", user_id, _ids(job_ids), reason)
    else:
        logger.info(
            "Chat events not sent, user_id=%s, job_ids=%s, reason=%s, connections=%s",
            user_id,
            _ids(job_ids),
            reason,
            connections,
        )


def sse(event: str, data: BaseModel) -> str:
    """One server-sent event; the JSON is a single line because JSON escapes line breaks."""
    return f"event: {event}\ndata: {data.model_dump_json()}\n\n"


class Closed:
    """Delivered last to a subscription that fell too far behind."""


CLOSED = Closed()

# What `Subscription.put` did with a frame.
Delivery = Literal["queued", "backlog", "closed"]


class Subscription:
    """The events of one member for one open connection, delivered on the connection's event loop."""

    def __init__(self, user_id: int, loop: asyncio.AbstractEventLoop) -> None:
        self.user_id = user_id
        self._loop = loop
        self._queue: asyncio.Queue[str | Closed] = asyncio.Queue()
        self._lock = threading.Lock()
        self._pending = 0
        self._closed = False

    def put(self, frame: str) -> Delivery:
        """Queue a frame from any thread and say whether it was queued.

        A subscription that is too far behind gets `CLOSED` instead (`backlog`); one that
        has already ended, or whose loop has closed, drops the frame (`closed`).
        """
        item: str | Closed = frame
        with self._lock:
            if self._closed:
                return "closed"
            self._pending += 1
            if self._pending > MAX_PENDING:
                self._closed = True
                item = CLOSED
        try:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, item)
        except RuntimeError:
            # The connection's loop has already closed.
            with self._lock:
                self._closed = True
            return "closed"
        return "backlog" if item is CLOSED else "queued"

    def end(self) -> None:
        """Deliver `CLOSED` after the frames already queued, from any thread; later frames are dropped."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
        try:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, CLOSED)
        except RuntimeError:
            pass

    async def get(self) -> str | Closed:
        item = await self._queue.get()
        with self._lock:
            self._pending -= 1
        return item


@dataclass(frozen=True)
class Opened:
    subscription: Subscription
    # The earliest quota reset after the snapshot; a `limits` event is due then.
    next_reset: datetime


class ChatEvents:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[int, set[Subscription]] = {}
        self._member_locks: dict[int, threading.Lock] = {}
        self._sessions: SessionOpener | None = None
        self._worker: ChatJobWorker | None = None

    # The worker -------------------------------------------------------------

    def attach(self, sessions: SessionOpener, worker: ChatJobWorker) -> None:
        self._sessions = sessions
        self._worker = worker

    @property
    def attached(self) -> bool:
        return self._worker is not None

    def detach(self) -> None:
        self._worker = None

    def wake(self) -> None:
        """Ask the worker to look for work now, for example right after an admission commits."""
        if self._worker is not None:
            self._worker.wake()

    # Subscriptions ----------------------------------------------------------

    def _member_lock(self, user_id: int) -> threading.Lock:
        with self._lock:
            return self._member_locks.setdefault(user_id, threading.Lock())

    def _current(self, user_id: int) -> list[Subscription]:
        with self._lock:
            return list(self._subscribers.get(user_id, ()))

    def subscribed(self, user_id: int) -> bool:
        return bool(self._current(user_id))

    def open(self, session: Session, user_id: int, loop: asyncio.AbstractEventLoop, since: datetime | None) -> Opened:
        """Subscribe the member and queue the snapshot as the first event."""
        subscription = Subscription(user_id, loop)
        with self._member_lock(user_id):
            with self._lock:
                self._subscribers.setdefault(user_id, set()).add(subscription)
            try:
                found = chat_views.snapshot(session, user_id, since)
            except BaseException:
                self.close(subscription)
                raise
            limits = limits_out(found.limits)
            body = Snapshot(
                items=[item_out(item) for item in found.items], limits=limits, server_time=found.server_time
            )
            subscription.put(sse("snapshot", body))
        return Opened(subscription, min(limits.daily.resets_at, limits.six_hour.resets_at))

    def close(self, subscription: Subscription) -> None:
        with self._lock:
            subscribers = self._subscribers.get(subscription.user_id)
            if subscribers is not None:
                subscribers.discard(subscription)
                if not subscribers:
                    del self._subscribers[subscription.user_id]

    def refresh_limits(self, session: Session, subscription: Subscription) -> datetime:
        """Send the current `limits` to one subscription, after a quota period reset; return the next reset."""
        with self._member_lock(subscription.user_id):
            limits = limits_out(chat_views.limits(session, subscription.user_id))
            subscription.put(sse("limits", limits))
        return min(limits.daily.resets_at, limits.six_hour.resets_at)

    # Publishing -------------------------------------------------------------

    def _end_member(self, user_id: int) -> None:
        """End every open connection of the member, so each reconnects with `since` and reads what is stored.

        Used when a committed change could not be announced. Resending would read the
        same failing database; a reconnect's snapshot carries the stored outcome instead,
        so no screen stays at "답변 생성 중" for an answer that was already saved.
        """
        for subscription in self._current(user_id):
            subscription.end()

    def publish(self, session: Session, user_id: int, job_ids: Sequence[int]) -> None:
        """Send the committed state of the changed jobs, the jobs they affect and the limits; never raises.

        Call it after the commit, on a session whose next reads see that commit. If the
        reads fail, the member's connections are ended instead of being left without the change.
        """
        if not job_ids:
            return
        if not self.subscribed(user_id):
            _not_sent(user_id, job_ids, "no_subscription")
            return
        try:
            with self._member_lock(user_id):
                ids = chat_views.related_ids(session, user_id, job_ids)
                jobs = repository.owned_jobs(session, user_id, ids)
                frames = [sse("job", item_out(found)) for found in chat_views.items(session, user_id, jobs)]
                frames.append(sse("limits", limits_out(chat_views.limits(session, user_id))))
                delivered = 0
                dropped: dict[Delivery, int] = {}
                for subscription in self._current(user_id):
                    result: Delivery = "queued"
                    for frame in frames:
                        result = subscription.put(frame)
                        if result != "queued":
                            break
                    if result == "queued":
                        delivered += 1
                    else:
                        dropped[result] = dropped.get(result, 0) + 1
        except Exception as error:
            # The change is stored; ending the connections makes each reconnect and read it.
            logger.error(
                "Chat event publish failed, user_id=%s, job_ids=%s, %s", user_id, _ids(job_ids), SafeError.of(error)
            )
            self._end_member(user_id)
            return
        # Published only for connections that queued every frame of this change; a dropped
        # one reconnects with `since` and reads the stored change from its snapshot.
        if delivered:
            logger.info(
                "Chat events published, user_id=%s, job_ids=%s, connections=%s", user_id, _ids(job_ids), delivered
            )
        for reason, count in dropped.items():
            _not_sent(user_id, job_ids, reason, connections=count)
        if not delivered and not dropped:
            # The last connection closed after the subscription check.
            _not_sent(user_id, job_ids, "no_subscription")

    def notify(self, user_id: int, job_ids: Sequence[int], *, open_session: SessionOpener | None = None) -> None:
        """Publish with an independent session and skip opening it without subscribers."""
        sessions = self._sessions if open_session is None else open_session
        if sessions is None:
            _not_sent(user_id, job_ids, "no_worker")
            return
        if not self.subscribed(user_id):
            _not_sent(user_id, job_ids, "no_subscription")
            return
        try:
            with sessions() as session:
                self.publish(session, user_id, job_ids)
                session.rollback()
        except Exception as error:
            logger.error(
                "Chat event session failed, user_id=%s, job_ids=%s, %s", user_id, _ids(job_ids), SafeError.of(error)
            )
            self._end_member(user_id)

    def delta(self, user_id: int, job_id: int, text: str) -> None:
        """The worker's `on_delta`: temporary output that is never stored or replayed."""
        subscriptions = self._current(user_id)
        if subscriptions:
            frame = sse("delta", AnswerDelta(job_id=str(job_id), text=text))
            for subscription in subscriptions:
                subscription.put(frame)
