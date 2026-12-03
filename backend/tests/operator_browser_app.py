"""Local synthetic operator browser fixture. No database, provider or real credentials.

Database authorization is a synthetic flag lookup here; real DB/CLI coverage is separate.
Only launched by the explicit operator browser config, never app.main production.
"""

import base64
import os

from app.main import create_app
from unittest.mock import Mock
import app.api.operator as operator_api
from app.readiness import Readiness
from app.security.settings import AuthSettings
from app.security.tokens import issue_access_token

if os.environ.get("OPS_BROWSER_FIXTURE") != "synthetic-local-only":
    raise RuntimeError("operator browser fixture requires explicit opt-in")

os.environ["CHAT_WORKER"] = "off"
os.environ["CHAT_PROVIDER"] = "mock"

settings = AuthSettings.from_env(
    {
        **{
            name: base64.b64encode(bytes([index]) * 32).decode()
            for index, name in enumerate(
                ("AUTH_ACCESS_KEY", "AUTH_REFRESH_KEY", "AUTH_REFRESH_DIGEST_KEY", "AUTH_CSRF_KEY"), start=1
            )
        },
        "AUTH_ENV": "development",
        "AUTH_ACCESS_KID": "test-access-v1",
        "AUTH_REFRESH_KID": "test-refresh-v1",
        "AUTH_JWT_ISSUER": "fixture-issuer",
        "AUTH_JWT_AUDIENCE": "fixture-api",
        "AUTH_API_ORIGIN": "http://127.0.0.1:8000",
        "AUTH_ALLOWED_ORIGINS": "http://127.0.0.1:5173",
        "AUTH_COOKIE_SECURE": "false",
    }
)
app = create_app(settings)
app.dependency_overrides[operator_api.operator_session] = lambda: Mock()
operator_api.is_admin = lambda session, user_id: user_id == 101
app.state.readiness_check = lambda: Readiness("ok", "ok", "ok", "disabled")
tokens = {str(member): issue_access_token(member, settings).token for member in (101, 202)}
