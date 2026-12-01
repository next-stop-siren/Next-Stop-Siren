"""Deliver real SMTP locally using stdlib only; never contact external mail servers."""

from contextlib import contextmanager
from email import policy
from email.parser import BytesParser
import logging
from socketserver import StreamRequestHandler, ThreadingTCPServer
from threading import Thread
from unittest.mock import Mock, patch

import pytest

from app.integrations.signup_mail import MailUnavailable, SmtpSettings, send_verification


@contextmanager
def local_mailbox():
    messages = []

    class Handler(StreamRequestHandler):
        def handle(self):
            self.wfile.write(b"220 fixture SMTP\r\n")
            while line := self.rfile.readline():
                command = line.split(b" ", 1)[0].strip().upper()
                if command in {b"EHLO", b"HELO"}:
                    self.wfile.write(b"250-fixture\r\n250 SMTPUTF8\r\n")
                elif command == b"DATA":
                    self.wfile.write(b"354 send message\r\n")
                    data = b""
                    while (piece := self.rfile.readline()) != b".\r\n":
                        if not piece:
                            return
                        data += piece
                    messages.append(BytesParser(policy=policy.default).parsebytes(data))
                    self.wfile.write(b"250 accepted\r\n")
                elif command == b"QUIT":
                    self.wfile.write(b"221 bye\r\n")
                    return
                else:
                    self.wfile.write(b"250 OK\r\n")

    server = ThreadingTCPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1], messages
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_actual_local_smtp_delivery_and_no_address_or_token_logs(caplog):
    caplog.set_level(logging.DEBUG)
    with local_mailbox() as (port, messages):
        settings = SmtpSettings.from_env(
            {
                "SIGNUP_SMTP_HOST": "127.0.0.1",
                "SIGNUP_SMTP_PORT": str(port),
                "SIGNUP_SMTP_MODE": "local",
                "SIGNUP_SMTP_FROM": "sender@example.test",
            }
        )
        send_verification(settings, "owner@example.test", "fixture-one-time-proof")
        assert len(messages) == 1
        assert messages[0]["To"] == "owner@example.test"
        assert "fixture-one-time-proof" in messages[0].get_content()
    for private in ["sender@example.test", "owner@example.test", "fixture-one-time-proof"]:
        assert private not in caplog.text


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"SIGNUP_SMTP_HOST": "mail.example.test", "SIGNUP_SMTP_MODE": "local"},
        {"SIGNUP_SMTP_HOST": "127.0.0.1", "SIGNUP_SMTP_MODE": "invalid"},
        {"SIGNUP_SMTP_HOST": "127.0.0.1", "SIGNUP_SMTP_MODE": "local", "SIGNUP_SMTP_USERNAME": "secret"},
        {"SIGNUP_SMTP_HOST": "127.0.0.1", "SIGNUP_SMTP_MODE": "local", "SIGNUP_SMTP_FROM": "a@b.test\r\nBcc:x@y.test"},
    ],
)
def test_settings_fail_closed_without_echo(values):
    base = {
        "SIGNUP_SMTP_HOST": "127.0.0.1",
        "SIGNUP_SMTP_PORT": "1025",
        "SIGNUP_SMTP_MODE": "local",
        "SIGNUP_SMTP_FROM": "sender@example.test",
    }
    supplied = {} if not values else {**base, **values}
    with pytest.raises(MailUnavailable) as caught:
        SmtpSettings.from_env(supplied)
    assert str(caught.value) == "Signup mail is not configured"


def test_tls_failure_never_sends_or_falls_back(caplog):
    import smtplib

    client = Mock()
    client.starttls.side_effect = smtplib.SMTPNotSupportedError("private-address@example.test")
    settings = SmtpSettings(
        "smtp.example.test", 587, "sender@example.test", "starttls", "private-user", "private-password"
    )
    with patch("app.integrations.signup_mail.smtplib.SMTP", return_value=client):
        with pytest.raises(MailUnavailable) as caught:
            send_verification(settings, "owner@example.test", "private-proof")
    client.login.assert_not_called()
    client.send_message.assert_not_called()
    client.close.assert_called_once()
    assert "private" not in str(caught.value) and "private" not in caplog.text


def test_authenticated_tls_transport_uses_verified_context():
    client = Mock()
    client.send_message.return_value = {}
    settings = SmtpSettings("smtp.example.test", 465, "sender@example.test", "tls", "fixture-user", "fixture-password")
    with patch("app.integrations.signup_mail.smtplib.SMTP_SSL", return_value=client) as connect:
        send_verification(settings, "owner@example.test", "fixture-proof")
    context = connect.call_args.kwargs["context"]
    assert context.check_hostname and context.verify_mode == 2
    client.login.assert_called_once_with("fixture-user", "fixture-password")
    assert "fixture-password" not in repr(settings)
