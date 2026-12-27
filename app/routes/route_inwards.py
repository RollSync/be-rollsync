# Receiving stock from a delivery file. Uploading, reviewing and confirming
# need RECEIVE_STOCK (a draft is seen only by the person who uploaded it);
# reading inwards, their rolls and original files needs VIEW_STOCK. A received
# delivery's details are changed with RECEIVE_STOCK; cancelling it needs
# CANCEL_INWARD. Fixed paths (drafts, the template) are declared before
# /inwards/{inwardId}, so they are never read as an inward id.

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from fastapi.responses import StreamingResponse

from app.core.auth import AuthContext
from app.core.pagination import Page, PageParams, pageParams
from app.core.permissions import Permission
from app.core.response.factory import sendFileResponse, sendStreamResponse, sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require
from app.dependencies.deps_inwards import (
    getInwardChangeService,
    getInwardDraftService,
    getInwardFileService,
    getInwardService,
    getInwardUploadService,
)
from app.schemas.schema_inwards import (
    DraftRowSavedOut,
    DraftRowView,
    InwardCancelIn,
    InwardConfirmIn,
    InwardDetailOut,
    InwardDetailsForm,
    InwardDetailsUpdateIn,
    InwardDraftOut,
    InwardDraftRowOut,
    InwardDraftRowUpdateIn,
    InwardEditIn,
    InwardFilters,
    InwardOut,
    InwardRollOut,
    UploadRulesOut,
)
from app.services.service_inward_changes import (
    InwardCancel,
    InwardChangeServiceInf,
    InwardEdit,
)
from app.services.service_inward_drafts import (
    DraftDetailsChange,
    DraftRowChange,
    DraftRowRef,
    DraftRowsRequest,
    InwardDraftServiceInf,
)
from app.services.service_inward_files import InwardFileServiceInf
from app.services.service_inward_upload import DraftUpload, InwardUploadServiceInf
from app.services.service_inwards import InwardListRequest, InwardRollsRequest, InwardServiceInf
from app.services.service_uploads import UploadedFile

router = APIRouter(prefix="/inwards", tags=["inwards"])

InwardService = Annotated[InwardServiceInf, Depends(getInwardService)]
ChangeService = Annotated[InwardChangeServiceInf, Depends(getInwardChangeService)]
FileService = Annotated[InwardFileServiceInf, Depends(getInwardFileService)]
DraftService = Annotated[InwardDraftServiceInf, Depends(getInwardDraftService)]
UploadService = Annotated[InwardUploadServiceInf, Depends(getInwardUploadService)]
Params = Annotated[PageParams, Depends(pageParams)]
Receiver = Annotated[AuthContext, Depends(require(Permission.RECEIVE_STOCK))]
Viewer = Annotated[AuthContext, Depends(require(Permission.VIEW_STOCK))]
ReceiveStock = [Depends(require(Permission.RECEIVE_STOCK))]
ViewStock = [Depends(require(Permission.VIEW_STOCK))]


# What the upload screen shows before a file is chosen: limits, columns, rules.
@router.get("/upload-rules", dependencies=ReceiveStock)
async def getUploadRules(service: InwardService) -> RestResponse[UploadRulesOut]:
    return sendSuccessResponse(await service.uploadRules())


# Upload a delivery file (.xlsx or .csv) with its details; returns the draft to review.
@router.post("/drafts")
async def createDraft(
    details: Annotated[InwardDetailsForm, Form()],
    file: Annotated[UploadFile, File()],
    context: Receiver,
    service: UploadService,
) -> RestResponse[InwardDraftOut]:
    upload = DraftUpload(details=details, file=UploadedFile(name=file.filename, source=file.file))
    return sendSuccessResponse(await service.createDraft(context, upload))


# The caller's drafts waiting for review, newest first.
@router.get("/drafts")
async def listDrafts(
    context: Receiver, service: DraftService, params: Params
) -> RestResponse[Page[InwardDraftOut]]:
    return sendSuccessResponse(await service.listDrafts(context, params))


@router.get("/drafts/{draftId}")
async def getDraft(
    draftId: int, context: Receiver, service: DraftService
) -> RestResponse[InwardDraftOut]:
    return sendSuccessResponse(await service.getDraft(context, draftId))


# Change the delivery details; every row is checked again.
@router.patch("/drafts/{draftId}")
async def updateDraft(
    draftId: int, body: InwardDetailsUpdateIn, context: Receiver, service: DraftService
) -> RestResponse[InwardDraftOut]:
    change = DraftDetailsChange(draftId=draftId, body=body)
    return sendSuccessResponse(await service.updateDetails(context, change))


# Throw the draft away, with its stored file.
@router.delete("/drafts/{draftId}")
async def discardDraft(
    draftId: int, context: Receiver, service: DraftService
) -> RestResponse[None]:
    await service.discardDraft(context, draftId)
    return sendSuccessResponse()


# A page of the draft's rows: all, or only those with a problem or warning.
@router.get("/drafts/{draftId}/rows")
async def listDraftRows(
    draftId: int,
    context: Receiver,
    service: DraftService,
    params: Params,
    view: DraftRowView = DraftRowView.ALL,
) -> RestResponse[Page[InwardDraftRowOut]]:
    request = DraftRowsRequest(draftId=draftId, view=view, params=params)
    return sendSuccessResponse(await service.listRows(context, request))


# Save a fix to one row; returns the row and the draft's new totals.
@router.patch("/drafts/{draftId}/rows/{rowNo}")
async def updateDraftRow(
    draftId: int,
    rowNo: int,
    body: InwardDraftRowUpdateIn,
    context: Receiver,
    service: DraftService,
) -> RestResponse[DraftRowSavedOut]:
    change = DraftRowChange(ref=DraftRowRef(draftId=draftId, rowNo=rowNo), body=body)
    return sendSuccessResponse(await service.updateRow(context, change))


# Remove a row that isn't a roll; returns the draft's new totals.
@router.delete("/drafts/{draftId}/rows/{rowNo}")
async def deleteDraftRow(
    draftId: int, rowNo: int, context: Receiver, service: DraftService
) -> RestResponse[InwardDraftOut]:
    ref = DraftRowRef(draftId=draftId, rowNo=rowNo)
    return sendSuccessResponse(await service.deleteRow(context, ref))


# A blank delivery file with every column Receive stock reads.
@router.get("/template.xlsx", dependencies=ReceiveStock)
async def downloadTemplate(service: FileService) -> Response:
    return sendFileResponse(await service.template())


# Confirm a draft: creates the inward and its rolls. Safe to retry with the
# same clientRequestId.
@router.post("")
async def confirmInward(
    body: InwardConfirmIn, context: Receiver, service: InwardService
) -> RestResponse[InwardDetailOut]:
    return sendSuccessResponse(await service.confirm(context, body))


# Inwards, newest first; search by inward or invoice number, filter by supplier.
@router.get("", dependencies=ViewStock)
async def listInwards(
    service: InwardService,
    params: Params,
    search: str | None = None,
    supplierId: int | None = None,
) -> RestResponse[Page[InwardOut]]:
    filters = InwardFilters(search=search, supplierId=supplierId)
    return sendSuccessResponse(await service.listInwards(InwardListRequest(filters, params)))


# One inward and what the caller may do with it.
@router.get("/{inwardId}")
async def getInward(
    inwardId: int, context: Viewer, service: InwardService
) -> RestResponse[InwardDetailOut]:
    return sendSuccessResponse(await service.getInward(context, inwardId))


# The rolls an inward brought, in the file's order.
@router.get("/{inwardId}/rolls", dependencies=ViewStock)
async def listInwardRolls(
    inwardId: int, service: InwardService, params: Params
) -> RestResponse[Page[InwardRollOut]]:
    request = InwardRollsRequest(inwardId=inwardId, params=params)
    return sendSuccessResponse(await service.listRolls(request))


# Change a received delivery's details; send the version the form was opened with.
@router.patch("/{inwardId}")
async def updateInward(
    inwardId: int, body: InwardEditIn, context: Receiver, service: ChangeService
) -> RestResponse[InwardDetailOut]:
    edit = InwardEdit(inwardId=inwardId, body=body)
    return sendSuccessResponse(await service.editDetails(context, edit))


# Cancel a delivery received by mistake: its rolls are removed. Only while
# none of them has moved since it arrived.
@router.post("/{inwardId}/cancel")
async def cancelInward(
    inwardId: int,
    body: InwardCancelIn,
    context: Annotated[AuthContext, Depends(require(Permission.CANCEL_INWARD))],
    service: ChangeService,
) -> RestResponse[InwardDetailOut]:
    request = InwardCancel(inwardId=inwardId, body=body)
    return sendSuccessResponse(await service.cancel(context, request))


# The file the inward was received from.
@router.get("/{inwardId}/file", dependencies=ViewStock)
async def downloadInwardFile(inwardId: int, service: FileService) -> StreamingResponse:
    return sendStreamResponse(await service.originalFile(inwardId))
