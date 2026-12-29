# Builders for the notify area. For the worker: the mailer and the template
# renderer are made once per process; the senders and services once per job
# run, sharing that run's database session. For the API: My email alerts.

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_aws import SES_SERVICE
from app.constants.const_notify import (
    DISPLAY_TIME_FORMAT,
    LIVE_CHANNELS,
    SMTP_TIMEOUT_SECONDS,
    TEMPLATES_FOLDER,
)
from app.core.config import Settings
from app.core.logs import AppLogger
from app.dependencies.deps_aws import buildAwsClient
from app.dependencies.deps_common import DbSession, getNotifyService, getSettingsService
from app.dependencies.deps_files import buildFileStore
from app.pkg.files.file_store import FileStore
from app.pkg.mail.fake_mailer import FakeMailer
from app.pkg.mail.mailer import Mailer
from app.pkg.mail.ses_mailer import SesMailer
from app.pkg.mail.smtp_mailer import SmtpMailer, SmtpOptions
from app.pkg.templates.renderer import TemplateRenderer
from app.repositories.repo_notify_prefs import NotifyPrefRepository
from app.repositories.repo_outbox import OutboxRepository
from app.repositories.repo_sessions import SessionRepository
from app.repositories.repo_users import LoginFailureRepository
from app.services.service_channels import ChannelRegistry, EmailSender, EmailSenderDependencies
from app.services.service_cleanup import (
    CleanupService,
    CleanupServiceDependencies,
    CleanupServiceInf,
)
from app.services.service_notify import NotifyServiceInf
from app.services.service_notify_prefs import (
    NotifyPrefsService,
    NotifyPrefsServiceDependencies,
    NotifyPrefsServiceInf,
)
from app.services.service_outbox import (
    OutboxService,
    OutboxServiceDependencies,
    OutboxServiceInf,
)
from app.services.service_settings import SettingsServiceInf

TEMPLATES_PATH = Path(__file__).resolve().parent.parent / TEMPLATES_FOLDER


# What the worker makes once and every dispatch run reuses.
@dataclass(frozen=True)
class SendingKit:
    mailer: Mailer
    renderer: TemplateRenderer
    fileStore: FileStore
    appUrl: str
    logger: AppLogger


# The mailer MAILER picks: Amazon SES, an SMTP server, or the in-memory fake.
def buildMailer(settings: Settings) -> Mailer:
    if settings.mailer == "ses":
        return SesMailer(buildAwsClient(settings, SES_SERVICE))
    if settings.mailer == "smtp":
        password = settings.smtpPassword.get_secret_value() if settings.smtpPassword else None
        return SmtpMailer(
            SmtpOptions(
                host=settings.smtpHost or "",
                port=settings.smtpPort,
                username=settings.smtpUsername,
                password=password,
                startTls=settings.smtpStarttls,
                timeoutSeconds=SMTP_TIMEOUT_SECONDS,
            )
        )
    return FakeMailer()


# Templates with a `localTime` filter: an RFC 3339 time shown in the app's
# timezone, e.g. "21 Dec 2026, 4:20 PM IST".
def buildTemplateRenderer(timezone: str) -> TemplateRenderer:
    zone = ZoneInfo(timezone)

    def localTime(value: str) -> str:
        local = datetime.fromisoformat(value).astimezone(zone)
        return f"{local.strftime(DISPLAY_TIME_FORMAT)} {local.tzname()}"

    return TemplateRenderer(TEMPLATES_PATH, {"localTime": localTime})


def buildSendingKit(settings: Settings, logger: AppLogger) -> SendingKit:
    return SendingKit(
        mailer=buildMailer(settings),
        renderer=buildTemplateRenderer(settings.timezone),
        fileStore=buildFileStore(settings),
        appUrl=settings.publicUrl,
        logger=logger,
    )


# One sender per live channel (system design §9).
def buildChannelRegistry(session: AsyncSession, kit: SendingKit) -> ChannelRegistry:
    email = EmailSender(
        EmailSenderDependencies(
            mailer=kit.mailer,
            renderer=kit.renderer,
            files=kit.fileStore,
            settings=getSettingsService(session),
            appUrl=kit.appUrl,
        )
    )
    return ChannelRegistry([email])


def buildOutboxService(session: AsyncSession, kit: SendingKit) -> OutboxServiceInf:
    return OutboxService(
        OutboxServiceDependencies(
            session=session,
            outbox=OutboxRepository(session),
            channels=buildChannelRegistry(session, kit),
            logger=kit.logger,
        )
    )


def buildCleanupService(session: AsyncSession) -> CleanupServiceInf:
    return CleanupService(
        CleanupServiceDependencies(
            session=session,
            sessions=SessionRepository(session),
            loginFailures=LoginFailureRepository(session),
            outbox=OutboxRepository(session),
        )
    )


def getNotifyPrefsService(
    session: DbSession,
    settings: Annotated[SettingsServiceInf, Depends(getSettingsService)],
    notify: Annotated[NotifyServiceInf, Depends(getNotifyService)],
) -> NotifyPrefsServiceInf:
    return NotifyPrefsService(
        NotifyPrefsServiceDependencies(
            session=session,
            prefs=NotifyPrefRepository(session),
            settings=settings,
            notify=notify,
            liveChannels=LIVE_CHANNELS,
        )
    )
