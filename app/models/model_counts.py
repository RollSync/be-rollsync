# Stock counts (migrations 20261219101000 and 20261229100000): a count and its
# scope, every scan made in it, the variance frozen when it closed (with the
# admin's decisions), and the rolls a recount checks.

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import BigInteger, FetchedValue, ForeignKey, Integer, Numeric
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin


class StockCount(IdMixin, Base):
    __tablename__ = "stock_counts"

    countNo: Mapped[str] = mapped_column("count_no", server_default=FetchedValue())
    status: Mapped[str] = mapped_column(server_default="open")
    # None = any; all None = the whole warehouse. Location is a prefix.
    scopeLocation: Mapped[str | None] = mapped_column("scope_location")
    scopeFilm: Mapped[str | None] = mapped_column("scope_film", ForeignKey("films.name"))
    scopeTreatment: Mapped[str | None] = mapped_column(
        "scope_treatment", ForeignKey("treatments.name")
    )
    scopeMicron: Mapped[Decimal | None] = mapped_column("scope_micron", Numeric(5, 1))
    scopeWidthMm: Mapped[Decimal | None] = mapped_column("scope_width_mm", Numeric(6, 1))
    isBlind: Mapped[bool] = mapped_column("is_blind", server_default="true")
    recountOfId: Mapped[int | None] = mapped_column("recount_of_id", BigInteger)
    notes: Mapped[str | None]
    clientRequestId: Mapped[Any] = mapped_column("client_request_id", UUID, nullable=True)
    startedBy: Mapped[int] = mapped_column("started_by", ForeignKey("users.id"))
    startedAt: Mapped[datetime] = mapped_column("started_at", server_default=FetchedValue())
    closedBy: Mapped[int | None] = mapped_column("closed_by", ForeignKey("users.id"))
    closedAt: Mapped[datetime | None] = mapped_column("closed_at")
    # rolls in stock the count covered when it closed
    expectedRolls: Mapped[int | None] = mapped_column("expected_rolls")
    approvedBy: Mapped[int | None] = mapped_column("approved_by", ForeignKey("users.id"))
    approvedAt: Mapped[datetime | None] = mapped_column("approved_at")
    cancelledBy: Mapped[int | None] = mapped_column("cancelled_by", ForeignKey("users.id"))
    cancelledAt: Mapped[datetime | None] = mapped_column("cancelled_at")
    cancelReason: Mapped[str | None] = mapped_column("cancel_reason")
    version: Mapped[int] = mapped_column(Integer, server_default="1")


# One scan in a count (append-only). rollId None: an unknown barcode.
class StockCountLine(IdMixin, Base):
    __tablename__ = "stock_count_lines"

    countId: Mapped[int] = mapped_column("count_id", ForeignKey("stock_counts.id"))
    clientScanId: Mapped[Any] = mapped_column("client_scan_id", UUID)
    rawCode: Mapped[str] = mapped_column("raw_code")
    codeKey: Mapped[str] = mapped_column("code_key", server_default=FetchedValue())
    rollId: Mapped[int | None] = mapped_column("roll_id", ForeignKey("rolls.id"))
    locationScanned: Mapped[str | None] = mapped_column("location_scanned")
    countedBy: Mapped[int] = mapped_column("counted_by", ForeignKey("users.id"))
    deviceLabel: Mapped[str | None] = mapped_column("device_label")
    deviceScannedAt: Mapped[datetime | None] = mapped_column("device_scanned_at")
    scannedAt: Mapped[datetime] = mapped_column("scanned_at", server_default=FetchedValue())


# What one roll (or unknown code) turned out to be at close, and the fix approved.
class StockCountResult(IdMixin, Base):
    __tablename__ = "stock_count_results"

    countId: Mapped[int] = mapped_column("count_id", ForeignKey("stock_counts.id"))
    rollId: Mapped[int | None] = mapped_column("roll_id", ForeignKey("rolls.id"))
    codeKey: Mapped[str | None] = mapped_column("code_key")
    result: Mapped[str]
    statusAtClose: Mapped[str | None] = mapped_column("status_at_close")
    expectedLocation: Mapped[str | None] = mapped_column("expected_location")
    scannedLocation: Mapped[str | None] = mapped_column("scanned_location")
    firstScanId: Mapped[int | None] = mapped_column(
        "first_scan_id", ForeignKey("stock_count_lines.id")
    )
    decision: Mapped[str | None]
    decidedBy: Mapped[int | None] = mapped_column("decided_by", ForeignKey("users.id"))
    decidedAt: Mapped[datetime | None] = mapped_column("decided_at")
    note: Mapped[str | None]


# A roll a recount checks.
class StockCountTarget(Base):
    __tablename__ = "stock_count_targets"

    countId: Mapped[int] = mapped_column(
        "count_id", ForeignKey("stock_counts.id"), primary_key=True
    )
    rollId: Mapped[int] = mapped_column("roll_id", ForeignKey("rolls.id"), primary_key=True)
