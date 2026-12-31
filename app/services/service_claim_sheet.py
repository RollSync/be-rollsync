# The claim sheet of a packing-list check: a PDF on the letterhead listing
# what is claimed from the supplier (the differences decided "claim"), with
# the rolls not received and the kg short.

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from app.constants.const_dates import DISPLAY_DATE_FORMAT
from app.constants.const_files import PDF_MEDIA_TYPE
from app.constants.const_reconciliation import (
    CLAIM_FILE_NAME,
    CLAIM_LETTERHEAD_MISSING,
    CLAIM_RESULT_LABELS,
    CLAIM_ROLL_COUNT,
    CLAIM_TEMPLATE,
    RECON_CLAIM_NONE,
    ReconDecision,
    ReconResult,
)
from app.core.errors.domain import ValidationError
from app.core.response.factory import FileDownload
from app.pkg.pdf.html_pdf import renderPdf
from app.pkg.templates.renderer import TemplateRenderer
from app.pkg.utils.numbers import groupedDecimal
from app.pkg.utils.text import pluralOf
from app.pkg.utils.time import nowUtc
from app.repositories.repo_reconciliation import ReconRow
from app.services.service_letterhead import Letterhead, LetterheadServiceInf
from app.services.service_recon_views import ReconSnapshot, claimOf
from app.services.service_spec_text import specText

ZERO = Decimal(0)


# The check to print the claim of.
@dataclass(frozen=True)
class ClaimDocument:
    snapshot: ReconSnapshot


class ClaimSheetMakerInf(ABC):
    # Raises ValidationError when nothing is decided "claim" or the
    # letterhead isn't filled in.
    @abstractmethod
    async def claimSheet(self, document: ClaimDocument) -> FileDownload: ...


@dataclass(frozen=True)
class ClaimSheetMakerDependencies:
    renderer: TemplateRenderer
    letterhead: LetterheadServiceInf
    zone: ZoneInfo


class ClaimSheetMaker(ClaimSheetMakerInf):
    def __init__(self, deps: ClaimSheetMakerDependencies) -> None:
        self.renderer = deps.renderer
        self.letterhead = deps.letterhead
        self.zone = deps.zone

    async def claimSheet(self, document: ClaimDocument) -> FileDownload:
        claimed = [
            row for row in document.snapshot.rows if row.line.decision == ReconDecision.CLAIM
        ]
        if not claimed:
            raise ValidationError(RECON_CLAIM_NONE)
        company = await self.letterhead.readyLetterhead(CLAIM_LETTERHEAD_MISSING)
        context = self.contextOf(document.snapshot, claimed, company)
        html = self.renderer.render(CLAIM_TEMPLATE, context)
        inwardNo = document.snapshot.facts.inward.inwardNo
        return FileDownload(
            content=await asyncio.to_thread(renderPdf, html),
            fileName=CLAIM_FILE_NAME.format(inwardNo=inwardNo),
            mediaType=PDF_MEDIA_TYPE,
        )

    def contextOf(
        self, snapshot: ReconSnapshot, claimed: list[ReconRow], company: Letterhead
    ) -> dict[str, Any]:
        inward = snapshot.facts.inward
        packingList = snapshot.listFacts.packingList if snapshot.listFacts else None
        claim = claimOf([row.line for row in claimed])
        return {
            "inwardNo": inward.inwardNo,
            "today": nowUtc().astimezone(self.zone).date().strftime(DISPLAY_DATE_FORMAT),
            "receivedOn": inward.receivedOn.strftime(DISPLAY_DATE_FORMAT),
            "invoiceNo": inward.supplierInvoiceNo,
            "supplier": snapshot.facts.supplier or "",
            "listNo": packingList.supplierListNo or packingList.listNo if packingList else "",
            "company": {
                "name": company.name,
                "address": company.address,
                "gstin": company.gstin,
                "phone": company.phone,
                "email": company.email,
                "signatory": company.signatory,
                "logo": company.logo.dataUri() if company.logo else None,
            },
            "lines": [lineOf(index, row) for index, row in enumerate(claimed, start=1)],
            "totals": {
                "missingRolls": pluralOf(claim.missingRolls, CLAIM_ROLL_COUNT),
                "shortKg": groupedDecimal(claim.shortKg),
                "kg": groupedDecimal(claim.kg),
            },
        }


def lineOf(index: int, row: ReconRow) -> dict[str, Any]:
    line = row.line
    listed = line.expectedKg or ZERO
    received = line.receivedKg or ZERO
    return {
        "no": index,
        "rollNo": row.supplierRollNo or row.rollNo or "",
        "spec": specText(line.film, line.treatment, line.micron, line.widthMm),
        "result": CLAIM_RESULT_LABELS[ReconResult(line.result)],
        "rolls": f"{line.receivedRolls or 0} / {line.expectedRolls or 0}",
        "listedKg": groupedDecimal(listed),
        "receivedKg": groupedDecimal(received),
        "shortKg": groupedDecimal(max(listed - received, ZERO)),
        "note": line.note or "",
    }
