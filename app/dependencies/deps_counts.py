# Stock checks: the services behind /stock-counts.

from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies.deps_common import AppSettings, DbSession, getAuditService
from app.dependencies.deps_dispatch import buildReviewNotices
from app.dependencies.deps_holds import buildHoldMover, buildHoldNotices
from app.dependencies.deps_reports import buildWorkbookMaker
from app.repositories.repo_count_lines import CountLineRepository
from app.repositories.repo_count_results import CountResultRepository
from app.repositories.repo_counts import CountRepository
from app.repositories.repo_holds import HoldRepository
from app.repositories.repo_masters import FilmRepository, TreatmentRepository
from app.repositories.repo_rolls import RollRepository
from app.services.service_count_approval import (
    CountApprovalService,
    CountApprovalServiceDependencies,
    CountApprovalServiceInf,
)
from app.services.service_count_changes import (
    CountChangeService,
    CountChangeServiceDependencies,
    CountChangeServiceInf,
)
from app.services.service_count_scans import (
    CountScanService,
    CountScanServiceDependencies,
    CountScanServiceInf,
)
from app.services.service_counts import CountService, CountServiceDependencies, CountServiceInf
from app.services.service_roll_state import RollStateMachine


def buildCountService(session: AsyncSession, batchRows: int) -> CountServiceInf:
    return CountService(
        CountServiceDependencies(
            session=session,
            counts=CountRepository(session),
            lines=CountLineRepository(session),
            variance=CountResultRepository(session),
            workbooks=buildWorkbookMaker(),
            batchRows=batchRows,
        )
    )


def getCountService(session: DbSession, settings: AppSettings) -> CountServiceInf:
    return buildCountService(session, settings.exportBatchRows)


def getCountChangeService(session: DbSession, settings: AppSettings) -> CountChangeServiceInf:
    return CountChangeService(
        CountChangeServiceDependencies(
            session=session,
            counts=CountRepository(session),
            lines=CountLineRepository(session),
            variance=CountResultRepository(session),
            films=FilmRepository(session),
            treatments=TreatmentRepository(session),
            notices=buildReviewNotices(session, settings),
            reads=buildCountService(session, settings.exportBatchRows),
            audit=getAuditService(session),
        )
    )


def getCountScanService(session: DbSession) -> CountScanServiceInf:
    return CountScanService(
        CountScanServiceDependencies(
            session=session,
            counts=CountRepository(session),
            lines=CountLineRepository(session),
            rolls=RollRepository(session),
        )
    )


def getCountApprovalService(session: DbSession, settings: AppSettings) -> CountApprovalServiceInf:
    return CountApprovalService(
        CountApprovalServiceDependencies(
            session=session,
            counts=CountRepository(session),
            variance=CountResultRepository(session),
            holds=HoldRepository(session),
            rolls=RollRepository(session),
            mover=buildHoldMover(session),
            notices=buildHoldNotices(session, settings),
            machine=RollStateMachine(),
            reads=buildCountService(session, settings.exportBatchRows),
            audit=getAuditService(session),
        )
    )
