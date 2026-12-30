# The rolls that left a hold: released by hand, expired, or dispatched (with
# the dispatch, its buyer and the weight it went at), newest first.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.constants.const_rolls import MovementType
from app.models.model_dispatch import Dispatch, DispatchItem
from app.models.model_inwards import Roll, RollMovement
from app.models.model_masters import Customer
from app.models.model_users import User

LEAVING_MOVES = (
    MovementType.RELEASE,
    MovementType.EXPIRE,
    MovementType.DISPATCH,
    MovementType.MARK_MISSING,
)


# A roll that left a hold, with who moved it (None = the system) and, when it
# was dispatched, the dispatch.
@dataclass(frozen=True)
class DepartureRow:
    movement: RollMovement
    rollNo: str
    userName: str | None
    dispatchNo: str | None
    buyerName: str | None
    dispatchKg: Decimal | None


class HoldDepartureRepositoryInf(ABC):
    @abstractmethod
    async def departures(self, holdId: int, limit: int) -> list[DepartureRow]: ...


class HoldDepartureRepository(HoldDepartureRepositoryInf):
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def departures(self, holdId: int, limit: int) -> list[DepartureRow]:
        buyer = aliased(Customer)
        statement = (
            select(
                RollMovement,
                Roll.rollNo,
                User.fullName,
                Dispatch.dispatchNo,
                buyer.name,
                DispatchItem.weightKg,
            )
            .join(Roll, Roll.id == RollMovement.rollId)
            .outerjoin(User, User.id == RollMovement.userId)
            .outerjoin(Dispatch, Dispatch.id == RollMovement.dispatchId)
            .outerjoin(buyer, buyer.id == Dispatch.customerId)
            .outerjoin(
                DispatchItem,
                and_(
                    DispatchItem.dispatchId == RollMovement.dispatchId,
                    DispatchItem.rollId == RollMovement.rollId,
                ),
            )
            .where(RollMovement.holdId == holdId, RollMovement.type.in_(LEAVING_MOVES))
            .order_by(RollMovement.at.desc(), RollMovement.id.desc())
            .limit(limit)
        )
        return [DepartureRow(*found) for found in await self.session.execute(statement)]
