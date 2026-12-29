# Builders for receiving stock. The worker's staleDrafts job builds the draft
# service from the same builders, with its own session and file store.

from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.logs import getLogger
from app.dependencies.deps_common import AppSettings, DbSession, getAuditService, getSettingsService
from app.dependencies.deps_files import FileKit, KitDep, buildUploadService
from app.dependencies.deps_masters import getFilmService, getSupplierService, getTreatmentService
from app.repositories.repo_inward_drafts import DraftRowRepository, InwardDraftRepository
from app.repositories.repo_inward_rolls import InwardRollRepository
from app.repositories.repo_inwards import InwardRepository
from app.services.service_draft_review import (
    DraftReview,
    DraftReviewDependencies,
    DraftReviewInf,
)
from app.services.service_inward_changes import (
    InwardChangeService,
    InwardChangeServiceDependencies,
    InwardChangeServiceInf,
)
from app.services.service_inward_drafts import (
    InwardDraftService,
    InwardDraftServiceDependencies,
    InwardDraftServiceInf,
)
from app.services.service_inward_files import (
    InwardFileService,
    InwardFileServiceDependencies,
    InwardFileServiceInf,
)
from app.services.service_inward_reading import DeliveryReader
from app.services.service_inward_upload import (
    InwardUploadService,
    InwardUploadServiceDependencies,
    InwardUploadServiceInf,
)
from app.services.service_inwards import (
    ImportLimits,
    InwardService,
    InwardServiceDependencies,
    InwardServiceInf,
)


def buildDraftReview(session: AsyncSession, settings: Settings) -> DraftReviewInf:
    audit = getAuditService(session)
    return DraftReview(
        DraftReviewDependencies(
            rows=DraftRowRepository(session),
            rolls=InwardRollRepository(session),
            settings=getSettingsService(session),
            suppliers=getSupplierService(session, audit),
            films=getFilmService(session, audit),
            treatments=getTreatmentService(session, audit),
            batchRows=settings.importBatchRows,
            zone=ZoneInfo(settings.timezone),
        )
    )


def buildInwardDraftService(session: AsyncSession, kit: FileKit) -> InwardDraftServiceInf:
    return InwardDraftService(
        InwardDraftServiceDependencies(
            session=session,
            drafts=InwardDraftRepository(session),
            rows=DraftRowRepository(session),
            inwards=InwardRepository(session),
            review=buildDraftReview(session, kit.settings),
            uploads=buildUploadService(kit),
            retentionHours=kit.settings.importDraftRetentionHours,
            logger=getLogger("app.inward.drafts"),
        )
    )


def getInwardDraftService(session: DbSession, kit: KitDep) -> InwardDraftServiceInf:
    return buildInwardDraftService(session, kit)


def getInwardUploadService(
    session: DbSession,
    kit: KitDep,
    draftService: Annotated[InwardDraftServiceInf, Depends(getInwardDraftService)],
) -> InwardUploadServiceInf:
    return InwardUploadService(
        InwardUploadServiceDependencies(
            session=session,
            drafts=InwardDraftRepository(session),
            rows=DraftRowRepository(session),
            review=buildDraftReview(session, kit.settings),
            uploads=buildUploadService(kit),
            reader=DeliveryReader(kit.settings.importMaxRows),
            draftService=draftService,
            batchRows=kit.settings.importBatchRows,
            logger=getLogger("app.inward.upload"),
        )
    )


def buildInwardService(session: AsyncSession, settings: Settings) -> InwardServiceInf:
    return InwardService(
        InwardServiceDependencies(
            session=session,
            inwards=InwardRepository(session),
            rolls=InwardRollRepository(session),
            drafts=InwardDraftRepository(session),
            rows=DraftRowRepository(session),
            review=buildDraftReview(session, settings),
            audit=getAuditService(session),
            limits=ImportLimits(maxUploadMb=settings.maxUploadMb, maxRows=settings.importMaxRows),
            timezone=settings.timezone,
        )
    )


def getInwardService(session: DbSession, settings: AppSettings) -> InwardServiceInf:
    return buildInwardService(session, settings)


def getInwardChangeService(session: DbSession, settings: AppSettings) -> InwardChangeServiceInf:
    return InwardChangeService(
        InwardChangeServiceDependencies(
            session=session,
            inwards=InwardRepository(session),
            rolls=InwardRollRepository(session),
            review=buildDraftReview(session, settings),
            reads=buildInwardService(session, settings),
            audit=getAuditService(session),
        )
    )


def getInwardFileService(session: DbSession, kit: KitDep) -> InwardFileServiceInf:
    return InwardFileService(
        InwardFileServiceDependencies(
            session=session, inwards=InwardRepository(session), uploads=buildUploadService(kit)
        )
    )
