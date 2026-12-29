# Scans of a loading list: a scan by the phone's id (a retry), every scan of
# a list with its roll and the people named on it, and the scans that put a
# roll on the truck.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import aliased

from app.models.model_inwards import Roll
from app.models.model_loads import DispatchLoadScan
from app.models.model_users import User
from app.repositories.base_repository import BaseRepository


# A scan with its roll (None: an unknown code), the held roll a swap replaces
# and the people named on it.
@dataclass(frozen=True)
class ScanRow:
    scan: DispatchLoadScan
    roll: Roll | None
    swapForRollNo: str | None
    scannedByName: str
    removedByName: str | None


class LoadScanRepositoryInf(ABC):
    @abstractmethod
    async def get(self, rowId: int, forUpdate: bool = False) -> DispatchLoadScan | None: ...

    @abstractmethod
    async def add(self, row: DispatchLoadScan) -> DispatchLoadScan: ...

    @abstractmethod
    async def byClientScan(self, clientScanId: UUID) -> DispatchLoadScan | None: ...

    @abstractmethod
    async def rows(self, loadId: int) -> list[ScanRow]: ...

    @abstractmethod
    async def onTruck(self, loadId: int) -> list[DispatchLoadScan]: ...


class LoadScanRepository(BaseRepository[DispatchLoadScan], LoadScanRepositoryInf):
    model = DispatchLoadScan

    async def byClientScan(self, clientScanId: UUID) -> DispatchLoadScan | None:
        statement = select(DispatchLoadScan).where(DispatchLoadScan.clientScanId == clientScanId)
        return (await self.session.scalars(statement)).first()

    # Every scan of the list, newest first.
    async def rows(self, loadId: int) -> list[ScanRow]:
        held = aliased(Roll)
        scanner = aliased(User)
        remover = aliased(User)
        statement = (
            select(DispatchLoadScan, Roll, held.rollNo, scanner.fullName, remover.fullName)
            .outerjoin(Roll, Roll.id == DispatchLoadScan.rollId)
            .outerjoin(held, held.id == DispatchLoadScan.swapForRollId)
            .join(scanner, scanner.id == DispatchLoadScan.scannedBy)
            .outerjoin(remover, remover.id == DispatchLoadScan.removedBy)
            .where(DispatchLoadScan.loadId == loadId)
            .order_by(DispatchLoadScan.id.desc())
            .execution_options(populate_existing=True)
        )
        return [ScanRow(*found) for found in await self.session.execute(statement)]

    # The scans that put a roll on the truck and weren't taken off, oldest first.
    async def onTruck(self, loadId: int) -> list[DispatchLoadScan]:
        statement = (
            select(DispatchLoadScan)
            .where(
                DispatchLoadScan.loadId == loadId,
                DispatchLoadScan.onLoad.is_(True),
                DispatchLoadScan.removedAt.is_(None),
            )
            .order_by(DispatchLoadScan.id)
        )
        return list(await self.session.scalars(statement))
