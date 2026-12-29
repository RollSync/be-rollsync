# Offer documents: the OfferRenderer draws an offer as its PDF (the letterhead,
# the lines, the totals in figures and words) and the PNG of its pages for
# WhatsApp; the document service serves the draft preview (drawn now, marked
# DRAFT) and the issued files, read back exactly as they were frozen.

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_dates import DISPLAY_DATE_FORMAT
from app.constants.const_files import PDF_MEDIA_TYPE
from app.constants.const_offers import (
    OFFER_FILE_NOT_READY,
    OFFER_IMAGE_FILE_NAME,
    OFFER_IMAGE_MAX_PAGES,
    OFFER_IMAGE_SCALE,
    OFFER_IMAGE_TOO_LONG,
    OFFER_NOT_DRAFT,
    OFFER_NOT_FOUND,
    OFFER_PDF_FILE_NAME,
    OFFER_PREVIEW_FILE_NAME,
    OFFER_ROLL_COUNT,
    OFFER_TEMPLATE,
    OfferStatus,
)
from app.core.database import transaction
from app.core.errors.domain import ResourceNotFound, ValidationError
from app.core.response.factory import FileDownload, FileStream
from app.models.model_masters import Customer
from app.models.model_offers import Offer, OfferItem
from app.pkg.pdf.html_pdf import renderPdf
from app.pkg.pdf.pdf_image import PageImageOptions, stackedPagesPng
from app.pkg.templates.renderer import TemplateRenderer
from app.pkg.utils.money import amountInWords, indianGrouped
from app.pkg.utils.numbers import groupedDecimal, plainDecimal
from app.pkg.utils.text import pluralOf
from app.repositories.repo_masters import PartyRepositoryInf
from app.repositories.repo_offers import OfferRepositoryInf
from app.services.service_letterhead import Letterhead, LetterheadServiceInf
from app.services.service_offer_lines import totalsOf
from app.services.service_uploads import StoredDownload, UploadServiceInf


# Everything an offer's PDF prints. draft marks a preview.
@dataclass(frozen=True)
class OfferDocument:
    offer: Offer
    customer: Customer
    items: Sequence[OfferItem]
    letterhead: Letterhead
    draft: bool


# The issued files: the PDF, and the PNG unless the offer is too long for one.
@dataclass(frozen=True)
class OfferFiles:
    pdf: bytes
    image: bytes | None


class OfferRenderer:
    def __init__(self, renderer: TemplateRenderer, zone: ZoneInfo) -> None:
        self.renderer = renderer
        self.zone = zone

    # Drawing is CPU work, so it runs off the event loop.
    async def pdf(self, document: OfferDocument) -> bytes:
        html = self.renderer.render(OFFER_TEMPLATE, self.contextOf(document))
        return await asyncio.to_thread(renderPdf, html)

    async def files(self, document: OfferDocument) -> OfferFiles:
        pdf = await self.pdf(document)
        options = PageImageOptions(scale=OFFER_IMAGE_SCALE, maxPages=OFFER_IMAGE_MAX_PAGES)
        return OfferFiles(pdf=pdf, image=await asyncio.to_thread(stackedPagesPng, pdf, options))

    def contextOf(self, document: OfferDocument) -> dict[str, Any]:
        offer, customer, company = document.offer, document.customer, document.letterhead
        totals = totalsOf(document.items, offer.gstPct)
        issuedOn = offer.issuedAt.astimezone(self.zone).date() if offer.issuedAt else None
        return {
            "draft": document.draft,
            "offerNo": offer.offerNo,
            "offerDate": shownDate(issuedOn or offer.offerDate),
            "validUntil": shownDate(offer.validUntil),
            "terms": offer.terms,
            "notes": offer.notes,
            "company": {
                "name": company.name,
                "address": company.address,
                "gstin": company.gstin,
                "phone": company.phone,
                "email": company.email,
                "bankDetails": company.bankDetails,
                "signatory": company.signatory,
                "logo": company.logo.dataUri() if company.logo else None,
            },
            "customer": {
                "name": customer.name,
                "city": customer.city,
                "gstin": customer.gstin,
                "contact": customer.contactPerson,
            },
            "lines": [
                {
                    "lineNo": item.lineNo,
                    "rollNo": item.rollNo,
                    "film": item.film,
                    "treatment": item.treatment or "",
                    "micron": plainDecimal(item.micron),
                    "widthMm": groupedDecimal(item.widthMm),
                    "weightKg": indianGrouped(item.weightKg),
                    "rate": indianGrouped(item.ratePerKg),
                    "amount": indianGrouped(item.amount),
                }
                for item in document.items
            ],
            "totals": {
                "rolls": pluralOf(totals.rolls, OFFER_ROLL_COUNT),
                "kg": indianGrouped(totals.kg),
                "subtotal": indianGrouped(totals.subtotal),
                "gstPct": plainDecimal(totals.gstPct),
                "gstAmount": indianGrouped(totals.gstAmount),
                "grandTotal": indianGrouped(totals.grandTotal),
                "inWords": amountInWords(totals.grandTotal),
            },
        }


def shownDate(day: date) -> str:
    return day.strftime(DISPLAY_DATE_FORMAT)


class OfferDocumentServiceInf(ABC):
    @abstractmethod
    async def preview(self, offerId: int) -> FileDownload: ...

    @abstractmethod
    async def pdf(self, offerId: int) -> FileStream: ...

    @abstractmethod
    async def image(self, offerId: int) -> FileStream: ...


@dataclass(frozen=True)
class OfferDocumentServiceDependencies:
    session: AsyncSession
    offers: OfferRepositoryInf
    customers: PartyRepositoryInf[Customer]
    renderer: OfferRenderer
    letterhead: LetterheadServiceInf
    uploads: UploadServiceInf


class OfferDocumentService(OfferDocumentServiceInf):
    def __init__(self, deps: OfferDocumentServiceDependencies) -> None:
        self.session = deps.session
        self.offers = deps.offers
        self.customers = deps.customers
        self.renderer = deps.renderer
        self.letterhead = deps.letterhead
        self.uploads = deps.uploads

    # A draft as its PDF would look now. Raises ResourceNotFound and
    # ValidationError (an issued offer has its PDF).
    async def preview(self, offerId: int) -> FileDownload:
        async with transaction(self.session):
            offer = await self.offerOf(offerId)
            if offer.status != OfferStatus.DRAFT:
                raise ValidationError(OFFER_NOT_DRAFT)
            customer = await self.customers.getById(offer.customerId)
            items = await self.offers.items(offer.id)
        if customer is None:
            raise ResourceNotFound(OFFER_NOT_FOUND)
        document = OfferDocument(
            offer=offer,
            customer=customer,
            items=items,
            letterhead=await self.letterhead.letterhead(),
            draft=True,
        )
        return FileDownload(
            content=await self.renderer.pdf(document),
            fileName=OFFER_PREVIEW_FILE_NAME.format(offerNo=offer.offerNo),
            mediaType=PDF_MEDIA_TYPE,
        )

    # Raises ResourceNotFound and ValidationError (not issued yet).
    async def pdf(self, offerId: int) -> FileStream:
        async with transaction(self.session):
            offer = await self.offerOf(offerId)
        if offer.pdfKey is None:
            raise ValidationError(OFFER_FILE_NOT_READY)
        fileName = OFFER_PDF_FILE_NAME.format(offerNo=offer.offerNo)
        return await self.uploads.open(StoredDownload(key=offer.pdfKey, fileName=fileName))

    # Raises ResourceNotFound and ValidationError (not issued yet, or too long
    # for an image).
    async def image(self, offerId: int) -> FileStream:
        async with transaction(self.session):
            offer = await self.offerOf(offerId)
        if offer.pdfKey is None:
            raise ValidationError(OFFER_FILE_NOT_READY)
        if offer.imageKey is None:
            raise ValidationError(OFFER_IMAGE_TOO_LONG)
        fileName = OFFER_IMAGE_FILE_NAME.format(offerNo=offer.offerNo)
        return await self.uploads.open(StoredDownload(key=offer.imageKey, fileName=fileName))

    async def offerOf(self, offerId: int) -> Offer:
        offer = await self.offers.get(offerId)
        if offer is None:
            raise ResourceNotFound(OFFER_NOT_FOUND)
        return offer
