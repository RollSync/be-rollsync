# Builders for packing, and which rolls to pack read from the query string.

from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, Query

from app.constants.const_packing import PACKING_MAX_ROLLS
from app.dependencies.deps_common import AppSettings, DbSession, getAuditService, getSettingsService
from app.dependencies.deps_reports import buildWorkbookMaker
from app.repositories.repo_holds import HoldRepository
from app.repositories.repo_packing import PackingRepository
from app.repositories.repo_rolls import RollRepository
from app.services.service_packing import (
    PackingChoice,
    PackingService,
    PackingServiceDependencies,
    PackingServiceInf,
)


def getPackingService(session: DbSession, settings: AppSettings) -> PackingServiceInf:
    return PackingService(
        PackingServiceDependencies(
            session=session,
            packingRolls=PackingRepository(session),
            rolls=RollRepository(session),
            holds=HoldRepository(session),
            settings=getSettingsService(session),
            audit=getAuditService(session),
            workbooks=buildWorkbookMaker(),
            zone=ZoneInfo(settings.timezone),
        )
    )


# A hold (?holdId=) or chosen rolls (?rollId=1&rollId=2).
def getPackingChoice(
    holdId: Annotated[int | None, Query(gt=0)] = None,
    rollId: Annotated[list[int] | None, Query(max_length=PACKING_MAX_ROLLS)] = None,
) -> PackingChoice:
    return PackingChoice(holdId=holdId, rollIds=tuple(dict.fromkeys(rollId or ())))


PackingChoiceValue = Annotated[PackingChoice, Depends(getPackingChoice)]
