# Dispatches: rolls sent to a customer against an invoice (migration
# 20261219100900). One row per roll on the dispatch; a roll is on at most one
# live dispatch (a unique index), and a returned or cancelled roll's row is
# kept, marked cancelled, so the dispatch still shows what went out.

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import BigInteger, FetchedValue, ForeignKey, Numeric, SmallInteger
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, IdMixin


class Dispatch(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "dispatches"

    dispatchNo: Mapped[str] = mapped_column("dispatch_no", server_default=FetchedValue())
    customerId: Mapped[int] = mapped_column("customer_id", ForeignKey("customers.id"))
    invoiceNo: Mapped[str] = mapped_column("invoice_no")
    dispatchDate: Mapped[date] = mapped_column("dispatch_date")
    financialYear: Mapped[int] = mapped_column(
        "financial_year", SmallInteger, server_default=FetchedValue()
    )
    transporter: Mapped[str | None]
    vehicleNo: Mapped[str | None] = mapped_column("vehicle_no")
    lrNo: Mapped[str | None] = mapped_column("lr_no")
    status: Mapped[str] = mapped_column(server_default="completed")
    loadId: Mapped[int | None] = mapped_column("load_id", BigInteger)
    needsReview: Mapped[bool] = mapped_column("needs_review", server_default="false")
    clientRequestId: Mapped[Any] = mapped_column("client_request_id", UUID, nullable=True)
    createdBy: Mapped[int] = mapped_column("created_by", ForeignKey("users.id"))
    cancelledBy: Mapped[int | None] = mapped_column("cancelled_by", ForeignKey("users.id"))
    cancelledAt: Mapped[datetime | None] = mapped_column("cancelled_at")
    cancelReason: Mapped[str | None] = mapped_column("cancel_reason")


class DispatchItem(Base):
    __tablename__ = "dispatch_items"

    dispatchId: Mapped[int] = mapped_column(
        "dispatch_id", ForeignKey("dispatches.id"), primary_key=True
    )
    rollId: Mapped[int] = mapped_column("roll_id", ForeignKey("rolls.id"), primary_key=True)
    weightKg: Mapped[Decimal] = mapped_column("dispatched_weight_kg", Numeric(9, 2))
    fromHoldId: Mapped[int | None] = mapped_column("from_hold_id", ForeignKey("holds.id"))
    # the roll came back (a return) or the whole dispatch was cancelled
    isCancelled: Mapped[bool] = mapped_column("is_cancelled", server_default="false")
    # when it was taken back on its own (None: still out, or back with the cancel)
    returnedAt: Mapped[datetime | None] = mapped_column("returned_at")


# A roll loaded in place of a held one (from a loading list's swap scan). The
# dispatch needs review until an admin resolves every swap on it.
class DispatchSwap(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "dispatch_swaps"

    dispatchId: Mapped[int] = mapped_column("dispatch_id", ForeignKey("dispatches.id"))
    source: Mapped[str]
    loadId: Mapped[int | None] = mapped_column("load_id", BigInteger)
    scanId: Mapped[int | None] = mapped_column("scan_id", BigInteger)
    heldRollId: Mapped[int] = mapped_column("held_roll_id", ForeignKey("rolls.id"))
    scannedRollId: Mapped[int] = mapped_column("scanned_roll_id", BigInteger)
    reason: Mapped[str]
    reasonNote: Mapped[str | None] = mapped_column("reason_note")
    resolution: Mapped[str | None]
    resolutionNote: Mapped[str | None] = mapped_column("resolution_note")
    resolvedBy: Mapped[int | None] = mapped_column("resolved_by", ForeignKey("users.id"))
    resolvedAt: Mapped[datetime | None] = mapped_column("resolved_at")
    createdBy: Mapped[int] = mapped_column("created_by", ForeignKey("users.id"))
