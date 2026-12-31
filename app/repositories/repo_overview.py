# The Overview's figures: stock by status, active holds, this month's
# dispatches, holds ending soon, recent dispatches and available stock by
# film. Each is one grouped query.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_dispatch import DispatchStatus
from app.constants.const_holds import HoldStatus
from app.constants.const_rolls import RollStatus
from app.models.model_dispatch import Dispatch, DispatchItem
from app.models.model_holds import Hold, HoldItem
from app.models.model_inwards import Roll
from app.models.model_masters import Customer


# Rolls and their mill weight.
@dataclass(frozen=True)
class RollFigure:
    rolls: int
    kg: Decimal


# A window of time: holds ending in it, dispatches dated in it.
@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime


@dataclass(frozen=True)
class EndingHold:
    id: int
    holdNo: str
    customer: str
    rolls: int
    kg: Decimal
    expiresAt: datetime


@dataclass(frozen=True)
class RecentDispatch:
    id: int
    dispatchNo: str
    customer: str
    rolls: int
    kg: Decimal
    dispatchedAt: datetime
    needsReview: bool


@dataclass(frozen=True)
class FilmFigure:
    film: str
    rolls: int
    kg: Decimal


# One spec's available and on-hold stock (the summary download).
@dataclass(frozen=True)
class SpecStock:
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal
    availableRolls: int
    availableKg: Decimal
    heldRolls: int
    heldKg: Decimal


class OverviewRepositoryInf(ABC):
    @abstractmethod
    async def stockByStatus(self) -> dict[str, RollFigure]: ...

    @abstractmethod
    async def activeHolds(self) -> int: ...

    @abstractmethod
    async def dispatchedSince(self, since: date) -> RollFigure: ...

    @abstractmethod
    async def holdsEnding(self, window: Window, limit: int) -> list[EndingHold]: ...

    @abstractmethod
    async def dispatchesSince(self, since: date, limit: int) -> list[RecentDispatch]: ...

    @abstractmethod
    async def availableByFilm(self) -> list[FilmFigure]: ...

    @abstractmethod
    async def stockBySpec(self) -> list[SpecStock]: ...


class OverviewRepository(OverviewRepositoryInf):
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # Available and on-hold rolls (the statuses in stock), by status.
    async def stockByStatus(self) -> dict[str, RollFigure]:
        statement = (
            select(Roll.status, func.count(), func.coalesce(func.sum(Roll.millWeightKg), 0))
            .where(Roll.status.in_((RollStatus.AVAILABLE, RollStatus.ON_HOLD)))
            .group_by(Roll.status)
        )
        return {
            status: RollFigure(int(rolls), Decimal(kg))
            for status, rolls, kg in await self.session.execute(statement)
        }

    async def activeHolds(self) -> int:
        statement = select(func.count()).where(Hold.status == HoldStatus.ACTIVE)
        return int(await self.session.scalar(statement) or 0)

    # Items still out on completed dispatches dated from `since`, by their
    # dispatched weight.
    async def dispatchedSince(self, since: date) -> RollFigure:
        statement = (
            select(func.count(), func.coalesce(func.sum(DispatchItem.weightKg), 0))
            .join(Dispatch, Dispatch.id == DispatchItem.dispatchId)
            .where(
                Dispatch.status == DispatchStatus.COMPLETED,
                Dispatch.dispatchDate >= since,
                DispatchItem.isCancelled.is_(False),
            )
        )
        rolls, kg = (await self.session.execute(statement)).one()
        return RollFigure(int(rolls), Decimal(kg))

    # Active holds ending in the window, soonest first, with their open rolls.
    async def holdsEnding(self, window: Window, limit: int) -> list[EndingHold]:
        statement = (
            select(
                Hold.id,
                Hold.holdNo,
                Customer.name,
                func.count(HoldItem.rollId),
                func.coalesce(func.sum(Roll.millWeightKg), 0),
                Hold.expiresAt,
            )
            .join(Customer, Customer.id == Hold.customerId)
            .join(HoldItem, (HoldItem.holdId == Hold.id) & HoldItem.releasedAt.is_(None))
            .join(Roll, Roll.id == HoldItem.rollId)
            .where(
                Hold.status == HoldStatus.ACTIVE,
                Hold.expiresAt > window.start,
                Hold.expiresAt <= window.end,
            )
            .group_by(Hold.id, Customer.name)
            .order_by(Hold.expiresAt, Hold.id)
            .limit(limit)
        )
        return [endingHoldOf(row) for row in await self.session.execute(statement)]

    # Completed dispatches dated from `since`, newest first, with the rolls
    # still on them.
    async def dispatchesSince(self, since: date, limit: int) -> list[RecentDispatch]:
        statement = (
            select(
                Dispatch.id,
                Dispatch.dispatchNo,
                Customer.name,
                func.count(DispatchItem.rollId),
                func.coalesce(func.sum(DispatchItem.weightKg), 0),
                Dispatch.createdAt,
                Dispatch.needsReview,
            )
            .join(Customer, Customer.id == Dispatch.customerId)
            .join(
                DispatchItem,
                (DispatchItem.dispatchId == Dispatch.id) & DispatchItem.isCancelled.is_(False),
            )
            .where(Dispatch.status == DispatchStatus.COMPLETED, Dispatch.dispatchDate >= since)
            .group_by(Dispatch.id, Customer.name)
            .order_by(Dispatch.createdAt.desc(), Dispatch.id.desc())
            .limit(limit)
        )
        return [RecentDispatch(*row) for row in await self.session.execute(statement)]

    # Available stock per film, largest first.
    async def availableByFilm(self) -> list[FilmFigure]:
        kg = func.coalesce(func.sum(Roll.millWeightKg), 0)
        statement = (
            select(Roll.film, func.count(), kg)
            .where(Roll.status == RollStatus.AVAILABLE)
            .group_by(Roll.film)
            .order_by(kg.desc(), Roll.film)
        )
        return [
            FilmFigure(film, int(rolls), Decimal(total))
            for film, rolls, total in await self.session.execute(statement)
        ]

    # Available and on-hold stock per spec, by film, treatment (none first),
    # micron and width.
    async def stockBySpec(self) -> list[SpecStock]:
        spec = (Roll.film, Roll.treatment, Roll.micron, Roll.widthMm)
        available = Roll.status == RollStatus.AVAILABLE
        held = Roll.status == RollStatus.ON_HOLD
        statement = (
            select(
                *spec,
                func.count().filter(available),
                func.coalesce(func.sum(Roll.millWeightKg).filter(available), 0),
                func.count().filter(held),
                func.coalesce(func.sum(Roll.millWeightKg).filter(held), 0),
            )
            .where(Roll.status.in_((RollStatus.AVAILABLE, RollStatus.ON_HOLD)))
            .group_by(*spec)
            .order_by(Roll.film, Roll.treatment.asc().nulls_first(), Roll.micron, Roll.widthMm)
        )
        return [SpecStock(*row) for row in await self.session.execute(statement)]


def endingHoldOf(row: Any) -> EndingHold:
    holdId, holdNo, customer, rolls, kg, expiresAt = row
    return EndingHold(holdId, holdNo, customer, int(rolls), Decimal(kg), expiresAt)
