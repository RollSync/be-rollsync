# Notifications: the kinds of message, each user's per-channel preferences and
# the outbox. Outbox rows are written in the same transaction as the change
# that causes them, and the outboxDispatch job sends them (migration 20261219101200).

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, SmallInteger, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, IdMixin


class NotificationKind(Base):
    __tablename__ = "notification_kinds"

    kind: Mapped[str] = mapped_column(primary_key=True)
    isUrgent: Mapped[bool] = mapped_column("is_urgent", default=False)
    isAlert: Mapped[bool] = mapped_column("is_alert", default=True)
    description: Mapped[str]


# A user's choice for one kind on one channel. No row = the channel's default.
class NotificationPref(Base):
    __tablename__ = "notification_prefs"

    userId: Mapped[int] = mapped_column("user_id", ForeignKey("users.id"), primary_key=True)
    kind: Mapped[str] = mapped_column(ForeignKey("notification_kinds.kind"), primary_key=True)
    channel: Mapped[str] = mapped_column(primary_key=True)
    enabled: Mapped[bool]
    updatedAt: Mapped[datetime] = mapped_column("updated_at", server_default=func.now())


class NotificationOutbox(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "notification_outbox"

    kind: Mapped[str] = mapped_column(ForeignKey("notification_kinds.kind"))
    channel: Mapped[str] = mapped_column(default="email")
    template: Mapped[str]
    toUserId: Mapped[int | None] = mapped_column("to_user_id", ForeignKey("users.id"))
    toAddress: Mapped[str] = mapped_column("to_address")
    subject: Mapped[str]
    payload: Mapped[dict[str, Any]]
    dedupeKey: Mapped[str] = mapped_column("dedupe_key")
    status: Mapped[str] = mapped_column(default="pending")
    attempts: Mapped[int] = mapped_column(SmallInteger, default=0)
    nextAttemptAt: Mapped[datetime] = mapped_column("next_attempt_at", server_default=func.now())
    expiresAt: Mapped[datetime | None] = mapped_column("expires_at")
    lastError: Mapped[str | None] = mapped_column("last_error")
    providerMsgId: Mapped[str | None] = mapped_column("provider_msg_id")
    sentAt: Mapped[datetime | None] = mapped_column("sent_at")


# "Send once until it recovers": one open row per kind and subject
# ("hold:226"); closed when the condition clears.
class Alert(IdMixin, Base):
    __tablename__ = "alerts"

    kind: Mapped[str] = mapped_column(ForeignKey("notification_kinds.kind"))
    subjectKey: Mapped[str] = mapped_column("subject_key")
    title: Mapped[str]
    state: Mapped[str] = mapped_column(default="open")
    openedAt: Mapped[datetime] = mapped_column("opened_at", server_default=func.now())
    closedAt: Mapped[datetime | None] = mapped_column("closed_at")
    lastValue: Mapped[dict[str, Any] | None] = mapped_column("last_value")
