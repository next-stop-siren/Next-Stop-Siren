"""Shared conversation api helpers; no test-module dependencies."""

import asyncio


from datetime import datetime

from types import SimpleNamespace

import httpx


from app.api.auth import current_user_id


from app.main import app


def message(message_id: int, role: str, status: str, created: datetime, **fields) -> SimpleNamespace:
    values = {
        "content": None,
        "request_key": None,
        "reply_to_message_id": None,
        "attempt_no": None,
        "retry_key": None,
        "error_code": None,
        "updated_at": created,
        "completed_at": None,
    }
    return SimpleNamespace(id=message_id, role=role, status=status, created_at=created, **{**values, **fields})


def sign_in(user_id: int) -> None:
    """Stand in for access token verification with an already verified user ID."""
    app.dependency_overrides[current_user_id] = lambda: user_id


def call(method: str, path: str, **kwargs) -> httpx.Response:
    async def send() -> httpx.Response:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            return await client.request(method, path, **kwargs)

    return asyncio.run(send())


def error_of(response: httpx.Response) -> dict:
    """The error body without its per-response trace ID."""
    error = response.json()["error"]
    assert set(error) == {"code", "message", "fields", "trace_id"}
    assert isinstance(error.pop("trace_id"), str)
    return error


def ids(response: httpx.Response) -> list[str]:
    return [item["id"] for item in response.json()["items"]]
