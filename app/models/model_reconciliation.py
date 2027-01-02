# Supplier packing lists, their lines, and the comparison of an inward with
# its list (migrations 20261219100500 and 20261230100000).

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import BigInteger, FetchedValue, ForeignKey, Integer, Numeric
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, IdMixin


class PackingList(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "packing_lists"

    listNo: Mapped[str] = mapped_column("list_no", server_default=FetchedValue())
    supplierId: Mapped[int] = mapped_column("supplier_id", ForeignKey("suppliers.id"))
    supplierListNo: Mapped[str | None] = mapped_column("supplier_list_no")
    supplierInvoiceNo: Mapped[str | None] = mapped_column("supplier_invoice_no")
    listDate: Mapped[date | None] = mapped_column("list_date")
    inwardId: Mapped[int | None] = mapped_column("inward_id", BigInteger)
    mode: Mapped[str]
    source: Mapped[str]
    sourceFileKey: Mapped[str | None] = mapped_column("source_file_key")
    sourceFileName: Mapped[str | None] = mapped_column("source_file_name")
    weightBasis: Mapped[str] = mapped_column("weight_basis")
    ocrMeta: Mapped[dict[str, Any] | None] = mapped_column("ocr_meta")
    status: Mapped[str] = mapped_column(server_default="draft")
    notes: Mapped[str | None]
    clientRequestId: Mapped[Any] = mapped_column("client_request_id", UUID, nullable=True)
    createdBy: Mapped[int] = mapped_column("created_by", ForeignKey("users.id"))
    confirmedBy: Mapped[int | None] = mapped_column("confirmed_by", ForeignKey("users.id"))
    confirmedAt: Mapped[datetime | None] = mapped_column("confirmed_at")
    cancelledBy: Mapped[int | None] = mapped_column("cancelled_by", ForeignKey("users.id"))
    cancelledAt: Mapped[datetime | None] = mapped_column("cancelled_at")
    cancelReason: Mapped[str | None] = mapped_column("cancel_reason")
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    updatedAt: Mapped[datetime] = mapped_column("updated_at", server_default=FetchedValue())


# One roll (per_roll) or one spec total (per_spec) of a list.
class PackingListLine(IdMixin, Base):
    __tablename__ = "packing_list_lines"

    packingListId: Mapped[int] = mapped_column("packing_list_id", ForeignKey("packing_lists.id"))
    lineNo: Mapped[int] = mapped_column("line_no", Integer)
    supplierRollNo: Mapped[str | None] = mapped_column("supplier_roll_no")
    supplierRollNoKey: Mapped[str | None] = mapped_column(
        "supplier_roll_no_key", server_default=FetchedValue()
    )
    film: Mapped[str | None] = mapped_column(ForeignKey("films.name"))
    treatment: Mapped[str | None] = mapped_column(ForeignKey("treatments.name"))
    micron: Mapped[Decimal | None] = mapped_column(Numeric(5, 1))
    widthMm: Mapped[Decimal | None] = mapped_column("width_mm", Numeric(6, 1))
    lengthM: Mapped[Decimal | None] = mapped_column("length_m", Numeric(9, 1))
    rollCount: Mapped[int] = mapped_column("roll_count", Integer, server_default="1")
    weightKg: Mapped[Decimal | None] = mapped_column("weight_kg", Numeric(11, 2))
    weightBasis: Mapped[str | None] = mapped_column("weight_basis")
    illegible: Mapped[bool] = mapped_column(server_default="false")
    raw: Mapped[dict[str, Any] | None]


# One line of an inward's comparison with its packing list.
class InwardReconLine(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "inward_recon_lines"

    inwardId: Mapped[int] = mapped_column("inward_id", ForeignKey("inwards.id"))
    level: Mapped[str]
    packingListLineId: Mapped[int | None] = mapped_column(
        "packing_list_line_id", ForeignKey("packing_list_lines.id")
    )
    rollId: Mapped[int | None] = mapped_column("roll_id", ForeignKey("rolls.id"))
    result: Mapped[str]
    film: Mapped[str | None]
    treatment: Mapped[str | None]
    micron: Mapped[Decimal | None] = mapped_column(Numeric(5, 1))
    widthMm: Mapped[Decimal | None] = mapped_column("width_mm", Numeric(6, 1))
    expectedRolls: Mapped[int | None] = mapped_column("expected_rolls", Integer)
    receivedRolls: Mapped[int | None] = mapped_column("received_rolls", Integer)
    expectedKg: Mapped[Decimal | None] = mapped_column("expected_kg", Numeric(11, 2))
    receivedKg: Mapped[Decimal | None] = mapped_column("received_kg", Numeric(11, 2))
    receivedWeightSource: Mapped[str | None] = mapped_column("received_weight_source")
    weightDiffKg: Mapped[Decimal | None] = mapped_column(
        "weight_diff_kg", Numeric(11, 2), server_default=FetchedValue()
    )
    weightDiffPct: Mapped[Decimal | None] = mapped_column(
        "weight_diff_pct", Numeric(7, 2), server_default=FetchedValue()
    )
    tolerancePct: Mapped[Decimal | None] = mapped_column("tolerance_pct", Numeric(4, 2))
    specDiff: Mapped[dict[str, Any] | None] = mapped_column("spec_diff")
    weightCompared: Mapped[bool] = mapped_column("weight_compared", default=True)
    decision: Mapped[str | None]
    decidedBy: Mapped[int | None] = mapped_column("decided_by", ForeignKey("users.id"))
    decidedAt: Mapped[datetime | None] = mapped_column("decided_at")
    note: Mapped[str | None]
    supersededAt: Mapped[datetime | None] = mapped_column("superseded_at")
