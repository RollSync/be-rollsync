# Live offers past their last valid day become expired (offerExpiry job). An
# offer never reserved stock, so nothing else changes.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import ACTION_OFFER_EXPIRE, AuditEntity
from app.constants.const_dates import DISPLAY_DATE_FORMAT
from app.constants.const_offers import OFFER_EXPIRE_BATCH, OFFER_EXPIRED_SUMMARY, OfferStatus
from app.core.auth import SYSTEM_ACTOR
from app.core.database import transaction
from app.pkg.utils.time import todayIn
from app.repositories.repo_offers import OfferRepositoryInf
from app.services.service_audit import AuditEntry, AuditServiceInf, changedFields
from app.services.service_offer_audit import offerStateOf


class OfferExpiryServiceInf(ABC):
    @abstractmethod
    async def expireDue(self) -> int: ...


@dataclass(frozen=True)
class OfferExpiryServiceDependencies:
    session: AsyncSession
    offers: OfferRepositoryInf
    audit: AuditServiceInf
    zone: ZoneInfo


class OfferExpiryService(OfferExpiryServiceInf):
    def __init__(self, deps: OfferExpiryServiceDependencies) -> None:
        self.session = deps.session
        self.offers = deps.offers
        self.audit = deps.audit
        self.zone = deps.zone

    # Every due offer, a batch per transaction. Returns how many expired.
    async def expireDue(self) -> int:
        expired = 0
        while True:
            async with transaction(self.session):
                offers = await self.offers.dueForExpiry(todayIn(self.zone), OFFER_EXPIRE_BATCH)
                for offer in offers:
                    before = offerStateOf(offer)
                    offer.status = OfferStatus.EXPIRED
                    offer.version += 1
                    entry = AuditEntry(
                        action=ACTION_OFFER_EXPIRE,
                        entityType=AuditEntity.OFFER,
                        entityId=offer.id,
                        summary=OFFER_EXPIRED_SUMMARY.format(
                            offerNo=offer.offerNo,
                            validUntil=offer.validUntil.strftime(DISPLAY_DATE_FORMAT),
                        ),
                        changes=changedFields(before, offerStateOf(offer)),
                    )
                    await self.audit.record(SYSTEM_ACTOR, entry)
            expired += len(offers)
            if len(offers) < OFFER_EXPIRE_BATCH:
                return expired
