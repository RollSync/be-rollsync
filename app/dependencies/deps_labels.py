# Builders for roll labels.

from zoneinfo import ZoneInfo

from app.dependencies.deps_common import AppSettings, DbSession, getSettingsService
from app.dependencies.deps_notify import TEMPLATES_PATH
from app.pkg.templates.renderer import TemplateRenderer
from app.repositories.repo_roll_labels import RollLabelRepository
from app.repositories.repo_rolls import RollRepository
from app.services.service_labels import LabelService, LabelServiceDependencies, LabelServiceInf


def getLabelService(session: DbSession, settings: AppSettings) -> LabelServiceInf:
    return LabelService(
        LabelServiceDependencies(
            session=session,
            rolls=RollRepository(session),
            labels=RollLabelRepository(session),
            settings=getSettingsService(session),
            renderer=TemplateRenderer(TEMPLATES_PATH, {}),
            zone=ZoneInfo(settings.timezone),
        )
    )
