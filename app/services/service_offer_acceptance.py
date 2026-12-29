# Holding from an offer: the hold's rolls must be on the offer, for its
# customer, while the offer is live; the hold then marks the offer accepted.
# The offer is locked before the hold and its rolls (offers, holds, rolls).

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from app.constants.const_audit import ACTION_OFFER_ACCEPT, AuditEntity
from app.constants.const_offers import (
    OFFER_ACCEPTED_SUMMARY,
    OFFER_ACTION_HELD,
    OFFER_HOLD_OTHER_CUSTOMER,
    OFFER_LIVE_STATUSES,
    OFFER_NOT_FOUND,
    OFFER_NOT_LIVE,
    OFFER_ROLLS_NOT_ON_OFFER,
    OfferStatus,
)
from app.core.auth import AuthContext
from app.core.errors.domain import ValidationError
from app.models.model_holds import Hold
from app.models.model_offers import Offer
from app.pkg.utils.text import pluralOf
from app.repositories.repo_offers import OfferRepositoryInf
from app.services.service_audit import AuditEntry, AuditServiceInf, changedFields
from app.services.service_offer_audit import offerStateOf

OFFER_FIELD = "offerId"


# A hold about to be made from an offer.
@dataclass(frozen=True)
class OfferHolding:
    offerId: int
    customerId: int
    rollIds: Sequence[int]


# The offer a hold was made from, the hold, who made it and when.
@dataclass(frozen=True)
class OfferAccepted:
    offer: Offer
    hold: Hold
    context: AuthContext
    at: datetime


class OfferAcceptance:
    def __init__(self, offers: OfferRepositoryInf, audit: AuditServiceInf) -> None:
        self.offers = offers
        self.audit = audit

    # The offer, locked. Raises ValidationError (field offerId) when it doesn't
    # exist, isn't live or is another customer's, and (field rollIds) when a
    # roll isn't on it.
    async def lockOffer(self, holding: OfferHolding) -> Offer:
        offer = await self.offers.get(holding.offerId, forUpdate=True)
        if offer is None:
            raise ValidationError.ofField(OFFER_FIELD, OFFER_NOT_FOUND)
        if offer.status not in OFFER_LIVE_STATUSES:
            raise ValidationError.ofField(
                OFFER_FIELD, OFFER_NOT_LIVE.format(action=OFFER_ACTION_HELD)
            )
        if offer.customerId != holding.customerId:
            raise ValidationError.ofField(OFFER_FIELD, OFFER_HOLD_OTHER_CUSTOMER)
        offered = {item.rollId for item in await self.offers.items(offer.id)}
        strangers = set(holding.rollIds) - offered
        if strangers:
            raise ValidationError.ofField(
                "rollIds", pluralOf(len(strangers), OFFER_ROLLS_NOT_ON_OFFER)
            )
        return offer

    async def accept(self, accepted: OfferAccepted) -> None:
        offer = accepted.offer
        before = offerStateOf(offer)
        offer.status = OfferStatus.ACCEPTED
        offer.acceptedAt = accepted.at
        offer.version += 1
        entry = AuditEntry(
            action=ACTION_OFFER_ACCEPT,
            entityType=AuditEntity.OFFER,
            entityId=offer.id,
            summary=OFFER_ACCEPTED_SUMMARY.format(
                offerNo=offer.offerNo, holdNo=accepted.hold.holdNo
            ),
            changes=changedFields(before, offerStateOf(offer)),
        )
        await self.audit.record(accepted.context.actor(), entry)
