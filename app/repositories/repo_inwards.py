# Inwards (InwardRepository: create, list, detail, the same-file and
# same-invoice matches). The rolls they bring are in repo_inward_rolls.py.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    ScalarSelect,
    func,
    or_,
    select,
)
from sqlalchemy.orm import aliased

from app.constants.const_inward import INWARD_STATUS_CONFIRMED
from app.core.pagination import PageParams, PageResult
from app.models.model_inwards import Inward, Roll
from app.models.model_masters import Supplier
from app.models.model_users import User
from app.repositories.base_repository import AnySelect, BaseRepository, containsPattern
from app.schemas.schema_inwards import InwardFilters


# An inward with what its list and detail show beside it.
@dataclass(frozen=True)
class InwardView:
    inward: Inward
    supplierName: str | None
    createdByName: str
    rollCount: int
    totalMillWeightKg: Decimal
    cancelledByName: str | None


# A confirmed inward matched by something (the same file, the same invoice).
@dataclass(frozen=True)
class InwardMatch:
    id: int
    inwardNo: str
    receivedOn: date


class InwardRepositoryInf(ABC):
    @abstractmethod
    async def get(self, rowId: int, forUpdate: bool = False) -> Inward | None: ...

    @abstractmethod
    async def add(self, row: Inward) -> Inward: ...

    @abstractmethod
    async def reload(self, row: Inward) -> Inward: ...

    @abstractmethod
    async def byClientRequest(self, clientRequestId: UUID) -> Inward | None: ...

    @abstractmethod
    async def view(self, inwardId: int) -> InwardView | None: ...

    @abstractmethod
    async def pageViews(
        self, filters: InwardFilters, params: PageParams
    ) -> PageResult[InwardView]: ...

    @abstractmethod
    async def latestWithFile(self, sha256: str) -> InwardMatch | None: ...

    @abstractmethod
    async def latestWithInvoice(self, supplierId: int, invoiceNo: str) -> InwardMatch | None: ...


class InwardRepository(BaseRepository[Inward], InwardRepositoryInf):
    model = Inward

    async def byClientRequest(self, clientRequestId: UUID) -> Inward | None:
        statement = select(Inward).where(Inward.clientRequestId == clientRequestId)
        return await self.session.scalar(statement)

    async def view(self, inwardId: int) -> InwardView | None:
        found = (await self.session.execute(viewStatement().where(Inward.id == inwardId))).first()
        return viewOf(found) if found else None

    # Newest first: by receipt date, then by inward number.
    async def pageViews(self, filters: InwardFilters, params: PageParams) -> PageResult[InwardView]:
        conditions = conditionsOf(filters)
        total = await self.session.scalar(
            select(func.count()).select_from(Inward).where(*conditions)
        )
        statement = (
            viewStatement()
            .where(*conditions)
            .order_by(Inward.receivedOn.desc(), Inward.id.desc())
            .limit(params.limit)
            .offset(params.offset)
        )
        rows = await self.session.execute(statement)
        return PageResult(items=[viewOf(row) for row in rows], total=total or 0)

    async def latestWithFile(self, sha256: str) -> InwardMatch | None:
        return await self.latestMatch(Inward.sourceFileSha256 == sha256)

    # Invoice numbers match ignoring case and outer spaces.
    async def latestWithInvoice(self, supplierId: int, invoiceNo: str) -> InwardMatch | None:
        return await self.latestMatch(
            Inward.supplierId == supplierId,
            func.lower(func.btrim(Inward.supplierInvoiceNo)) == invoiceNo.strip().lower(),
        )

    async def latestMatch(self, *conditions: ColumnElement[bool]) -> InwardMatch | None:
        statement = (
            select(Inward.id, Inward.inwardNo, Inward.receivedOn)
            .where(Inward.status == INWARD_STATUS_CONFIRMED, *conditions)
            .order_by(Inward.id.desc())
            .limit(1)
        )
        found = (await self.session.execute(statement)).first()
        return InwardMatch(id=found[0], inwardNo=found[1], receivedOn=found[2]) if found else None


def rollCountOf() -> ScalarSelect[int]:
    return select(func.count(Roll.id)).where(Roll.inwardId == Inward.id).scalar_subquery()


def millWeightOf() -> ScalarSelect[Decimal]:
    return (
        select(func.coalesce(func.sum(Roll.millWeightKg), 0))
        .where(Roll.inwardId == Inward.id)
        .scalar_subquery()
    )


def viewStatement() -> AnySelect:
    canceller = aliased(User)
    return (
        select(
            Inward, Supplier.name, User.fullName, rollCountOf(), millWeightOf(), canceller.fullName
        )
        .outerjoin(Supplier, Supplier.id == Inward.supplierId)
        .join(User, User.id == Inward.createdBy)
        .outerjoin(canceller, canceller.id == Inward.cancelledBy)
        .execution_options(populate_existing=True)
    )


def viewOf(row: Any) -> InwardView:
    inward, supplierName, createdByName, rollCount, millKg, cancelledByName = row
    return InwardView(
        inward=inward,
        supplierName=supplierName,
        createdByName=createdByName,
        rollCount=rollCount,
        totalMillWeightKg=Decimal(millKg),
        cancelledByName=cancelledByName,
    )


# Search matches the inward number or the supplier's invoice number.
def conditionsOf(filters: InwardFilters) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if filters.search:
        pattern = containsPattern(filters.search.strip())
        conditions.append(
            or_(Inward.inwardNo.ilike(pattern), Inward.supplierInvoiceNo.ilike(pattern))
        )
    if filters.supplierId is not None:
        conditions.append(Inward.supplierId == filters.supplierId)
    return conditions
