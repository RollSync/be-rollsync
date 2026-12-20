# GET /health: the process is alive. GET /health/ready: the database answers.

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.database import Database, getDatabase
from app.core.errors.http import ServiceUnavailable
from app.core.response.factory import sendSuccessResponse
from app.core.response.model import RestResponse
from app.schemas.schema_health import HealthOut

router = APIRouter(prefix="/health", tags=["health"])


@router.get("")
async def live() -> RestResponse[HealthOut]:
    return sendSuccessResponse(HealthOut())


# Raises ServiceUnavailable (503) when the database doesn't answer in time.
@router.get("/ready")
async def ready(database: Annotated[Database, Depends(getDatabase)]) -> RestResponse[HealthOut]:
    if not await database.ping():
        raise ServiceUnavailable("The database can't be reached")
    return sendSuccessResponse(HealthOut())
