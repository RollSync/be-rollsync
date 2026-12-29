# Loading lists: the services behind /loads, and the one the idle job uses.

from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.dependencies.deps_common import AppSettings, DbSession, getAuditService, getSettingsService
from app.dependencies.deps_dispatch import buildDispatchWriter, buildReviewNotices
from app.dependencies.deps_holds import buildHoldMover
from app.repositories.repo_dispatch_rolls import DispatchRollRepository
from app.repositories.repo_holds import HoldRepository
from app.repositories.repo_load_scans import LoadScanRepository
from app.repositories.repo_loads import LoadRepository
from app.repositories.repo_masters import CustomerRepository
from app.repositories.repo_rolls import RollRepository
from app.repositories.repo_swaps import SwapRepository
from app.services.service_load_changes import (
    LoadChangeService,
    LoadChangeServiceDependencies,
    LoadChangeServiceInf,
)
from app.services.service_load_finalize import (
    LoadFinalizer,
    LoadFinalizerDependencies,
    LoadFinalizerInf,
)
from app.services.service_load_scans import (
    LoadScanService,
    LoadScanServiceDependencies,
    LoadScanServiceInf,
)
from app.services.service_loads import LoadService, LoadServiceDependencies, LoadServiceInf


def buildLoadService(session: AsyncSession) -> LoadServiceInf:
    return LoadService(
        LoadServiceDependencies(
            session=session,
            loads=LoadRepository(session),
            scans=LoadScanRepository(session),
            holds=HoldRepository(session),
            rolls=RollRepository(session),
        )
    )


def getLoadService(session: DbSession) -> LoadServiceInf:
    return buildLoadService(session)


def buildLoadChangeService(session: AsyncSession, settings: Settings) -> LoadChangeServiceInf:
    return LoadChangeService(
        LoadChangeServiceDependencies(
            session=session,
            loads=LoadRepository(session),
            scans=LoadScanRepository(session),
            holds=HoldRepository(session),
            rolls=RollRepository(session),
            customers=CustomerRepository(session),
            dispatchRolls=DispatchRollRepository(session),
            mover=buildHoldMover(session),
            reads=buildLoadService(session),
            settings=getSettingsService(session),
            audit=getAuditService(session),
            zone=ZoneInfo(settings.timezone),
        )
    )


def getLoadChangeService(session: DbSession, settings: AppSettings) -> LoadChangeServiceInf:
    return buildLoadChangeService(session, settings)


def getLoadScanService(session: DbSession) -> LoadScanServiceInf:
    return LoadScanService(
        LoadScanServiceDependencies(
            session=session,
            loads=LoadRepository(session),
            scans=LoadScanRepository(session),
            holds=HoldRepository(session),
            rolls=RollRepository(session),
            dispatchRolls=DispatchRollRepository(session),
            reads=buildLoadService(session),
            audit=getAuditService(session),
        )
    )


def buildLoadFinalizer(session: AsyncSession, settings: Settings) -> LoadFinalizerInf:
    return LoadFinalizer(
        LoadFinalizerDependencies(
            session=session,
            loads=LoadRepository(session),
            scans=LoadScanRepository(session),
            swaps=SwapRepository(session),
            rolls=RollRepository(session),
            customers=CustomerRepository(session),
            writer=buildDispatchWriter(session, settings),
            notices=buildReviewNotices(session, settings),
            reads=buildLoadService(session),
            audit=getAuditService(session),
        )
    )


def getLoadFinalizer(session: DbSession, settings: AppSettings) -> LoadFinalizerInf:
    return buildLoadFinalizer(session, settings)
