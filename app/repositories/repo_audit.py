# The audit log (append-only): adding entries and reading them back a page at a time.

from abc import ABC, abstractmethod
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import ColumnElement, Select, String, cast, func, select
from sqlalchemy.orm import InstrumentedAttribute

from app.constants.const_audit import AuditEntity
from app.constants.const_prices import PRICE_ANY_SPEC, PRICE_LABEL_RATE
from app.constants.const_specs import (
    SPEC_MICRON_UNIT,
    SPEC_SEPARATOR,
    SPEC_SQL_NUMBER_FORMAT,
    SPEC_WIDTH_UNIT,
)
from app.core.pagination import PageParams, PageResult
from app.models.model_audit import AuditLog
from app.models.model_counts import StockCount
from app.models.model_dispatch import Dispatch
from app.models.model_holds import Hold
from app.models.model_inwards import Inward, Roll
from app.models.model_loads import DispatchLoad
from app.models.model_masters import Customer, Supplier
from app.models.model_offers import Offer, SpecPrice
from app.models.model_stock import StockLevel
from app.models.model_users import LoginSession, User
from app.repositories.base_repository import BaseRepository, containsPattern
from app.schemas.schema_audit import AuditFilters


# One entry with the name of the user who made it (None for the system) and
# what its record is called now (None when the area has no names).
@dataclass(frozen=True)
class AuditRow:
    entry: AuditLog
    userName: str | None
    recordLabel: str | None


# (area, record id) -> what the record is called now.
type RecordLabels = dict[tuple[str, int], str]
# The (id, name) query of some records of one area.
type LabelSource = Callable[[Collection[int]], Select[int, str]]


def namedBy(idColumn: InstrumentedAttribute[int], name: InstrumentedAttribute[str]) -> LabelSource:
    return lambda ids: select(idColumn, name).where(idColumn.in_(ids))


# A price is named by its spec and rate ("BOPP · 20 mic · ₹182.50/kg"), the
# spec reading as specText writes it.
def priceNames(ids: Collection[int]) -> Select[int, str]:
    spec = func.concat_ws(
        SPEC_SEPARATOR,
        SpecPrice.film,
        SpecPrice.treatment,
        measured(SpecPrice.micron, SPEC_MICRON_UNIT),
        measured(SpecPrice.widthMm, SPEC_WIDTH_UNIT),
    )
    before, after = PRICE_LABEL_RATE.split("{rate}")
    label = func.concat(
        func.coalesce(func.nullif(spec, ""), PRICE_ANY_SPEC),
        before,
        cast(SpecPrice.ratePerKg, String),
        after,
    )
    return select(SpecPrice.id, label).where(SpecPrice.id.in_(ids))


# A low-stock level is named by its spec ("BOPP Gloss · 20 mic").
def levelNames(ids: Collection[int]) -> Select[int, str]:
    spec = func.concat_ws(
        SPEC_SEPARATOR,
        StockLevel.film,
        StockLevel.treatment,
        measured(StockLevel.micron, SPEC_MICRON_UNIT),
        measured(StockLevel.widthMm, SPEC_WIDTH_UNIT),
    )
    return select(StockLevel.id, spec).where(StockLevel.id.in_(ids))


# "1,000 mm" (grouped, trailing zeros dropped, as groupedDecimal writes it);
# NULL when the field is "any" (|| keeps NULL, which concat_ws then leaves out).
def measured(column: InstrumentedAttribute[Decimal | None], unit: str) -> ColumnElement[str]:
    picture = func.to_char(func.trim_scale(column), SPEC_SQL_NUMBER_FORMAT)
    grouped = func.rtrim(picture, ".", type_=String)
    return grouped + f" {unit}"


# A sign-in is named by the person who signed in.
def sessionNames(ids: Collection[int]) -> Select[int, str]:
    return (
        select(LoginSession.id, User.fullName)
        .join(User, User.id == LoginSession.userId)
        .where(LoginSession.id.in_(ids))
    )


# Each area whose records have a name to show.
LABEL_SOURCES: dict[str, LabelSource] = {
    AuditEntity.ROLL: namedBy(Roll.id, Roll.rollNo),
    AuditEntity.INWARD: namedBy(Inward.id, Inward.inwardNo),
    AuditEntity.USER: namedBy(User.id, User.fullName),
    AuditEntity.SUPPLIER: namedBy(Supplier.id, Supplier.name),
    AuditEntity.CUSTOMER: namedBy(Customer.id, Customer.name),
    AuditEntity.HOLD: namedBy(Hold.id, Hold.holdNo),
    AuditEntity.DISPATCH: namedBy(Dispatch.id, Dispatch.dispatchNo),
    AuditEntity.OFFER: namedBy(Offer.id, Offer.offerNo),
    AuditEntity.LOAD: namedBy(DispatchLoad.id, DispatchLoad.loadNo),
    AuditEntity.COUNT: namedBy(StockCount.id, StockCount.countNo),
    AuditEntity.PRICE: priceNames,
    AuditEntity.STOCK_LEVEL: levelNames,
    AuditEntity.SESSION: sessionNames,
}


class AuditRepositoryInf(ABC):
    @abstractmethod
    async def add(self, row: AuditLog) -> AuditLog: ...

    @abstractmethod
    async def pageEntries(
        self, filters: AuditFilters, params: PageParams
    ) -> PageResult[AuditRow]: ...

    @abstractmethod
    async def recordLabels(self, records: Iterable[tuple[str, int | None]]) -> RecordLabels: ...


class AuditRepository(BaseRepository[AuditLog], AuditRepositoryInf):
    model = AuditLog

    # Newest first.
    async def pageEntries(self, filters: AuditFilters, params: PageParams) -> PageResult[AuditRow]:
        conditions = conditionsOf(filters)
        statement = (
            select(AuditLog, User.fullName)
            .outerjoin(User, User.id == AuditLog.userId)
            .where(*conditions)
            .order_by(AuditLog.at.desc(), AuditLog.id.desc())
        )
        countStatement = select(func.count()).select_from(AuditLog).where(*conditions)
        total = await self.session.scalar(countStatement) or 0
        rows = (
            await self.session.execute(statement.limit(params.limit).offset(params.offset))
        ).all()
        labels = await self.recordLabels((entry.entityType, entry.entityId) for entry, _ in rows)
        items = [
            AuditRow(
                entry=entry,
                userName=name,
                recordLabel=labelOf(labels, entry.entityType, entry.entityId),
            )
            for entry, name in rows
        ]
        return PageResult(items=items, total=total)

    # One query per area (never per record); records without a name are left out.
    async def recordLabels(self, records: Iterable[tuple[str, int | None]]) -> RecordLabels:
        idsByArea: defaultdict[str, set[int]] = defaultdict(set)
        for area, recordId in records:
            if recordId is not None and area in LABEL_SOURCES:
                idsByArea[area].add(recordId)
        labels: RecordLabels = {}
        for area, ids in idsByArea.items():
            found = await self.session.execute(LABEL_SOURCES[area](ids))
            labels.update({(area, key): name for key, name in found})
        return labels


def conditionsOf(filters: AuditFilters) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if filters.since is not None:
        conditions.append(AuditLog.at >= filters.since)
    if filters.until is not None:
        conditions.append(AuditLog.at < filters.until)
    if filters.system:
        conditions.append(AuditLog.userId.is_(None))
    elif filters.userId is not None:
        conditions.append(AuditLog.userId == filters.userId)
    if filters.entityType:
        conditions.append(AuditLog.entityType == filters.entityType)
    if filters.entityId is not None:
        conditions.append(AuditLog.entityId == filters.entityId)
    if filters.actions:
        conditions.append(AuditLog.action.in_(filters.actions))
    if filters.search:
        conditions.append(AuditLog.summary.ilike(containsPattern(filters.search)))
    return conditions


def labelOf(labels: RecordLabels, area: str, recordId: int | None) -> str | None:
    return None if recordId is None else labels.get((area, recordId))
