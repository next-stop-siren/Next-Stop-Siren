"""Pending proofs contain no password or account; claims protect all account types."""

from datetime import datetime
from sqlalchemy import CheckConstraint, DateTime, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base


class EmailClaim(Base):
    __tablename__ = "email_claims"
    email_key: Mapped[str] = mapped_column(Text, primary_key=True)


class EmailVerification(Base):
    __tablename__ = "email_verifications"
    email_key: Mapped[str] = mapped_column(Text, primary_key=True)
    token_digest: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    window_started: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sends: Mapped[int] = mapped_column(Integer)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    __table_args__ = (
        CheckConstraint("attempts BETWEEN 0 AND 5 AND sends BETWEEN 0 AND 5", name="email_verifications_counts_check"),
        CheckConstraint("token_digest IS NULL OR length(token_digest)=64", name="email_verifications_digest_check"),
        Index("email_verifications_expiry_idx", "expires_at"),
    )
