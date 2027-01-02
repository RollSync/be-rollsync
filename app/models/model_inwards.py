# Receiving: inwards, their rolls and the rolls' movement history (migrations
# 20261219100400, 20261219101100, 20261224100000 and 20261225100000), and the
# drafts an uploaded file is read into before Confirm.

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Computed,
    FetchedValue,
    ForeignKey,
    Integer,
    Numeric,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, IdMixin, TimestampMixin

# Same rule as the database's roll_code_key(): case and spaces are ignored.
ROLL_NO_KEY_SQL = "roll_code_key(roll_no)"


class Inward(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "inwards"

    # 'IN-000123', set by the database from its sequence
    inwardNo: Mapped[str] = mapped_column("inward_no", server_default=FetchedValue())
    supplierId: Mapped[int | None] = mapped_column("supplier_id", ForeignKey("suppliers.id"))
    supplierInvoiceNo: Mapped[str | None] = mapped_column("supplier_invoice_no")
    supplierInvoiceDate: Mapped[date | None] = mapped_column("supplier_invoice_date")
    receivedOn: Mapped[date] = mapped_column("received_on")
    source: Mapped[str]
    sourceFileKey: Mapped[str | None] = mapped_column("source_file_key")
    sourceFileName: Mapped[str | None] = mapped_column("source_file_name")
    sourceFileSha256: Mapped[str | None] = mapped_column("source_file_sha256")
    ocrMeta: Mapped[dict[str, Any] | None] = mapped_column("ocr_meta")
    notes: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default="confirmed")
    reconStatus: Mapped[str] = mapped_column("recon_status", server_default="none")
    clientRequestId: Mapped[Any] = mapped_column("client_request_id", UUID, nullable=True)
    createdBy: Mapped[int] = mapped_column("created_by", ForeignKey("users.id"))
    cancelledBy: Mapped[int | None] = mapped_column("cancelled_by", ForeignKey("users.id"))
    cancelledAt: Mapped[datetime | None] = mapped_column("cancelled_at")
    cancelReason: Mapped[str | None] = mapped_column("cancel_reason")
    version: Mapped[int] = mapped_column(Integer, server_default="1")


class Roll(IdMixin, TimestampMixin, Base):
    __tablename__ = "rolls"

    rollNo: Mapped[str] = mapped_column("roll_no")
    rollNoKey: Mapped[str] = mapped_column("roll_no_key", Computed(ROLL_NO_KEY_SQL))
    rollNoSource: Mapped[str] = mapped_column("roll_no_source")
    millRollNo: Mapped[str | None] = mapped_column("mill_roll_no")
    inwardId: Mapped[int] = mapped_column("inward_id", ForeignKey("inwards.id"))
    film: Mapped[str] = mapped_column(ForeignKey("films.name"))
    treatment: Mapped[str | None] = mapped_column(ForeignKey("treatments.name"))
    micron: Mapped[Decimal] = mapped_column(Numeric(5, 1))
    widthMm: Mapped[Decimal] = mapped_column("width_mm", Numeric(6, 1))
    lengthM: Mapped[Decimal | None] = mapped_column("length_m", Numeric(9, 1))
    millWeightKg: Mapped[Decimal] = mapped_column("mill_weight_kg", Numeric(9, 2))
    millWeightBasis: Mapped[str] = mapped_column("mill_weight_basis")
    coreWeightKg: Mapped[Decimal | None] = mapped_column("core_weight_kg", Numeric(7, 2))
    scaleWeightKg: Mapped[Decimal | None] = mapped_column("scale_weight_kg", Numeric(9, 2))
    scaleWeighedAt: Mapped[datetime | None] = mapped_column("scale_weighed_at")
    scaleWeighedBy: Mapped[int | None] = mapped_column("scale_weighed_by", ForeignKey("users.id"))
    scaleWeighedStage: Mapped[str | None] = mapped_column("scale_weighed_stage")
    supplierRollNo: Mapped[str | None] = mapped_column("supplier_roll_no")
    locationCode: Mapped[str | None] = mapped_column("location_code")
    remarks: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default="available")
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    # the number on the last printed label, and when (None until printed)
    labelRollNo: Mapped[str | None] = mapped_column("label_roll_no")
    labelPrintedAt: Mapped[datetime | None] = mapped_column("label_printed_at")


# One status change of a roll. Append-only. hold_id, dispatch_id and count_id
# point at tables of later features, so they are plain columns here.
class RollMovement(IdMixin, Base):
    __tablename__ = "roll_movements"

    rollId: Mapped[int] = mapped_column("roll_id", ForeignKey("rolls.id"))
    at: Mapped[datetime] = mapped_column(server_default=func.now())
    type: Mapped[str]
    fromStatus: Mapped[str | None] = mapped_column("from_status")
    toStatus: Mapped[str] = mapped_column("to_status")
    inwardId: Mapped[int | None] = mapped_column("inward_id", ForeignKey("inwards.id"))
    holdId: Mapped[int | None] = mapped_column("hold_id", BigInteger)
    dispatchId: Mapped[int | None] = mapped_column("dispatch_id", BigInteger)
    countId: Mapped[int | None] = mapped_column("count_id", BigInteger)
    userId: Mapped[int | None] = mapped_column("user_id", ForeignKey("users.id"))
    reason: Mapped[str | None]


class InwardDraft(IdMixin, TimestampMixin, Base):
    __tablename__ = "inward_drafts"

    status: Mapped[str]
    supplierId: Mapped[int] = mapped_column("supplier_id", ForeignKey("suppliers.id"))
    supplierInvoiceNo: Mapped[str] = mapped_column("supplier_invoice_no")
    supplierInvoiceDate: Mapped[date] = mapped_column("supplier_invoice_date")
    receivedOn: Mapped[date] = mapped_column("received_on")
    millWeightBasis: Mapped[str] = mapped_column("mill_weight_basis")
    sourceFileKey: Mapped[str] = mapped_column("source_file_key")
    sourceFileName: Mapped[str] = mapped_column("source_file_name")
    sourceFileBytes: Mapped[int] = mapped_column("source_file_bytes")
    sourceFileSha256: Mapped[str] = mapped_column("source_file_sha256")
    createdBy: Mapped[int] = mapped_column("created_by", ForeignKey("users.id"))


# One row of a draft. Values are text exactly as read (see the migration).
class InwardDraftRow(Base):
    __tablename__ = "inward_draft_rows"

    draftId: Mapped[int] = mapped_column(
        "draft_id", ForeignKey("inward_drafts.id", ondelete="CASCADE"), primary_key=True
    )
    rowNo: Mapped[int] = mapped_column("row_no", Integer, primary_key=True)
    rollNo: Mapped[str | None] = mapped_column("roll_no")
    rollNoKey: Mapped[str | None] = mapped_column("roll_no_key", Computed(ROLL_NO_KEY_SQL))
    film: Mapped[str | None]
    treatment: Mapped[str | None]
    micron: Mapped[str | None]
    widthMm: Mapped[str | None] = mapped_column("width_mm")
    lengthM: Mapped[str | None] = mapped_column("length_m")
    millWeightKg: Mapped[str | None] = mapped_column("mill_weight_kg")
    coreWeightKg: Mapped[str | None] = mapped_column("core_weight_kg")
    scaleWeightKg: Mapped[str | None] = mapped_column("scale_weight_kg")
    supplierRollNo: Mapped[str | None] = mapped_column("supplier_roll_no")
    locationCode: Mapped[str | None] = mapped_column("location_code")
    remarks: Mapped[str | None]
    filled: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    problems: Mapped[list[dict[str, str]]] = mapped_column(JSONB, server_default="[]")
    warnings: Mapped[list[dict[str, str]]] = mapped_column(JSONB, server_default="[]")
