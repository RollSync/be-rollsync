# The email that carries an issued offer's PDF to the customer.

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.constants.const_files import PDF_MEDIA_TYPE
from app.constants.const_notify import (
    KIND_OFFER,
    OFFER_EVENT_KEY_FORMAT,
    SUBJECT_OFFER,
    TEMPLATE_OFFER,
)
from app.constants.const_offers import OFFER_PDF_FILE_NAME, OFFER_ROLL_COUNT
from app.models.model_masters import Customer
from app.models.model_offers import Offer
from app.pkg.utils.money import indianGrouped
from app.pkg.utils.text import pluralOf
from app.services.service_channels import ATTACHMENTS_KEY
from app.services.service_letterhead import Letterhead
from app.services.service_notify import ExternalEmail
from app.services.service_offer_documents import shownDate


# Who gets which offer, from whom, and when it was sent.
@dataclass(frozen=True)
class OfferEmail:
    offer: Offer
    customer: Customer
    company: Letterhead
    to: str
    sentAt: datetime


# The dedupe key names this sending, so sending again later is a new message.
def offerEmail(email: OfferEmail) -> ExternalEmail:
    offer, company = email.offer, email.company
    payload: dict[str, Any] = {
        "offerNo": offer.offerNo,
        "company": company.name,
        "companyEmail": company.email,
        "companyPhone": company.phone,
        "customer": email.customer.name,
        "rolls": pluralOf(offer.totalRolls, OFFER_ROLL_COUNT),
        "validUntil": shownDate(offer.validUntil),
        "grandTotal": indianGrouped(offer.subtotal + offer.gstAmount),
        ATTACHMENTS_KEY: [
            {
                "key": offer.pdfKey,
                "fileName": OFFER_PDF_FILE_NAME.format(offerNo=offer.offerNo),
                "mediaType": PDF_MEDIA_TYPE,
            }
        ],
    }
    return ExternalEmail(
        kind=KIND_OFFER,
        template=TEMPLATE_OFFER,
        subject=SUBJECT_OFFER.format(offerNo=offer.offerNo, company=company.name),
        toAddress=email.to,
        dedupeKey=OFFER_EVENT_KEY_FORMAT.format(
            offerId=offer.id, to=email.to, sentAt=email.sentAt.isoformat()
        ),
        payload=payload,
    )
