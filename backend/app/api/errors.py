"""Convert expected API failures into safe, stable public responses."""

import logging
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app.api.cookies import AuthCookieError, clear_auth_cookies
from app.observability import FailureDetails, error_types, request_trace_id
from app.schemas.errors import ErrorDetail, ErrorResponse
from app.security.login_limits import LoginRateLimited
from app.security.settings import AuthSettings

logger = logging.getLogger(__name__)

# 연결·조회 시간 제한·풀 대기는 503, 다른 DB 오류는 원래 예외를 유지한다.
DATABASE_UNAVAILABLE = (OperationalError, InterfaceError, PoolTimeoutError)
ApiErrorCode = Literal[
    "operator_forbidden",
    "local_email_exists",
    "csrf_failed",
    "refresh_race",
    "temporarily_unavailable",
    "unauthenticated",
    "not_found",
    "rate_limited",
    "registration_rate_limited",
    "registration_busy",
    "email_verification_invalid",
    "request_key_conflict",
    "retry_not_allowed",
    "retry_not_latest",
    "queue_full",
    "retry_queue_full",
    "job_not_cancelable",
    "skip_not_allowed",
    "quota_exceeded",
    "attempt_too_soon",
]
# 다시 요청할 수 있을 때까지의 초를 `Retry-After`로 반드시 알리는 회원 채팅 거부.
_CHAT_WAITS: frozenset[ApiErrorCode] = frozenset({"quota_exceeded", "attempt_too_soon"})
_REGISTRATION_WAITS: frozenset[ApiErrorCode] = frozenset({"registration_rate_limited", "registration_busy"})

_API_ERRORS: dict[ApiErrorCode, tuple[int, str]] = {
    "operator_forbidden": (403, "운영자 권한이 필요합니다."),
    "local_email_exists": (409, "이미 가입된 이메일입니다."),
    "csrf_failed": (403, "요청 출처 또는 CSRF 값을 확인해 주세요."),
    "refresh_race": (409, "다른 요청에서 인증 정보를 갱신했습니다. 잠시 후 다시 시도해 주세요."),
    "temporarily_unavailable": (503, "일시적으로 서비스를 이용할 수 없습니다."),
    "unauthenticated": (401, "로그인이 필요합니다."),
    "not_found": (404, "찾을 수 없습니다."),
    "rate_limited": (429, "로그인 시도가 너무 많습니다. 잠시 후 다시 시도해 주세요."),
    "registration_rate_limited": (429, "가입 요청이 많습니다. {retry_after}초 후 다시 시도해 주세요."),
    "registration_busy": (503, "다른 가입 요청을 처리하고 있습니다. {retry_after}초 후 다시 시도해 주세요."),
    "email_verification_invalid": (
        400,
        "이메일 확인 코드가 없거나 만료되었습니다. 메일을 다시 요청하거나 이미 가입했다면 로그인해 주세요.",
    ),
    "request_key_conflict": (409, "같은 요청 키로 다른 질문을 보낼 수 없습니다."),
    "retry_not_allowed": (409, "이 답변은 다시 시도할 수 없습니다. 대화 기록을 확인해 주세요."),
    "retry_not_latest": (409, "가장 최근 질문만 다시 시도할 수 있습니다. 새 질문으로 보내 주세요."),
    "queue_full": (409, "대기 중인 질문이 많습니다. 답변을 받은 뒤 다시 보내 주세요."),
    "retry_queue_full": (409, "다른 재시도가 대기 중입니다."),
    "job_not_cancelable": (409, "이미 실행 중이거나 끝난 질문은 취소할 수 없습니다."),
    "skip_not_allowed": (409, "지금은 건너뛸 수 없습니다. 대기 중인 재시도가 있으면 먼저 취소해 주세요."),
    "quota_exceeded": (429, "질문 한도를 모두 사용했습니다. 초기화 뒤에 다시 시도해 주세요."),
    "attempt_too_soon": (429, "잠시 후 다시 보내 주세요."),
}
_VALIDATION_MESSAGES = {
    "missing": "필수 값입니다.",
    "string_type": "문자열로 입력해 주세요.",
    "extra_forbidden": "허용하지 않은 필드가 포함되어 있습니다.",
    "json_invalid": "올바른 JSON 본문을 보내 주세요.",
}
_LOCATIONS = {"body", "path", "query", "header", "cookie"}
_PUBLIC_FIELDS = {
    "email",
    "password",
    "verification_token",
    "limit",
    "before_id",
    "after_id",
    "conversation_id",
    "message_id",
    "content",
    "request_key",
    "retry_key",
    "return_to",
    "job_id",
    "since",
}


class ApiError(Exception):
    """예상 가능한 오류는 내부 메시지 대신 정해진 코드를 사용한다."""

    def __init__(
        self,
        code: ApiErrorCode,
        *,
        failure: FailureDetails | None = None,
        retry_after: int | None = None,
        clear_cookies: bool = False,
    ) -> None:
        if code == "rate_limited":
            if type(retry_after) is not int or retry_after < 1:
                raise ValueError("로그인 제한에는 양의 정수 대기 시간이 필요합니다.")
        elif code == "refresh_race":
            if type(retry_after) is not int or retry_after != 1:
                raise ValueError("refresh 경합에는 1초 대기 시간이 필요합니다.")
        elif code in _CHAT_WAITS:
            if type(retry_after) is not int or retry_after < 1:
                raise ValueError("채팅 한도·간격 거부에는 양의 정수 대기 시간이 필요합니다.")
        elif code in _REGISTRATION_WAITS:
            if type(retry_after) is not int or retry_after < 1:
                raise ValueError("가입 제한에는 양의 정수 대기 시간이 필요합니다.")
        elif retry_after is not None:
            raise ValueError("대기 시간은 로그인·가입 제한, refresh 경합, 채팅 한도·간격 오류에만 지정할 수 있습니다.")
        if clear_cookies and code != "unauthenticated":
            raise ValueError("인증 쿠키 만료는 폐기 커밋 후 인증 실패에만 지정할 수 있습니다.")
        self.code = code
        self.status_code, self.public_message = _API_ERRORS[code]
        if code in _REGISTRATION_WAITS:
            self.public_message = self.public_message.format(retry_after=retry_after)
        self.failure = failure
        self.retry_after = retry_after
        self.clear_cookies = clear_cookies
        super().__init__(code)


def unauthenticated() -> ApiError:
    return ApiError("unauthenticated")


def not_found() -> ApiError:
    """없는 리소스와 다른 사용자의 리소스에 같은 오류를 반환한다."""
    return ApiError("not_found")


def request_key_conflict() -> ApiError:
    return ApiError("request_key_conflict")


def retry_not_allowed() -> ApiError:
    return ApiError("retry_not_allowed")


def retry_not_latest() -> ApiError:
    return ApiError("retry_not_latest")


def loggable(exc: Exception) -> str:
    """SQL·입력값 없이 예외 클래스와 SQLSTATE만 기록한다."""
    return error_types(exc)


def _error_response(
    status_code: int, code: str, message: str, fields: dict[str, str], trace_id: str | None = None
) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorDetail(code=code, message=message, fields=fields, trace_id=trace_id or str(uuid4()))
    )
    return JSONResponse(status_code=status_code, content=body.model_dump(mode="json"))


def api_error_body(error: ApiError, trace_id: str) -> ErrorResponse:
    """상태 코드를 이미 보낸 스트림에서 같은 오류 본문을 이벤트로 보낼 때 쓴다."""
    return ErrorResponse(error=ErrorDetail(code=error.code, message=error.public_message, trace_id=trace_id))


def database_unavailable_body(exc: Exception, trace_id: str) -> ErrorResponse:
    # 응답과 로그를 같은 trace ID로 연결하며, 예외 원문은 기록하지 않는다.
    logger.error("Database unavailable, trace_id=%s, error=%s", trace_id, loggable(exc))
    return ErrorResponse(
        error=ErrorDetail(code="temporarily_unavailable", message="잠시 후 다시 시도해 주세요.", trace_id=trace_id)
    )


async def api_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ApiError):
        raise exc
    trace_id = request_trace_id(request)
    cookie_operation = {
        "/api/auth/csrf": "csrf",
        "/api/auth/refresh": "refresh",
        "/api/auth/logout": "logout",
    }.get(request.url.path)
    if cookie_operation is not None and exc.failure is None:
        logger.warning("event=%s_rejected trace_id=%s code=%s", cookie_operation, trace_id, exc.code)
    if exc.failure is not None:
        operation = {
            "/api/auth/login": "login",
            "/api/auth/register": "registration",
            "/api/auth/csrf": "csrf",
            "/api/auth/refresh": "refresh",
            "/api/auth/logout": "logout",
        }.get(request.url.path, "authentication")
        logger.error(
            "event=%s_failed trace_id=%s stage=%s error_type=%s",
            operation,
            trace_id,
            exc.failure.stage,
            exc.failure.error_type,
        )
    response = _error_response(exc.status_code, exc.code, exc.public_message, {}, trace_id=trace_id)
    if exc.code == "unauthenticated":
        response.headers["WWW-Authenticate"] = "Bearer"
    if exc.retry_after is not None:
        response.headers["Retry-After"] = str(exc.retry_after)
    if exc.clear_cookies:
        settings = getattr(request.app.state, "auth_settings", None)
        if isinstance(settings, AuthSettings):
            try:
                clear_auth_cookies(response, settings)
            except (AuthCookieError, ValueError, TypeError, OverflowError) as cookie_error:
                logger.error(
                    "event=authentication_cookie_failed trace_id=%s error_type=%s",
                    trace_id,
                    type(cookie_error).__name__,
                )
                # 부분적으로 준비한 쿠키 만료 헤더를 버리고 인증 정보 없는 503을 반환한다.
                response = _error_response(
                    503,
                    "temporarily_unavailable",
                    _API_ERRORS["temporarily_unavailable"][1],
                    {},
                    trace_id=trace_id,
                )
    if request.url.path.startswith("/api/auth/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    return response


async def login_rate_limit_handler(request: Request, exc: Exception) -> JSONResponse:
    """제한 모듈의 오류를 공통 429 응답으로 바꾼다."""
    if not isinstance(exc, LoginRateLimited):
        raise exc
    return await api_error_handler(request, ApiError("rate_limited", retry_after=exc.retry_after))


async def validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):
        raise exc
    fields: dict[str, str] = {}
    for error in exc.errors():
        location = error.get("loc", ())
        root = location[0] if location and location[0] in _LOCATIONS else "body"
        # 임의 필드명·중첩 키는 숨기고, 공개 필드명만 표시한다.
        field = root
        if error.get("type") != "extra_forbidden" and len(location) > 1 and location[1] in _PUBLIC_FIELDS:
            field = location[1]
        message = _VALIDATION_MESSAGES.get(error.get("type", ""), "입력값을 확인해 주세요.")
        fields.setdefault(field, message)
    return _error_response(422, "validation_error", "요청을 확인해 주세요.", fields, trace_id=request_trace_id(request))


async def database_unavailable_handler(request: Request, exc: Exception) -> JSONResponse:
    body = database_unavailable_body(exc, request_trace_id(request))
    return JSONResponse(status_code=503, content=body.model_dump(mode="json"))


def register_error_handlers(app: FastAPI) -> None:
    """입력·예상 오류와 DB 연결 실패 핸들러를 등록한다."""
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(LoginRateLimited, login_rate_limit_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    for kind in DATABASE_UNAVAILABLE:
        app.add_exception_handler(kind, database_unavailable_handler)
