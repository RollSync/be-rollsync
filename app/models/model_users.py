# Users, login sessions, failed-login counters, 2FA secrets and recovery codes
# (migration 20261219100100).

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, LargeBinary, SmallInteger
from sqlalchemy.dialects.postgresql import INET
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, IdMixin, TimestampMixin


class User(IdMixin, TimestampMixin, Base):
    __tablename__ = "users"

    email: Mapped[str]
    fullName: Mapped[str] = mapped_column("full_name")
    role: Mapped[str]
    passwordHash: Mapped[str] = mapped_column("password_hash")
    isActive: Mapped[bool] = mapped_column("is_active", default=True)
    mustChangePassword: Mapped[bool] = mapped_column("must_change_password", default=True)
    lastLoginAt: Mapped[datetime | None] = mapped_column("last_login_at")
    phone: Mapped[str | None]
    whatsappOptInAt: Mapped[datetime | None] = mapped_column("whatsapp_opt_in_at")


# One signed-in browser or phone. Only the SHA-256 of the cookie token is kept.
class LoginSession(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "sessions"

    userId: Mapped[int] = mapped_column("user_id", ForeignKey("users.id"))
    tokenHash: Mapped[bytes] = mapped_column("token_hash", LargeBinary)
    mfaState: Mapped[str] = mapped_column("mfa_state", default="none")
    mfaVerifiedAt: Mapped[datetime | None] = mapped_column("mfa_verified_at")
    lastSeenAt: Mapped[datetime] = mapped_column("last_seen_at")
    expiresAt: Mapped[datetime] = mapped_column("expires_at")
    revokedAt: Mapped[datetime | None] = mapped_column("revoked_at")
    mfaFailures: Mapped[int] = mapped_column("mfa_failures", SmallInteger, default=0)
    scannedAt: Mapped[datetime | None] = mapped_column("scanned_at")
    ip: Mapped[Any] = mapped_column(INET, nullable=True)
    userAgent: Mapped[str | None] = mapped_column("user_agent")


class LoginFailure(Base):
    __tablename__ = "login_failures"

    email: Mapped[str] = mapped_column(primary_key=True)
    ip: Mapped[Any] = mapped_column(INET, primary_key=True)
    failures: Mapped[int] = mapped_column(SmallInteger, default=1)
    lastFailedAt: Mapped[datetime] = mapped_column("last_failed_at")
    lockedUntil: Mapped[datetime | None] = mapped_column("locked_until")


class UserMfa(TimestampMixin, Base):
    __tablename__ = "user_mfa"

    userId: Mapped[int] = mapped_column("user_id", ForeignKey("users.id"), primary_key=True)
    secretEncrypted: Mapped[bytes] = mapped_column("secret_encrypted", LargeBinary)
    keyVersion: Mapped[int] = mapped_column("key_version", SmallInteger, default=1)
    enabledAt: Mapped[datetime | None] = mapped_column("enabled_at")
    lastUsedStep: Mapped[int | None] = mapped_column("last_used_step")


class UserRecoveryCode(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "user_recovery_codes"

    userId: Mapped[int] = mapped_column("user_id", ForeignKey("users.id"))
    codeHash: Mapped[bytes] = mapped_column("code_hash", LargeBinary)
    usedAt: Mapped[datetime | None] = mapped_column("used_at")
    revokedAt: Mapped[datetime | None] = mapped_column("revoked_at")
