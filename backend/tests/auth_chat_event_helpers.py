"""Shared auth chat event helpers; no test-module dependencies."""

from contextlib import contextmanager

import json

import socket

import threading

import time

from types import SimpleNamespace


import httpx

import pytest

from sqlalchemy import select

import uvicorn

from app.models.chat_job import ChatJob


from app.models.quota import QuotaReservation

from app.integrations.provider import ProviderTimeout


from app.services import quota

from app.services.chat_runner import ChatJobWorker

from auth_chat_boundary_helpers import (
    boundary_database as boundary_database,
    members as members,
)

from auth_chat_helpers import bearer


@pytest.fixture
def live_api(members):
    app = members.users[0].client.app
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False, ws="none")
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 5
            while not server.started:
                assert thread.is_alive() and time.monotonic() < deadline, "HTTP server did not start"
                time.sleep(0.01)
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=5, trust_env=False) as client:
                yield SimpleNamespace(app=app, client=client)
        finally:
            server.should_exit = True
            thread.join(7)
            assert not thread.is_alive(), "HTTP server did not stop"


class Frames:
    def __init__(self, response, owner):
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        self.lines = response.iter_lines()
        self.owner = owner
        self.seen = []

    def next(self):
        event, data = None, None
        for line in self.lines:
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
            elif not line and event is not None:
                frame = (event, data)
                self.seen.append(frame)
                return frame
        raise AssertionError("SSE ended before the expected event")

    def until(self, predicate):
        for _ in range(40):
            frame = self.next()
            if predicate(*frame):
                return frame[1]
        raise AssertionError("Expected event not received")

    def assert_owned(self, factory):
        with factory() as reader:
            ids = {
                str(value) for value in reader.scalars(select(ChatJob.id).where(ChatJob.user_id == self.owner.user_id))
            }
        for event, data in self.seen:
            if event == "snapshot":
                for item in data["items"]:
                    assert item["job"]["id"] in ids
                    assert item["job"]["conversation_id"] == self.owner.conversation
            elif event == "job":
                assert data["job"]["id"] in ids
                assert data["job"]["conversation_id"] == self.owner.conversation
            elif event == "delta":
                assert data["job_id"] in ids


@contextmanager
def subscribe(api, actor, since=None):
    params = {} if since is None else {"since": since}
    with api.client.stream("GET", "/api/chat/events", headers=bearer(actor.token), params=params) as response:
        frames = Frames(response, actor)
        yield frames


def limits(api, actor):
    response = api.client.get("/api/chat/limits", headers=bearer(actor.token))
    assert response.status_code == 200
    return response.json()


def reservation_states(factory, actor):
    with factory() as reader:
        return list(reader.scalars(select(QuotaReservation.state).where(QuotaReservation.user_id == actor.user_id)))


class GatedProvider:
    def __init__(self, users):
        self.gates = {f"합성 질문 {actor.user_id}": threading.Event() for actor in users}

    def stream(self, messages, *, timeout_seconds):
        question = messages[-1].content
        yield f"{question} 임시 출력"
        if not self.gates[question].wait(timeout_seconds):
            raise ProviderTimeout()
        yield " 저장 완료"


@contextmanager
def running_worker(api, members):
    provider = GatedProvider(members.users)
    events = api.app.state.chat_events
    worker = ChatJobWorker(
        members.factory,
        provider,
        quota.MemberQuota(),
        poll_seconds=0.05,
        notify=events.notify,
        on_delta=events.delta,
    )
    events.attach(members.factory, worker)
    worker.start()
    try:
        yield provider
    finally:
        for gate in provider.gates.values():
            gate.set()
        worker.stop(timeout=5)
        events.detach()
