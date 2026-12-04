"""Unit checks for running one chat job without a database (#52).

The provider is a fake; no network call is made. The queue service is replaced, so
these checks only cover what the runner does between the two transactions.
"""

import threading
import time
import uuid
from contextlib import contextmanager

import pytest

from app.integrations.provider import ContextMessage, ProviderFailed, ProviderTimeout
from app.services import chat_context, chat_queue, chat_runner
from app.services.chat_queue import Changes, Claimed, Outcome

CONTEXT = [ContextMessage("user", "질문")]


class Provider:
    def __init__(self, pieces=(), error=None, pause=0.0):
        self.pieces = pieces
        self.error = error
        self.pause = pause
        self.calls = 0

    def complete(self, messages, *, timeout_seconds):
        raise AssertionError("the runner streams")

    def stream(self, messages, *, timeout_seconds):
        self.calls += 1
        for piece in self.pieces:
            if self.pause:
                time.sleep(self.pause)
            yield piece
        if self.error is not None:
            raise self.error


def test_pieces_join_into_a_completed_answer_and_reach_on_delta():
    seen = []
    outcome = chat_runner.generate(Provider(("모의 ", "답변")), CONTEXT, on_delta=seen.append)
    assert outcome == Outcome("completed", text="모의 답변")
    assert seen == ["모의 ", "답변"]


@pytest.mark.parametrize(
    "values",
    [{"status": "completed"}, {"status": "completed", "text": "  "}, {"status": "failed", "text": "답변"}],
)
def test_a_completed_outcome_needs_text_and_only_it_has_text(values):
    # `messages` refuses a completed answer without content, so the mistake is caught before the database.
    with pytest.raises(ValueError):
        Outcome(**values)


def test_blank_answer_and_provider_failure_are_failed():
    assert chat_runner.generate(Provider((" ", "\n")), CONTEXT) == chat_queue.PROVIDER_FAILED
    assert chat_runner.generate(Provider(("조각",), ProviderFailed()), CONTEXT) == chat_queue.PROVIDER_FAILED


def test_timeout_and_unexpected_errors_leave_the_outcome_unknown():
    assert chat_runner.generate(Provider((), ProviderTimeout()), CONTEXT) == chat_queue.OUTCOME_UNKNOWN
    assert chat_runner.generate(Provider((), RuntimeError("boom")), CONTEXT) == chat_queue.OUTCOME_UNKNOWN


def test_a_provider_that_stops_sending_is_cut_off_at_the_time_limit():
    started = time.monotonic()
    outcome = chat_runner.generate(Provider(("늦은", "조각"), pause=1.0), CONTEXT, time_limit=0.2)
    assert outcome == chat_queue.OUTCOME_UNKNOWN
    assert time.monotonic() - started < 0.9


class Sessions:
    """Counts open fake sessions so a provider call can check that none is open."""

    def __init__(self):
        self.open = 0
        self.lock = threading.Lock()

    @contextmanager
    def __call__(self):
        with self.lock:
            self.open += 1
        try:
            yield self
        finally:
            with self.lock:
                self.open -= 1

    def commit(self):
        pass


def test_no_session_is_open_while_the_provider_runs(monkeypatch):
    sessions = Sessions()
    token = uuid.uuid4()
    finished = []
    open_during_call = []

    class CheckingProvider(Provider):
        def stream(self, messages, *, timeout_seconds):
            open_during_call.append(sessions.open)
            yield "답변"

    monkeypatch.setattr(
        chat_queue, "claim_next", lambda session, ledger, user_id: (Claimed(7, token, 70, CONTEXT), Changes([7]))
    )

    def finish(session, ledger, job_id, run_token, outcome):
        finished.append((job_id, run_token, outcome))
        return Changes([job_id])

    monkeypatch.setattr(chat_queue, "finish", finish)
    notified = []
    deltas = []
    ran = chat_runner.run_next(
        sessions, CheckingProvider(), object(), 101, notify=notified.append, on_delta=lambda *a: deltas.append(a)
    )

    assert ran is True
    assert open_during_call == [0]
    assert finished == [(7, token, Outcome("completed", text="답변"))]
    assert notified == [[7], [7]]
    assert deltas == [(7, "답변")]


class Commit(Exception):
    """The outcome's commit failed."""


def test_a_failed_outcome_commit_announces_nothing_and_never_calls_the_provider_again(monkeypatch):
    """No `completed` event without the stored answer; the job stays running for recovery (#53)."""
    token = uuid.uuid4()
    commits = []

    class FailingSessions(Sessions):
        def commit(self):
            commits.append(len(commits))
            if len(commits) == 2:
                raise Commit

    monkeypatch.setattr(
        chat_queue, "claim_next", lambda session, ledger, user_id: (Claimed(7, token, 70, CONTEXT), Changes([7]))
    )
    monkeypatch.setattr(chat_queue, "finish", lambda *args: Changes([7]))
    provider = Provider(("답변",))
    notified = []
    with pytest.raises(Commit):
        chat_runner.run_next(FailingSessions(), provider, object(), 101, notify=notified.append)
    # Only the start was announced, after its own commit.
    assert notified == [[7]] and provider.calls == 1


def test_the_worker_passes_the_member_to_its_callbacks(monkeypatch):
    calls = []

    def run_next(sessions, provider, ledger, user_id, *, notify, on_delta):
        notify([7])
        on_delta(7, "조각")
        return False

    monkeypatch.setattr(chat_runner, "run_next", run_next)
    worker = chat_runner.ChatJobWorker(
        Sessions(),  # type: ignore[arg-type]
        Provider(),
        object(),  # type: ignore[arg-type]
        notify=lambda *args: calls.append(("notify", *args)),
        on_delta=lambda *args: calls.append(("delta", *args)),
    )
    worker._drain(101)
    worker.stop(timeout=1)
    assert calls == [("notify", 101, [7]), ("delta", 101, 7, "조각")]


def test_nothing_runs_when_the_execution_right_is_taken(monkeypatch):
    provider = Provider(("답변",))
    monkeypatch.setattr(chat_queue, "claim_next", lambda session, ledger, user_id: (None, Changes()))
    assert chat_runner.run_next(Sessions(), provider, object(), 101) is False
    assert provider.calls == 0


@pytest.mark.parametrize(
    ("over_budget", "kept"),
    [(0, True), (1, False)],
    ids=["exact-input-budget", "oversized-history"],
)
def test_model_input_keeps_instruction_and_traffic_followup(over_budget, kept):
    question = "그러면 어떤 경우에 감속하나요?"
    history_question = "횡단보도 통행 기준은?"
    budget = chat_context.CONTEXT_CHAR_BUDGET
    instruction = chat_context.TRAFFIC_INSTRUCTION
    history_answer = "가" * (budget - len(instruction.content) - len(history_question) - len(question) + over_budget)
    history = [chat_context.ContextPair(history_question, history_answer)]
    built = chat_context.build_context(history, question)
    requests = []

    class CapturingProvider(Provider):
        def stream(self, messages, *, timeout_seconds):
            requests.append(list(messages))
            yield "모의 답변"

    assert chat_runner.generate(CapturingProvider(), built.messages) == Outcome("completed", text="모의 답변")
    expected = [instruction]
    if kept:
        expected.extend([ContextMessage("user", history_question), ContextMessage("assistant", history_answer)])
    expected.append(ContextMessage("user", question))
    assert requests == [expected]
    length = sum(len(message.content) for message in requests[0])
    assert length == built.characters == (budget if kept else len(instruction.content) + len(question))
