"""Standard SMTP only. No debug output, fallback delivery, or secret-bearing exceptions."""

from dataclasses import dataclass, field
from email.message import EmailMessage
import ipaddress
import os
import smtplib
import ssl
from collections.abc import Mapping


class MailUnavailable(Exception):
    pass


@dataclass(frozen=True)
class SmtpSettings:
    host: str
    port: int
    sender: str
    mode: str
    username: str = field(repr=False)
    password: str = field(repr=False)

    @classmethod
    def from_env(cls, values: Mapping[str, str] | None = None) -> "SmtpSettings":
        v = os.environ if values is None else values
        try:
            host, sender, mode = v["SIGNUP_SMTP_HOST"], v["SIGNUP_SMTP_FROM"], v["SIGNUP_SMTP_MODE"]
            port = int(v["SIGNUP_SMTP_PORT"])
            username, password = v.get("SIGNUP_SMTP_USERNAME", ""), v.get("SIGNUP_SMTP_PASSWORD", "")
            if not host or not 1 <= port <= 65535 or mode not in {"starttls", "tls", "local"}:
                raise ValueError
            if any(c in host + sender for c in "\r\n") or "@" not in sender or not sender.isascii():
                raise ValueError
            if bool(username) != bool(password):
                raise ValueError
            if mode == "local" and (not ipaddress.ip_address(host).is_loopback or username or password):
                raise ValueError
            return cls(host, port, sender, mode, username, password)
        except (KeyError, ValueError):
            raise MailUnavailable("Signup mail is not configured") from None


def send_verification(settings: SmtpSettings, recipient: str, token: str) -> None:
    message = EmailMessage()
    message["From"] = settings.sender
    message["To"] = recipient
    message["Subject"] = "Next-Stop-Siren 이메일 소유 확인"
    message.set_content(
        "가입 화면에 아래 확인 코드를 붙여넣고 본인의 새 비밀번호를 입력하세요.\n"
        "10분 동안 한 번만 사용할 수 있습니다. 요청하지 않았다면 무시하세요.\n\n" + token
    )
    client: smtplib.SMTP | None = None
    try:
        if settings.mode == "tls":
            client = smtplib.SMTP_SSL(settings.host, settings.port, timeout=5, context=ssl.create_default_context())
        else:
            client = smtplib.SMTP(settings.host, settings.port, timeout=5)
            if settings.mode == "starttls":
                client.starttls(context=ssl.create_default_context())
        if settings.username:
            client.login(settings.username, settings.password)
        refused = client.send_message(message)
        if refused:
            raise MailUnavailable
    except (OSError, smtplib.SMTPException, ValueError, MailUnavailable):
        raise MailUnavailable("Signup mail could not be delivered") from None
    finally:
        if client is not None:
            try:
                client.close()
            except OSError:
                pass
