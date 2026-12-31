# Builder for the packing-list check of an inward.

from zoneinfo import ZoneInfo

from app.dependencies.deps_common import DbSession, getAuditService, getSettingsService
from app.dependencies.deps_dispatch import buildReviewNotices
from app.dependencies.deps_files import KitDep, buildUploadService
from app.dependencies.deps_masters import getFilmService, getTreatmentService
from app.dependencies.deps_notify import TEMPLATES_PATH
from app.dependencies.deps_offers import buildLetterheadService
from app.dependencies.deps_rolls import getRollEditService
from app.pkg.templates.renderer import TemplateRenderer
from app.repositories.repo_reconciliation import ReconRepository
from app.services.service_claim_sheet import ClaimSheetMaker, ClaimSheetMakerDependencies
from app.services.service_inward_reading import DeliveryReader
from app.services.service_packing_list_reading import PackingListReader
from app.services.service_recon_views import ReconView
from app.services.service_reconciliation import (
    ReconciliationService,
    ReconciliationServiceDependencies,
    ReconciliationServiceInf,
)


def getReconciliationService(session: DbSession, kit: KitDep) -> ReconciliationServiceInf:
    audit = getAuditService(session)
    settings = kit.settings
    return ReconciliationService(
        ReconciliationServiceDependencies(
            session=session,
            recon=ReconRepository(session),
            uploads=buildUploadService(kit),
            reader=PackingListReader(DeliveryReader(settings.importMaxRows)),
            films=getFilmService(session, audit),
            treatments=getTreatmentService(session, audit),
            rollEdits=getRollEditService(session),
            settings=getSettingsService(session),
            notices=buildReviewNotices(session, settings),
            audit=audit,
            claims=ClaimSheetMaker(
                ClaimSheetMakerDependencies(
                    renderer=TemplateRenderer(TEMPLATES_PATH, {}),
                    letterhead=buildLetterheadService(session, kit),
                    zone=ZoneInfo(settings.timezone),
                )
            ),
            view=ReconView(maxUploadMb=settings.maxUploadMb),
        )
    )
