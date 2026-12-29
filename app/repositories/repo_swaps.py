# Swaps of a dispatch (a roll loaded in place of a held one) and the loading
# list a dispatch was finalized from: what the review shows, the swap being
# decided (locked), and whether any swap is still open.

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import aliased

from app.constants.const_loads import ScanReason
from app.models.model_dispatch import DispatchSwap
from app.models.model_loads import DispatchLoad, DispatchLoadScan
from app.models.model_users import User
from app.repositories.base_repository import BaseRepository


# A swap with the names of who made and who decided it.
@dataclass(frozen=True)
class SwapRow:
    swap: DispatchSwap
    createdByName: str
    resolvedByName: str | None


# The loading list a dispatch came from, and what it loaded: rolls of the
# hold or list (matched) and swaps.
@dataclass(frozen=True)
class LoadSummaryRow:
    loadId: int
    loadNo: str
    finalizedAt: datetime | None
    matched: int
    swapped: int


class SwapRepositoryInf(ABC):
    @abstractmethod
    async def get(self, rowId: int, forUpdate: bool = False) -> DispatchSwap | None: ...

    @abstractmethod
    async def addMany(self, swaps: Sequence[DispatchSwap]) -> None: ...

    @abstractmethod
    async def rows(self, dispatchId: int) -> list[SwapRow]: ...

    @abstractmethod
    async def openCount(self, dispatchId: int) -> int: ...

    @abstractmethod
    async def loadSummary(self, loadId: int) -> LoadSummaryRow | None: ...


class SwapRepository(BaseRepository[DispatchSwap], SwapRepositoryInf):
    model = DispatchSwap

    async def addMany(self, swaps: Sequence[DispatchSwap]) -> None:
        self.session.add_all(swaps)
        await self.session.flush()

    # The dispatch's swaps, oldest first.
    async def rows(self, dispatchId: int) -> list[SwapRow]:
        creator = aliased(User)
        resolver = aliased(User)
        statement = (
            select(DispatchSwap, creator.fullName, resolver.fullName)
            .join(creator, creator.id == DispatchSwap.createdBy)
            .outerjoin(resolver, resolver.id == DispatchSwap.resolvedBy)
            .where(DispatchSwap.dispatchId == dispatchId)
            .order_by(DispatchSwap.id)
            .execution_options(populate_existing=True)
        )
        return [SwapRow(*found) for found in await self.session.execute(statement)]

    async def openCount(self, dispatchId: int) -> int:
        statement = select(func.count()).where(
            DispatchSwap.dispatchId == dispatchId, DispatchSwap.resolution.is_(None)
        )
        return await self.session.scalar(statement) or 0

    # The list, and its scans that put a roll on the truck (not taken off).
    async def loadSummary(self, loadId: int) -> LoadSummaryRow | None:
        live = DispatchLoadScan.onLoad.is_(True) & DispatchLoadScan.removedAt.is_(None)
        swap = DispatchLoadScan.reason == ScanReason.SWAP
        statement = (
            select(
                DispatchLoad.id,
                DispatchLoad.loadNo,
                DispatchLoad.finalizedAt,
                func.count(DispatchLoadScan.id).filter(live & ~swap),
                func.count(DispatchLoadScan.id).filter(live & swap),
            )
            .outerjoin(DispatchLoadScan, DispatchLoadScan.loadId == DispatchLoad.id)
            .where(DispatchLoad.id == loadId)
            .group_by(DispatchLoad.id)
        )
        found = (await self.session.execute(statement)).first()
        return LoadSummaryRow(*found) if found else None
