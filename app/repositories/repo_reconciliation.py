# The packing-list check of an inward: its list, the list's lines, the
# comparison's lines, and what the comparison reads (the inward's rolls and
# each film's weight tolerance).

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.constants.const_reconciliation import (
    PACKING_LIST_STATUS_CANCELLED,
    PACKING_LIST_STATUS_CONFIRMED,
)
from app.models.model_inwards import Inward, Roll
from app.models.model_masters import Film, Supplier
from app.models.model_reconciliation import InwardReconLine, PackingList, PackingListLine
from app.models.model_users import User


# An inward with its supplier's name.
@dataclass(frozen=True)
class InwardFacts:
    inward: Inward
    supplier: str | None


# The current list with who uploaded it and how many lines it has.
@dataclass(frozen=True)
class ListFacts:
    packingList: PackingList
    uploadedBy: str
    lines: int


# A line of the current comparison with what it shows: the list line's
# supplier roll number, the roll's number and who decided it.
@dataclass(frozen=True)
class ReconRow:
    line: InwardReconLine
    supplierRollNo: str | None
    rollNo: str | None
    decidedBy: str | None


# A supplier list number already used on another inward.
@dataclass(frozen=True)
class ListNumber:
    supplierId: int
    supplierListNo: str
    inwardId: int


class ReconRepositoryInf(ABC):
    @abstractmethod
    async def inward(self, inwardId: int, forUpdate: bool = False) -> InwardFacts | None: ...

    @abstractmethod
    async def currentList(self, inwardId: int) -> ListFacts | None: ...

    @abstractmethod
    async def listNumberTaken(self, number: ListNumber) -> bool: ...

    @abstractmethod
    async def addList(self, packingList: PackingList) -> PackingList: ...

    @abstractmethod
    async def addListLines(self, lines: Sequence[PackingListLine]) -> None: ...

    @abstractmethod
    async def addReconLines(self, lines: Sequence[InwardReconLine]) -> None: ...

    @abstractmethod
    async def supersede(self, inwardId: int, at: datetime) -> None: ...

    @abstractmethod
    async def currentRows(self, inwardId: int) -> list[ReconRow]: ...

    @abstractmethod
    async def lockLines(self, inwardId: int, lineIds: Sequence[int]) -> list[InwardReconLine]: ...

    @abstractmethod
    async def receivedRolls(self, inwardId: int) -> list[Roll]: ...

    @abstractmethod
    async def tolerances(self) -> dict[str, Decimal]: ...

    @abstractmethod
    async def flush(self) -> None: ...


class ReconRepository(ReconRepositoryInf):
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def inward(self, inwardId: int, forUpdate: bool = False) -> InwardFacts | None:
        statement = (
            select(Inward, Supplier.name)
            .join(Supplier, Supplier.id == Inward.supplierId, isouter=True)
            .where(Inward.id == inwardId)
        )
        if forUpdate:
            statement = statement.with_for_update(of=Inward)
        found = (await self.session.execute(statement)).first()
        return InwardFacts(inward=found[0], supplier=found[1]) if found else None

    async def currentList(self, inwardId: int) -> ListFacts | None:
        lines = (
            select(func.count())
            .where(PackingListLine.packingListId == PackingList.id)
            .scalar_subquery()
        )
        statement = (
            select(PackingList, User.fullName, lines)
            .join(User, User.id == PackingList.createdBy)
            .where(
                PackingList.inwardId == inwardId,
                PackingList.status == PACKING_LIST_STATUS_CONFIRMED,
            )
        )
        found = (await self.session.execute(statement)).first()
        if found is None:
            return None
        return ListFacts(packingList=found[0], uploadedBy=found[1], lines=int(found[2]))

    # Used by a list still in force, on another inward of the same supplier.
    async def listNumberTaken(self, number: ListNumber) -> bool:
        statement = select(PackingList.id).where(
            PackingList.supplierId == number.supplierId,
            func.lower(func.btrim(PackingList.supplierListNo))
            == number.supplierListNo.strip().lower(),
            PackingList.status != PACKING_LIST_STATUS_CANCELLED,
            PackingList.inwardId != number.inwardId,
        )
        return await self.session.scalar(statement.limit(1)) is not None

    async def addList(self, packingList: PackingList) -> PackingList:
        self.session.add(packingList)
        await self.session.flush()
        return packingList

    async def addListLines(self, lines: Sequence[PackingListLine]) -> None:
        self.session.add_all(lines)
        await self.session.flush()

    async def addReconLines(self, lines: Sequence[InwardReconLine]) -> None:
        self.session.add_all(lines)
        await self.session.flush()

    async def supersede(self, inwardId: int, at: datetime) -> None:
        statement = (
            update(InwardReconLine)
            .where(InwardReconLine.inwardId == inwardId, InwardReconLine.supersededAt.is_(None))
            .values(supersededAt=at)
        )
        await self.session.execute(statement)

    # The current comparison, in line order (list lines first, then extras).
    async def currentRows(self, inwardId: int) -> list[ReconRow]:
        decider = aliased(User)
        statement = (
            select(InwardReconLine, PackingListLine.supplierRollNo, Roll.rollNo, decider.fullName)
            .join(
                PackingListLine,
                PackingListLine.id == InwardReconLine.packingListLineId,
                isouter=True,
            )
            .join(Roll, Roll.id == InwardReconLine.rollId, isouter=True)
            .join(decider, decider.id == InwardReconLine.decidedBy, isouter=True)
            .where(InwardReconLine.inwardId == inwardId, InwardReconLine.supersededAt.is_(None))
            .order_by(PackingListLine.lineNo.asc().nulls_last(), InwardReconLine.id)
        )
        return [ReconRow(*row) for row in await self.session.execute(statement)]

    # Current lines of the inward with these ids, locked, in id order.
    async def lockLines(self, inwardId: int, lineIds: Sequence[int]) -> list[InwardReconLine]:
        statement = (
            select(InwardReconLine)
            .where(
                InwardReconLine.inwardId == inwardId,
                InwardReconLine.supersededAt.is_(None),
                InwardReconLine.id.in_(lineIds),
            )
            .order_by(InwardReconLine.id)
            .with_for_update()
        )
        return list((await self.session.scalars(statement)).all())

    async def receivedRolls(self, inwardId: int) -> list[Roll]:
        statement = select(Roll).where(Roll.inwardId == inwardId).order_by(Roll.id)
        return list((await self.session.scalars(statement)).all())

    # Film name -> its packing tolerance, for films that set one.
    async def tolerances(self) -> dict[str, Decimal]:
        statement = select(Film.name, Film.packingTolerancePct).where(
            Film.packingTolerancePct.is_not(None)
        )
        rows = await self.session.execute(statement)
        return {name: Decimal(pct) for name, pct in rows if pct is not None}

    async def flush(self) -> None:
        await self.session.flush()
