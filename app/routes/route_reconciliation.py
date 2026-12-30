# The packing-list check of an inward (design 30). Staff with RECONCILE
# upload the supplier's list and see the check; deciding the differences
# needs DECIDE_RECONCILIATION (admins, no 2FA prompt).

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from fastapi.responses import StreamingResponse

from app.core.auth import AuthContext
from app.core.permissions import Permission
from app.core.response.factory import sendFileResponse, sendStreamResponse, sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require
from app.dependencies.deps_reconciliation import getReconciliationService
from app.schemas.schema_reconciliation import (
    PackingListUploadForm,
    ReconciliationOut,
    ReconDecisionsIn,
)
from app.services.service_recon_rows import ListUpload
from app.services.service_reconciliation import ReconciliationServiceInf, ReconDecisions
from app.services.service_uploads import UploadedFile

router = APIRouter(prefix="/inwards", tags=["reconciliation"])

ReconService = Annotated[ReconciliationServiceInf, Depends(getReconciliationService)]
Reconciler = Annotated[AuthContext, Depends(require(Permission.RECONCILE))]
Decider = Annotated[AuthContext, Depends(require(Permission.DECIDE_RECONCILIATION))]


# The inward's packing-list check (empty until a list is uploaded).
@router.get("/{inwardId}/reconciliation")
async def getReconciliation(
    inwardId: int, context: Reconciler, service: ReconService
) -> RestResponse[ReconciliationOut]:
    return sendSuccessResponse(await service.getReconciliation(context, inwardId))


# Upload the supplier's packing list (.xlsx or .csv) and run the check. A new
# upload replaces the earlier list and its decisions.
@router.post("/{inwardId}/packing-list")
async def uploadPackingList(
    inwardId: int,
    fields: Annotated[PackingListUploadForm, Form()],
    file: Annotated[UploadFile, File()],
    context: Reconciler,
    service: ReconService,
) -> RestResponse[ReconciliationOut]:
    upload = ListUpload(
        inwardId=inwardId,
        fields=fields,
        file=UploadedFile(name=file.filename, source=file.file),
    )
    return sendSuccessResponse(await service.uploadList(context, upload))


# The uploaded file, as it was sent.
@router.get("/{inwardId}/packing-list/file", dependencies=[Depends(require(Permission.RECONCILE))])
async def downloadPackingList(inwardId: int, service: ReconService) -> StreamingResponse:
    return sendStreamResponse(await service.listFile(inwardId))


# Save decisions on the differences (all or nothing). Rejecting a roll writes
# it off.
@router.put("/{inwardId}/reconciliation/decisions")
async def decideDifferences(
    inwardId: int, body: ReconDecisionsIn, context: Decider, service: ReconService
) -> RestResponse[ReconciliationOut]:
    return sendSuccessResponse(await service.decide(context, ReconDecisions(inwardId, body)))


# The claim sheet for the supplier: every difference decided "claim".
@router.get(
    "/{inwardId}/reconciliation/claim.pdf",
    dependencies=[Depends(require(Permission.RECONCILE))],
)
async def downloadClaimSheet(inwardId: int, service: ReconService) -> Response:
    return sendFileResponse(await service.claimSheet(inwardId))
