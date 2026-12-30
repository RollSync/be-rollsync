# "Needs attention" (the Overview and the bell): what is waiting, read live,
# so an item drops off on its own once it is fixed. Each role sees only what
# it can act on: swaps and counts for admins, packing-list differences for
# those who decide them, the integrity check for admins, low stock for all.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import tzinfo

from app.constants.const_alerts import INTEGRITY_ISSUES_KEY, INTEGRITY_ROLLS_KEY
from app.constants.const_overview import (
    ATTENTION_COUNT_DETAIL,
    ATTENTION_COUNT_TITLE,
    ATTENTION_DATE_FORMAT,
    ATTENTION_DETAIL_SEPARATOR,
    ATTENTION_DIFFERENCES,
    ATTENTION_DISPATCH_DETAIL,
    ATTENTION_DISPATCH_TITLE,
    ATTENTION_INTEGRITY_DETAIL,
    ATTENTION_INTEGRITY_TITLE,
    ATTENTION_LOW_KG,
    ATTENTION_LOW_ROLLS,
    ATTENTION_LOW_TITLE,
    ATTENTION_MAX_ITEMS,
    ATTENTION_RECON_TITLE,
    ATTENTION_ROLLS,
    ATTENTION_SWAPS,
    ATTENTION_TIME_FORMAT,
    AttentionKind,
)
from app.constants.const_reports import NO_SUPPLIER_LABEL
from app.core.auth import AuthContext
from app.core.permissions import Permission
from app.models.model_notify import Alert
from app.pkg.utils.numbers import groupedDecimal
from app.pkg.utils.text import pluralOf
from app.repositories.repo_attention import (
    AttentionRepositoryInf,
    CountWaiting,
    ReconWaiting,
    ReviewWaiting,
)
from app.repositories.repo_stock_levels import LevelStatus, StockLevelRepositoryInf
from app.schemas.schema_overview import AttentionItemOut, AttentionOut
from app.services.service_count_views import scopeTextOf
from app.services.service_spec_text import specText


@dataclass(frozen=True)
class AttentionServiceDependencies:
    waiting: AttentionRepositoryInf
    levels: StockLevelRepositoryInf
    zone: tzinfo


class AttentionServiceInf(ABC):
    @abstractmethod
    async def attention(self, context: AuthContext) -> AttentionOut: ...


class AttentionService(AttentionServiceInf):
    def __init__(self, deps: AttentionServiceDependencies) -> None:
        self.waiting = deps.waiting
        self.levels = deps.levels
        self.zone = deps.zone

    # Most urgent first: the integrity check, swaps, counts, packing lists,
    # then low stock.
    async def attention(self, context: AuthContext) -> AttentionOut:
        items: list[AttentionItemOut] = []
        if context.can(Permission.VIEW_AUDIT):
            items += integrityItems(await self.waiting.integrityAlert())
        if context.can(Permission.RESOLVE_SWAPS):
            items += [reviewItem(review) for review in await self.waiting.reviewsWaiting()]
        if context.can(Permission.MANAGE_COUNTS):
            items += [self.countItem(count) for count in await self.waiting.countsWaiting()]
        if context.can(Permission.DECIDE_RECONCILIATION):
            items += [reconItem(recon) for recon in await self.waiting.reconsWaiting()]
        items += [lowItem(status) for status in await self.levels.statuses() if status.isLow]
        return AttentionOut(items=items[:ATTENTION_MAX_ITEMS], total=len(items))

    def countItem(self, waiting: CountWaiting) -> AttentionItemOut:
        count = waiting.count
        closedAt = count.closedAt.astimezone(self.zone) if count.closedAt else None
        closed = closedAt.strftime(ATTENTION_TIME_FORMAT).lower() if closedAt else ""
        return AttentionItemOut(
            kind=AttentionKind.COUNT_WAITING,
            targetId=count.id,
            title=ATTENTION_COUNT_TITLE.format(countNo=count.countNo),
            detail=ATTENTION_COUNT_DETAIL.format(
                scope=scopeTextOf(count, waiting.recountOfNo), closedAt=closed
            ),
            since=count.closedAt,
        )


def reviewItem(review: ReviewWaiting) -> AttentionItemOut:
    return AttentionItemOut(
        kind=AttentionKind.DISPATCH_REVIEW,
        targetId=review.dispatchId,
        title=ATTENTION_DISPATCH_TITLE.format(
            dispatchNo=review.dispatchNo, swaps=pluralOf(review.swaps, ATTENTION_SWAPS)
        ),
        detail=ATTENTION_DISPATCH_DETAIL.format(
            customer=review.customer,
            rolls=pluralOf(review.rolls, ATTENTION_ROLLS),
            loadedBy=review.loadedBy,
        ),
        since=review.since,
    )


def reconItem(recon: ReconWaiting) -> AttentionItemOut:
    parts = (
        recon.supplier or NO_SUPPLIER_LABEL,
        recon.invoiceNo,
        recon.receivedOn.strftime(ATTENTION_DATE_FORMAT),
    )
    return AttentionItemOut(
        kind=AttentionKind.RECON_OPEN,
        targetId=recon.inwardId,
        title=ATTENTION_RECON_TITLE.format(
            inwardNo=recon.inwardNo,
            differences=pluralOf(recon.differences, ATTENTION_DIFFERENCES),
        ),
        detail=ATTENTION_DETAIL_SEPARATOR.join(part for part in parts if part),
        since=recon.since,
    )


# Kg when the level has a kg minimum and is under it, else rolls.
def lowItem(status: LevelStatus) -> AttentionItemOut:
    level = status.level
    if level.minKg is not None and status.freeKg < level.minKg:
        detail = ATTENTION_LOW_KG.format(
            kg=groupedDecimal(status.freeKg), level=groupedDecimal(level.minKg)
        )
    else:
        detail = ATTENTION_LOW_ROLLS.format(
            rolls=pluralOf(status.freeRolls, ATTENTION_ROLLS), level=level.minRolls
        )
    return AttentionItemOut(
        kind=AttentionKind.LOW_STOCK,
        targetId=level.id,
        title=ATTENTION_LOW_TITLE.format(
            spec=specText(level.film, level.treatment, level.micron, level.widthMm)
        ),
        detail=detail,
        since=status.lowSince,
    )


# The open integrity alert, with how many rolls it found and which checks.
def integrityItems(alert: Alert | None) -> list[AttentionItemOut]:
    if alert is None:
        return []
    found = alert.lastValue or {}
    rolls = int(found.get(INTEGRITY_ROLLS_KEY, 0))
    issues = ", ".join(str(issue) for issue in found.get(INTEGRITY_ISSUES_KEY, []))
    return [
        AttentionItemOut(
            kind=AttentionKind.INTEGRITY,
            targetId=None,
            title=ATTENTION_INTEGRITY_TITLE.format(rolls=pluralOf(rolls, ATTENTION_ROLLS)),
            detail=ATTENTION_INTEGRITY_DETAIL.format(issues=issues),
            since=alert.openedAt,
        )
    ]
