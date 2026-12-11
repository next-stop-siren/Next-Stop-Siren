"""Exercise the actual login route and its failure-limit boundaries."""

from unittest.mock import patch

import pytest
from fastapi import Request
from sqlalchemy.exc import OperationalError

from app.api.auth import request_client_ip, request_login_limiter
from app.api.errors import ApiError
from app.main import create_app
from app.services.login import InvalidCredentials, LoginUnavailable

from login_api_helpers import BODY, HEADERS, ORIGIN, PATH, login_client as login_client


@pytest.fixture
def email_key():
    with patch("app.services.login.local_email_key", side_effect=lambda session, email: email.lower()) as key:
        yield key


def test_email_variants_share_limits_and_return_safe_429(login_client, email_key) -> None:
    client, _, verify, _, _, clock = login_client
    verify.side_effect = InvalidCredentials()
    for index in range(5):
        email = BODY["email"] if index % 2 else " FIXTURE@EXAMPLE.TEST "
        response = client.post(PATH, json={**BODY, "email": email}, headers=HEADERS)
        assert response.status_code == 401
        assert "retry-after" not in response.headers
    response = client.post(PATH, json=BODY, headers=HEADERS)
    assert response.status_code == 429
    assert response.headers["retry-after"] == "600"
    assert response.headers["access-control-expose-headers"] == "Retry-After"
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert "set-cookie" not in response.headers
    error = response.json()["error"]
    assert set(error) == {"code", "message", "fields", "trace_id"}
    assert error["code"] == "rate_limited" and error["fields"] == {} and error["trace_id"]
    assert all(private not in response.text for private in (BODY["email"], BODY["password"], "192.0.2.1"))
    assert verify.call_count == 5
    assert all(call.args[1] == call.args[1].strip() for call in email_key.call_args_list)
    clock[0] = 600
    assert client.post(PATH, json=BODY, headers=HEADERS).status_code == 401


def test_internal_failures_do_not_consume_attempts(login_client) -> None:
    client, _, verify, _, _, _ = login_client
    verify.side_effect = LoginUnavailable()
    for _ in range(6):
        assert client.post(PATH, json=BODY, headers=HEADERS).status_code == 503
    verify.side_effect = InvalidCredentials()
    for _ in range(5):
        assert client.post(PATH, json=BODY, headers=HEADERS).status_code == 401
    assert client.post(PATH, json=BODY, headers=HEADERS).status_code == 429


def test_invalid_input_and_origin_do_not_consume_attempts(login_client, email_key) -> None:
    client, _, verify, _, _, _ = login_client
    for _ in range(6):
        assert client.post(PATH, json={**BODY, "password": "short"}, headers=HEADERS).status_code == 422
        assert client.post(PATH, json=BODY, headers={"Origin": "https://evil.test"}).status_code == 403
    verify.assert_not_called()
    email_key.assert_not_called()


def test_database_key_is_used_before_credential_lookup(login_client, email_key) -> None:
    client, session, verify, _, _, _ = login_client
    email_key.side_effect = None
    email_key.return_value = "db-comparison-key"
    verify.side_effect = InvalidCredentials()
    for _ in range(5):
        assert client.post(PATH, json=BODY, headers=HEADERS).status_code == 401
    alternate = {**BODY, "email": "alias@example.test"}
    assert client.post(PATH, json=alternate, headers=HEADERS).status_code == 429
    assert verify.call_count == 5
    email_key.assert_called_with(session, alternate["email"])


@pytest.mark.parametrize(
    "failure", [OperationalError("private SQL", None, RuntimeError("private")), ValueError("private")]
)
def test_email_key_failure_is_safe_and_skips_authentication(login_client, email_key, failure: Exception) -> None:
    client, _, verify, _, _, _ = login_client
    email_key.side_effect = failure
    response = client.post(PATH, json=BODY, headers=HEADERS)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "temporarily_unavailable"
    assert "private" not in response.text
    verify.assert_not_called()


@pytest.mark.parametrize("peer", [None, ("testclient", 123), ("not-an-ip", 123)])
def test_missing_or_invalid_peer_ip_is_unavailable(peer) -> None:
    request = Request({"type": "http", "client": peer, "headers": [(b"x-forwarded-for", b"192.0.2.1")]})
    with pytest.raises(ApiError) as caught:
        request_client_ip(request)
    assert caught.value.code == "temporarily_unavailable"


def test_each_app_has_an_independent_limiter(auth_settings) -> None:
    first = create_app(auth_settings)
    second = create_app(auth_settings)
    first_request = Request({"type": "http", "app": first})
    second_request = Request({"type": "http", "app": second})
    assert request_login_limiter(first_request) is request_login_limiter(first_request)
    assert request_login_limiter(first_request) is not request_login_limiter(second_request)
    del first.state.login_failure_limiter
    with pytest.raises(ApiError) as caught:
        request_login_limiter(first_request)
    assert caught.value.code == "temporarily_unavailable"


@pytest.mark.parametrize("retry_after", [None, 0, -1, True, 1.5, "600\r\nSet-Cookie: private"])
def test_rate_limit_error_requires_positive_integer_wait(retry_after) -> None:
    with pytest.raises(ValueError):
        ApiError("rate_limited", retry_after=retry_after)


def test_other_errors_do_not_accept_retry_after() -> None:
    with pytest.raises(ValueError):
        ApiError("unauthenticated", retry_after=600)
