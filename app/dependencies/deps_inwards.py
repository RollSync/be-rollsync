# Builders for receiving stock. The worker's staleDrafts job builds the draft
# service from the same builders, with its own session and file store.

from dataclasses import dataclass
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_files import BYTES_PER_MB, FILE_HEAD_BYTES, UPLOAD_CHUNK_BYTES
from app.core.config import Settings
from app.core.logs import getLogger
from app.dependencies.deps_common import AppSettings, DbSession, getAuditService, getSettingsService
from app.dependencies.deps_files import getFileStore
from app.dependencies.deps_masters import getFilmService, getSupplierService, getTreatmentService
from app.pkg.files.file_inspector import FileInspector, InspectorLimits
from app.pkg.files.file_store import FileStore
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
from app.services.service_uploads import (
    UploadService,
    UploadServiceDependencies,
    UploadServiceInf,
)


# What receiving needs besides the database session: the config and where files go.
@dataclass(frozen=True)
class ReceivingKit:
    settings: Settings
    fileStore: FileStore


def getReceivingKit(
    settings: AppSettings, fileStore: Annotated[FileStore, Depends(getFileStore)]
) -> ReceivingKit:
    return ReceivingKit(settings=settings, fileStore=fileStore)


KitDep = Annotated[ReceivingKit, Depends(getReceivingKit)]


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


def buildUploadService(kit: ReceivingKit) -> UploadServiceInf:
    maxMb = kit.settings.maxUploadMb
    inspector = FileInspector(
        InspectorLimits(
            maxBytes=maxMb * BYTES_PER_MB, chunkBytes=UPLOAD_CHUNK_BYTES, headBytes=FILE_HEAD_BYTES
        )
    )
    return UploadService(
        UploadServiceDependencies(
            fileStore=kit.fileStore,
            inspector=inspector,
            maxUploadMb=maxMb,
            logger=getLogger("app.uploads"),
        )
    )


def buildInwardDraftService(session: AsyncSession, kit: ReceivingKit) -> InwardDraftServiceInf:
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
