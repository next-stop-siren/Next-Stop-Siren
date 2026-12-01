"""Store a local user and initial refresh session as one transaction."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib

from psycopg.errors import UniqueViolation
from sqlalchemy import delete, exists, func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from app.models.user import User
from app.email_schema import EmailGuardMissing
from sqlalchemy.orm import Session

from app.observability import FailureDetails, FailureStage
from app.repositories.refresh_sessions import (
    add_initial_refresh_session,
    delete_refresh_session,
    find_refresh_session_for_update,
)
from app.repositories.users import add_local_user, delete_user, find_user_for_update
from app.models.email_verification import EmailClaim, EmailVerification
from app.repositories.users import find_email_claim, local_email_key
from app.services.email_verification import consume_verification, VerificationInvalid
from app.schemas.auth import PublicUser, RegisterRequest
from app.security.passwords import PasswordHashError, hash_password
from app.security.session_values import create_refresh_digest
from app.security.settings import AuthSettings
from app.security.tokens import IssuedToken, TokenIssueError, issue_access_token, issue_refresh_token


class LocalEmailExists(Exception):
    """로컬 이메일 중복으로 가입 실패."""


class RegistrationUnavailable(Exception):
    """내부 정보를 노출하지 않는 저장·토큰 발급 오류."""

    def __init__(self, message: str, *, failure: FailureDetails | None = None) -> None:
        super().__init__(message)
        self.failure = failure


@dataclass(frozen=True, slots=True)
class RegistrationResult:
    """커밋 성공 후 반환할 사용자 정보와 토큰."""

    user: PublicUser
    access: IssuedToken
    refresh: IssuedToken
    verification_digest: str | None = field(default=None, repr=False)
    verification_sent_at: datetime | None = field(default=None, repr=False)


def _rollback(session: Session, stage: FailureStage = "rollback") -> None:
    try:
        session.rollback()
    except SQLAlchemyError as exc:
        raise RegistrationUnavailable(
            "가입 저장을 완료할 수 없습니다.", failure=FailureDetails.from_exception(stage, exc)
        ) from None


def register_local_user(request: RegisterRequest, session: Session, settings: AuthSettings) -> RegistrationResult:
    """가입 전용 DB 세션을 사용하며, HTTP 응답·쿠키는 별도로 처리한다."""
    stage: FailureStage = "email_lookup"
    try:
        proof_sent_at = consume_verification(request.email, request.verification_token, session)
        stage = "password_hash"
        # Hash only after ownership proof; never activate another applicant's stored password.
        password_hash = hash_password(request.password)
        stage = "email_lookup"
        if find_email_claim(session, request.email) is not None:
            raise LocalEmailExists("이미 가입된 로컬 이메일입니다.")
        stage = "user_insert"
        user = add_local_user(session, request.email, password_hash)
        stage = "token_issue"
        now = datetime.now(timezone.utc)
        access = issue_access_token(user.id, settings, now=now)
        refresh = issue_refresh_token(user.id, settings, now=now)
        stage = "refresh_session"
        add_initial_refresh_session(
            session,
            user.id,
            create_refresh_digest(refresh.token, settings),
            refresh.issued_at,
            refresh.expires_at,
        )
        # 커밋 후 DB 재조회 없이 반환하도록 미리 응답 정보를 만든다.
        result = RegistrationResult(
            user=PublicUser.model_validate(user),
            access=access,
            refresh=refresh,
            verification_digest=hashlib.sha256(request.verification_token.encode()).hexdigest(),
            verification_sent_at=proof_sent_at,
        )
        stage = "commit"
        session.commit()
        return result
    except VerificationInvalid:
        _rollback(session)
        raise
    except EmailGuardMissing:
        _rollback(session)
        raise RegistrationUnavailable("가입 저장을 완료할 수 없습니다.") from None
    except LocalEmailExists:
        _rollback(session)
        raise
    except IntegrityError as exc:
        _rollback(session)
        if isinstance(exc.orig, UniqueViolation) and exc.orig.diag.constraint_name in {
            "users_local_email_uq",
            "email_claims_pkey",
        }:
            raise LocalEmailExists("이미 가입된 로컬 이메일입니다.") from None
        raise RegistrationUnavailable(
            "가입 저장을 완료할 수 없습니다.", failure=FailureDetails.from_exception(stage, exc)
        ) from None
    except (SQLAlchemyError, PasswordHashError, TokenIssueError) as exc:
        _rollback(session)
        raise RegistrationUnavailable(
            "가입 저장을 완료할 수 없습니다.", failure=FailureDetails.from_exception(stage, exc)
        ) from None
    except Exception:
        # 코드 오류도 롤백하되 원래 예외를 유지한다.
        _rollback(session)
        raise


def cancel_registration(result: RegistrationResult, session: Session, settings: AuthSettings) -> None:
    """쿠키 발급에 실패한 이번 가입의 사용자·최초 세션만 원자적으로 취소한다."""
    try:
        # 이미 커밋된 데이터이므로 새 트랜잭션에서 사용자부터 잠근다.
        user = find_user_for_update(session, int(result.user.id))
        if user is None:
            session.rollback()
            return
        token_digest = create_refresh_digest(result.refresh.token, settings)
        refresh = find_refresh_session_for_update(session, user.id, token_digest)
        if (
            user.email != result.user.email
            or user.created_at != result.user.created_at
            or refresh is None
            or refresh.rotated_from_id is not None
            or refresh.revoked_at is not None
        ):
            raise RegistrationUnavailable(
                "가입 취소를 완료할 수 없습니다.",
                failure=FailureDetails(stage="compensation", error_type="RegistrationStateChanged"),
            )
        # 세션을 먼저 지우며, 다른 참조가 있으면 전체 삭제를 롤백한다.
        delete_refresh_session(session, refresh)
        delete_user(session, user)
        session.flush()
        key = local_email_key(session, result.user.email)
        session.execute(
            delete(EmailClaim).where(
                EmailClaim.email_key == key, ~exists(select(User.id).where(func.lower(User.email) == key))
            )
        )
        proof = session.get(EmailVerification, key, with_for_update=True)
        if (
            proof is not None
            and proof.token_digest is None
            and proof.attempts < 5
            and result.verification_digest is not None
            and proof.sent_at == result.verification_sent_at
        ):
            proof.token_digest = result.verification_digest
        session.commit()
    except RegistrationUnavailable:
        _rollback(session, "compensation_rollback")
        raise
    except SQLAlchemyError as exc:
        _rollback(session, "compensation_rollback")
        raise RegistrationUnavailable(
            "가입 취소를 완료할 수 없습니다.", failure=FailureDetails.from_exception("compensation", exc)
        ) from None
    except Exception:
        _rollback(session, "compensation_rollback")
        raise
