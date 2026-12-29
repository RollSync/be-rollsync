# What the audit log compares before and after an offer changes: a draft's
# content when it is edited, and its state (status, how it was sent, totals)
# when it is issued, sent, accepted, cancelled or expires.

from typing import Any

from app.models.model_masters import Customer
from app.models.model_offers import Offer


# A changed rate shows in the subtotal.
def draftFields(offer: Offer, customer: Customer) -> dict[str, Any]:
    return {
        "customer": customer.name,
        "validUntil": offer.validUntil,
        "terms": offer.terms,
        "notes": offer.notes,
        "rolls": offer.totalRolls,
        "subtotal": offer.subtotal,
    }


# Issuing prices the lines again, so the totals can change with the status.
def offerStateOf(offer: Offer) -> dict[str, Any]:
    return {
        "status": offer.status,
        "sentVia": offer.sentVia,
        "sentTo": offer.sentTo,
        "rolls": offer.totalRolls,
        "subtotal": offer.subtotal,
        "grandTotal": offer.grandTotal,
    }
