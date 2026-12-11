"""Run queued chat jobs: claim, call the provider outside any transaction, store the outcome (#52).

`run_next` is one execution of one member's next job in three steps: a short
transaction that takes the execution right and starts the job, the provider call with
no session open, and a short transaction that stores the outcome under the job's
`run_token`. If that last commit fails, the job stays running and `recover` interrupts
it after its deadline; the provider is never called again for it.

`ChatJobWorker` polls for members with work and runs each member's jobs one after
another on a small thread pool, so one member's generation never waits for another
member's. The database lock decides who runs; the worker's own bookkeeping only avoids
asking twice. The app starts the worker (#53) and turns its `notify` and `on_delta`,
which also receive the member's ID, into subscription events. `notify` is called only
after a commit, so a stored outcome that failed to commit is never announced. Log
entries carry row IDs only, never a question or an answer, and a failure is logged as
its `SafeError` classification and the `Stage` it stopped at, never its exception text
or traceback (#70).
"""

import logging
import queue
import threading
import time
from bisect import bisect_right
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timezone
from functools import partial
from typing import Literal

from sqlalchemy.orm import Session, sessionmaker

from app.integrations.provider import (
    AnswerProvider,
    ContextMessage,
    ProviderFailed,
    ProviderRateLimited,
    ProviderStreamInterrupted,
    ProviderTimeout,
)
from app.models.chat_job import FailureCategory
from app.observability import SafeError
from app.services import chat_queue
from app.services.chat import ANSWER_TIME_LIMIT_SECONDS
from app.services.chat_queue import OUTCOME_UNKNOWN, PROVIDER_FAILED, Outcome, QuotaLedger

logger = logging.getLogger(__name__)

Notify = Callable[[Sequence[int]], None]
OnDelta = Callable[[int, str], None]
# The worker's callbacks also receive the member whose jobs changed.
MemberNotify = Callable[[int, Sequence[int]], None]
MemberDelta = Callable[[int, int, str], None]


class _Ended:
    """Put on the queue after the provider's last piece."""


STREAM_THREAD_NAME = "chat-provider-stream"

# Where `run_next` stopped; storing the outcome also resolves the quota in the same transaction.
Stage = Literal["claim", "start_notify", "generate", "store", "outcome_notify"]


def generate(
    provider: AnswerProvider,
    context: Sequence[ContextMessage],
    *,
    time_limit: float = ANSWER_TIME_LIMIT_SECONDS,
    on_delta: Callable[[str], None] | None = None,
    job_id: int | None = None,
) -> Outcome:
    """Stream the answer within the time limit and return how it ended; pieces go to `on_delta` as they arrive.

    The provider is read on a helper thread, so a provider that stops sending cannot
    hold the job past the limit; a piece that arrives after it counts as a timeout.
    Any failure other than `ProviderFailed` leaves the outcome unknown. A stream that
    fails to close is logged as its `SafeError` and does not change the outcome; it
    never leaves the helper thread, whose default hook would print the exception text
    and traceback to stderr (#70).
    """
    deadline = time.monotonic() + time_limit
    arrivals: queue.Queue[tuple[str | _Ended | Exception, float]] = queue.Queue()
    stop = threading.Event()
    provider_started_at: datetime | None = None
    first_visible_text_at: datetime | None = None

    def observed(outcome: Outcome, category: FailureCategory | None = None) -> Outcome:
        # Persist only with the existing token-guarded terminal transaction.
        return replace(
            outcome,
            provider_started_at=provider_started_at,
            first_visible_text_at=first_visible_text_at,
            failure_category=category,
        )

    def receive() -> None:
        nonlocal provider_started_at
        pieces: Iterator[str] | None = None
        try:
            provider_started_at = datetime.now(timezone.utc)
            pieces = provider.stream(context, timeout_seconds=time_limit)
            for piece in pieces:
                arrivals.put((piece, time.monotonic()))
                if stop.is_set():
                    return
            arrivals.put((_Ended(), time.monotonic()))
        except Exception as error:
            arrivals.put((error, time.monotonic()))
        finally:
            close = getattr(pieces, "close", None)
            if close is not None:
                try:
                    close()
                except Exception as error:
                    logger.error("Provider stream close failed, job_id=%s, %s", job_id, SafeError.of(error))

    threading.Thread(target=receive, name=STREAM_THREAD_NAME, daemon=True).start()
    parts: list[str] = []
    try:
        while True:
            try:
                item, arrived_at = arrivals.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                return observed(OUTCOME_UNKNOWN, "provider_timeout")
            if arrived_at > deadline:
                return observed(OUTCOME_UNKNOWN, "provider_timeout")
            if isinstance(item, str):
                parts.append(item)
                if first_visible_text_at is None and item.strip():
                    first_visible_text_at = datetime.now(timezone.utc)
                if on_delta is not None:
                    on_delta(item)
                continue
            if isinstance(item, _Ended):
                text = "".join(parts)
                if text.strip():
                    return observed(Outcome("completed", text=text))
                return observed(PROVIDER_FAILED, "provider_failure")
            if isinstance(item, ProviderRateLimited):
                return observed(PROVIDER_FAILED, "provider_http_429")
            if isinstance(item, ProviderTimeout):
                return observed(OUTCOME_UNKNOWN, "provider_timeout")
            if isinstance(item, ProviderStreamInterrupted):
                return observed(PROVIDER_FAILED, "provider_stream_interrupted")
            if isinstance(item, ProviderFailed):
                return observed(
                    PROVIDER_FAILED, "provider_stream_interrupted" if first_visible_text_at else "provider_failure"
                )
            logger.error("Provider raised an unexpected error, job_id=%s, %s", job_id, SafeError.of(item))
            return observed(
                OUTCOME_UNKNOWN, "provider_stream_interrupted" if first_visible_text_at else "provider_error"
            )
    finally:
        stop.set()


def run_next(
    session_factory: Callable[[], Session],
    provider: AnswerProvider,
    ledger: QuotaLedger,
    user_id: int,
    *,
    time_limit: float = ANSWER_TIME_LIMIT_SECONDS,
    notify: Notify | None = None,
    on_delta: OnDelta | None = None,
) -> bool:
    """Run the member's next job if the execution right is free; False when nothing started.

    Every line carries the job ID that admission logged, from the start to the stored
    outcome, its quota resolution and the notification. A failure is logged with the
    `Stage` it stopped at before it is raised (`store` as "Job outcome not stored", which
    also covers the quota resolved in that transaction); a job that stopped after its
    start stays running until recovery interrupts it.
    """
    stage: Stage = "claim"
    job_id: int | None = None
    try:
        with session_factory() as session:
            claimed, changes = chat_queue.claim_next(session, ledger, user_id)
            session.commit()
        # Jobs that recovery or expiry ended under the same lock.
        chat_queue.log_quota(changes)
        stage = "start_notify"
        if notify is not None and changes.job_ids:
            notify(changes.job_ids)
        if claimed is None:
            return False
        job_id = started = claimed.job_id
        stage = "generate"
        logger.info("Job started, job_id=%s, answer_id=%s", job_id, claimed.answer_message_id)
        called_at = time.monotonic()
        delta = None if on_delta is None else (lambda text: on_delta(started, text))
        outcome = generate(provider, claimed.context, time_limit=time_limit, on_delta=delta, job_id=job_id)
        logger.info(
            "Provider call ended, job_id=%s, outcome=%s, elapsed_ms=%s",
            job_id,
            outcome.error_code or outcome.status,
            round((time.monotonic() - called_at) * 1000),
        )
        stage = "store"
        try:
            with session_factory() as session:
                finished = chat_queue.finish(session, ledger, started, claimed.run_token, outcome)
                session.commit()
        except Exception as error:
            # The outcome is not stored: the job stays running and recovery interrupts it later.
            logger.error(
                "Job outcome not stored, job_id=%s, outcome=%s, %s",
                job_id,
                outcome.error_code or outcome.status,
                SafeError.of(error),
            )
            raise
        if finished is None:
            # `finish` already logged the late result; nothing was stored or resolved.
            return True
        logger.info(
            "Job outcome stored, job_id=%s, outcome=%s, answer_id=%s",
            job_id,
            outcome.error_code or outcome.status,
            claimed.answer_message_id,
        )
        chat_queue.log_quota(finished)
        stage = "outcome_notify"
        if notify is not None:
            notify(finished.job_ids)
        return True
    except Exception as error:
        if stage != "store":
            logger.error(
                "Job run stopped, user_id=%s, job_id=%s, stage=%s, %s", user_id, job_id, stage, SafeError.of(error)
            )
        raise


class ChatJobWorker:
    """Poll for members with work and drain each member's queue on its own pool thread."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        provider: AnswerProvider,
        ledger: QuotaLedger,
        *,
        max_members: int = 4,
        poll_seconds: float = 1.0,
        notify: MemberNotify | None = None,
        on_delta: MemberDelta | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._provider = provider
        self._ledger = ledger
        self._max_members = max_members
        self._poll_seconds = poll_seconds
        self._notify = notify
        self._on_delta = on_delta
        self._pool = ThreadPoolExecutor(max_workers=max_members, thread_name_prefix="chat-job")
        self._busy: set[int] = set()
        self._busy_lock = threading.Lock()
        self._last_dispatched = 0
        self._wake = threading.Event()
        self._stopping = threading.Event()
        self._loop: threading.Thread | None = None
        # When a poll last succeeded (monotonic seconds); readiness reads it (#72).
        self._last_poll: float | None = None

    def status(self, *, stale_after: float) -> str:
        """`ok` while polling; otherwise `not_started`, `stopped`, `starting` (no poll yet) or `stalled`."""
        if self._loop is None:
            return "not_started"
        if self._stopping.is_set() or not self._loop.is_alive():
            return "stopped"
        last_poll = self._last_poll
        if last_poll is None:
            return "starting"
        if time.monotonic() - last_poll > stale_after:
            return "stalled"
        return "ok"

    def start(self) -> None:
        self._loop = threading.Thread(target=self._run, name="chat-job-poll", daemon=True)
        self._loop.start()

    def wake(self) -> None:
        """Look for work now, for example right after an admission commits."""
        self._wake.set()

    def stop(self, *, timeout: float | None = None) -> None:
        """Stop polling and wait for running jobs; a job cut off here is recovered after a restart."""
        self._stopping.set()
        self._wake.set()
        if self._loop is not None:
            self._loop.join(timeout)
        self._pool.shutdown(wait=True)

    def tick(self) -> list[int]:
        """Dispatch the members with work that this worker is not already running; return them."""
        with self._session_factory() as session:
            members = chat_queue.members_with_work(session)
            session.rollback()
        dispatched = []
        with self._busy_lock:
            # The repository returns member IDs in ascending order.
            pivot = bisect_right(members, self._last_dispatched)
            for user_id in (*members[pivot:], *members[:pivot]):
                if len(self._busy) >= self._max_members:
                    break
                if user_id in self._busy:
                    continue
                self._busy.add(user_id)
                dispatched.append(user_id)
                self._last_dispatched = user_id
        for user_id in dispatched:
            self._pool.submit(self._drain, user_id)
        return dispatched

    def _drain(self, user_id: int) -> None:
        """Run one job per dispatch so a backlogged member yields its slot to others."""
        notify = None if self._notify is None else partial(self._notify, user_id)
        on_delta = None if self._on_delta is None else partial(self._on_delta, user_id)
        started = False
        try:
            if not self._stopping.is_set():
                started = run_next(
                    self._session_factory,
                    self._provider,
                    self._ledger,
                    user_id,
                    notify=notify,
                    on_delta=on_delta,
                )
        except Exception as error:
            # Never the exception text or traceback: a database error carries its SQL and bound values.
            logger.error("Chat job run failed, user_id=%s, %s", user_id, SafeError.of(error))
        finally:
            with self._busy_lock:
                self._busy.discard(user_id)
            if started:
                self.wake()

    def _run(self) -> None:
        while not self._stopping.is_set():
            try:
                self.tick()
                self._last_poll = time.monotonic()
            except Exception as error:
                logger.error("Chat job poll failed, %s", SafeError.of(error))
            self._wake.wait(self._poll_seconds)
            self._wake.clear()
