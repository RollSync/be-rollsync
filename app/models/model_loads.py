# Loading lists (migration 20261219100800): a truck being loaded for one
# customer, the rolls the office added to it besides its hold's, and every scan
# made on it. Triggers keep each scan's load_active in step with its list, so a
# roll is on one active list at most.

from datetime import date, datetime
from typing import Any

from sqlalchemy import BigInteger, FetchedValue, ForeignKey, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin


class DispatchLoad(IdMixin, Base):
    __tablename__ = "dispatch_loads"

    loadNo: Mapped[str] = mapped_column("load_no", server_default=FetchedValue())
    customerId: Mapped[int] = mapped_column("customer_id", ForeignKey("customers.id"))
    holdId: Mapped[int | None] = mapped_column("hold_id", BigInteger)
    status: Mapped[str] = mapped_column(server_default="open")
    invoiceNo: Mapped[str | None] = mapped_column("invoice_no")
    dispatchDate: Mapped[date | None] = mapped_column("dispatch_date")
    transporter: Mapped[str | None]
    vehicleNo: Mapped[str | None] = mapped_column("vehicle_no")
    lrNo: Mapped[str | None] = mapped_column("lr_no")
    notes: Mapped[str | None]
    clientRequestId: Mapped[Any] = mapped_column("client_request_id", UUID, nullable=True)
    openedBy: Mapped[int] = mapped_column("opened_by", ForeignKey("users.id"))
    openedAt: Mapped[datetime] = mapped_column("opened_at", server_default=FetchedValue())
    lastActivityAt: Mapped[datetime] = mapped_column(
        "last_activity_at", server_default=FetchedValue()
    )
    loadedBy: Mapped[int | None] = mapped_column("loaded_by", ForeignKey("users.id"))
    loadedAt: Mapped[datetime | None] = mapped_column("loaded_at")
    finalizedBy: Mapped[int | None] = mapped_column("finalized_by", ForeignKey("users.id"))
    finalizedAt: Mapped[datetime | None] = mapped_column("finalized_at")
    # None with abandonedAt set: the idle job abandoned it
    abandonedBy: Mapped[int | None] = mapped_column("abandoned_by", ForeignKey("users.id"))
    abandonedAt: Mapped[datetime | None] = mapped_column("abandoned_at")
    abandonReason: Mapped[str | None] = mapped_column("abandon_reason")
    # Rolls expected when it was finalized or abandoned (None while active)
    expectedRolls: Mapped[int | None] = mapped_column("expected_rolls")
    version: Mapped[int] = mapped_column(Integer, server_default="1")


# An available roll the office planned onto a list (removedAt: taken off the plan).
class DispatchLoadRoll(Base):
    __tablename__ = "dispatch_load_rolls"

    loadId: Mapped[int] = mapped_column(
        "load_id", ForeignKey("dispatch_loads.id"), primary_key=True
    )
    rollId: Mapped[int] = mapped_column("roll_id", ForeignKey("rolls.id"), primary_key=True)
    addedBy: Mapped[int] = mapped_column("added_by", ForeignKey("users.id"))
    addedAt: Mapped[datetime] = mapped_column("added_at", server_default=FetchedValue())
    removedAt: Mapped[datetime | None] = mapped_column("removed_at")


# One scan attempt, with the answer it got. onLoad: it put the roll on the truck.
class DispatchLoadScan(IdMixin, Base):
    __tablename__ = "dispatch_load_scans"

    loadId: Mapped[int] = mapped_column("load_id", ForeignKey("dispatch_loads.id"))
    clientScanId: Mapped[Any] = mapped_column("client_scan_id", UUID)
    rawCode: Mapped[str] = mapped_column("raw_code")
    codeKey: Mapped[str] = mapped_column("code_key", server_default=FetchedValue())
    rollId: Mapped[int | None] = mapped_column("roll_id", ForeignKey("rolls.id"))
    result: Mapped[str]
    reason: Mapped[str]
    message: Mapped[str]
    onLoad: Mapped[bool] = mapped_column("on_load")
    swapForRollId: Mapped[int | None] = mapped_column("swap_for_roll_id", ForeignKey("rolls.id"))
    swapReason: Mapped[str | None] = mapped_column("swap_reason")
    swapNote: Mapped[str | None] = mapped_column("swap_note")
    # an admin override of "held for another customer" (the app offers none)
    overrideBy: Mapped[int | None] = mapped_column("override_by", ForeignKey("users.id"))
    overrideReason: Mapped[str | None] = mapped_column("override_reason")
    loadActive: Mapped[bool] = mapped_column("load_active", server_default=FetchedValue())
    scannedBy: Mapped[int] = mapped_column("scanned_by", ForeignKey("users.id"))
    deviceLabel: Mapped[str | None] = mapped_column("device_label")
    deviceScannedAt: Mapped[datetime | None] = mapped_column("device_scanned_at")
    scannedAt: Mapped[datetime] = mapped_column("scanned_at", server_default=FetchedValue())
    removedBy: Mapped[int | None] = mapped_column("removed_by", ForeignKey("users.id"))
    removedAt: Mapped[datetime | None] = mapped_column("removed_at")
    removedReason: Mapped[str | None] = mapped_column("removed_reason")
