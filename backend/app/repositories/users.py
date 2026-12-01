"""User queries and inserts for separate local and Google accounts."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.user import User
from app.models.email_verification import EmailClaim


def find_user_by_id(session: Session, user_id: int) -> User | None:
    """검증된 사용자 ID로 조회하며, 로컬·Google 계정을 모두 지원한다."""
    return session.get(User, user_id)


def local_email_key(session: Session, email: str) -> str:
    """로그인 제한에도 사용자 조회와 같은 DB 소문자 변환을 사용한다."""
    key = session.scalar(select(func.lower(email)))
    if not isinstance(key, str):
        raise ValueError("로컬 이메일 비교 키를 만들 수 없습니다.")
    return key


def find_local_user_by_email(session: Session, email: str) -> User | None:
    """Google 전용 계정은 로컬 이메일 중복에서 제외한다."""
    matches = list(
        session.scalars(
            select(User).where(User.password_hash.is_not(None), func.lower(User.email) == func.lower(email)).limit(2)
        )
    )
    # A pre-constraint legacy DB may contain multiple local accounts. Never pick an arbitrary owner.
    return matches[0] if len(matches) == 1 else None


def add_local_user(session: Session, email: str, password_hash: str) -> User:
    """커밋 없이 flush로 ID와 생성 시각을 확보한다."""
    user = User(email=email, password_hash=password_hash)
    session.add(user)
    session.flush()
    return user


def add_google_user(session: Session, email: str) -> User:
    """Add a Google-only user without looking up or modifying local accounts by email."""
    user = User(email=email, password_hash=None)
    session.add(user)
    session.flush()
    return user


def find_user_for_update(session: Session, user_id: int) -> User | None:
    """사용자를 잠그고 기존 ORM 객체도 최신 DB 값으로 갱신한다."""
    return session.scalar(
        select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
    )


def delete_user(session: Session, user: User) -> None:
    """사용자 삭제를 예약하며 커밋은 호출자가 담당한다."""
    session.delete(user)


def find_email_claim(session: Session, email: str) -> EmailClaim | None:
    """Check cross-provider occupancy using the same database normalization."""
    return session.get(EmailClaim, local_email_key(session, email))
