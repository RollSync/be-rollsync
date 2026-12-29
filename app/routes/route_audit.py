# The admin's Audit log screen: every change, who made it and when, newest first.

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends

from app.constants.const_audit import AuditEntity
from app.core.pagination import PageParams, pageParams
from app.core.permissions import Permission
from app.core.response.factory import sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require
from app.dependencies.deps_common import getAuditLogService
from app.schemas.schema_audit import AuditFilters, AuditPageOut
from app.services.service_audit import AuditLogServiceInf

router = APIRouter(tags=["audit"])

AuditLogService = Annotated[AuditLogServiceInf, Depends(getAuditLogService)]


# since (inclusive) and until (exclusive) are RFC 3339 times. system=true keeps
# only entries made by the system; userId keeps one user's.
@router.get("/audit", dependencies=[Depends(require(Permission.VIEW_AUDIT))])
async def listAudit(
    service: AuditLogService,
    params: Annotated[PageParams, Depends(pageParams)],
    since: datetime | None = None,
    until: datetime | None = None,
    userId: int | None = None,
    system: bool = False,
    entityType: AuditEntity | None = None,
    entityId: int | None = None,
    action: str | None = None,
    search: str | None = None,
) -> RestResponse[AuditPageOut]:
    filters = AuditFilters(
        since=since,
        until=until,
        userId=userId,
        system=system,
        entityType=entityType,
        entityId=entityId,
        actions=(action,) if action else (),
        search=search.strip() if search else None,
    )
    return sendSuccessResponse(await service.listEntries(filters, params))
