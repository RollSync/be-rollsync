# Offers, write side: save and replace drafts, issue (the PDF and image are
# made and frozen with the offer), send by email or mark as shared on
# WhatsApp, and cancel.

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import (
    ACTION_OFFER_CANCEL,
    ACTION_OFFER_CREATE,
    ACTION_OFFER_ISSUE,
    ACTION_OFFER_SEND,
    ACTION_OFFER_UPDATE,
    AuditEntity,
)
from app.constants.const_offers import (
    OFFER_ACTION_SENT,
    OFFER_CANCELLABLE_STATUSES,
    OFFER_CANCELLED_SUMMARY,
    OFFER_CREATED_SUMMARY,
    OFFER_CUSTOMER,
    OFFER_ISSUED_SUMMARY,
    OFFER_LETTERHEAD_MISSING,
    OFFER_LIVE_STATUSES,
    OFFER_NO_EMAIL,
    OFFER_NOT_CANCELLABLE,
    OFFER_NOT_DRAFT,
    OFFER_NOT_FOUND,
    OFFER_NOT_LIVE,
    OFFER_SENT_SUMMARY,
    OFFER_SHARED_SUMMARY,
    OFFER_UPDATED_SUMMARY,
    OFFER_VALID_IN_PAST,
    OfferChannel,
    OfferStatus,
)
from app.constants.const_settings import SETTING_OFFER_GST_PCT
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ConflictError, ResourceNotFound, ValidationError
from app.models.model_masters import Customer
from app.models.model_offers import Offer, OfferItem
from app.pkg.utils.money import indianGrouped
from app.pkg.utils.text import pluralOf
from app.pkg.utils.time import nowUtc, todayIn
from app.repositories.repo_masters import PartyRepositoryInf
from app.repositories.repo_offers import OfferRepositoryInf
from app.schemas.schema_offers import (
    OfferCancelIn,
    OfferCreateIn,
    OfferDetailOut,
    OfferIssueIn,
    OfferLineIn,
    OfferSendIn,
    OfferUpdateIn,
)
from app.services.service_audit import AuditEntry, AuditServiceInf, changedFields
from app.services.service_customer_check import activeCustomer
from app.services.service_letterhead import Letterhead, LetterheadServiceInf
from app.services.service_notify import NotifyServiceInf
from app.services.service_offer_audit import draftFields, offerStateOf
from app.services.service_offer_documents import OfferDocument
from app.services.service_offer_email import OfferEmail, offerEmail
from app.services.service_offer_files import OfferFreezer
from app.services.service_offer_lines import LineRequest, OfferLinePricer, totalsOf
from app.services.service_offers import OfferServiceInf
from app.services.service_settings import SettingsServiceInf


@dataclass(frozen=True)
class OfferUpdate:
    offerId: int
    body: OfferUpdateIn


@dataclass(frozen=True)
class OfferIssue:
    offerId: int
    body: OfferIssueIn


@dataclass(frozen=True)
class OfferSend:
    offerId: int
    body: OfferSendIn


@dataclass(frozen=True)
class OfferCancel:
    offerId: int
    body: OfferCancelIn


class OfferChangeServiceInf(ABC):
    @abstractmethod
    async def createDraft(self, context: AuthContext, body: OfferCreateIn) -> OfferDetailOut: ...

    @abstractmethod
    async def updateDraft(self, context: AuthContext, change: OfferUpdate) -> OfferDetailOut: ...

    @abstractmethod
    async def issue(self, context: AuthContext, change: OfferIssue) -> OfferDetailOut: ...

    @abstractmethod
    async def send(self, context: AuthContext, change: OfferSend) -> OfferDetailOut: ...

    @abstractmethod
    async def cancel(self, context: AuthContext, change: OfferCancel) -> OfferDetailOut: ...


@dataclass(frozen=True)
class OfferChangeServiceDependencies:
    session: AsyncSession
    offers: OfferRepositoryInf
    customers: PartyRepositoryInf[Customer]
    pricer: OfferLinePricer
    reads: OfferServiceInf
    freezer: OfferFreezer
    letterhead: LetterheadServiceInf
    notify: NotifyServiceInf
    settings: SettingsServiceInf
    audit: AuditServiceInf
    zone: ZoneInfo


# A draft's content, as created or replaced.
@dataclass(frozen=True)
class DraftContent:
    customerId: int
    validUntil: date
    terms: str
    notes: str | None
    lines: Sequence[OfferLineIn]


# One offer change to record.
@dataclass(frozen=True)
class OfferRecord:
    context: AuthContext
    offer: Offer
    action: str
    summary: str
    reason: str | None = None
    changes: dict[str, Any] | None = None


class OfferChangeService(OfferChangeServiceInf):
    def __init__(self, deps: OfferChangeServiceDependencies) -> None:
        self.session = deps.session
        self.offers = deps.offers
        self.customers = deps.customers
        self.pricer = deps.pricer
        self.reads = deps.reads
        self.freezer = deps.freezer
        self.letterhead = deps.letterhead
        self.notify = deps.notify
        self.settings = deps.settings
        self.audit = deps.audit
        self.zone = deps.zone

    # Raises ValidationError (customer, validity, a roll listed twice) and
    # RollsUnavailable. A retry with the same clientRequestId returns the
    # draft it made.
    async def createDraft(self, context: AuthContext, body: OfferCreateIn) -> OfferDetailOut:
        async with transaction(self.session):
            existing = await self.offers.byClientRequest(body.clientRequestId)
            offerId = existing.id if existing else await self.newDraft(context, body)
        return await self.reads.getOffer(context, offerId)

    async def newDraft(self, context: AuthContext, body: OfferCreateIn) -> int:
        content = DraftContent(body.customerId, body.validUntil, body.terms, body.notes, body.lines)
        customer = await self.ensureContent(content)
        offer = await self.offers.add(
            Offer(
                customerId=customer.id,
                validUntil=body.validUntil,
                gstPct=await self.settings.getNumber(SETTING_OFFER_GST_PCT),
                terms=body.terms,
                notes=body.notes or None,
                clientRequestId=body.clientRequestId,
                createdBy=context.userId,
            )
        )
        offer = await self.offers.reload(offer)
        await self.priceLines(offer, content.lines)
        summary = OFFER_CREATED_SUMMARY.format(offerNo=offer.offerNo, customer=customer.name)
        await self.record(OfferRecord(context, offer, ACTION_OFFER_CREATE, summary))
        return offer.id

    # Raises ResourceNotFound, ConflictError, ValidationError (issued offer,
    # customer, validity, a roll listed twice) and RollsUnavailable.
    async def updateDraft(self, context: AuthContext, change: OfferUpdate) -> OfferDetailOut:
        body = change.body
        async with transaction(self.session):
            offer = await self.draftOffer(change.offerId, body.version)
            content = DraftContent(
                body.customerId, body.validUntil, body.terms, body.notes, body.lines
            )
            customer = await self.ensureContent(content)
            old = draftFields(offer, await self.customerOf(offer))
            offer.customerId = customer.id
            offer.validUntil = body.validUntil
            offer.terms = body.terms
            offer.notes = body.notes or None
            await self.priceLines(offer, content.lines)
            offer.version += 1
            summary = OFFER_UPDATED_SUMMARY.format(offerNo=offer.offerNo, customer=customer.name)
            changes = changedFields(old, draftFields(offer, customer))
            await self.record(
                OfferRecord(context, offer, ACTION_OFFER_UPDATE, summary, changes=changes)
            )
        return await self.reads.getOffer(context, offer.id)

    # The lines are priced again as of today (the rates kept), then the PDF and
    # image are drawn and frozen with the offer. Raises ResourceNotFound,
    # ConflictError, ValidationError (issued offer, validity, letterhead not
    # filled in, customer) and RollsUnavailable.
    async def issue(self, context: AuthContext, change: OfferIssue) -> OfferDetailOut:
        async with transaction(self.session):
            offer = await self.draftOffer(change.offerId, change.body.version)
            self.ensureValidity(offer.validUntil)
            letterhead = await self.readyLetterhead()
            customer = await activeCustomer(self.customers, offer.customerId, OFFER_CUSTOMER)
            current = await self.offers.items(offer.id)
            lines = [OfferLineIn(rollId=item.rollId, ratePerKg=item.ratePerKg) for item in current]
            before = offerStateOf(offer)
            items = await self.priceLines(offer, lines)
            offer.status = OfferStatus.ISSUED
            offer.issuedAt = nowUtc()
            offer.issuedBy = context.userId
            await self.freezer.freeze(
                OfferDocument(offer, customer, items, letterhead, draft=False)
            )
            offer.version += 1
            summary = pluralOf(
                len(items),
                OFFER_ISSUED_SUMMARY,
                offerNo=offer.offerNo,
                customer=customer.name,
                subtotal=indianGrouped(offer.subtotal),
            )
            changes = changedFields(before, offerStateOf(offer))
            await self.record(
                OfferRecord(context, offer, ACTION_OFFER_ISSUE, summary, changes=changes)
            )
        return await self.reads.getOffer(context, offer.id)

    # Email: the PDF goes to the address sent, else the customer's. WhatsApp:
    # the image was shared by hand, so the offer is only marked sent. Raises
    # ResourceNotFound, ConflictError and ValidationError (not live, no email).
    async def send(self, context: AuthContext, change: OfferSend) -> OfferDetailOut:
        body = change.body
        async with transaction(self.session):
            offer = await self.lockedOffer(change.offerId, body.version)
            if offer.status not in OFFER_LIVE_STATUSES:
                raise ValidationError(OFFER_NOT_LIVE.format(action=OFFER_ACTION_SENT))
            before = offerStateOf(offer)
            now = nowUtc()
            if body.channel == OfferChannel.EMAIL:
                customer = await self.customerOf(offer)
                to = body.to or customer.email
                if not to:
                    raise ValidationError.ofField("to", OFFER_NO_EMAIL)
                company = await self.letterhead.letterhead()
                await self.notify.queueExternal(
                    offerEmail(OfferEmail(offer, customer, company, to, now))
                )
                summary = OFFER_SENT_SUMMARY.format(offerNo=offer.offerNo, to=to)
            else:
                to = None
                summary = OFFER_SHARED_SUMMARY.format(offerNo=offer.offerNo)
            offer.status = OfferStatus.SENT
            offer.sentAt = now
            offer.sentVia = body.channel
            offer.sentTo = to
            offer.version += 1
            changes = changedFields(before, offerStateOf(offer))
            await self.record(
                OfferRecord(context, offer, ACTION_OFFER_SEND, summary, changes=changes)
            )
        return await self.reads.getOffer(context, offer.id)

    # Raises ResourceNotFound, ConflictError and ValidationError (already
    # accepted, expired, cancelled or replaced).
    async def cancel(self, context: AuthContext, change: OfferCancel) -> OfferDetailOut:
        body = change.body
        async with transaction(self.session):
            offer = await self.lockedOffer(change.offerId, body.version)
            if offer.status not in OFFER_CANCELLABLE_STATUSES:
                raise ValidationError(OFFER_NOT_CANCELLABLE.format(status=offer.status))
            before = offerStateOf(offer)
            offer.status = OfferStatus.CANCELLED
            offer.cancelledAt = nowUtc()
            offer.cancelledBy = context.userId
            offer.cancelReason = body.reason
            offer.version += 1
            customer = await self.customerOf(offer)
            summary = OFFER_CANCELLED_SUMMARY.format(
                offerNo=offer.offerNo, customer=customer.name, reason=body.reason
            )
            record = OfferRecord(
                context,
                offer,
                ACTION_OFFER_CANCEL,
                summary,
                reason=body.reason,
                changes=changedFields(before, offerStateOf(offer)),
            )
            await self.record(record)
        return await self.reads.getOffer(context, offer.id)

    # The lines priced and saved, and the totals worked out at today's GST.
    async def priceLines(self, offer: Offer, lines: Sequence[OfferLineIn]) -> list[OfferItem]:
        items = await self.pricer.price(
            LineRequest(
                offerId=offer.id,
                customerId=offer.customerId,
                lines=lines,
                on=todayIn(self.zone),
            )
        )
        await self.offers.replaceItems(offer.id, items)
        totals = totalsOf(items, await self.settings.getNumber(SETTING_OFFER_GST_PCT))
        offer.gstPct = totals.gstPct
        offer.totalRolls = totals.rolls
        offer.totalKg = totals.kg
        offer.subtotal = totals.subtotal
        offer.gstAmount = totals.gstAmount
        return items

    # Raises ValidationError (customer, validity).
    async def ensureContent(self, content: DraftContent) -> Customer:
        self.ensureValidity(content.validUntil)
        return await activeCustomer(self.customers, content.customerId, OFFER_CUSTOMER)

    def ensureValidity(self, validUntil: date) -> None:
        if validUntil < todayIn(self.zone):
            raise ValidationError.ofField("validUntil", OFFER_VALID_IN_PAST)

    # Raises ValidationError naming the letterhead fields still empty.
    async def readyLetterhead(self) -> Letterhead:
        state = await self.letterhead.state()
        if not state.ready:
            raise ValidationError(
                OFFER_LETTERHEAD_MISSING.format(fields=" and ".join(state.missing))
            )
        return await self.letterhead.letterhead()

    # The offer, locked, at the version sent. Raises ResourceNotFound and ConflictError.
    async def lockedOffer(self, offerId: int, version: int) -> Offer:
        offer = await self.offers.get(offerId, forUpdate=True)
        if offer is None:
            raise ResourceNotFound(OFFER_NOT_FOUND)
        ConflictError.ensureCurrent(offer.version, version)
        return offer

    # As lockedOffer, and still a draft. Raises ValidationError too.
    async def draftOffer(self, offerId: int, version: int) -> Offer:
        offer = await self.lockedOffer(offerId, version)
        if offer.status != OfferStatus.DRAFT:
            raise ValidationError(OFFER_NOT_DRAFT)
        return offer

    async def customerOf(self, offer: Offer) -> Customer:
        customer = await self.customers.getById(offer.customerId)
        if customer is None:
            raise ResourceNotFound(OFFER_CUSTOMER.notFound)
        return customer

    async def record(self, record: OfferRecord) -> None:
        entry = AuditEntry(
            action=record.action,
            entityType=AuditEntity.OFFER,
            entityId=record.offer.id,
            summary=record.summary,
            changes=record.changes,
            reason=record.reason,
        )
        await self.audit.record(record.context.actor(), entry)
