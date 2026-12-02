"""Operator contract using real signed access tokens; no DB or external services."""

import base64
import importlib.util
import json
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.api.operator import operator_session
from app.operator_status import MAX_EVENTS, RETENTION_SECONDS, project_journal, read_feed
from app.readiness import Readiness
from app.security.tokens import issue_access_token

NOW = 1_800_000_000


def journal(at, result="HTTP_200", active=False, scope="prod", **extra):
    return (
        json.dumps(
            {
                "MESSAGE": json.dumps(
                    {
                        "scope": scope,
                        "last": {"at": at, "result": result},
                        "consecutive_failures": 3 if active else 0,
                        "active_incident": active,
                        "pending": 0,
                        "head": None,
                        "confirmed_sent": 1,
                        **extra,
                    }
                )
            }
        ).encode()
        + b"\n"
    )


def fixture_feed():
    return project_journal(journal(NOW - 300) + journal(NOW - 200, "HTTP_503", True) + journal(NOW - 100), now=NOW)


@pytest.fixture
def operator_client(auth_settings, monkeypatch):
    monkeypatch.setenv("OPS_OPERATOR_IDS", "9007199254740993")
    monkeypatch.delenv("OPS_STATUS_FILE", raising=False)
    app = create_app(auth_settings)
    app.state.admin_flags = {9007199254740993: True}
    app.dependency_overrides[operator_session] = lambda: Mock()
    monkeypatch.setattr("app.api.operator.is_admin", lambda session, user_id: app.state.admin_flags.get(user_id, False))
    app.state.readiness_check = Mock(return_value=Readiness("ok", "ok", "ok", "ok"))
    with TestClient(app) as client:
        yield client, app, auth_settings


def bearer(user_id, settings):
    return {"Authorization": "Bearer " + issue_access_token(user_id, settings).token}


def test_default_deny_and_no_health_or_file_access(operator_client, monkeypatch):
    client, app, settings = operator_client
    reader = Mock(side_effect=AssertionError("unauthorized file access"))
    monkeypatch.setattr("app.api.operator.read_feed", reader)
    for ids in (None, "", "101, fixture@example.test", "01", "101,", "9223372036854775808", "101, 202"):
        if ids is None:
            monkeypatch.delenv("OPS_OPERATOR_IDS", raising=False)
        else:
            monkeypatch.setenv("OPS_OPERATOR_IDS", ids)
        response = client.get(
            "/api/operator/status?user_id=101&operator=true",
            headers={**bearer(101, settings), "X-Operator": "true", "X-Email": "operator@example.test"},
        )
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "operator_forbidden"
    app.state.readiness_check.assert_not_called()
    reader.assert_not_called()


def test_anonymous_forged_and_unlisted_tokens(operator_client):
    client, app, settings = operator_client
    assert client.get("/api/operator/status").status_code == 401
    assert client.get("/api/operator/status", headers=bearer(101, settings)).status_code == 403
    token = issue_access_token(101, settings).token
    header, payload, signature = token.split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    claims["sub"] = "9007199254740993"
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    assert (
        client.get(
            "/api/operator/status", headers={"Authorization": f"Bearer {header}.{payload}.{signature}"}
        ).status_code
        == 401
    )
    app.state.readiness_check.assert_not_called()


def test_authorized_bigint_contract_revocation_and_safe_readiness(operator_client, monkeypatch):
    client, app, settings = operator_client
    app.state.readiness_check.return_value = Readiness("unavailable", "ok", "unknown", "disabled", error="SECRET SQL")
    headers = bearer(9007199254740993, settings)
    response = client.get("/api/operator/status", headers=headers)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["ready"] is False
    assert response.json()["health"] == "ok"
    assert response.json()["monitor"] == {"status": "missing", "data": None}
    assert set(response.json()["checks"]) == {"database", "auth", "schema", "worker"}
    assert "SECRET" not in response.text and "9007199254740993" not in response.text
    app.state.admin_flags[9007199254740993] = False
    assert client.get("/api/operator/status", headers=headers).status_code == 403


def test_real_summary_transitions_and_sanitization():
    raw = b"not json\n" + journal(NOW - 400, active=True, result="HTTP_503")
    raw += journal(NOW - 300) + journal(
        NOW - 200, active=True, result="TIMEOUT", head={"id": "SECRET", "delivery": "https://secret"}
    )
    raw += journal(NOW - 100) + journal(NOW, active=True, scope="test")
    feed = project_journal(raw, now=NOW)
    assert feed["events"] == [
        {"at": NOW - 300, "kind": "recovery"},
        {"at": NOW - 200, "kind": "incident"},
        {"at": NOW - 100, "kind": "recovery"},
    ]
    assert feed["observed_at"] == NOW - 100
    assert "SECRET" not in json.dumps(feed) and "https" not in json.dumps(feed)
    # First already-active sample does not invent an incident start.
    assert project_journal(journal(NOW, active=True), now=NOW)["events"] == []


def test_bounds_and_retention():
    raw = journal(NOW - RETENTION_SECONDS - 1, active=True)
    raw += b"".join(journal(NOW - 300 + index, active=bool(index % 2)) for index in range(250))
    feed = project_journal(raw, now=NOW)
    assert len(feed["events"]) == MAX_EVENTS
    assert feed["window_started_at"] == NOW - 300
    assert feed["events"][-1]["at"] == NOW - 51
    for raw in (b"x" * 2_097_153, b"\n" * 2001):
        with pytest.raises(ValueError):
            project_journal(raw, now=NOW)


def test_feed_missing_empty_stale_invalid_and_safe_file(tmp_path):
    path = tmp_path / "status.json"
    assert read_feed(str(path), now=NOW)["status"] == "missing"

    def write(value):
        path.write_text(json.dumps(value))
        path.chmod(0o640)

    write(project_journal(b"", now=NOW))
    assert read_feed(str(path), now=NOW)["status"] == "empty"
    write(fixture_feed())
    assert read_feed(str(path), now=NOW)["status"] == "fresh"
    assert read_feed(str(path), now=NOW + 601)["status"] == "stale"
    invalids = []
    for key, value in (
        ("extra", "SECRET"),
        ("probe_result", "https://SECRET"),
        ("generated_at", NOW + 100),
        ("events", [{"at": NOW, "kind": "SECRET"}]),
    ):
        feed = fixture_feed()
        feed[key] = value
        invalids.append(feed)
    for feed in invalids:
        write(feed)
        assert read_feed(str(path), now=NOW) == {"status": "invalid", "data": None}
    path.chmod(0o666)
    assert read_feed(str(path), now=NOW)["status"] == "invalid"
    path.chmod(0o640)
    link = tmp_path / "link"
    link.symlink_to(path)
    assert read_feed(str(link), now=NOW)["status"] == "invalid"
    assert read_feed(str(tmp_path), now=NOW)["status"] == "invalid"


def test_exporter_atomic_permissions_and_failure_preserves_previous(tmp_path, monkeypatch):
    source = Path(__file__).parents[2] / "deploy/export-operator-status.py"
    spec = importlib.util.spec_from_file_location("exporter", source)
    exporter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(exporter)
    path = tmp_path / "status.json"
    exporter.atomic_export(path, fixture_feed())
    before = path.stat().st_ino
    assert path.stat().st_mode & 0o777 == 0o640
    assert read_feed(str(path), now=NOW)["status"] == "fresh"
    exporter.atomic_export(path, project_journal(b"", now=NOW))
    assert path.stat().st_ino != before
    assert read_feed(str(path), now=NOW)["status"] == "empty"
    monkeypatch.setattr("sys.argv", [str(source), "--output", str(path)])
    monkeypatch.setattr(exporter, "journal_bytes", Mock(side_effect=ValueError("SECRET")))
    with pytest.raises(SystemExit) as exc:
        exporter.main()
    assert exc.value.code == 1
    assert read_feed(str(path), now=NOW)["status"] == "empty"


def test_env_ids_cannot_grant_and_database_failure_is_safe(operator_client, monkeypatch):
    from sqlalchemy.exc import OperationalError

    client, app, settings = operator_client
    app.state.admin_flags.clear()
    monkeypatch.setenv("OPS_OPERATOR_IDS", "9007199254740993")
    assert client.get("/api/operator/status", headers=bearer(9007199254740993, settings)).status_code == 403

    def failed(*_args):
        raise OperationalError("SECRET SQL", {}, RuntimeError("SECRET"))

    monkeypatch.setattr("app.api.operator.is_admin", failed)
    response = client.get("/api/operator/status", headers=bearer(9007199254740993, settings))
    assert response.status_code == 503 and "SECRET" not in response.text
    app.state.readiness_check.assert_not_called()


def test_authorized_api_reads_real_sanitized_fixture(operator_client, monkeypatch, tmp_path):
    client, _, settings = operator_client
    import time

    now = int(time.time())
    feed = project_journal(journal(now - 300) + journal(now - 200, "HTTP_503", True) + journal(now - 100), now=now)
    path = tmp_path / "status.json"
    path.write_text(json.dumps(feed))
    path.chmod(0o640)
    monkeypatch.setenv("OPS_STATUS_FILE", str(path))
    response = client.get("/api/operator/status", headers=bearer(9007199254740993, settings))
    assert response.json()["monitor"] == {"status": "fresh", "data": feed}


def test_exporter_reads_bounded_subprocess_stdout_without_shell(monkeypatch):
    import subprocess
    import sys

    source = Path(__file__).parents[2] / "deploy/export-operator-status.py"
    spec = importlib.util.spec_from_file_location("exporter_subprocess", source)
    exporter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(exporter)
    popen = subprocess.Popen
    seen = []

    def fixture_popen(args, **kwargs):
        seen.append(args)
        # A real child process emits the actual monitor summary envelope.
        return popen([sys.executable, "-c", f"import sys; sys.stdout.buffer.write({journal(NOW)!r})"], **kwargs)

    monkeypatch.setattr(exporter.subprocess, "Popen", fixture_popen)
    assert exporter.journal_bytes() == journal(NOW)
    assert seen == [
        [
            "/usr/bin/journalctl",
            "--unit=nss-ready-alert76.service",
            "--since=-7days",
            "--lines=2000",
            "--output=json",
            "--output-fields=MESSAGE,__REALTIME_TIMESTAMP",
            "--no-pager",
        ]
    ]


@pytest.mark.parametrize("failure", ["oversized", "nonzero", "timeout"])
def test_exporter_subprocess_failure_bounds(monkeypatch, failure):
    import subprocess
    import sys

    source = Path(__file__).parents[2] / "deploy/export-operator-status.py"
    spec = importlib.util.spec_from_file_location("exporter_bounds", source)
    exporter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(exporter)
    popen = subprocess.Popen
    children = []

    def fixture_popen(args, **kwargs):
        script = {
            "oversized": "import sys; sys.stdout.buffer.write(b'x' * 2097153)",
            "nonzero": "raise SystemExit(1)",
            "timeout": "import time; time.sleep(30)",
        }[failure]
        child = popen([sys.executable, "-c", script], **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(exporter.subprocess, "Popen", fixture_popen)
    if failure == "timeout":
        clock = iter([0, 11])
        monkeypatch.setattr(exporter.time, "monotonic", lambda: next(clock))
    with pytest.raises(ValueError):
        exporter.journal_bytes()
    assert children[0].poll() is not None


def test_missing_database_configuration_is_safe_before_operator_data(auth_settings, monkeypatch):
    app = create_app(auth_settings)
    app.state.readiness_check = Mock()
    monkeypatch.setattr("app.db.get_session_factory", Mock(side_effect=RuntimeError("SECRET connection details")))
    with TestClient(app) as client:
        response = client.get("/api/operator/status", headers=bearer(101, auth_settings))
    assert response.status_code == 503 and "SECRET" not in response.text
    app.state.readiness_check.assert_not_called()
