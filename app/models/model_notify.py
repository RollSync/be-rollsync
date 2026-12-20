# The email outbox: rows are written in the same transaction as the change that
# causes them, and the outboxDispatch job sends them (migration 20261219101200).

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, SmallInteger, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, IdMixin


class NotificationOutbox(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "notification_outbox"

    kind: Mapped[str]
    toUserId: Mapped[int | None] = mapped_column("to_user_id", ForeignKey("users.id"))
    toEmail: Mapped[str] = mapped_column("to_email")
    subject: Mapped[str]
    payload: Mapped[dict[str, Any]]
    dedupeKey: Mapped[str] = mapped_column("dedupe_key")
    status: Mapped[str] = mapped_column(default="pending")
    attempts: Mapped[int] = mapped_column(SmallInteger, default=0)
    nextAttemptAt: Mapped[datetime] = mapped_column("next_attempt_at", server_default=func.now())
    lastError: Mapped[str | None] = mapped_column("last_error")
    providerMsgId: Mapped[str | None] = mapped_column("provider_msg_id")
    sentAt: Mapped[datetime | None] = mapped_column("sent_at")
