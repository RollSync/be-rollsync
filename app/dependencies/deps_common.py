# Builders of the services every area uses: settings, audit, notify and
# sessions. Each request gets its own instances, sharing the request's
# database session.

import base64
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import SessionCookie
from app.core.config import Settings
from app.core.database import getSession
from app.core.ratelimit import SlidingWindowLimiter
from app.repositories.repo_audit import AuditRepository
from app.repositories.repo_outbox import OutboxRepository
from app.repositories.repo_sessions import SessionRepository
from app.repositories.repo_settings import SettingsRepository
from app.services.service_audit import AuditService, AuditServiceInf
from app.services.service_notify import NotifyService, NotifyServiceInf
from app.services.service_sessions import (
    SessionService,
    SessionServiceDependencies,
    SessionServiceInf,
)
from app.services.service_settings import SettingsService, SettingsServiceInf

DbSession = Annotated[AsyncSession, Depends(getSession)]


# The settings the app was started with (set in the lifespan).
def getAppSettings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


AppSettings = Annotated[Settings, Depends(getAppSettings)]


def getLoginLimiter(request: Request) -> SlidingWindowLimiter:
    limiter: SlidingWindowLimiter = request.app.state.loginLimiter
    return limiter


def getSessionCookie(settings: AppSettings) -> SessionCookie:
    return SessionCookie(settings)


def getAuditService(session: DbSession) -> AuditServiceInf:
    return AuditService(AuditRepository(session))


def getSettingsService(session: DbSession) -> SettingsServiceInf:
    return SettingsService(SettingsRepository(session))


def getNotifyService(session: DbSession) -> NotifyServiceInf:
    return NotifyService(OutboxRepository(session))


def getSessionService(
    session: DbSession,
    settings: AppSettings,
    appSettings: Annotated[SettingsServiceInf, Depends(getSettingsService)],
) -> SessionServiceInf:
    return SessionService(
        SessionServiceDependencies(
            sessions=SessionRepository(session), settings=appSettings, config=settings
        )
    )


# The 2FA secret key, decoded (config already checked it is base64 of 32 bytes).
def mfaKeyOf(settings: Settings) -> bytes:
    return base64.b64decode(settings.mfaEncryptionKey.get_secret_value())
