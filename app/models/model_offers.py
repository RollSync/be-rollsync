# The price list and offers (migrations 20261219100600 and 20261228100000).
# An issued offer is frozen by a trigger: its lines, totals, terms and files
# never change, so the PDF the customer has always matches the record.

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import FetchedValue, ForeignKey, Integer, LargeBinary, Numeric, SmallInteger
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin


class SpecPrice(IdMixin, TimestampMixin, Base):
    __tablename__ = "spec_prices"

    # None = every customer (a general price)
    customerId: Mapped[int | None] = mapped_column("customer_id", ForeignKey("customers.id"))
    # None = any value of that spec field
    film: Mapped[str | None]
    treatment: Mapped[str | None]
    micron: Mapped[Decimal | None] = mapped_column(Numeric(5, 1))
    widthMm: Mapped[Decimal | None] = mapped_column("width_mm", Numeric(6, 1))
    ratePerKg: Mapped[Decimal] = mapped_column("rate_per_kg", Numeric(10, 2))
    validFrom: Mapped[date] = mapped_column("valid_from")
    # None = until replaced; inclusive otherwise
    validTo: Mapped[date | None] = mapped_column("valid_to")
    notes: Mapped[str | None]
    createdBy: Mapped[int] = mapped_column("created_by", ForeignKey("users.id"))
    retiredBy: Mapped[int | None] = mapped_column("retired_by", ForeignKey("users.id"))
    retiredAt: Mapped[datetime | None] = mapped_column("retired_at")
    version: Mapped[int] = mapped_column(Integer, server_default="1")


class Offer(IdMixin, TimestampMixin, Base):
    __tablename__ = "offers"

    offerSeq: Mapped[int] = mapped_column("offer_seq", server_default=FetchedValue())
    offerDate: Mapped[date] = mapped_column("offer_date", server_default=FetchedValue())
    financialYear: Mapped[int] = mapped_column(
        "financial_year", SmallInteger, server_default=FetchedValue()
    )
    offerNo: Mapped[str] = mapped_column("offer_no", server_default=FetchedValue())
    customerId: Mapped[int] = mapped_column("customer_id", ForeignKey("customers.id"))
    status: Mapped[str] = mapped_column(server_default="draft")
    validUntil: Mapped[date] = mapped_column("valid_until")
    gstPct: Mapped[Decimal] = mapped_column("gst_pct", Numeric(4, 2))
    terms: Mapped[str]
    totalRolls: Mapped[int] = mapped_column("total_rolls", Integer, server_default="0")
    totalKg: Mapped[Decimal] = mapped_column("total_kg", Numeric(12, 2), server_default="0")
    subtotal: Mapped[Decimal] = mapped_column(Numeric(14, 2), server_default="0")
    gstAmount: Mapped[Decimal] = mapped_column("gst_amount", Numeric(14, 2), server_default="0")
    grandTotal: Mapped[Decimal] = mapped_column(
        "grand_total", Numeric(14, 2), server_default=FetchedValue()
    )
    pdfKey: Mapped[str | None] = mapped_column("pdf_key")
    pdfSha256: Mapped[bytes | None] = mapped_column("pdf_sha256", LargeBinary)
    imageKey: Mapped[str | None] = mapped_column("image_key")
    imageSha256: Mapped[bytes | None] = mapped_column("image_sha256", LargeBinary)
    replacesOfferId: Mapped[int | None] = mapped_column(
        "replaces_offer_id", ForeignKey("offers.id")
    )
    notes: Mapped[str | None]
    clientRequestId: Mapped[Any] = mapped_column("client_request_id", UUID, nullable=True)
    createdBy: Mapped[int] = mapped_column("created_by", ForeignKey("users.id"))
    issuedBy: Mapped[int | None] = mapped_column("issued_by", ForeignKey("users.id"))
    issuedAt: Mapped[datetime | None] = mapped_column("issued_at")
    sentAt: Mapped[datetime | None] = mapped_column("sent_at")
    # email or whatsapp, set with sentAt
    sentVia: Mapped[str | None] = mapped_column("sent_via")
    sentTo: Mapped[str | None] = mapped_column("sent_to")
    acceptedAt: Mapped[datetime | None] = mapped_column("accepted_at")
    cancelledBy: Mapped[int | None] = mapped_column("cancelled_by", ForeignKey("users.id"))
    cancelledAt: Mapped[datetime | None] = mapped_column("cancelled_at")
    cancelReason: Mapped[str | None] = mapped_column("cancel_reason")
    version: Mapped[int] = mapped_column(Integer, server_default="1")


class OfferItem(Base):
    __tablename__ = "offer_items"

    offerId: Mapped[int] = mapped_column("offer_id", ForeignKey("offers.id"), primary_key=True)
    rollId: Mapped[int] = mapped_column("roll_id", ForeignKey("rolls.id"), primary_key=True)
    lineNo: Mapped[int] = mapped_column("line_no", Integer)
    # the roll as it was offered
    rollNo: Mapped[str] = mapped_column("roll_no")
    film: Mapped[str]
    treatment: Mapped[str | None]
    micron: Mapped[Decimal] = mapped_column(Numeric(5, 1))
    widthMm: Mapped[Decimal] = mapped_column("width_mm", Numeric(6, 1))
    weightKg: Mapped[Decimal] = mapped_column("weight_kg", Numeric(9, 2))
    ratePerKg: Mapped[Decimal] = mapped_column("rate_per_kg", Numeric(10, 2))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    # the price-list row the rate came from; None = typed by hand
    priceId: Mapped[int | None] = mapped_column("price_id", ForeignKey("spec_prices.id"))
    # the price list's rate when the line was priced; None = no price applied
    listRate: Mapped[Decimal | None] = mapped_column("list_rate", Numeric(10, 2))
