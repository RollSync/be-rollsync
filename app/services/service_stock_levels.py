# Low-stock levels (design 35): everyone sees them with free stock now;
# admins add, change and remove them, each change audited. Whether a level is
# low is worked out live; the hourly alerts job opens and closes its alert.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import AuditEntity
from app.constants.const_jobs import STOCK_ALERTS_INTERVAL_MINUTES
from app.constants.const_notify import KIND_LOW_STOCK
from app.constants.const_settings import SETTING_LOW_STOCK_RECOVER_MARGIN_PCT
from app.constants.const_stock_levels import (
    AUDIT_LEVEL_CREATE,
    AUDIT_LEVEL_DELETE,
    AUDIT_LEVEL_UPDATE,
    LEVEL_CREATED,
    LEVEL_DELETED,
    LEVEL_EXISTS,
    LEVEL_NEEDS_MINIMUM,
    LEVEL_NOT_FOUND,
    LEVEL_SUBJECT_KEY_FORMAT,
    LEVEL_UNKNOWN_FILM,
    LEVEL_UNKNOWN_TREATMENT,
    LEVEL_UPDATED,
    LevelState,
)
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ConflictError, ResourceNotFound, ValidationError
from app.core.permissions import Permission
from app.models.model_stock import StockLevel
from app.pkg.utils.time import nowUtc
from app.repositories.repo_alerts import AlertClose, AlertRepositoryInf
from app.repositories.repo_masters import NamedRepositoryInf
from app.repositories.repo_stock_levels import LevelSpec, LevelStatus, StockLevelRepositoryInf
from app.schemas.schema_common import sentFields
from app.schemas.schema_stock_levels import (
    StockLevelIn,
    StockLevelListOut,
    StockLevelOut,
    StockLevelUpdateIn,
)
from app.services.service_audit import AuditEntry, AuditServiceInf, changedFields
from app.services.service_settings import SettingsServiceInf
from app.services.service_spec_text import specText

# The fields of a level its audit entries compare.
LEVEL_FIELDS = ("film", "treatment", "micron", "widthMm", "minKg", "minRolls", "notes")


@dataclass(frozen=True)
class StockLevelServiceDependencies:
    session: AsyncSession
    levels: StockLevelRepositoryInf
    films: NamedRepositoryInf[Any]
    treatments: NamedRepositoryInf[Any]
    alerts: AlertRepositoryInf
    settings: SettingsServiceInf
    audit: AuditServiceInf


# A change to one level.
@dataclass(frozen=True)
class LevelChange:
    levelId: int
    body: StockLevelUpdateIn


class StockLevelServiceInf(ABC):
    @abstractmethod
    async def listLevels(self, context: AuthContext) -> StockLevelListOut: ...

    @abstractmethod
    async def createLevel(self, context: AuthContext, body: StockLevelIn) -> StockLevelOut: ...

    @abstractmethod
    async def updateLevel(self, context: AuthContext, change: LevelChange) -> StockLevelOut: ...

    @abstractmethod
    async def deleteLevel(self, context: AuthContext, levelId: int) -> None: ...


class StockLevelService(StockLevelServiceInf):
    def __init__(self, deps: StockLevelServiceDependencies) -> None:
        self.session = deps.session
        self.levels = deps.levels
        self.films = deps.films
        self.treatments = deps.treatments
        self.alerts = deps.alerts
        self.settings = deps.settings
        self.audit = deps.audit

    async def listLevels(self, context: AuthContext) -> StockLevelListOut:
        statuses = await self.levels.statuses()
        low = sum(1 for status in statuses if status.isLow)
        return StockLevelListOut(
            items=[levelOut(status) for status in statuses],
            total=len(statuses),
            low=low,
            ok=len(statuses) - low,
            recoverMarginPct=await self.settings.getNumber(SETTING_LOW_STOCK_RECOVER_MARGIN_PCT),
            checkEveryMinutes=STOCK_ALERTS_INTERVAL_MINUTES,
            canManage=context.can(Permission.MANAGE_STOCK_LEVELS),
        )

    # Raises ValidationError for an unknown film or treatment, ConflictError
    # when the spec already has a level.
    async def createLevel(self, context: AuthContext, body: StockLevelIn) -> StockLevelOut:
        async with transaction(self.session):
            values = body.model_dump()
            await self.ensureUsable(values, None)
            level = await self.levels.add(
                StockLevel(**values, createdBy=context.userId, isActive=True)
            )
            entry = AuditEntry(
                action=AUDIT_LEVEL_CREATE,
                entityType=AuditEntity.STOCK_LEVEL,
                entityId=level.id,
                summary=LEVEL_CREATED.format(spec=levelSpecText(level)),
                changes=changedFields({}, fieldsOf(level)),
            )
            await self.audit.record(context.actor(), entry)
        return await self.statusOut(level.id)

    # Raises ResourceNotFound, ConflictError for a stale version or a spec
    # that already has a level, ValidationError as createLevel.
    async def updateLevel(self, context: AuthContext, change: LevelChange) -> StockLevelOut:
        async with transaction(self.session):
            level = await self.activeLevel(change.levelId)
            ConflictError.ensureCurrent(level.version, change.body.version)
            before = fieldsOf(level)
            after = {**before, **sentFields(change.body)}
            after.pop("version", None)
            if after == before:
                return await self.statusOut(level.id)
            await self.ensureUsable(after, level.id)
            for name in LEVEL_FIELDS:
                setattr(level, name, after[name])
            level.version += 1
            await self.levels.reload(level)
            entry = AuditEntry(
                action=AUDIT_LEVEL_UPDATE,
                entityType=AuditEntity.STOCK_LEVEL,
                entityId=level.id,
                summary=LEVEL_UPDATED.format(spec=levelSpecText(level)),
                changes=changedFields(before, fieldsOf(level)),
            )
            await self.audit.record(context.actor(), entry)
        return await self.statusOut(level.id)

    # The level stops counting and its open alert closes. Raises ResourceNotFound.
    async def deleteLevel(self, context: AuthContext, levelId: int) -> None:
        async with transaction(self.session):
            level = await self.activeLevel(levelId)
            level.isActive = False
            level.version += 1
            subjectKey = LEVEL_SUBJECT_KEY_FORMAT.format(levelId=level.id)
            await self.alerts.close(AlertClose((KIND_LOW_STOCK,), subjectKey, nowUtc()))
            entry = AuditEntry(
                action=AUDIT_LEVEL_DELETE,
                entityType=AuditEntity.STOCK_LEVEL,
                entityId=level.id,
                summary=LEVEL_DELETED.format(spec=levelSpecText(level)),
            )
            await self.audit.record(context.actor(), entry)

    async def activeLevel(self, levelId: int) -> StockLevel:
        level = await self.levels.get(levelId, forUpdate=True)
        if level is None or not level.isActive:
            raise ResourceNotFound(LEVEL_NOT_FOUND)
        return level

    # The film and treatment must be in use, there must be a minimum, and
    # the spec must not have another active level.
    async def ensureUsable(self, values: dict[str, Any], exceptId: int | None) -> None:
        if values["minKg"] is None and values["minRolls"] is None:
            raise ValidationError.ofField("minKg", LEVEL_NEEDS_MINIMUM)
        film = await self.films.getByName(values["film"])
        if film is None or not film.isActive:
            raise ValidationError.ofField("film", LEVEL_UNKNOWN_FILM)
        if values["treatment"] is not None:
            treatment = await self.treatments.getByName(values["treatment"])
            if treatment is None or not treatment.isActive:
                raise ValidationError.ofField("treatment", LEVEL_UNKNOWN_TREATMENT)
        spec = LevelSpec(
            film=values["film"],
            treatment=values["treatment"],
            micron=values["micron"],
            widthMm=values["widthMm"],
        )
        if await self.levels.specTaken(spec, exceptId):
            raise ConflictError(LEVEL_EXISTS)

    async def statusOut(self, levelId: int) -> StockLevelOut:
        statuses = await self.levels.statuses(levelId)
        if not statuses:
            raise ResourceNotFound(LEVEL_NOT_FOUND)
        return levelOut(statuses[0])


def levelOut(status: LevelStatus) -> StockLevelOut:
    level = status.level
    return StockLevelOut(
        id=level.id,
        film=level.film or "",
        treatment=level.treatment,
        micron=level.micron,
        widthMm=level.widthMm,
        minKg=level.minKg,
        minRolls=level.minRolls,
        notes=level.notes,
        freeKg=status.freeKg,
        freeRolls=status.freeRolls,
        state=LevelState.LOW if status.isLow else LevelState.OK,
        lowSince=status.lowSince if status.isLow else None,
        version=level.version,
    )


def fieldsOf(level: StockLevel) -> dict[str, Any]:
    return {name: getattr(level, name) for name in LEVEL_FIELDS}


# "BOPP Metalized · 12 mic": the parts the level names, blanks left out.
def levelSpecText(level: StockLevel) -> str:
    return specText(level.film, level.treatment, level.micron, level.widthMm)
