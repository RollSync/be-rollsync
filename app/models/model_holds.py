# Holds: rolls reserved for a customer (migrations 20261219100700 and
# 20261227100000). A hold has one row per roll it ever held; a roll is in at
# most one open hold (a unique index), so two people holding it at once can't
# both win.

from datetime import date, datetime
from typing import Any

from sqlalchemy import BigInteger, FetchedValue, ForeignKey, Integer, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, IdMixin


class Hold(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "holds"

    holdNo: Mapped[str] = mapped_column("hold_no", server_default=FetchedValue())
    customerId: Mapped[int] = mapped_column("customer_id", ForeignKey("customers.id"))
    offerId: Mapped[int | None] = mapped_column("offer_id", BigInteger)
    status: Mapped[str] = mapped_column(server_default="active")
    # None = no expiry (admin only)
    expiresAt: Mapped[datetime | None] = mapped_column("expires_at")
    targetDispatchDate: Mapped[date | None] = mapped_column("target_dispatch_date")
    notes: Mapped[str | None]
    clientRequestId: Mapped[Any] = mapped_column("client_request_id", UUID, nullable=True)
    createdBy: Mapped[int] = mapped_column("created_by", ForeignKey("users.id"))
    closedAt: Mapped[datetime | None] = mapped_column("closed_at")
    closeReason: Mapped[str | None] = mapped_column("close_reason")
    expiryChangedBy: Mapped[int | None] = mapped_column("expiry_changed_by", ForeignKey("users.id"))
    expiryChangedAt: Mapped[datetime | None] = mapped_column("expiry_changed_at")
    version: Mapped[int] = mapped_column(Integer, server_default="1")


class HoldItem(Base):
    __tablename__ = "hold_items"

    holdId: Mapped[int] = mapped_column("hold_id", ForeignKey("holds.id"), primary_key=True)
    rollId: Mapped[int] = mapped_column("roll_id", ForeignKey("rolls.id"), primary_key=True)
    addedAt: Mapped[datetime] = mapped_column("added_at", server_default=func.now())
    releasedAt: Mapped[datetime | None] = mapped_column("released_at")
    releaseReason: Mapped[str | None] = mapped_column("release_reason")
