# Stock checks, write side: start a count (one open at a time), close it (the
# variance is worked out and frozen, and the admins are told), recount chosen
# rolls in a new count, and cancel. Nothing here changes stock: only approval
# does.

from abc import ABC, abstractmethod
from dataclasses import dataclass

from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import (
    ACTION_COUNT_CANCEL,
    ACTION_COUNT_CLOSE,
    ACTION_COUNT_START,
    AuditEntity,
)
from app.constants.const_counts import (
    COUNT_ALREADY_OPEN,
    COUNT_CANCELLED_SUMMARY,
    COUNT_CLOSED_SUMMARY,
    COUNT_FILM_NOT_FOUND,
    COUNT_NOT_CANCELLABLE,
    COUNT_NOT_CLOSED,
    COUNT_NOT_FOUND,
    COUNT_NOT_OPEN,
    COUNT_NOTHING_SCANNED,
    COUNT_RECOUNT_NOTHING,
    COUNT_RESULT_UNKNOWN,
    COUNT_STARTED_SUMMARY,
    COUNT_TREATMENT_NOT_FOUND,
    CountResult,
    CountStatus,
)
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ConflictError, ResourceNotFound, ValidationError
from app.models.model_counts import StockCount
from app.models.model_masters import Film, Treatment
from app.pkg.utils.text import pluralOf
from app.repositories.repo_count_lines import CountLineRepositoryInf
from app.repositories.repo_count_results import CountResultRepositoryInf
from app.repositories.repo_counts import CountRepositoryInf
from app.repositories.repo_masters import NamedRepositoryInf
from app.schemas.schema_counts import (
    CountCancelIn,
    CountCloseIn,
    CountCreateIn,
    CountDetailOut,
    CountRecountIn,
    CountScopeIn,
)
from app.services.service_audit import AuditEntry, AuditServiceInf
from app.services.service_count_variance import CountFindings, varianceOf
from app.services.service_count_views import scopeKeyOf, scopeTextOf
from app.services.service_counts import CountChange, CountServiceInf
from app.services.service_review_notices import CountWaitingNotice, ReviewNoticesInf


class CountChangeServiceInf(ABC):
    @abstractmethod
    async def startCount(self, context: AuthContext, body: CountCreateIn) -> CountDetailOut: ...

    @abstractmethod
    async def close(
        self, context: AuthContext, change: CountChange[CountCloseIn]
    ) -> CountDetailOut: ...

    @abstractmethod
    async def recount(
        self, context: AuthContext, change: CountChange[CountRecountIn]
    ) -> CountDetailOut: ...

    @abstractmethod
    async def cancel(
        self, context: AuthContext, change: CountChange[CountCancelIn]
    ) -> CountDetailOut: ...


@dataclass(frozen=True)
class CountChangeServiceDependencies:
    session: AsyncSession
    counts: CountRepositoryInf
    lines: CountLineRepositoryInf
    variance: CountResultRepositoryInf
    films: NamedRepositoryInf[Film]
    treatments: NamedRepositoryInf[Treatment]
    notices: ReviewNoticesInf
    reads: CountServiceInf
    audit: AuditServiceInf


# One audit line about a count.
@dataclass(frozen=True)
class CountRecord:
    context: AuthContext
    count: StockCount
    action: str
    summary: str
    reason: str | None = None


class CountChangeService(CountChangeServiceInf):
    def __init__(self, deps: CountChangeServiceDependencies) -> None:
        self.session = deps.session
        self.counts = deps.counts
        self.lines = deps.lines
        self.variance = deps.variance
        self.films = deps.films
        self.treatments = deps.treatments
        self.notices = deps.notices
        self.reads = deps.reads
        self.audit = deps.audit

    # Raises ValidationError (another count is open, a film or treatment that
    # doesn't exist). A retry with the same clientRequestId returns the count
    # it made.
    async def startCount(self, context: AuthContext, body: CountCreateIn) -> CountDetailOut:
        async with transaction(self.session):
            existing = await self.counts.byClientRequest(body.clientRequestId)
            countId = existing.id if existing else await self.newCount(context, body)
        return await self.reads.getCount(context, countId)

    async def newCount(self, context: AuthContext, body: CountCreateIn) -> int:
        await self.ensureScope(body.scope)
        await self.ensureNoneOpen()
        scope = body.scope
        count = await self.counts.add(
            StockCount(
                scopeLocation=scope.location,
                scopeFilm=scope.film,
                scopeTreatment=scope.treatment,
                scopeMicron=scope.micron,
                scopeWidthMm=scope.widthMm,
                isBlind=body.isBlind,
                notes=body.notes,
                clientRequestId=body.clientRequestId,
                startedBy=context.userId,
            )
        )
        summary = COUNT_STARTED_SUMMARY.format(
            countNo=count.countNo, scope=scopeTextOf(count, None)
        )
        await self.record(CountRecord(context, count, ACTION_COUNT_START, summary))
        return count.id

    async def ensureScope(self, scope: CountScopeIn) -> None:
        if scope.film and await self.films.getByName(scope.film) is None:
            raise ValidationError.ofField("scope.film", COUNT_FILM_NOT_FOUND)
        if scope.treatment and await self.treatments.getByName(scope.treatment) is None:
            raise ValidationError.ofField("scope.treatment", COUNT_TREATMENT_NOT_FOUND)

    # Starting takes turns, so one count is open at most.
    async def ensureNoneOpen(self) -> None:
        await self.counts.lockStarting()
        current = await self.counts.openCount()
        if current is not None:
            raise ValidationError(COUNT_ALREADY_OPEN.format(countNo=current.countNo))

    # The variance is worked out and frozen; stock doesn't change. Raises
    # ResourceNotFound, ConflictError and ValidationError (not open, nothing
    # scanned).
    async def close(
        self, context: AuthContext, change: CountChange[CountCloseIn]
    ) -> CountDetailOut:
        async with transaction(self.session):
            count = await self.lockedCount(change.countId, change.body.version)
            if count.status != CountStatus.OPEN:
                raise ValidationError(COUNT_NOT_OPEN.format(status=count.status))
            scanned = await self.lines.total(count.id, None)
            if not scanned:
                raise ValidationError(COUNT_NOTHING_SCANNED)
            findings = CountFindings(
                countId=count.id,
                expected=await self.counts.expectedRolls(scopeKeyOf(count)),
                scans=await self.lines.firstRollScans(count.id),
                unknown=await self.lines.firstUnknownScans(count.id),
            )
            rows = varianceOf(findings)
            await self.variance.addMany(rows)
            count.status = CountStatus.CLOSED
            count.closedAt = func.now()
            count.closedBy = context.userId
            count.expectedRolls = len(findings.expected)
            count.version += 1
            matched = sum(1 for row in rows if row.result == CountResult.MATCHED)
            gone = sum(1 for row in rows if row.result == CountResult.LEFT_DURING_COUNT)
            problems = len(rows) - matched - gone
            summary = COUNT_CLOSED_SUMMARY.format(
                countNo=count.countNo, scanned=scanned, differences=len(rows) - matched
            )
            await self.record(CountRecord(context, count, ACTION_COUNT_CLOSE, summary))
            notice = CountWaitingNotice(
                countId=count.id,
                countNo=count.countNo,
                scope=scopeTextOf(count, await self.recountOfNo(count)),
                matched=matched,
                problems=problems,
            )
            await self.notices.countWaiting(notice)
        return await self.reads.getCount(context, change.countId)

    # A new count of the chosen rows' rolls. Raises ResourceNotFound and
    # ValidationError (the count isn't closed, rows not in it, no rolls in
    # RollSync among them, another count is open).
    async def recount(
        self, context: AuthContext, change: CountChange[CountRecountIn]
    ) -> CountDetailOut:
        resultIds = change.body.resultIds
        async with transaction(self.session):
            original = await self.counts.get(change.countId, forUpdate=True)
            if original is None:
                raise ResourceNotFound(COUNT_NOT_FOUND)
            if original.status != CountStatus.CLOSED:
                raise ValidationError(COUNT_NOT_CLOSED)
            rows = await self.variance.ofIds(original.id, resultIds)
            if len(rows) < len(resultIds):
                reason = pluralOf(len(resultIds) - len(rows), COUNT_RESULT_UNKNOWN)
                raise ValidationError.ofField("resultIds", reason)
            rollIds = sorted({row.rollId for row in rows if row.rollId is not None})
            if not rollIds:
                raise ValidationError.ofField("resultIds", COUNT_RECOUNT_NOTHING)
            await self.ensureNoneOpen()
            count = await self.counts.add(
                StockCount(
                    isBlind=original.isBlind,
                    recountOfId=original.id,
                    startedBy=context.userId,
                )
            )
            await self.counts.addTargets(count.id, rollIds)
            summary = COUNT_STARTED_SUMMARY.format(
                countNo=count.countNo, scope=scopeTextOf(count, original.countNo)
            )
            await self.record(CountRecord(context, count, ACTION_COUNT_START, summary))
        return await self.reads.getCount(context, count.id)

    # Stock doesn't change. Raises ResourceNotFound, ConflictError and
    # ValidationError (approved or cancelled already).
    async def cancel(
        self, context: AuthContext, change: CountChange[CountCancelIn]
    ) -> CountDetailOut:
        async with transaction(self.session):
            count = await self.lockedCount(change.countId, change.body.version)
            if count.status not in (CountStatus.OPEN, CountStatus.CLOSED):
                raise ValidationError(COUNT_NOT_CANCELLABLE.format(status=count.status))
            count.status = CountStatus.CANCELLED
            count.cancelledAt = func.now()
            count.cancelledBy = context.userId
            count.cancelReason = change.body.reason
            count.version += 1
            summary = COUNT_CANCELLED_SUMMARY.format(
                countNo=count.countNo, reason=change.body.reason
            )
            record = CountRecord(context, count, ACTION_COUNT_CANCEL, summary, change.body.reason)
            await self.record(record)
        return await self.reads.getCount(context, change.countId)

    # The count, locked, at the version the screen read. Raises
    # ResourceNotFound and ConflictError.
    async def lockedCount(self, countId: int, version: int) -> StockCount:
        count = await self.counts.get(countId, forUpdate=True)
        if count is None:
            raise ResourceNotFound(COUNT_NOT_FOUND)
        ConflictError.ensureCurrent(count.version, version)
        return count

    async def recountOfNo(self, count: StockCount) -> str | None:
        if count.recountOfId is None:
            return None
        original = await self.counts.get(count.recountOfId)
        return original.countNo if original else None

    async def record(self, record: CountRecord) -> None:
        entry = AuditEntry(
            action=record.action,
            entityType=AuditEntity.COUNT,
            entityId=record.count.id,
            summary=record.summary,
            reason=record.reason,
        )
        await self.audit.record(record.context.actor(), entry)
